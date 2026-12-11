using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Autodesk.Revit.UI;
using Button = System.Windows.Controls.Button;
using Panel = System.Windows.Controls.Panel;
using ColorConverter = System.Windows.Media.ColorConverter;
using TextBox = System.Windows.Controls.TextBox;
using OpenFileDialog = Microsoft.Win32.OpenFileDialog;

namespace REA.Revit
{
    /// <summary>
    /// Runs builds and live updates on Revit's thread (a modeless window may not change the model directly).
    /// Updates are coalesced: if REA Spacio sends three versions while Revit is busy, only the newest is applied.
    /// </summary>
    public sealed class ReaImportHandler : IExternalEventHandler
    {
        private readonly object _lock = new object();
        private ReaHandoff? _pending;
        private ReaBuildOptions _pendingOptions = new ReaBuildOptions();

        public string? DocKey { get; private set; }          // the project the link writes to (first build)
        public string DocTitle { get; private set; } = "";
        public int Applied { get; private set; }
        public string State { get; private set; } = "idle";   // idle | updating | waiting | error
        public string Message { get; private set; } = "";
        public bool Busy { get; private set; }
        /// <summary>The scheme as last applied to Revit (what REA asked for), to compare Revit edits with.</summary>
        public ReaHandoff? LastApplied { get; private set; }

        public bool IsLinkedDoc(Autodesk.Revit.DB.Document doc)
        {
            if (DocKey == null || doc == null || doc.IsFamilyDocument) return false;
            var key = string.IsNullOrEmpty(doc.PathName) ? doc.Title : doc.PathName;
            return key == DocKey;
        }

        /// <summary>Called on Revit's thread after each run: report (null if nothing ran), text, success.</summary>
        public Action<ReaBuildReport?, string, bool>? Done;
        /// <summary>Called when a newer version arrived during a run, so the window raises the event again.</summary>
        public Action? MoreQueued;

        public void Queue(ReaHandoff h, ReaBuildOptions o)
        {
            lock (_lock) { _pending = h; _pendingOptions = o.Clone(); }
        }

        public bool HasPending { get { lock (_lock) return _pending != null; } }

        public void Execute(UIApplication app)
        {
            ReaHandoff? h; ReaBuildOptions o;
            lock (_lock) { h = _pending; o = _pendingOptions; _pending = null; }
            if (h == null) return;
            Busy = true;
            try
            {
                var doc = app.ActiveUIDocument?.Document;
                if (doc == null || doc.IsFamilyDocument)
                {
                    Requeue(h, o);
                    State = "waiting"; Message = "Open a Revit project to receive the REA scheme.";
                    Done?.Invoke(null, Message, false);
                    return;
                }
                var key = string.IsNullOrEmpty(doc.PathName) ? doc.Title : doc.PathName;
                if (DocKey == null && (IsCloud(doc) || doc.IsWorkshared))
                {
                    // never write a concept into a shared or cloud model (often a client's or a team's live model)
                    Requeue(h, o);
                    State = "waiting";
                    Message = $"\"{doc.Title}\" is a {(IsCloud(doc) ? "cloud" : "shared (workshared)")} model, so REA will not build in it. " +
                              "In Revit open a new project (File › New › Project) or a local copy, then press Build in the REA window.";
                    Done?.Invoke(null, Message, false);
                    return;
                }
                if (DocKey != null && key != DocKey)
                {
                    Requeue(h, o);
                    State = "waiting"; Message = $"Switch back to {DocTitle} in Revit to receive REA updates.";
                    Done?.Invoke(null, Message, false);
                    return;
                }
                State = "updating";
                var report = new ReaModelBuilder(doc, h, o).Build(Applied == 0 ? "REA import" : "REA live update");
                DocKey ??= key; DocTitle = doc.Title;
                LastApplied = h;
                Applied++;
                State = "idle"; Message = report.Short();
                Done?.Invoke(report, report.ToString(), true);
            }
            catch (Exception ex)
            {
                State = "error"; Message = ex.Message;
                Done?.Invoke(null, "The update stopped: " + ex.Message + " Nothing was changed (Revit undid this update).", false);
            }
            finally
            {
                Busy = false;
                if (HasPending) MoreQueued?.Invoke();
            }
        }

        private static bool IsCloud(Autodesk.Revit.DB.Document doc)
        {
            try { return doc.IsModelInCloud; } catch { return false; }
        }

        private void Requeue(ReaHandoff h, ReaBuildOptions o)
        {
            lock (_lock) { if (_pending == null) { _pending = h; _pendingOptions = o; } }
        }

        /// <summary>The answer to GET /rea/status, so REA Spacio can show what Revit has applied.</summary>
        public string StatusJson(int received, int changes = 0)
        {
            string E(string s) => s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", " ").Replace("\n", " ");
            return $"{{\"ok\":true,\"state\":\"{State}\",\"received\":{received},\"applied\":{Applied},\"changes\":{changes},\"message\":\"{E(Message)}\",\"document\":\"{E(DocTitle)}\"}}";
        }

        public string GetName() => "REA for Revit";
    }
}
