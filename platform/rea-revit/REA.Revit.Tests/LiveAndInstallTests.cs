using System.IO.Compression;
using System.Net;
using System.Text;
using Newtonsoft.Json.Linq;
using REA.Revit;
using REA.Revit.Setup;
using Xunit;

namespace ReaTests
{
    [Collection("ports")]
    public class ApprovePairingTests
    {
        private const string Origin = "https://spacio.reaspacio.duckdns.org";
        private static readonly int[] Ports = { 47180, 47181, 47182, 47183, 47184 };
        private static string Fixture() => File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "fixtures", "revit-handoff-sample.json"));

        private static async Task<HttpResponseMessage> Req(HttpMethod m, int port, string path, string? code = null, string? session = null, string? body = null, string origin = Origin)
        {
            using var c = new HttpClient { Timeout = TimeSpan.FromSeconds(30) };
            var r = new HttpRequestMessage(m, $"http://127.0.0.1:{port}{path}");
            if (body != null) r.Content = new StringContent(body, Encoding.UTF8, "application/json");
            r.Headers.Add("Origin", origin);
            if (code != null) r.Headers.Add("X-REA-Pair-Code", code);
            if (session != null) r.Headers.Add("X-REA-Session", session);
            return await c.SendAsync(r);
        }

        [Fact]
        public async Task Ping_tells_the_web_app_that_Revit_is_ready()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            s.Version = "1.2.3"; s.DocumentTitle = () => "Tower \"A\"";
            var j = JObject.Parse(await (await Req(HttpMethod.Get, s.Port, "/rea/ping")).Content.ReadAsStringAsync());
            Assert.Equal("REA for Revit", (string)j["app"]!);
            Assert.Equal("1.2.3", (string)j["version"]!);
            Assert.Equal("Tower \"A\"", (string)j["document"]!);
            Assert.False((bool)j["paired"]!);
        }

        [Fact]
        public async Task Allowed_in_Revit_starts_a_live_session()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            ReaPairRequest? asked = null;
            s.Approve = r => { asked = r; return Task.FromResult(true); };
            var got = new List<ReaHandoff>(); s.Received += (h, o) => got.Add(h);
            var r = await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "482913", body: Fixture());
            Assert.Equal(HttpStatusCode.OK, r.StatusCode);
            var session = (string)JObject.Parse(await r.Content.ReadAsStringAsync())["session"]!;
            Assert.Equal("482913", asked!.Code);
            Assert.Equal(Origin, asked.Origin);
            Assert.Single(got);
            Assert.Equal(HttpStatusCode.Accepted, (await Req(HttpMethod.Post, s.Port, "/rea/handoff", session: session, body: Fixture())).StatusCode);
            Assert.Equal(2, got.Count);
            Assert.True(s.IsPaired);
        }

        [Fact]
        public async Task Declined_or_unanswered_is_refused_and_three_refusals_pause_pairing()
        {
            var old = ReaLinkServer.ApproveTimeout;
            ReaLinkServer.ApproveTimeout = TimeSpan.FromMilliseconds(400);
            try
            {
                using var s = ReaLinkServer.Start(ports: Ports);
                int calls = 0;
                s.Approve = r => { calls++; return calls == 1 ? Task.FromResult(false) : new TaskCompletionSource<bool>().Task; };
                Assert.Equal(HttpStatusCode.Forbidden, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "111111", body: Fixture())).StatusCode);
                Assert.Equal(HttpStatusCode.RequestTimeout, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "222222", body: Fixture())).StatusCode);
                Assert.Equal(HttpStatusCode.RequestTimeout, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "333333", body: Fixture())).StatusCode);
                Assert.Equal((HttpStatusCode)429, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "444444", body: Fixture())).StatusCode);
                Assert.Equal(3, calls);
                Assert.False(s.IsPaired);
            }
            finally { ReaLinkServer.ApproveTimeout = old; }
        }

        [Fact]
        public async Task One_question_at_a_time_and_codes_must_be_six_digits()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            var gate = new TaskCompletionSource<bool>();
            s.Approve = r => gate.Task;
            var first = Req(HttpMethod.Post, s.Port, "/rea/pair", code: "123123", body: Fixture());
            await Task.Delay(300);
            Assert.Equal(HttpStatusCode.Conflict, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "456456", body: Fixture())).StatusCode);
            gate.SetResult(true);
            Assert.Equal(HttpStatusCode.OK, (await first).StatusCode);
            Assert.Equal(HttpStatusCode.BadRequest, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "12ab56", body: Fixture())).StatusCode);
        }

        [Fact]
        public async Task Other_websites_cannot_ask_to_pair()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            bool asked = false; s.Approve = r => { asked = true; return Task.FromResult(true); };
            Assert.Equal(HttpStatusCode.Forbidden, (await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "123456", body: Fixture(), origin: "https://evil.example.net")).StatusCode);
            Assert.False(asked);
        }

        [Fact]
        public async Task Stop_live_link_ends_the_session_but_Revit_keeps_listening()
        {
            using var s = ReaLinkServer.Start(ports: Ports);
            s.Approve = r => Task.FromResult(true);
            var r1 = await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "123456", body: Fixture());
            var session = (string)JObject.Parse(await r1.Content.ReadAsStringAsync())["session"]!;
            s.EndSession();
            Assert.Equal(HttpStatusCode.Unauthorized, (await Req(HttpMethod.Post, s.Port, "/rea/handoff", session: session, body: Fixture())).StatusCode);
            Assert.Equal(HttpStatusCode.OK, (await Req(HttpMethod.Get, s.Port, "/rea/ping")).StatusCode);
            // pairing again gives a new, different key
            var r2 = await Req(HttpMethod.Post, s.Port, "/rea/pair", code: "654321", body: Fixture());
            Assert.NotEqual(session, (string)JObject.Parse(await r2.Content.ReadAsStringAsync())["session"]!);
        }
    }

    public class UpdaterTests
    {
        private const string Sha = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef";
        private static string M(string version, string url, string sha = Sha) =>
            new JObject { ["version"] = version, ["url"] = url, ["sha256"] = sha }.ToString();
        private const string Base = "https://account.reaspacio.duckdns.org/downloads/rea-revit/";

        [Fact]
        public void Reads_a_good_update_list()
        {
            var i = ReaUpdater.Parse(M("1.2.0", Base + "REA-for-Revit-Setup-1.2.0.exe"));
            Assert.NotNull(i);
            Assert.Equal("1.2.0", i!.Version);
        }

        [Theory]
        [InlineData("1.2.0", "http://account.reaspacio.duckdns.org/downloads/rea-revit/REA-for-Revit-Setup-1.2.0.exe")]   // not https
        [InlineData("1.2.0", "https://evil.example.net/downloads/rea-revit/REA-for-Revit-Setup-1.2.0.exe")]             // other site
        [InlineData("1.2.0", "https://account.reaspacio.duckdns.org/other/REA-for-Revit-Setup-1.2.0.exe")]              // other folder
        [InlineData("1.2.0", "https://account.reaspacio.duckdns.org/downloads/rea-revit/tool.exe")]                      // other file
        [InlineData("1.2.0", "https://account.reaspacio.duckdns.org/downloads/rea-revit/REA-for-Revit-Setup-1.1.0.exe")] // version mismatch
        [InlineData("1.2", "https://account.reaspacio.duckdns.org/downloads/rea-revit/REA-for-Revit-Setup-1.2.exe")]     // bad version
        public void Refuses_anything_unexpected(string version, string url) => Assert.Null(ReaUpdater.Parse(M(version, url)));

        [Fact]
        public void Refuses_a_bad_checksum_and_bad_json()
        {
            Assert.Null(ReaUpdater.Parse(M("1.2.0", Base + "REA-for-Revit-Setup-1.2.0.exe", "abc")));
            Assert.Null(ReaUpdater.Parse("not json"));
        }

        [Fact]
        public void Only_newer_versions_install()
        {
            Assert.True(ReaUpdater.IsNewer("1.0.1", "1.0.0"));
            Assert.True(ReaUpdater.IsNewer("1.10.0", "1.9.9"));
            Assert.False(ReaUpdater.IsNewer("1.0.0", "1.0.0"));
            Assert.False(ReaUpdater.IsNewer("0.9.0", "1.0.0"));
            Assert.False(ReaUpdater.IsNewer("x", "1.0.0"));
        }

        [Fact]
        public void Checksum_is_sha256() =>
            Assert.Equal("2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824", ReaUpdater.Sha256Hex(Encoding.UTF8.GetBytes("hello")));
    }

    public class InstallerTests : IDisposable
    {
        private readonly string _root = Path.Combine(Path.GetTempPath(), "rea-setup-" + Guid.NewGuid().ToString("N"));
        private InstallPaths P() => new InstallPaths { LocalAppData = Path.Combine(_root, "Local"), AppData = Path.Combine(_root, "Roaming"), ProgramFiles = Path.Combine(_root, "PF") };
        public void Dispose() { try { Directory.Delete(_root, true); } catch { } }

        private static MemoryStream Payload(bool complete = true, string? evil = null)
        {
            var ms = new MemoryStream();
            using (var z = new ZipArchive(ms, ZipArchiveMode.Create, true))
            {
                foreach (var t in complete ? new[] { "net48", "net8.0-windows", "net10.0-windows" } : new[] { "net48" })
                {
                    using (var w = new StreamWriter(z.CreateEntry($"{t}/REA.Revit.dll").Open())) w.Write("dll " + t);
                    using (var w = new StreamWriter(z.CreateEntry($"{t}/Newtonsoft.Json.dll").Open())) w.Write("json");
                }
                if (evil != null) using (var w = new StreamWriter(z.CreateEntry(evil).Open())) w.Write("x");
            }
            ms.Position = 0;
            return ms;
        }

        [Fact]
        public void Each_Revit_version_gets_the_matching_build()
        {
            Assert.Equal("net48", InstallerCore.TargetFor(2022));
            Assert.Equal("net48", InstallerCore.TargetFor(2024));
            Assert.Equal("net8.0-windows", InstallerCore.TargetFor(2025));
            Assert.Equal("net8.0-windows", InstallerCore.TargetFor(2026));
            Assert.Equal("net10.0-windows", InstallerCore.TargetFor(2027));
        }

        [Fact]
        public void Finds_installed_Revit_versions()
        {
            var p = P();
            Directory.CreateDirectory(Path.Combine(p.ProgramFiles, "Autodesk", "Revit 2025"));
            File.WriteAllText(Path.Combine(p.ProgramFiles, "Autodesk", "Revit 2025", "Revit.exe"), "");
            Directory.CreateDirectory(p.AddinsDir(2024));
            Assert.Equal(new[] { 2024, 2025 }, InstallerCore.DetectRevit(p));
        }

        [Fact]
        public void Installs_for_the_chosen_versions_with_correct_manifests()
        {
            var p = P();
            var r = InstallerCore.Install(Payload(), "1.0.0", p, new[] { 2024, 2026, 2027 });
            Assert.Equal(new[] { 2024, 2026, 2027 }, r.Years);
            foreach (var (y, t) in new[] { (2024, "net48"), (2026, "net8.0-windows"), (2027, "net10.0-windows") })
            {
                var xml = File.ReadAllText(p.Manifest(y));
                Assert.Contains(InstallerCore.AddInId, xml);
                Assert.Contains("<FullClassName>REA.Revit.App</FullClassName>", xml);
                var asm = System.Text.RegularExpressions.Regex.Match(xml, "<Assembly>(.*)</Assembly>").Groups[1].Value;
                Assert.True(File.Exists(asm), asm);
                Assert.Contains(Path.Combine("1.0.0", t), asm);
            }
            Assert.False(File.Exists(p.Manifest(2025)));
            Assert.Equal("1.0.0", InstallerCore.InstalledVersion(p));
        }

        [Fact]
        public void An_update_installs_beside_the_old_version_and_removes_it()
        {
            var p = P();
            InstallerCore.Install(Payload(), "1.0.0", p, new[] { 2026 });
            var r = InstallerCore.Install(Payload(), "1.1.0", p, new[] { 2026 });
            Assert.Contains(Path.Combine("1.1.0", "net8.0-windows"), File.ReadAllText(p.Manifest(2026)));
            Assert.False(Directory.Exists(Path.Combine(p.BaseDir, "1.0.0")));
            Assert.Empty(r.OldVersionsLeft);
            Assert.Equal("1.1.0", InstallerCore.InstalledVersion(p));
        }

        [Fact]
        public void Refuses_broken_or_unsafe_packages()
        {
            var p = P();
            Assert.Throws<InvalidDataException>(() => InstallerCore.Install(Payload(complete: false), "1.0.0", p, new[] { 2026 }));
            Assert.Throws<InvalidDataException>(() => InstallerCore.Install(Payload(evil: "net48/../../../escape.dll"), "1.0.0", p, new[] { 2026 }));
            Assert.False(File.Exists(Path.Combine(_root, "escape.dll")));
            Assert.False(File.Exists(p.Manifest(2026)));
        }

        [Fact]
        public void Uninstall_removes_only_REA()
        {
            var p = P();
            InstallerCore.Install(Payload(), "1.0.0", p, new[] { 2025, 2026 });
            var other = Path.Combine(p.AddinsDir(2026), "Other.addin");
            File.WriteAllText(other, "<RevitAddIns><AddIn><AddInId>someone-else</AddInId></AddIn></RevitAddIns>");
            var left = InstallerCore.Uninstall(p);
            Assert.Empty(left);
            Assert.False(File.Exists(p.Manifest(2025)));
            Assert.False(File.Exists(p.Manifest(2026)));
            Assert.True(File.Exists(other));
            Assert.Null(InstallerCore.InstalledVersion(p));
        }
    }
}
