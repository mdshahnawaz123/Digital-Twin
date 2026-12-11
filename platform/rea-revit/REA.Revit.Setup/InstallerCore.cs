using System;
using System.Collections.Generic;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security;
using System.Text;

namespace REA.Revit.Setup
{
    public sealed class InstallPaths
    {
        public string LocalAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        public string AppData = Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData);
        public string ProgramFiles = Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles);

        public string BaseDir => Path.Combine(LocalAppData, "REA", "RevitAddin");
        public string AddinsDir(int year) => Path.Combine(AppData, "Autodesk", "Revit", "Addins", year.ToString());
        public string Manifest(int year) => Path.Combine(AddinsDir(year), "REA.addin");
    }

    public sealed class InstallResult
    {
        public string Version = "";
        public List<int> Years = new List<int>();
        public List<string> OldVersionsLeft = new List<string>();
    }

    /// <summary>
    /// Installs REA for Revit for the current user (no admin rights):
    ///   %LOCALAPPDATA%\REA\RevitAddin\{version}\{net48|net8.0-windows|net10.0-windows}\REA.Revit.dll
    ///   %APPDATA%\Autodesk\Revit\Addins\{year}\REA.addin  → points at the folder for that Revit version.
    /// Each version gets its own folder, so an update can install while Revit is open (nothing in use is replaced);
    /// Revit loads the new version at its next start. Old version folders are removed when no longer locked.
    /// </summary>
    public static class InstallerCore
    {
        public const string AddInId = "8B7E2D41-5C3A-4F9E-A1D6-3E0C7B5F92A8";
        public const string ProductName = "REA for Revit";
        public static readonly int[] SupportedYears = { 2022, 2023, 2024, 2025, 2026, 2027 };
        private static readonly string[] Targets = { "net48", "net8.0-windows", "net10.0-windows" };

        /// <summary>Which build a Revit version loads: 2022–2024 run .NET Framework 4.8, 2025–2026 .NET 8, 2027 .NET 10.</summary>
        public static string TargetFor(int year) => year <= 2024 ? "net48" : year <= 2026 ? "net8.0-windows" : "net10.0-windows";

        public static List<int> DetectRevit(InstallPaths p) =>
            SupportedYears.Where(y => File.Exists(Path.Combine(p.ProgramFiles, "Autodesk", $"Revit {y}", "Revit.exe"))
                                      || Directory.Exists(Path.Combine(p.AppData, "Autodesk", "Revit", "Addins", y.ToString()))).ToList();

        public static string ManifestXml(string assemblyPath, string version)
        {
            string X(string s) => SecurityElement.Escape(s) ?? "";
            return "<?xml version=\"1.0\" encoding=\"utf-8\"?>\r\n" +
                   "<RevitAddIns>\r\n" +
                   "  <AddIn Type=\"Application\">\r\n" +
                   $"    <Name>{ProductName}</Name>\r\n" +
                   $"    <Assembly>{X(assemblyPath)}</Assembly>\r\n" +
                   $"    <AddInId>{AddInId}</AddInId>\r\n" +
                   "    <FullClassName>REA.Revit.App</FullClassName>\r\n" +
                   "    <VendorId>REA</VendorId>\r\n" +
                   $"    <VendorDescription>REA — live link from REA Spacio, version {X(version)}</VendorDescription>\r\n" +
                   "  </AddIn>\r\n" +
                   "</RevitAddIns>\r\n";
        }

        public static InstallResult Install(Stream payloadZip, string version, InstallPaths p, IEnumerable<int> years)
        {
            if (!System.Version.TryParse(version, out _)) throw new ArgumentException("Bad version " + version);
            var res = new InstallResult { Version = version };
            var verDir = Path.Combine(p.BaseDir, version);
            var staging = verDir + ".partial";
            if (Directory.Exists(staging)) Directory.Delete(staging, true);
            Directory.CreateDirectory(staging);
            using (var zip = new ZipArchive(payloadZip, ZipArchiveMode.Read, leaveOpen: true))
            {
                var root = Path.GetFullPath(staging) + Path.DirectorySeparatorChar;
                foreach (var e in zip.Entries)
                {
                    if (string.IsNullOrEmpty(e.Name)) continue;                          // folder entry
                    var rel = e.FullName.Replace('\\', '/');
                    if (!Targets.Any(t => rel.StartsWith(t + "/", StringComparison.Ordinal))) continue;
                    var dest = Path.GetFullPath(Path.Combine(staging, rel.Replace('/', Path.DirectorySeparatorChar)));
                    if (!dest.StartsWith(root, StringComparison.OrdinalIgnoreCase)) throw new InvalidDataException("Unsafe path in the package: " + e.FullName);
                    Directory.CreateDirectory(Path.GetDirectoryName(dest)!);
                    e.ExtractToFile(dest, overwrite: true);
                }
            }
            foreach (var t in Targets)
                if (!File.Exists(Path.Combine(staging, t, "REA.Revit.dll"))) throw new InvalidDataException($"The package is missing {t}/REA.Revit.dll.");
            if (Directory.Exists(verDir))
            {
                try { Directory.Delete(verDir, true); }
                catch (Exception) { /* same version in use by Revit: keep it, it is identical */ Directory.Delete(staging, true); staging = verDir; }
            }
            if (staging != verDir) Directory.Move(staging, verDir);

            foreach (var y in years.Distinct().OrderBy(y => y))
            {
                if (!SupportedYears.Contains(y)) continue;
                Directory.CreateDirectory(p.AddinsDir(y));
                var dll = Path.Combine(verDir, TargetFor(y), "REA.Revit.dll");
                File.WriteAllText(p.Manifest(y), ManifestXml(dll, version), new UTF8Encoding(false));
                res.Years.Add(y);
            }
            File.WriteAllText(Path.Combine(p.BaseDir, "installed.txt"), $"{version}\n{string.Join(",", res.Years)}\n");
            res.OldVersionsLeft = RemoveOldVersions(p, version);
            return res;
        }

        /// <summary>Deletes other version folders; ones still loaded by an open Revit stay until the next install or update.</summary>
        public static List<string> RemoveOldVersions(InstallPaths p, string keep)
        {
            var left = new List<string>();
            if (!Directory.Exists(p.BaseDir)) return left;
            foreach (var d in Directory.GetDirectories(p.BaseDir))
            {
                var name = Path.GetFileName(d);
                if (name == keep || !System.Version.TryParse(name.Replace(".partial", ""), out _)) continue;
                try { Directory.Delete(d, true); }
                catch (Exception) { left.Add(name); }
            }
            return left;
        }

        public static string? InstalledVersion(InstallPaths p)
        {
            var f = Path.Combine(p.BaseDir, "installed.txt");
            return File.Exists(f) ? File.ReadAllLines(f).FirstOrDefault()?.Trim() : null;
        }

        /// <summary>Removes the manifests (only ours) and the program folder. Returns the folders it could not delete yet.</summary>
        public static List<string> Uninstall(InstallPaths p)
        {
            var left = new List<string>();
            for (int y = 2018; y <= 2035; y++)
            {
                var m = p.Manifest(y);
                try { if (File.Exists(m) && File.ReadAllText(m).Contains(AddInId)) File.Delete(m); } catch { left.Add(m); }
            }
            if (Directory.Exists(p.BaseDir))
                foreach (var d in Directory.GetDirectories(p.BaseDir))
                    try { Directory.Delete(d, true); } catch { left.Add(d); }
            foreach (var f in new[] { "installed.txt", "last-update-check.txt" })
                try { File.Delete(Path.Combine(p.BaseDir, f)); } catch { }
            return left;
        }
    }
}
