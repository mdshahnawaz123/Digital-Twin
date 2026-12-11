using System;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using Newtonsoft.Json.Linq;

namespace REA.Revit
{
    public sealed class ReaUpdateInfo
    {
        public string Version = "", Url = "", Sha256 = "", Notes = "";
    }

    /// <summary>
    /// Automatic updates. At most every 12 hours, shortly after Revit starts, the add-in reads latest.json from the REA
    /// site. If a newer version is listed, it downloads the installer from the same site over https, checks its SHA-256
    /// against latest.json, and runs it quietly. Each version installs into its own folder, so nothing in use is
    /// replaced: the new version loads the next time Revit starts.
    /// </summary>
    public static class ReaUpdater
    {
        public const string ManifestUrl = "https://account.reaspacio.duckdns.org/downloads/rea-revit/latest.json";
        private static readonly Regex VersionRe = new Regex(@"^\d{1,4}\.\d{1,4}\.\d{1,5}$");
        private static readonly Regex ShaRe = new Regex("^[0-9a-f]{64}$");
        private static readonly Regex FileRe = new Regex(@"^REA-for-Revit-Setup-\d{1,4}\.\d{1,4}\.\d{1,5}\.exe$");

        /// <summary>Reads latest.json; anything unexpected (other host, http, odd file name, bad hash) is refused.</summary>
        public static ReaUpdateInfo? Parse(string json, string manifestUrl = ManifestUrl)
        {
            JObject j;
            try { j = JObject.Parse(json); } catch { return null; }
            var info = new ReaUpdateInfo
            {
                Version = (string?)j["version"] ?? "",
                Url = (string?)j["url"] ?? "",
                Sha256 = ((string?)j["sha256"] ?? "").ToLowerInvariant(),
                Notes = (string?)j["notes"] ?? "",
            };
            if (!VersionRe.IsMatch(info.Version) || !ShaRe.IsMatch(info.Sha256)) return null;
            if (!Uri.TryCreate(info.Url, UriKind.Absolute, out var u) || u.Scheme != Uri.UriSchemeHttps) return null;
            var m = new Uri(manifestUrl);
            if (!string.Equals(u.Host, m.Host, StringComparison.OrdinalIgnoreCase) || u.Port != m.Port) return null;
            if (!u.AbsolutePath.StartsWith("/downloads/rea-revit/", StringComparison.Ordinal)) return null;
            if (!FileRe.IsMatch(Path.GetFileName(u.AbsolutePath))) return null;
            if (!u.AbsolutePath.EndsWith($"-{info.Version}.exe", StringComparison.Ordinal)) return null;
            return info;
        }

        public static bool IsNewer(string candidate, string current) =>
            System.Version.TryParse(candidate, out var a) && System.Version.TryParse(current, out var b) && a > b;

        public static string Sha256Hex(byte[] data)
        {
            using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "").ToLowerInvariant();
        }

        public static string BaseDir => Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "REA", "RevitAddin");

        public static void Log(string line)
        {
            try
            {
                Directory.CreateDirectory(BaseDir);
                File.AppendAllText(Path.Combine(BaseDir, "update.log"), $"{DateTime.Now:yyyy-MM-dd HH:mm:ss}  {line}{Environment.NewLine}");
            }
            catch { }
        }

        /// <summary>Last result, for the About box.</summary>
        public static string LastStatus { get; private set; } = "Not checked yet in this Revit session.";

        /// <summary>Checks, downloads, verifies and installs a newer version. Never throws.</summary>
        public static async Task RunAsync(string currentVersion, bool force = false)
        {
            try
            {
                var stamp = Path.Combine(BaseDir, "last-update-check.txt");
                if (!force && File.Exists(stamp) && DateTime.UtcNow - File.GetLastWriteTimeUtc(stamp) < TimeSpan.FromHours(12))
                {
                    LastStatus = "Checked in the last 12 hours.";
                    return;
                }
                Directory.CreateDirectory(BaseDir);
                File.WriteAllText(stamp, DateTime.UtcNow.ToString("o"));
                using (var http = new HttpClient { Timeout = TimeSpan.FromSeconds(60) })
                {
                    http.DefaultRequestHeaders.UserAgent.ParseAdd($"REA-for-Revit/{currentVersion}");
                    var info = Parse(await http.GetStringAsync(ManifestUrl).ConfigureAwait(false));
                    if (info == null) { LastStatus = "The update list could not be read."; Log(LastStatus); return; }
                    if (!IsNewer(info.Version, currentVersion)) { LastStatus = $"Up to date (version {currentVersion})."; return; }
                    var data = await http.GetByteArrayAsync(info.Url).ConfigureAwait(false);
                    if (data.Length > 150 * 1024 * 1024 || Sha256Hex(data) != info.Sha256)
                    {
                        LastStatus = $"Version {info.Version} was downloaded but its checksum did not match, so it was not installed.";
                        Log(LastStatus);
                        return;
                    }
                    var dir = Path.Combine(BaseDir, "updates");
                    Directory.CreateDirectory(dir);
                    var exe = Path.Combine(dir, $"REA-for-Revit-Setup-{info.Version}.exe");
                    File.WriteAllBytes(exe, data);
                    var p = Process.Start(new ProcessStartInfo(exe, "/quiet /update") { UseShellExecute = false, CreateNoWindow = true });
                    if (p != null && p.WaitForExit(180000) && p.ExitCode == 0)
                    {
                        LastStatus = $"Version {info.Version} is installed and loads the next time Revit starts.";
                        Pending = info.Version;
                    }
                    else LastStatus = $"Version {info.Version} could not be installed (see update.log).";
                    Log(LastStatus);
                }
            }
            catch (Exception ex) { LastStatus = "Update check failed: " + ex.Message; Log(LastStatus); }
        }

        /// <summary>A version installed during this session that loads at the next Revit start.</summary>
        public static string? Pending { get; private set; }
    }
}
