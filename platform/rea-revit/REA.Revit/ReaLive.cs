using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Interop;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using Newtonsoft.Json;

namespace REA.Revit
{
    /// <summary>
    /// The live link inside Revit: owns the listener (started with Revit), the build queue, the "Allow?" prompt and the
    /// window. Network threads never touch the Revit API; they queue work that runs through ExternalEvents.
    /// </summary>
    public sealed class ReaLive
    {
        public static ReaLive? Current { get; private set; }

        public ReaLinkServer? Server { get; private set; }
        public readonly ReaImportHandler Handler = new ReaImportHandler();
        public ReaHandoff? Latest { get; private set; }
        public string? LatestOrigin { get; private set; }
        public bool BuiltOnce { get; private set; }
        public bool Auto { get; set; } = true;
        public ReaBuildOptions Options { get; set; } = new ReaBuildOptions();
        public string? ListenError { get; private set; }

        /// <summary>The active Revit project's title, kept from Revit events (read by the network thread).</summary>
        public volatile string? ActiveDocument;

        public event Action? Changed;
        public event Action<string>? Logged;
        public event Action<ReaBuildReport?, string, bool>? BuildDone;

        private readonly ExternalEvent _build;
        private readonly ExternalEvent _prompt;
        private readonly PromptHandler _promptHandler;
        private bool _firstBuildAfterApproval;

        private ReaLive()
        {
            _build = ExternalEvent.Create(Handler);
            _promptHandler = new PromptHandler(this);
            _prompt = ExternalEvent.Create(_promptHandler);
            Handler.Done = (report, msg, ok) =>
            {
                if (ok && report != null) BuiltOnce = true;
                BuildDone?.Invoke(report, msg, ok);
                Logged?.Invoke(ok && report != null ? (report.FirstBuild ? "Built: " : "") + report.Short() : msg);
                Changed?.Invoke();
            };
            Handler.MoreQueued = () => _build.Raise();
        }

        /// <summary>Called from OnStartup (Revit API context, so the ExternalEvents can be created).</summary>
        public static ReaLive Start(string version)
        {
            var live = Current = new ReaLive();
            try
            {
                var s = ReaLinkServer.Start();
                s.Version = version;
                s.DocumentTitle = () => live.ActiveDocument;
                s.StatusJson = () => live.Handler.StatusJson(s.ReceivedCount, live.ChangeCount);
                s.ChangesJson = live.ChangesJson;
                s.Restore = live.Restore;
                s.Approve = live.AskInRevit;
                s.Received += live.OnReceived;
                s.Paired += origin => { live.Logged?.Invoke($"Linked to {origin}."); live.Changed?.Invoke(); };
                s.Status += msg => { live.Logged?.Invoke(msg); live.Changed?.Invoke(); };
                live.Server = s;
            }
            catch (Exception ex) { live.ListenError = ex.Message; }
            return live;
        }

        public void Stop() => Server?.Stop();

        private void OnReceived(ReaHandoff h, string origin)
        {
            Latest = h; LatestOrigin = origin;
            if ((BuiltOnce && Auto) || _firstBuildAfterApproval)
            {
                _firstBuildAfterApproval = false;
                QueueBuild(rebuild: false);
            }
            else Logged?.Invoke(BuiltOnce ? "A newer version arrived. Press Update now to apply it." : "Scheme received. Check the options and press Build in Revit.");
            Changed?.Invoke();
        }

        /// <summary>Loads a handoff file opened in the window.</summary>
        public void Load(ReaHandoff h) { Latest = h; LatestOrigin = "file"; Changed?.Invoke(); }

        public void QueueBuild(bool rebuild, HashSet<string>? forceRestore = null)
        {
            if (Latest == null) return;
            var o = Options.Clone();
            o.Rebuild = rebuild;
            o.ForceRestore = forceRestore;
            Handler.Queue(Latest, o);
            if (!Handler.Busy) _build.Raise();
            Changed?.Invoke();
        }

        public void EndSession() { Server?.EndSession(); Changed?.Invoke(); }

        // ------------------------------------------------------------------ changes made in Revit, offered to REA Spacio
        private readonly object _changesLock = new object();
        private List<ReaChange> _changes = new List<ReaChange>();

        public List<ReaChange> Changes { get { lock (_changesLock) return _changes.ToList(); } }
        public int ChangeCount { get { lock (_changesLock) return _changes.Count; } }

        /// <summary>Revit's thread, after any change to the linked project: compare the REA elements with what REA asked for.</summary>
        public void OnDocumentChanged(Document doc)
        {
            var h = Handler.LastApplied;
            if (h == null || doc == null || !Handler.IsLinkedDoc(doc)) return;
            List<ReaChange> now;
            try { now = ReaChangeScanner.Scan(doc, h); }
            catch (Exception) { return; }
            string before, after;
            lock (_changesLock)
            {
                before = string.Join("|", _changes.Select(c => c.Id + c.Summary));
                _changes = now;
                after = string.Join("|", now.Select(c => c.Id + c.Summary));
            }
            if (before == after) return;
            if (now.Count > 0) Logged?.Invoke(now.Count == 1 ? "1 change made in Revit is waiting in REA Spacio: " + now[0].Summary + "."
                                                              : $"{now.Count} changes made in Revit are waiting in REA Spacio.");
            Changed?.Invoke();
        }

        public string ChangesJson() => JsonConvert.SerializeObject(new { ok = true, changes = Changes });

        /// <summary>REA Spacio said "keep REA's version" for these changes: put those elements back on the next update.</summary>
        public bool Restore(string[] changeIds)
        {
            var prefixes = ReaChanges.RestorePrefixes(Changes, changeIds);
            if (prefixes.Count == 0) return false;
            if (Latest == null) Latest = Handler.LastApplied;
            QueueBuild(rebuild: false, forceRestore: prefixes);
            Logged?.Invoke("REA Spacio kept its version: putting back what was changed in Revit.");
            return true;
        }

        // ------------------------------------------------------------------ "Allow REA Spacio?" in Revit
        private Task<bool> AskInRevit(ReaPairRequest req)
        {
            var tcs = new TaskCompletionSource<bool>(TaskCreationOptions.RunContinuationsAsynchronously);
            _promptHandler.Enqueue(req, tcs);
            _prompt.Raise();
            return tcs.Task;
        }

        internal void ApprovedFromPrompt() => _firstBuildAfterApproval = true;

        private sealed class PromptHandler : IExternalEventHandler
        {
            private readonly ReaLive _live;
            private readonly Queue<(ReaPairRequest req, TaskCompletionSource<bool> tcs)> _q = new Queue<(ReaPairRequest, TaskCompletionSource<bool>)>();
            public PromptHandler(ReaLive live) { _live = live; }

            public void Enqueue(ReaPairRequest r, TaskCompletionSource<bool> t) { lock (_q) _q.Enqueue((r, t)); }

            public void Execute(UIApplication app)
            {
                while (true)
                {
                    (ReaPairRequest req, TaskCompletionSource<bool> tcs) item;
                    lock (_q) { if (_q.Count == 0) return; item = _q.Dequeue(); }
                    bool allowed = false;
                    try
                    {
                        var dlg = new ReaPairPrompt(item.req, _live.ActiveDocument);
                        new WindowInteropHelper(dlg) { Owner = app.MainWindowHandle };
                        allowed = dlg.ShowDialog() == true;
                        if (allowed)
                        {
                            _live.ApprovedFromPrompt();
                            LiveLinkCommand.ShowWindow();
                        }
                    }
                    catch (Exception) { allowed = false; }
                    item.tcs.TrySetResult(allowed);
                }
            }

            public string GetName() => "REA link approval";
        }
    }
}
