using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json;

namespace REA.Revit
{
    /// <summary>A REA level as Revit has it now (metres).</summary>
    public sealed class ReaObservedLevel
    {
        public string SourceId = "";
        public double Elevation;
    }

    /// <summary>A REA exterior wall as Revit has it now: its source id and location line (wall centre, metres).</summary>
    public sealed class ReaObservedWall
    {
        public string SourceId = "";
        public Seg Line;
    }

    /// <summary>
    /// One change made in Revit to an element REA made, offered to REA Spacio to accept (it becomes the design)
    /// or to undo (Revit goes back to REA's version on the next update).
    /// </summary>
    public sealed class ReaChange
    {
        [JsonProperty("id")] public string Id = "";
        [JsonProperty("kind")] public string Kind = "";                 // level_moved | facade_moved
        [JsonProperty("summary")] public string Summary = "";
        [JsonProperty("building_id")] public string? BuildingId;
        [JsonProperty("building_tag")] public string? BuildingTag;
        [JsonProperty("building_name")] public string? BuildingName;
        [JsonProperty("level_id")] public string? LevelId;
        [JsonProperty("level_name")] public string? LevelName;
        [JsonProperty("old_elevation_m")] public double? OldElevation;
        [JsonProperty("new_elevation_m")] public double? NewElevation;
        [JsonProperty("wall_id")] public string? WallId;
        [JsonProperty("old_outer_start")] public double[]? OldOuterStart;
        [JsonProperty("old_outer_end")] public double[]? OldOuterEnd;
        [JsonProperty("new_outer_start")] public double[]? NewOuterStart;
        [JsonProperty("new_outer_end")] public double[]? NewOuterEnd;
        [JsonProperty("offset_m")] public double? Offset;                 // + outwards, - inwards (parallel part of the move)
        [JsonProperty("rotation_deg")] public double? Rotation;
        [JsonProperty("levels")] public List<string> Levels = new List<string>();     // where the facade moved
        [JsonProperty("all_levels")] public bool AllLevels;               // moved the same way on every level of the building
        [JsonProperty("source_ids")] public List<string> SourceIds = new List<string>();
    }

    /// <summary>Finds what was changed in Revit compared with what REA asked for (pure; unit-tested).</summary>
    public static class ReaChanges
    {
        public const double Tol = 0.005;           // 5 mm: smaller differences are rounding, not a change
        public const double AngleTol = 0.25;       // degrees

        private static string M(double v) => v.ToString("0.00", CultureInfo.InvariantCulture);

        public static List<ReaChange> Diff(ReaHandoff h, IEnumerable<ReaObservedLevel> levels, IEnumerable<ReaObservedWall> walls)
        {
            var outp = new List<ReaChange>();

            // ---- levels moved
            var levelById = h.Levels.ToDictionary(l => l.Id, l => l);
            foreach (var o in levels)
            {
                if (!levelById.TryGetValue(o.SourceId, out var rl)) continue;
                if (Math.Abs(o.Elevation - rl.Elevation) <= Tol) continue;
                outp.Add(new ReaChange
                {
                    Id = "level:" + rl.Id, Kind = "level_moved", LevelId = rl.Id, LevelName = rl.Name,
                    OldElevation = Math.Round(rl.Elevation, 3), NewElevation = Math.Round(o.Elevation, 3),
                    Summary = $"{rl.Name} moved from +{M(rl.Elevation)} m to +{M(o.Elevation)} m",
                    SourceIds = { rl.Id },
                });
            }

            // ---- facade walls moved off their line (sliding along the line is a wall join, not a design change)
            var seen = walls.GroupBy(w => w.SourceId).ToDictionary(g => g.Key, g => g.First().Line);
            foreach (var b in h.Buildings)
            {
                var byWall = new Dictionary<string, List<(ReaBuildingLevel bl, ReaWall w, Seg now)>>();
                int levelsWithWall(string id) => b.Levels.Count(l => l.ExteriorWalls.Any(w => w.Id == id));
                foreach (var bl in b.Levels)
                    foreach (var w in bl.ExteriorWalls)
                    {
                        var sid = $"{b.Id}:{bl.LevelId}:ext:{w.Id}";
                        if (!seen.TryGetValue(sid, out var now)) continue;
                        var asked = new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1]);
                        if (SameLine(asked, now)) continue;
                        if (!byWall.TryGetValue(w.Id, out var list)) byWall[w.Id] = list = new List<(ReaBuildingLevel, ReaWall, Seg)>();
                        list.Add((bl, w, now));
                    }
                foreach (var kv in byWall)
                {
                    var first = kv.Value[0];
                    var w = first.w;
                    var asked = new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1]);
                    var (offset, rot) = Movement(asked, first.now, w);
                    bool consistent = kv.Value.All(x => SameLine(x.now, first.now));
                    var newOuter = OuterLine(asked, first.now, w);
                    var c = new ReaChange
                    {
                        Id = $"facade:{b.Id}:{w.Id}", Kind = "facade_moved", BuildingId = b.Id, BuildingTag = b.Tag, BuildingName = b.Name,
                        WallId = w.Id, Offset = Math.Round(offset, 3), Rotation = Math.Round(rot, 2),
                        OldOuterStart = w.OuterStart ?? w.Start, OldOuterEnd = w.OuterEnd ?? w.End,
                        NewOuterStart = new[] { Math.Round(newOuter.X1, 3), Math.Round(newOuter.Y1, 3) },
                        NewOuterEnd = new[] { Math.Round(newOuter.X2, 3), Math.Round(newOuter.Y2, 3) },
                        Levels = kv.Value.Select(x => x.bl.LevelName).ToList(),
                        AllLevels = consistent && kv.Value.Count == levelsWithWall(w.Id),
                        SourceIds = kv.Value.Select(x => $"{b.Id}:{x.bl.LevelId}:ext:{w.Id}").ToList(),
                    };
                    var where = c.AllLevels ? "on every level" : "on " + string.Join(", ", c.Levels);
                    var how = Math.Abs(rot) > AngleTol
                        ? $"turned {M(Math.Abs(rot))}° and moved {M(Math.Abs(offset))} m"
                        : $"moved {M(Math.Abs(offset))} m {(offset >= 0 ? "outwards" : "inwards")}";
                    c.Summary = $"{b.Tag} {Facing(w)}facade wall {w.Id} {how} {where}";
                    outp.Add(c);
                }
            }
            return outp;
        }

        /// <summary>Same infinite line (within 5 mm at the ends and 0.25°), whatever the end points.</summary>
        public static bool SameLine(Seg a, Seg b)
        {
            double ang = AngleDeg(a, b);
            if (ang > AngleTol && 180 - ang > AngleTol) return false;
            return DistToLine(a, b.X1, b.Y1) <= Tol && DistToLine(a, b.X2, b.Y2) <= Tol;
        }

        public static double AngleDeg(Seg a, Seg b)
        {
            double a1 = Math.Atan2(a.Y2 - a.Y1, a.X2 - a.X1), a2 = Math.Atan2(b.Y2 - b.Y1, b.X2 - b.X1);
            double d = Math.Abs(a1 - a2) * 180 / Math.PI % 360;
            return d > 180 ? 360 - d : d;
        }

        public static double DistToLine(Seg l, double x, double y)
        {
            double len = l.Length;
            if (len < 1e-9) return Math.Sqrt((x - l.X1) * (x - l.X1) + (y - l.Y1) * (y - l.Y1));
            return Math.Abs((l.X2 - l.X1) * (l.Y1 - y) - (l.X1 - x) * (l.Y2 - l.Y1)) / len;
        }

        /// <summary>Outward unit normal of a wall: from its centreline towards its outer face (REA writes both).</summary>
        public static (double nx, double ny) Outward(ReaWall w)
        {
            var s = new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1]);
            double len = Math.Max(1e-9, s.Length);
            double nx = (s.Y2 - s.Y1) / len, ny = -(s.X2 - s.X1) / len;      // right-hand normal (outward for REA's CCW rings)
            if (w.OuterStart != null && w.OuterEnd != null)
            {
                double mx = (w.OuterStart[0] + w.OuterEnd[0]) / 2 - s.MidX, my = (w.OuterStart[1] + w.OuterEnd[1]) / 2 - s.MidY;
                if (mx * nx + my * ny < 0) { nx = -nx; ny = -ny; }
            }
            return (nx, ny);
        }

        /// <summary>How far the wall moved along its outward normal (at its middle) and how much it turned.</summary>
        public static (double offset, double rotationDeg) Movement(Seg asked, Seg now, ReaWall w)
        {
            var (nx, ny) = Outward(w);
            double offset = (now.MidX - asked.MidX) * nx + (now.MidY - asked.MidY) * ny;
            double a1 = Math.Atan2(asked.Y2 - asked.Y1, asked.X2 - asked.X1), a2 = Math.Atan2(now.Y2 - now.Y1, now.X2 - now.X1);
            double d = (a2 - a1) * 180 / Math.PI;
            while (d > 90) d -= 180;
            while (d < -90) d += 180;
            return (offset, d);
        }

        /// <summary>The new outer face line: the wall's new centreline moved out by half its thickness, kept in REA's direction.</summary>
        public static Seg OuterLine(Seg asked, Seg now, ReaWall w)
        {
            // keep the original direction (REA's start → end), so REA Spacio can match the edge
            double dot = (now.X2 - now.X1) * (asked.X2 - asked.X1) + (now.Y2 - now.Y1) * (asked.Y2 - asked.Y1);
            if (dot < 0) now = new Seg(now.X2, now.Y2, now.X1, now.Y1);
            var (onx, ony) = Outward(w);
            double len = Math.Max(1e-9, now.Length);
            double nx = (now.Y2 - now.Y1) / len, ny = -(now.X2 - now.X1) / len;
            if (nx * onx + ny * ony < 0) { nx = -nx; ny = -ny; }
            double half = (w.Thickness > 0 ? w.Thickness : 0.3) / 2;
            return new Seg(now.X1 + nx * half, now.Y1 + ny * half, now.X2 + nx * half, now.Y2 + ny * half);
        }

        private static string Facing(ReaWall w) => string.IsNullOrEmpty(w.Orientation) ? "" : w.Orientation!.ToLowerInvariant() + " ";

        /// <summary>The REA ids to put back as REA has them when REA Spacio says "keep REA's version".</summary>
        public static HashSet<string> RestorePrefixes(IEnumerable<ReaChange> pending, IEnumerable<string> changeIds)
        {
            var want = new HashSet<string>(changeIds);
            var outp = new HashSet<string>();
            foreach (var c in pending.Where(c => want.Contains(c.Id)))
            {
                if (c.Kind == "level_moved" && c.LevelId != null) outp.Add(c.LevelId);
                if (c.Kind == "facade_moved" && c.BuildingId != null)
                    foreach (var sid in c.SourceIds)
                    {
                        // the moved wall and its neighbours on that level (Revit stretched them to stay joined)
                        int cut = sid.LastIndexOf(":ext:", StringComparison.Ordinal);
                        if (cut > 0) outp.Add(sid.Substring(0, cut + 5));
                    }
            }
            return outp;
        }

        public static bool MatchesPrefix(ISet<string>? prefixes, string sourceId)
            => prefixes != null && prefixes.Count > 0 && prefixes.Any(p => sourceId == p || (p.EndsWith(":") && sourceId.StartsWith(p, StringComparison.Ordinal)));
    }
}
