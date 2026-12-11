using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace REA.Revit
{
    /// <summary>A pairing request from REA Spacio, shown in Revit for the user to allow or decline.</summary>
    public sealed class ReaPairRequest
    {
        public string Origin = "";
        public string Code = "";              // 6 digits, also shown in the browser: the user checks they match
        public ReaHandoff Handoff = new ReaHandoff();
    }

    /// <summary>
    /// The live link between REA Spacio (in the browser, hosted or on this PC) and Revit.
    ///
    /// REA for Revit starts this listener when Revit starts, on 127.0.0.1 only, so REA Spacio can find Revit
    /// (GET /rea/ping). To go live, REA Spacio posts the scheme to /rea/pair with a 6-digit code it also shows in the
    /// browser; Revit asks the user "Allow?" showing the same code. Allowed → the answer carries a session key, and
    /// REA Spacio sends each new version to /rea/handoff with "X-REA-Session: key" as the design changes.
    /// A code typed from the Revit window (X-REA-Pairing-Code on /rea/handoff) also pairs, for older REA Spacio pages.
    /// Safety:
    ///  - loopback only (never reachable from the network);
    ///  - only allowed REA origins (browser-enforced Origin header), and later versions only from the page that paired;
    ///  - pairing needs the user's click in Revit (or the typed one-time code); one request at a time; three declined
    ///    or unanswered requests pause pairing for 10 minutes;
    ///  - the session key is 256-bit random, compared in constant time, dropped after 8 idle hours or on Stop link;
    ///  - at most 60 MB, then the JSON is checked by <see cref="ReaHandoffReader"/> before anything is built.
    /// </summary>
    public sealed class ReaLinkServer : IDisposable
    {
        public static readonly int[] Ports = { 47110, 47111, 47112, 47113 };
        public static readonly string[] DefaultOrigins =
        {
            "https://spacio.reaspacio.duckdns.org",
            "http://127.0.0.1:8777", "http://localhost:8777",       // REA Spacio run on this PC (run.bat, default port 8777)
        };
        public static readonly TimeSpan SessionIdle = TimeSpan.FromHours(8);
        public static TimeSpan ApproveTimeout = TimeSpan.FromSeconds(90);

        private readonly TcpListener _listener;
        private readonly HashSet<string> _origins;
        private readonly CancellationTokenSource _cts = new CancellationTokenSource();
        private readonly object _lock = new object();
        private readonly TimeSpan _codeLifetime;
        private string _code;
        private DateTime _codeExpires;
        private bool _codeUsed;
        private int _wrongCodes;
        private string? _session;
        private string? _sessionOrigin;
        private DateTime _lastSeen;
        private int _received;
        private int _pairPending;
        private readonly List<DateTime> _refusals = new List<DateTime>();

        public int Port { get; }
        public string Version { get; set; } = "0.0.0";

        /// <summary>The typed fallback code (shown in the Revit window); valid for 10 minutes, once.</summary>
        public string Code { get { lock (_lock) return _code; } }

        /// <summary>Raised on a background thread with each checked handoff (the first after pairing, then every live update).</summary>
        public event Action<ReaHandoff, string>? Received;
        /// <summary>Raised when a new live session starts (by approval or typed code).</summary>
        public event Action<string>? Paired;
        /// <summary>Asks the user in Revit to allow a pairing; true = allowed. Without it, /rea/pair is refused.</summary>
        public Func<ReaPairRequest, Task<bool>>? Approve;
        /// <summary>Returns the JSON object answered on GET /rea/status (what Revit has applied so far).</summary>
        public Func<string>? StatusJson;
        /// <summary>The open Revit project's title, for REA Spacio to show ("Revit: Tower A").</summary>
        public Func<string?>? DocumentTitle;
        /// <summary>The changes made in Revit to REA elements (GET /rea/changes), as a JSON object.</summary>
        public Func<string>? ChangesJson;
        /// <summary>"Keep REA's version" for these change ids (POST /rea/changes/restore); false = none of them is pending.</summary>
        public Func<string[], bool>? Restore;
        /// <summary>Status lines (refused page, wrong code, session ended…).</summary>
        public event Action<string>? Status;

        public bool IsPaired { get { lock (_lock) return _session != null; } }
        public int ReceivedCount => Volatile.Read(ref _received);

        private ReaLinkServer(TcpListener l, int port, IEnumerable<string> origins, TimeSpan codeLifetime, string? code)
        {
            _listener = l; Port = port; _codeLifetime = codeLifetime;
            _origins = new HashSet<string>(origins.Select(o => o.TrimEnd('/')), StringComparer.OrdinalIgnoreCase);
            _code = code ?? NewCode();
            _codeExpires = DateTime.UtcNow + codeLifetime;
        }

        public static ReaLinkServer Start(IEnumerable<string>? origins = null, TimeSpan? lifetime = null, int[]? ports = null, string? fixedCodeForTests = null)
        {
            foreach (var port in ports ?? Ports)
            {
                var l = new TcpListener(IPAddress.Loopback, port);
                try { l.Start(); }
                catch (SocketException) { continue; }                         // port in use: try the next one
                var s = new ReaLinkServer(l, port, origins ?? DefaultOrigins, lifetime ?? TimeSpan.FromMinutes(10), fixedCodeForTests);
                _ = Task.Run(s.Loop);
                return s;
            }
            throw new InvalidOperationException("No free port for the REA link (47110–47113 are all in use).");
        }

        /// <summary>A fresh typed code, valid for 10 minutes (the Revit window's "New code").</summary>
        public string RenewCode()
        {
            lock (_lock) { _code = NewCode(); _codeExpires = DateTime.UtcNow + _codeLifetime; _codeUsed = false; _wrongCodes = 0; return _code; }
        }

        /// <summary>Ends the live session (Stop link); Revit keeps listening so REA Spacio can pair again.</summary>
        public void EndSession()
        {
            lock (_lock) { _session = null; _sessionOrigin = null; }
            Status?.Invoke("Live link stopped.");
        }

        public static string NewSessionKey()
        {
            var b = new byte[32];
            using (var r = RandomNumberGenerator.Create()) r.GetBytes(b);
            return BitConverter.ToString(b).Replace("-", "").ToLowerInvariant();
        }

        public static string NewCode()
        {
            var b = new byte[4];
            using (var r = RandomNumberGenerator.Create()) r.GetBytes(b);
            return (BitConverter.ToUInt32(b, 0) % 900000 + 100000).ToString();
        }

        private async Task Loop()
        {
            while (!_cts.IsCancellationRequested)
            {
                bool idle;
                lock (_lock) idle = _session != null && DateTime.UtcNow - _lastSeen > SessionIdle;
                if (idle) { lock (_lock) { _session = null; _sessionOrigin = null; } Status?.Invoke("The live link ended after 8 idle hours."); }
                TcpClient c;
                try
                {
                    var accept = _listener.AcceptTcpClientAsync();
                    var timeout = Task.Delay(TimeSpan.FromSeconds(1), _cts.Token);
                    if (await Task.WhenAny(accept, timeout).ConfigureAwait(false) != accept) continue;
                    c = accept.Result;
                }
                catch { if (_cts.IsCancellationRequested) return; continue; }
                _ = Task.Run(() => Handle(c));
            }
        }

        private string StartSession(string origin)
        {
            lock (_lock)
            {
                _session = NewSessionKey();
                _sessionOrigin = origin;
                _lastSeen = DateTime.UtcNow;
                return _session;
            }
        }

        private async Task Handle(TcpClient client)
        {
            using (client)
            {
                client.ReceiveTimeout = 15000; client.SendTimeout = 15000;
                var stream = client.GetStream();
                HttpRequest? req;
                try { req = await HttpRequest.Read(stream, ReaHandoffReader.MaxBytes).ConfigureAwait(false); }
                catch (Exception ex) { await Respond(stream, 400, null, "{\"error\":\"" + Esc(ex.Message) + "\"}").ConfigureAwait(false); return; }
                if (req == null) return;

                var origin = req.Header("origin")?.TrimEnd('/');
                bool originOk = origin != null && _origins.Contains(origin);
                string? allow = originOk ? origin : null;

                if (req.Method == "OPTIONS")      // CORS + Private Network Access preflight from the browser
                {
                    await Respond(stream, originOk ? 204 : 403, allow, null).ConfigureAwait(false);
                    return;
                }
                if (!originOk)
                {
                    Status?.Invoke($"Refused a connection from {(origin ?? "an unknown page")}.");
                    await Respond(stream, 403, null, "{\"error\":\"This page is not allowed to send to Revit.\"}").ConfigureAwait(false);
                    return;
                }
                if (req.Method == "GET" && req.Path == "/rea/ping")
                {
                    string? doc = null;
                    try { doc = DocumentTitle?.Invoke(); } catch { }
                    await Respond(stream, 200, allow, "{\"ok\":true,\"app\":\"REA for Revit\",\"version\":\"" + Esc(Version) + "\",\"live\":true,\"paired\":" +
                                                      (IsPaired ? "true" : "false") + ",\"needs_code\":false,\"document\":" + (doc == null ? "null" : "\"" + Esc(doc) + "\"") + "}").ConfigureAwait(false);
                    return;
                }
                var sessionHeader = req.Header("x-rea-session");
                bool inSession;
                lock (_lock) inSession = _session != null && sessionHeader != null && FixedEquals(sessionHeader, _session)
                                         && string.Equals(origin, _sessionOrigin, StringComparison.OrdinalIgnoreCase);
                if (req.Method == "GET" && req.Path == "/rea/status")
                {
                    if (!inSession) { await Respond(stream, 401, allow, "{\"error\":\"Not linked. Go live again from REA Spacio.\"}").ConfigureAwait(false); return; }
                    lock (_lock) _lastSeen = DateTime.UtcNow;
                    await Respond(stream, 200, allow, StatusJson?.Invoke() ?? "{\"ok\":true}").ConfigureAwait(false);
                    return;
                }
                if (req.Method == "GET" && req.Path == "/rea/changes" && inSession)
                {
                    lock (_lock) _lastSeen = DateTime.UtcNow;
                    string json;
                    try { json = ChangesJson?.Invoke() ?? "{\"ok\":true,\"changes\":[]}"; }
                    catch (Exception) { json = "{\"ok\":true,\"changes\":[]}"; }
                    await Respond(stream, 200, allow, json).ConfigureAwait(false);
                    return;
                }
                if (req.Method == "POST" && req.Path == "/rea/changes/restore" && inSession)
                {
                    string[] ids;
                    try { ids = ParseIds(Encoding.UTF8.GetString(req.Body)); }
                    catch (Exception) { await Respond(stream, 400, allow, "{\"error\":\"Send {\\\"ids\\\": [...]} with the changes to undo.\"}").ConfigureAwait(false); return; }
                    lock (_lock) _lastSeen = DateTime.UtcNow;
                    bool ok = false;
                    try { ok = Restore?.Invoke(ids) ?? false; } catch (Exception) { ok = false; }
                    await Respond(stream, ok ? 202 : 404, allow, ok ? "{\"ok\":true}" : "{\"error\":\"Those changes are no longer waiting in Revit.\"}").ConfigureAwait(false);
                    return;
                }
                if (req.Method == "POST" && req.Path == "/rea/handoff" && inSession)
                {
                    ReaHandoff upd;
                    try { upd = ReaHandoffReader.Parse(Encoding.UTF8.GetString(req.Body)); }
                    catch (ReaHandoffException ex) { await Respond(stream, 422, allow, "{\"error\":\"" + Esc(ex.Message) + "\"}").ConfigureAwait(false); return; }
                    lock (_lock) _lastSeen = DateTime.UtcNow;
                    int n = Interlocked.Increment(ref _received);
                    await Respond(stream, 202, allow, "{\"ok\":true,\"received\":" + n + "}").ConfigureAwait(false);
                    Received?.Invoke(upd, origin!);
                    return;
                }
                if (sessionHeader != null)
                {
                    await Respond(stream, 401, allow, "{\"error\":\"The live link ended in Revit. Go live again from REA Spacio.\"}").ConfigureAwait(false);
                    return;
                }
                if (req.Method == "POST" && req.Path == "/rea/pair") { await Pair(stream, req, origin!).ConfigureAwait(false); return; }
                if (req.Method == "POST" && req.Path == "/rea/handoff") { await TypedCodePair(stream, req, origin!).ConfigureAwait(false); return; }
                await Respond(stream, 404, allow, "{\"error\":\"Not found.\"}").ConfigureAwait(false);
            }
        }

        /// <summary>One-click pairing: the user allows it in Revit after checking the code matches the browser.</summary>
        private async Task Pair(Stream stream, HttpRequest req, string origin)
        {
            var code = req.Header("x-rea-pair-code") ?? "";
            if (code.Length != 6 || !code.All(char.IsDigit)) { await Respond(stream, 400, origin, "{\"error\":\"Send a 6-digit code in X-REA-Pair-Code.\"}").ConfigureAwait(false); return; }
            if (Approve == null) { await Respond(stream, 403, origin, "{\"error\":\"This Revit cannot be paired from the browser.\"}").ConfigureAwait(false); return; }
            bool paused;
            lock (_lock)
            {
                _refusals.RemoveAll(t => DateTime.UtcNow - t > TimeSpan.FromMinutes(10));
                paused = _refusals.Count >= 3;
            }
            if (paused) { await Respond(stream, 429, origin, "{\"error\":\"Pairing is paused for 10 minutes after three declined or unanswered requests.\"}").ConfigureAwait(false); return; }
            if (Interlocked.CompareExchange(ref _pairPending, 1, 0) != 0) { await Respond(stream, 409, origin, "{\"error\":\"Revit is already asking about another link. Answer it in Revit first.\"}").ConfigureAwait(false); return; }
            try
            {
                ReaHandoff h;
                try { h = ReaHandoffReader.Parse(Encoding.UTF8.GetString(req.Body)); }
                catch (ReaHandoffException ex) { await Respond(stream, 422, origin, "{\"error\":\"" + Esc(ex.Message) + "\"}").ConfigureAwait(false); return; }
                var ask = Approve(new ReaPairRequest { Origin = origin, Code = code, Handoff = h });
                var done = await Task.WhenAny(ask, Task.Delay(ApproveTimeout)).ConfigureAwait(false);
                bool allowed = done == ask && ask.Status == TaskStatus.RanToCompletion && ask.Result;
                if (!allowed)
                {
                    lock (_lock) _refusals.Add(DateTime.UtcNow);
                    if (done != ask) await Respond(stream, 408, origin, "{\"error\":\"No answer in Revit. Try again and press Allow in Revit.\"}").ConfigureAwait(false);
                    else await Respond(stream, 403, origin, "{\"error\":\"The link was declined in Revit.\"}").ConfigureAwait(false);
                    return;
                }
                var session = StartSession(origin);
                int count = Interlocked.Increment(ref _received);
                await Respond(stream, 200, origin, "{\"ok\":true,\"live\":true,\"session\":\"" + session + "\",\"received\":" + count +
                                                   ",\"message\":\"Linked to Revit. Changes you make will follow in Revit.\"}").ConfigureAwait(false);
                Status?.Invoke($"Linked to {origin}.");
                Paired?.Invoke(origin);
                Received?.Invoke(h, origin);
            }
            finally { Interlocked.Exchange(ref _pairPending, 0); }
        }

        /// <summary>Fallback pairing with the code shown in the Revit window (single use, 10 minutes, 5 tries).</summary>
        private async Task TypedCodePair(Stream stream, HttpRequest req, string origin)
        {
            var typed = req.Header("x-rea-pairing-code") ?? "";
            string code; bool expired, used; int wrong;
            lock (_lock) { code = _code; expired = DateTime.UtcNow > _codeExpires; used = _codeUsed; wrong = _wrongCodes; }
            if (used || expired || wrong >= 5)
            {
                await Respond(stream, 410, origin, "{\"error\":\"This code has been used or has expired. Press New code in Revit.\"}").ConfigureAwait(false);
                return;
            }
            if (!FixedEquals(typed, code))
            {
                int n;
                lock (_lock) n = ++_wrongCodes;
                Status?.Invoke(n >= 5 ? "Five wrong codes: typed pairing is off until you press New code." : $"A wrong pairing code was entered ({n} of 5).");
                await Respond(stream, 401, origin, "{\"error\":\"Wrong pairing code.\"}").ConfigureAwait(false);
                return;
            }
            ReaHandoff h;
            try { h = ReaHandoffReader.Parse(Encoding.UTF8.GetString(req.Body)); }
            catch (ReaHandoffException ex) { await Respond(stream, 422, origin, "{\"error\":\"" + Esc(ex.Message) + "\"}").ConfigureAwait(false); return; }
            bool already;
            lock (_lock) { already = _codeUsed; _codeUsed = true; }
            if (already) { await Respond(stream, 410, origin, "{\"error\":\"This code has already been used.\"}").ConfigureAwait(false); return; }
            var session = StartSession(origin);
            int count = Interlocked.Increment(ref _received);
            await Respond(stream, 200, origin, "{\"ok\":true,\"live\":true,\"session\":\"" + session + "\",\"received\":" + count +
                                               ",\"message\":\"Linked to Revit. Changes you make will follow in Revit.\"}").ConfigureAwait(false);
            Status?.Invoke($"Linked to {origin}.");
            Paired?.Invoke(origin);
            Received?.Invoke(h, origin);
        }

        /// <summary>{"ids": ["level:LVL-02", "facade:B1:W3"]}: at most 200 short ids.</summary>
        internal static string[] ParseIds(string body)
        {
            var o = Newtonsoft.Json.Linq.JObject.Parse(body);
            var arr = o["ids"] as Newtonsoft.Json.Linq.JArray ?? throw new FormatException("ids missing");
            var ids = arr.Select(t => t.Type == Newtonsoft.Json.Linq.JTokenType.String ? (string)t! : throw new FormatException("ids must be text")).ToArray();
            if (ids.Length == 0 || ids.Length > 200 || ids.Any(i => i.Length == 0 || i.Length > 200)) throw new FormatException("bad ids");
            return ids;
        }

        private static bool FixedEquals(string a, string b)
        {
            if (a.Length != b.Length) return false;
            int diff = 0;
            for (int i = 0; i < a.Length; i++) diff |= a[i] ^ b[i];
            return diff == 0;
        }

        private static string Esc(string s) => s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");

        private static async Task Respond(Stream s, int status, string? allowOrigin, string? json)
        {
            var reason = status switch
            {
                200 => "OK", 202 => "Accepted", 204 => "No Content", 400 => "Bad Request", 401 => "Unauthorized", 403 => "Forbidden",
                404 => "Not Found", 408 => "Request Timeout", 409 => "Conflict", 410 => "Gone", 413 => "Payload Too Large",
                422 => "Unprocessable Entity", 429 => "Too Many Requests", _ => "Error"
            };
            var body = json == null ? Array.Empty<byte>() : Encoding.UTF8.GetBytes(json);
            var sb = new StringBuilder();
            sb.Append($"HTTP/1.1 {status} {reason}\r\n");
            if (allowOrigin != null)
            {
                sb.Append($"Access-Control-Allow-Origin: {allowOrigin}\r\nVary: Origin\r\n");
                sb.Append("Access-Control-Allow-Methods: GET, POST, OPTIONS\r\n");
                sb.Append("Access-Control-Allow-Headers: Content-Type, X-REA-Pairing-Code, X-REA-Pair-Code, X-REA-Session\r\n");
                sb.Append("Access-Control-Allow-Private-Network: true\r\nAccess-Control-Max-Age: 60\r\n");
            }
            if (json != null) sb.Append("Content-Type: application/json; charset=utf-8\r\n");
            sb.Append($"Content-Length: {body.Length}\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nConnection: close\r\n\r\n");
            var head = Encoding.ASCII.GetBytes(sb.ToString());
            try
            {
                await s.WriteAsync(head, 0, head.Length).ConfigureAwait(false);
                if (body.Length > 0) await s.WriteAsync(body, 0, body.Length).ConfigureAwait(false);
                await s.FlushAsync().ConfigureAwait(false);
            }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
        }

        public void Stop()
        {
            if (_cts.IsCancellationRequested) return;
            _cts.Cancel();
            try { _listener.Stop(); } catch { }
        }

        public void Dispose() => Stop();

        /// <summary>A minimal HTTP/1.1 request reader: request line, headers (16 KB max) and a Content-Length body.</summary>
        internal sealed class HttpRequest
        {
            public string Method = "", Path = "";
            public Dictionary<string, string> Headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            public byte[] Body = Array.Empty<byte>();
            public string? Header(string n) => Headers.TryGetValue(n, out var v) ? v : null;

            public static async Task<HttpRequest?> Read(Stream s, int maxBody)
            {
                var head = new MemoryStream();
                var buf = new byte[1];
                int matched = 0;
                while (matched < 4)
                {
                    int n = await s.ReadAsync(buf, 0, 1).ConfigureAwait(false);
                    if (n == 0) return null;
                    head.WriteByte(buf[0]);
                    if (head.Length > 16384) throw new InvalidDataException("Headers too large.");
                    matched = (buf[0] == (matched % 2 == 0 ? (byte)'\r' : (byte)'\n')) ? matched + 1 : (buf[0] == '\r' ? 1 : 0);
                }
                var lines = Encoding.ASCII.GetString(head.ToArray()).Split(new[] { "\r\n" }, StringSplitOptions.None);
                var first = lines[0].Split(' ');
                if (first.Length < 3) throw new InvalidDataException("Bad request line.");
                var r = new HttpRequest { Method = first[0].ToUpperInvariant(), Path = first[1].Split('?')[0] };
                foreach (var line in lines.Skip(1))
                {
                    int i = line.IndexOf(':');
                    if (i > 0) r.Headers[line.Substring(0, i).Trim()] = line.Substring(i + 1).Trim();
                }
                if (r.Header("transfer-encoding") != null) throw new InvalidDataException("Chunked bodies are not accepted.");
                if (int.TryParse(r.Header("content-length") ?? "0", out int len) && len > 0)
                {
                    if (len > maxBody) throw new InvalidDataException("The scheme is larger than 60 MB.");
                    r.Body = new byte[len];
                    int got = 0;
                    while (got < len)
                    {
                        int n = await s.ReadAsync(r.Body, got, len - got).ConfigureAwait(false);
                        if (n == 0) throw new InvalidDataException("The connection closed before the whole scheme arrived.");
                        got += n;
                    }
                }
                return r;
            }
        }
    }
}
