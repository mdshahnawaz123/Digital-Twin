using System;
using System.Collections.Generic;
using System.IO;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using OpenFileDialog = Microsoft.Win32.OpenFileDialog;

namespace REA.Revit
{
    /// <summary>The REA for Revit window: link status, scheme summary, what to build, and the update log.</summary>
    public sealed class ReaLiveWindow : Window
    {
        private readonly ReaLive _live;
        private readonly StackPanel _body = new StackPanel { Margin = new Thickness(22) };
        private readonly TextBlock _status = new TextBlock { FontSize = 13, FontWeight = FontWeights.SemiBold, TextWrapping = TextWrapping.Wrap };
        private readonly TextBlock _hint = Ui.Text("", 12, "#5B6576", 2, 0);
        private readonly TextBlock _code = new TextBlock { FontSize = 26, FontWeight = FontWeights.Bold, Foreground = Ui.Hex("#1F2733"), Margin = new Thickness(0, 6, 0, 0) };
        private readonly TextBlock _summary = Ui.Text("No scheme yet.", 13, "#3B4352");
        private readonly TextBlock _result = Ui.Text("", 12, "#3B4352", 6, 0);
        private readonly TextBlock _log = Ui.Text("", 11.5, "#5B6576");
        private readonly List<string> _logLines = new List<string>();
        private readonly Button _build;
        private readonly CheckBox _auto, _levels, _grids, _floors, _roof, _ext, _core, _homeWalls, _roomWalls, _rooms, _windows, _doors, _fins, _columns, _views, _rebuild;
        private readonly TextBox _extT, _partyT, _partT, _coreT, _slabT;

        public ReaLiveWindow(ReaLive live)
        {
            _live = live;
            Title = "REA for Revit";
            Width = 560; Height = 820; MinHeight = 520;
            WindowStartupLocation = WindowStartupLocation.CenterScreen;
            Background = Brushes.White;
            Content = new ScrollViewer { Content = _body, VerticalScrollBarVisibility = ScrollBarVisibility.Auto };

            _body.Children.Add(new TextBlock { Text = "REA Spacio live link", FontSize = 19, FontWeight = FontWeights.SemiBold, Foreground = Ui.Hex("#1F2733") });
            _body.Children.Add(Ui.Text("In REA Spacio choose Live link to Revit, then press Allow here. Your design is built as native Revit levels, walls, floors, rooms, windows and doors, and every change you make in REA Spacio follows here. Each update is one undo step, and anything you edit in Revit is kept.", 13, "#3B4352", 4, 12));

            var statusBox = new StackPanel();
            statusBox.Children.Add(_status);
            statusBox.Children.Add(_hint);
            statusBox.Children.Add(_code);
            _body.Children.Add(new Border { Background = Ui.Hex("#F6F3EC"), CornerRadius = new CornerRadius(6), Padding = new Thickness(12), Child = statusBox });

            var row = new StackPanel { Orientation = Orientation.Horizontal, Margin = new Thickness(0, 10, 0, 0) };
            row.Children.Add(Ui.Btn("Stop live link", false, (s, e) => { _live.EndSession(); }));
            row.Children.Add(Ui.Btn("Open a handoff file…", false, (s, e) => OpenFile(), 10));
            row.Children.Add(Ui.Btn("Show a code", false, (s, e) => ShowCode(), 10));
            _body.Children.Add(row);

            Section("Scheme");
            _body.Children.Add(new Border { Background = Ui.Hex("#F4F6F9"), CornerRadius = new CornerRadius(6), Padding = new Thickness(12), Child = _summary });
            _auto = new CheckBox { Content = "Update Revit automatically when the design changes in REA Spacio", IsChecked = live.Auto, Margin = new Thickness(0, 10, 0, 0) };
            _auto.Click += (s, e) => _live.Auto = _auto.IsChecked == true;
            _body.Children.Add(_auto);

            Section("What to build");
            var grid = new System.Windows.Controls.Primitives.UniformGrid { Columns = 2 };
            var o = live.Options;
            _levels = Ui.Check(grid, "Levels", o.Levels); _views = Ui.Check(grid, "Floor plans and 3D view", o.Views);
            _grids = Ui.Check(grid, "Grids", o.Grids); _floors = Ui.Check(grid, "Floor slabs", o.Floors);
            _roof = Ui.Check(grid, "Roof slab", o.RoofSlab); _ext = Ui.Check(grid, "Exterior walls", o.ExteriorWalls);
            _core = Ui.Check(grid, "Core walls", o.CoreWalls); _homeWalls = Ui.Check(grid, "Party and corridor walls", o.HomeWalls);
            _roomWalls = Ui.Check(grid, "Partitions inside homes", o.RoomWalls); _rooms = Ui.Check(grid, "Rooms (with home number and type)", o.Rooms);
            _windows = Ui.Check(grid, "Windows", o.Windows); _doors = Ui.Check(grid, "Doors", o.Doors);
            _fins = Ui.Check(grid, "Shading fins", o.Fins); _columns = Ui.Check(grid, "Indicative structural columns", o.Columns);
            _body.Children.Add(grid);
            _rebuild = new CheckBox { Content = "Next build: start again (deletes this scheme's REA elements, including ones edited in Revit)", Margin = new Thickness(0, 8, 0, 0) };
            _body.Children.Add(_rebuild);

            Section("Thicknesses (mm)");
            var t = new System.Windows.Controls.Primitives.UniformGrid { Columns = 2 };
            _extT = Ui.Num(t, "Exterior wall (0 = from REA)", o.ExteriorThickness * 1000); _partyT = Ui.Num(t, "Party / corridor wall", o.PartyWallThickness * 1000);
            _partT = Ui.Num(t, "Partition", o.PartitionThickness * 1000); _coreT = Ui.Num(t, "Core wall", o.CoreWallThickness * 1000);
            _slabT = Ui.Num(t, "Floor slab", o.SlabThickness * 1000);
            _body.Children.Add(t);
            foreach (var cb in new[] { _levels, _views, _grids, _floors, _roof, _ext, _core, _homeWalls, _roomWalls, _rooms, _windows, _doors, _fins, _columns }) cb.Click += (s, e) => SaveOptions();
            foreach (var tb in new[] { _extT, _partyT, _partT, _coreT, _slabT }) tb.LostFocus += (s, e) => SaveOptions();

            _build = Ui.Btn("Build in Revit", true, (s, e) => { SaveOptions(); _result.Text = "Working… Revit may pause for a moment on large schemes."; _live.QueueBuild(_rebuild.IsChecked == true); _rebuild.IsChecked = false; });
            _build.Margin = new Thickness(0, 16, 0, 0);
            _body.Children.Add(_build);
            _body.Children.Add(_result);
            Section("Updates");
            _body.Children.Add(_log);

            Action changed = () => Dispatcher.BeginInvoke(new Action(Refresh));
            Action<string> logged = line => Dispatcher.BeginInvoke(new Action(() => Log(line)));
            Action<ReaBuildReport?, string, bool> done = (r, msg, ok) => Dispatcher.BeginInvoke(new Action(() =>
            {
                _result.Text = msg;
                _result.Foreground = ok ? Ui.Hex("#1F6B3A") : Ui.Hex("#B42318");
            }));
            _live.Changed += changed; _live.Logged += logged; _live.BuildDone += done;
            Closed += (s, e) => { _live.Changed -= changed; _live.Logged -= logged; _live.BuildDone -= done; };
            Refresh();
        }

        private void SaveOptions()
        {
            _live.Options = new ReaBuildOptions
            {
                Levels = On(_levels), Views = On(_views), Grids = On(_grids), Floors = On(_floors), RoofSlab = On(_roof),
                ExteriorWalls = On(_ext), CoreWalls = On(_core), HomeWalls = On(_homeWalls), RoomWalls = On(_roomWalls),
                Rooms = On(_rooms), Windows = On(_windows), Doors = On(_doors), Fins = On(_fins), Columns = On(_columns),
                ExteriorThickness = Ui.Mm(_extT, 0, 0, 1500), PartyWallThickness = Ui.Mm(_partyT, 200, 50, 1000),
                PartitionThickness = Ui.Mm(_partT, 100, 50, 500), CoreWallThickness = Ui.Mm(_coreT, 250, 100, 1500),
                SlabThickness = Ui.Mm(_slabT, 200, 100, 1000),
            };
        }

        private static bool On(CheckBox c) => c.IsChecked == true;

        private void Refresh()
        {
            var s = _live.Server;
            if (s == null)
            {
                _status.Text = "○ The live link is not available";
                _status.Foreground = Ui.Hex("#B42318");
                _hint.Text = _live.ListenError ?? "Restart Revit to try again.";
            }
            else if (_live.Handler.Busy)
            {
                _status.Text = "● Live: updating Revit…"; _status.Foreground = Ui.Hex("#1F6B3A"); _hint.Text = "";
            }
            else if (s.IsPaired)
            {
                _status.Text = $"● Live with REA Spacio · {s.ReceivedCount} versions received · {_live.Handler.Applied} applied";
                _status.Foreground = Ui.Hex("#1F6B3A");
                _hint.Text = _live.Handler.State == "waiting" || _live.Handler.State == "error" ? _live.Handler.Message : (_live.LatestOrigin ?? "");
                int n = _live.ChangeCount;
                if (n > 0) _hint.Text = (n == 1 ? "1 change you made in Revit is" : $"{n} changes you made in Revit are") +
                                        " waiting in REA Spacio: accept it there to make it part of the design, or keep REA's version.";
            }
            else
            {
                _status.Text = "○ Ready: waiting for REA Spacio";
                _status.Foreground = Ui.Hex("#8A6100");
                _hint.Text = "In REA Spacio choose Live link to Revit. Revit will ask you to allow it.";
            }
            if (_live.Latest != null)
            {
                var sum = ReaHandoffReader.Summarise(_live.Latest);
                _summary.Text = sum + (sum.AssumedThickness && !_live.BuiltOnce ? "\nExterior wall thickness is an assumption in REA Spacio; set the real value below if you know it." : "");
            }
            _build.IsEnabled = _live.Latest != null && !_live.Handler.Busy;
            _build.Content = _live.BuiltOnce ? "Update now" : "Build in Revit";
        }

        private void ShowCode()
        {
            var s = _live.Server;
            if (s == null) return;
            var c = s.RenewCode();
            _code.Text = c.Substring(0, 3) + " " + c.Substring(3);
            _hint.Text = "For REA Spacio pages that ask for a code: type this one (valid 10 minutes, once).";
        }

        private void OpenFile()
        {
            var dlg = new OpenFileDialog { Filter = "REA handoff (*.json)|*.json", Title = "Open a REA Spacio Revit handoff file" };
            if (dlg.ShowDialog(this) != true) return;
            try
            {
                if (new FileInfo(dlg.FileName).Length > ReaHandoffReader.MaxBytes) throw new ReaHandoffException("The file is larger than 60 MB.");
                _live.Load(ReaHandoffReader.Parse(File.ReadAllText(dlg.FileName)));
                Log("Opened " + Path.GetFileName(dlg.FileName) + (_live.BuiltOnce ? ". Press Update now to apply the differences." : "."));
            }
            catch (Exception ex) { _summary.Text = ex.Message; }
        }

        private void Section(string s) => _body.Children.Add(new TextBlock { Text = s, FontSize = 14, FontWeight = FontWeights.SemiBold, Foreground = Ui.Hex("#1F2733"), Margin = new Thickness(0, 18, 0, 6) });

        private void Log(string line)
        {
            _logLines.Insert(0, $"{DateTime.Now:HH:mm:ss}  {line}");
            if (_logLines.Count > 12) _logLines.RemoveAt(_logLines.Count - 1);
            _log.Text = string.Join(Environment.NewLine, _logLines);
            Refresh();
        }
    }
}
