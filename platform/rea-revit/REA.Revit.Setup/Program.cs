using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;
using Microsoft.Win32;

namespace REA.Revit.Setup
{
    /// <summary>
    /// REA-for-Revit-Setup.exe
    ///   (no arguments)  window: shows the Revit versions found and installs for them
    ///   /quiet          installs for every Revit found, no window (used by automatic updates with /update)
    ///   /uninstall      removes REA for Revit (add /quiet for no questions)
    /// Exit code 0 = done, 1 = failed, 2 = no Revit found.
    /// </summary>
    internal static class Program
    {
        private const string UninstallKey = @"Software\Microsoft\Windows\CurrentVersion\Uninstall\REAforRevit";

        public static string Version
        {
            get { var v = Assembly.GetExecutingAssembly().GetName().Version; return v == null ? "0.0.0" : $"{v.Major}.{v.Minor}.{v.Build}"; }
        }

        [STAThread]
        private static int Main(string[] args)
        {
            bool quiet = args.Any(a => a.Equals("/quiet", StringComparison.OrdinalIgnoreCase));
            bool uninstall = args.Any(a => a.Equals("/uninstall", StringComparison.OrdinalIgnoreCase));
            var paths = new InstallPaths();
            try
            {
                if (uninstall) return DoUninstall(paths, quiet);
                if (quiet)
                {
                    var years = InstallerCore.DetectRevit(paths);
                    if (years.Count == 0) return 2;
                    DoInstall(paths, years);
                    return 0;
                }
                Application.EnableVisualStyles();
                Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new SetupForm(paths));
                return 0;
            }
            catch (Exception ex)
            {
                Log(paths, "Failed: " + ex);
                if (!quiet) MessageBox.Show("REA for Revit could not be installed:\n\n" + ex.Message, InstallerCore.ProductName, MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
        }

        public static InstallResult DoInstall(InstallPaths paths, System.Collections.Generic.IEnumerable<int> years)
        {
            using (var payload = Assembly.GetExecutingAssembly().GetManifestResourceStream("payload.zip")
                                 ?? throw new InvalidOperationException("This installer has no add-in files inside (payload.zip)."))
            {
                var res = InstallerCore.Install(payload, Version, paths, years);
                // a copy of this installer stays, for uninstalling from Windows Settings › Apps
                var keep = Path.Combine(paths.BaseDir, "REA-for-Revit-Setup.exe");
                var self = Assembly.GetExecutingAssembly().Location;
                if (!string.Equals(Path.GetFullPath(self), Path.GetFullPath(keep), StringComparison.OrdinalIgnoreCase))
                    File.Copy(self, keep, overwrite: true);
                using (var k = Registry.CurrentUser.CreateSubKey(UninstallKey))
                {
                    k.SetValue("DisplayName", InstallerCore.ProductName);
                    k.SetValue("DisplayVersion", Version);
                    k.SetValue("Publisher", "REA");
                    k.SetValue("InstallLocation", paths.BaseDir);
                    k.SetValue("UninstallString", $"\"{keep}\" /uninstall");
                    k.SetValue("QuietUninstallString", $"\"{keep}\" /uninstall /quiet");
                    k.SetValue("URLInfoAbout", "https://spacio.reaspacio.duckdns.org");
                    k.SetValue("NoModify", 1, RegistryValueKind.DWord);
                    k.SetValue("NoRepair", 1, RegistryValueKind.DWord);
                }
                Log(paths, $"Installed {Version} for Revit {string.Join(", ", res.Years)}" + (res.OldVersionsLeft.Count > 0 ? $"; still in use: {string.Join(", ", res.OldVersionsLeft)}" : ""));
                return res;
            }
        }

        private static int DoUninstall(InstallPaths paths, bool quiet)
        {
            if (!quiet && MessageBox.Show("Remove REA for Revit from this computer?", InstallerCore.ProductName, MessageBoxButtons.YesNo, MessageBoxIcon.Question) != DialogResult.Yes) return 0;
            var left = InstallerCore.Uninstall(paths);
            try { Registry.CurrentUser.DeleteSubKeyTree(UninstallKey, false); } catch { }
            // the running installer copy and any folder still loaded by Revit are removed a few seconds later
            try
            {
                Process.Start(new ProcessStartInfo("cmd.exe", $"/c timeout /t 3 /nobreak >nul & rmdir /s /q \"{paths.BaseDir}\"")
                { CreateNoWindow = true, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden });
            }
            catch { }
            if (!quiet)
                MessageBox.Show(left.Count == 0 ? "REA for Revit was removed." : "REA for Revit was removed. Close Revit to remove the last files.", InstallerCore.ProductName);
            return 0;
        }

        public static void Log(InstallPaths p, string line)
        {
            try
            {
                Directory.CreateDirectory(p.BaseDir);
                File.AppendAllText(Path.Combine(p.BaseDir, "setup.log"), $"{DateTime.Now:yyyy-MM-dd HH:mm:ss}  {line}{Environment.NewLine}");
            }
            catch { }
        }
    }

    /// <summary>The installer window.</summary>
    internal sealed class SetupForm : Form
    {
        private readonly InstallPaths _paths;
        private readonly CheckedListBox _years = new CheckedListBox { CheckOnClick = true, BorderStyle = BorderStyle.None, Height = 120, Width = 360 };
        private readonly Label _status = new Label { AutoSize = false, Width = 400, Height = 70 };
        private readonly Button _install = new Button { Text = "Install", Width = 120, Height = 34 };

        public SetupForm(InstallPaths paths)
        {
            _paths = paths;
            Text = "Install REA for Revit";
            ClientSize = new Size(440, 400);
            FormBorderStyle = FormBorderStyle.FixedDialog; MaximizeBox = false; MinimizeBox = false;
            StartPosition = FormStartPosition.CenterScreen;
            BackColor = Color.White;
            Font = new Font("Segoe UI", 9.5f);

            var title = new Label { Text = "REA for Revit " + Program.Version, Font = new Font("Segoe UI Semibold", 14f), AutoSize = true, Location = new Point(20, 18) };
            var intro = new Label
            {
                Text = "Links REA Spacio to Revit: your design is built as native levels, walls, floors, rooms, windows and doors, and every change follows live. Installs for your Windows user only; no administrator rights needed. Updates install automatically.",
                AutoSize = false, Width = 400, Height = 70, Location = new Point(20, 54), ForeColor = Color.FromArgb(59, 67, 82),
            };
            var pick = new Label { Text = "Install for:", AutoSize = true, Location = new Point(20, 130), Font = new Font("Segoe UI Semibold", 9.5f) };
            _years.Location = new Point(20, 152);
            var found = InstallerCore.DetectRevit(paths);
            foreach (var y in InstallerCore.SupportedYears) _years.Items.Add($"Revit {y}" + (found.Contains(y) ? "" : "  (not found)"), found.Contains(y));
            _status.Location = new Point(20, 282);
            _status.ForeColor = Color.FromArgb(59, 67, 82);
            var installed = InstallerCore.InstalledVersion(paths);
            _status.Text = found.Count == 0 ? "No Revit 2022–2027 was found for this user. Tick a version to install anyway."
                         : installed != null ? $"Version {installed} is installed now; this will replace it." : "";
            _install.Location = new Point(300, 350);
            _install.BackColor = Color.FromArgb(201, 138, 18); _install.ForeColor = Color.White; _install.FlatStyle = FlatStyle.Flat; _install.FlatAppearance.BorderSize = 0;
            _install.Click += (s, e) => Install();
            var close = new Button { Text = "Close", Width = 100, Height = 34, Location = new Point(190, 350), FlatStyle = FlatStyle.Flat };
            close.Click += (s, e) => Close();
            Controls.AddRange(new Control[] { title, intro, pick, _years, _status, close, _install });
            AcceptButton = _install;
        }

        private void Install()
        {
            var years = _years.CheckedIndices.Cast<int>().Select(i => InstallerCore.SupportedYears[i]).ToList();
            if (years.Count == 0) { _status.Text = "Tick at least one Revit version."; return; }
            _install.Enabled = false;
            try
            {
                var r = Program.DoInstall(_paths, years);
                bool revitOpen = Process.GetProcessesByName("Revit").Length > 0;
                _status.Text = $"Installed for Revit {string.Join(", ", r.Years)}. " +
                               (revitOpen ? "Restart Revit to load it. " : "Start Revit: ") +
                               "you will find the REA tab on the ribbon. Then in REA Spacio choose Live link to Revit.";
                _status.ForeColor = Color.FromArgb(31, 107, 58);
                _install.Text = "Done";
            }
            catch (Exception ex)
            {
                _status.Text = "Install failed: " + ex.Message;
                _status.ForeColor = Color.FromArgb(180, 35, 24);
                _install.Enabled = true;
                Program.Log(_paths, "Failed: " + ex);
            }
        }
    }
}
