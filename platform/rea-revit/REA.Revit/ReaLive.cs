using System;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Windows.Interop;
using Autodesk.Revit.UI;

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
                s.StatusJson = () => live.Handler.StatusJson(s.ReceivedCount);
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

        public void QueueBuild(bool rebuild)
        {
            if (Latest == null) return;
            var o = Options.Clone();
            o.Rebuild = rebuild;
            Handler.Queue(Latest, o);
            if (!Handler.Busy) _build.Raise();
            Changed?.Invoke();
        }

        public void EndSession() { Server?.EndSession(); Changed?.Invoke(); }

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
