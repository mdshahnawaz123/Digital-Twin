using System;
using System.IO;
using System.Reflection;
using System.Threading.Tasks;
using System.Windows.Media.Imaging;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;

namespace REA.Revit
{
    /// <summary>REA for Revit: the REA ribbon tab, the live link listener (started with Revit) and automatic updates.</summary>
    public class App : IExternalApplication
    {
        public static string Version
        {
            get { var v = typeof(App).Assembly.GetName().Version; return v == null ? "0.0.0" : $"{v.Major}.{v.Minor}.{v.Build}"; }
        }

        public Result OnStartup(UIControlledApplication app)
        {
            try { app.CreateRibbonTab("REA"); } catch { }
            var panel = app.CreateRibbonPanel("REA", "Live link");
            var dll = Assembly.GetExecutingAssembly().Location;
            var live = new PushButtonData("REA_LiveLink", "Live\nLink", dll, typeof(LiveLinkCommand).FullName)
            {
                ToolTip = "Link REA Spacio to this Revit: the design is built here and follows every change",
                LongDescription = "In REA Spacio choose Live link to Revit and press Allow here. Builds native levels, grids, floors, walls, rooms, windows and doors, then updates only what changes. Each update is one undo step; your edits in Revit are kept.",
                LargeImage = Icon("rea32.png"), Image = Icon("rea16.png"),
            };
            var about = new PushButtonData("REA_About", "About", dll, typeof(AboutCommand).FullName)
            {
                ToolTip = "Version and updates of REA for Revit", LargeImage = Icon("info32.png"), Image = Icon("info16.png"),
            };
            panel.AddItem(live);
            panel.AddItem(about);

            var hub = ReaLive.Start(Version);
            app.ViewActivated += (s, e) => hub.ActiveDocument = e.Document?.Title;
            app.ControlledApplication.DocumentOpened += (s, e) => hub.ActiveDocument = e.Document?.Title;
            app.ControlledApplication.DocumentClosing += (s, e) => { if (e.Document?.Title == hub.ActiveDocument) hub.ActiveDocument = null; };
            app.ControlledApplication.DocumentChanged += (s, e) => hub.OnDocumentChanged(e.GetDocument());

            _ = Task.Run(async () => { await Task.Delay(TimeSpan.FromSeconds(30)).ConfigureAwait(false); await ReaUpdater.RunAsync(Version).ConfigureAwait(false); });
            return Result.Succeeded;
        }

        public Result OnShutdown(UIControlledApplication app)
        {
            ReaLive.Current?.Stop();
            return Result.Succeeded;
        }

        private static BitmapImage? Icon(string name)
        {
            try
            {
                var s = Assembly.GetExecutingAssembly().GetManifestResourceStream("REA.Revit.Resources." + name);
                if (s == null) return null;
                var img = new BitmapImage();
                img.BeginInit(); img.StreamSource = s; img.CacheOption = BitmapCacheOption.OnLoad; img.EndInit(); img.Freeze();
                return img;
            }
            catch { return null; }
        }
    }

    /// <summary>Opens the REA for Revit window (also opened automatically after you allow a link).</summary>
    [Transaction(TransactionMode.Manual)]
    public class LiveLinkCommand : IExternalCommand
    {
        private static ReaLiveWindow? _window;

        public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
        {
            ShowWindow();
            return Result.Succeeded;
        }

        public static void ShowWindow()
        {
            var live = ReaLive.Current;
            if (live == null) return;
            if (_window == null || !_window.IsLoaded)
            {
                _window = new ReaLiveWindow(live);
                _window.Closed += (s, e) => _window = null;
                _window.Show();
            }
            else
            {
                if (_window.WindowState == System.Windows.WindowState.Minimized) _window.WindowState = System.Windows.WindowState.Normal;
                _window.Activate();
            }
        }
    }

    [Transaction(TransactionMode.ReadOnly)]
    public class AboutCommand : IExternalCommand
    {
        public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
        {
            var live = ReaLive.Current;
            var link = live?.Server == null ? "Live link: not available (" + (live?.ListenError ?? "unknown") + ")"
                     : $"Live link: listening on this PC (port {live.Server.Port}){(live.Server.IsPaired ? ", linked to REA Spacio" : "")}";
            var d = new TaskDialog("REA for Revit")
            {
                MainInstruction = $"REA for Revit {App.Version}",
                MainContent = $"{link}\n\nUpdates: {ReaUpdater.LastStatus}" + (ReaUpdater.Pending != null ? $"\nRestart Revit to use version {ReaUpdater.Pending}." : "") +
                              "\n\nREA Spacio: https://spacio.reaspacio.duckdns.org",
                CommonButtons = TaskDialogCommonButtons.Close,
            };
            d.AddCommandLink(TaskDialogCommandLinkId.CommandLink1, "Check for updates now");
            if (d.Show() == TaskDialogResult.CommandLink1)
                _ = Task.Run(() => ReaUpdater.RunAsync(App.Version, force: true));
            return Result.Succeeded;
        }
    }
}
