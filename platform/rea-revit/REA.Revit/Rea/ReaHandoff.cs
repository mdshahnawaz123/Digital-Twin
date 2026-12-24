using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace REA.Revit
{
    // The REA Spacio → Revit handoff file ("rea-spacio-revit-handoff/1.0", metres, +X East, +Y North, +Z up).
    // These classes only hold data; nothing here touches Revit, so they are unit-tested on their own.

    public sealed class ReaHandoff
    {
        [JsonProperty("schema")] public string Schema { get; set; } = "";
        [JsonProperty("units")] public string Units { get; set; } = "";
        [JsonProperty("generated_at")] public string? GeneratedAt { get; set; }
        [JsonProperty("project")] public ReaProject Project { get; set; } = new ReaProject();
        [JsonProperty("assumptions")] public ReaAssumptions? Assumptions { get; set; }
        [JsonProperty("levels")] public List<ReaLevel> Levels { get; set; } = new List<ReaLevel>();
        [JsonProperty("buildings")] public List<ReaBuilding> Buildings { get; set; } = new List<ReaBuilding>();

        /// <summary>A stable key for this project and design option, used to find an earlier import of the same scheme.</summary>
        public string SchemeKey => $"{Project.Name}|{Project.AlternativeName}".Trim('|');
    }

    public sealed class ReaProject
    {
        [JsonProperty("name")] public string Name { get; set; } = "";
        [JsonProperty("alternative_name")] public string? AlternativeName { get; set; }
        [JsonProperty("address")] public string? Address { get; set; }
        [JsonProperty("base_point")] public ReaBasePoint? BasePoint { get; set; }
        [JsonProperty("true_north_deg")] public double TrueNorthDeg { get; set; }
        [JsonProperty("plot_outline")] public List<ReaLoop> PlotOutline { get; set; } = new List<ReaLoop>();
    }

    public sealed class ReaBasePoint
    {
        [JsonProperty("x_m")] public double X { get; set; }
        [JsonProperty("y_m")] public double Y { get; set; }
        [JsonProperty("z_m")] public double Z { get; set; }
        [JsonProperty("lat")] public double? Lat { get; set; }
        [JsonProperty("lon")] public double? Lon { get; set; }
    }

    public sealed class ReaAssumptions
    {
        [JsonProperty("default_exterior_wall_thickness_m")] public double? DefaultExteriorWallThickness { get; set; }
        [JsonProperty("note")] public string? Note { get; set; }
    }

    public sealed class ReaLevel
    {
        [JsonProperty("id")] public string Id { get; set; } = "";
        [JsonProperty("name")] public string Name { get; set; } = "";
        [JsonProperty("elevation_m")] public double Elevation { get; set; }
    }

    public sealed class ReaLoop
    {
        [JsonProperty("outer")] public List<double[]> Outer { get; set; } = new List<double[]>();
        [JsonProperty("holes")] public List<List<double[]>> Holes { get; set; } = new List<List<double[]>>();
        [JsonProperty("area_m2")] public double? Area { get; set; }
    }

    public sealed class ReaLine
    {
        [JsonProperty("name")] public string Name { get; set; } = "";
        [JsonProperty("start")] public double[] Start { get; set; } = new double[2];
        [JsonProperty("end")] public double[] End { get; set; } = new double[2];
    }

    public sealed class ReaGrids
    {
        [JsonProperty("max_span_m")] public double? MaxSpan { get; set; }
        [JsonProperty("x_lines")] public List<ReaLine> XLines { get; set; } = new List<ReaLine>();
        [JsonProperty("y_lines")] public List<ReaLine> YLines { get; set; } = new List<ReaLine>();
        [JsonProperty("columns")] public List<double[]> Columns { get; set; } = new List<double[]>();
    }

    public sealed class ReaBuilding
    {
        [JsonProperty("id")] public string Id { get; set; } = "";
        [JsonProperty("tag")] public string Tag { get; set; } = "";
        [JsonProperty("name")] public string Name { get; set; } = "";
        [JsonProperty("use")] public string? Use { get; set; }
        [JsonProperty("floors")] public int Floors { get; set; }
        [JsonProperty("base_m")] public double Base { get; set; }
        [JsonProperty("top_m")] public double Top { get; set; }
        [JsonProperty("wall_thickness_m")] public double? WallThickness { get; set; }
        [JsonProperty("wall_thickness_assumed")] public bool WallThicknessAssumed { get; set; }
        [JsonProperty("grids")] public ReaGrids? Grids { get; set; }
        [JsonProperty("levels")] public List<ReaBuildingLevel> Levels { get; set; } = new List<ReaBuildingLevel>();
        // optional; kept as raw JSON so that nothing in them can make the file unreadable
        [JsonProperty("roof")] public JToken? RoofData { get; set; }
        [JsonProperty("facade_system")] public JToken? FacadeData { get; set; }
        [JsonIgnore] public ReaRoof? Roof { get; set; }
        [JsonIgnore] public string RoofProblem { get; set; } = "";
        [JsonIgnore] public string FacadeSystem { get; set; } = "";
    }

    public sealed class ReaBuildingLevel
    {
        [JsonProperty("level_index")] public int Index { get; set; }
        [JsonProperty("level_id")] public string LevelId { get; set; } = "";
        [JsonProperty("level_name")] public string LevelName { get; set; } = "";
        [JsonProperty("elevation_m")] public double Elevation { get; set; }
        [JsonProperty("storey_height_m")] public double StoreyHeight { get; set; }
        [JsonProperty("use")] public string? Use { get; set; }
        [JsonProperty("floor_outlines")] public List<ReaLoop> FloorOutlines { get; set; } = new List<ReaLoop>();
        [JsonProperty("exterior_walls")] public List<ReaWall> ExteriorWalls { get; set; } = new List<ReaWall>();
        [JsonProperty("cores")] public List<ReaLoop> Cores { get; set; } = new List<ReaLoop>();
        [JsonProperty("corridors")] public List<ReaLoop> Corridors { get; set; } = new List<ReaLoop>();
        [JsonProperty("units")] public List<ReaUnit> Units { get; set; } = new List<ReaUnit>();
        [JsonProperty("openings")] public List<ReaOpening> Openings { get; set; } = new List<ReaOpening>();
    }

    public sealed class ReaWall
    {
        [JsonProperty("id")] public string Id { get; set; } = "";
        [JsonProperty("start")] public double[] Start { get; set; } = new double[2];
        [JsonProperty("end")] public double[] End { get; set; } = new double[2];
        [JsonProperty("outer_start")] public double[]? OuterStart { get; set; }
        [JsonProperty("outer_end")] public double[]? OuterEnd { get; set; }
        [JsonProperty("length_m")] public double? Length { get; set; }
        [JsonProperty("height_m")] public double Height { get; set; }
        [JsonProperty("thickness_m")] public double Thickness { get; set; }
        [JsonProperty("thickness_assumed")] public bool ThicknessAssumed { get; set; }
        [JsonProperty("courtyard")] public bool Courtyard { get; set; }
        [JsonProperty("orientation")] public string? Orientation { get; set; }
    }

    public sealed class ReaUnit
    {
        [JsonProperty("unit_id")] public string UnitId { get; set; } = "";
        [JsonProperty("type")] public string? Type { get; set; }
        [JsonProperty("type_label")] public string? TypeLabel { get; set; }
        [JsonProperty("nia_m2")] public double? Nia { get; set; }
        [JsonProperty("outline")] public List<ReaLoop> Outline { get; set; } = new List<ReaLoop>();
        [JsonProperty("rooms")] public List<ReaRoom> Rooms { get; set; } = new List<ReaRoom>();
    }

    public sealed class ReaRoom
    {
        [JsonProperty("id")] public string Id { get; set; } = "";
        [JsonProperty("kind")] public string? Kind { get; set; }
        [JsonProperty("name")] public string Name { get; set; } = "";
        [JsonProperty("area_m2")] public double? Area { get; set; }
        [JsonProperty("outline")] public List<ReaLoop> Outline { get; set; } = new List<ReaLoop>();
    }

    public sealed class ReaOpening
    {
        [JsonProperty("id")] public string Id { get; set; } = "";
        [JsonProperty("kind")] public string Kind { get; set; } = "";              // window | door | shading_fin
        [JsonProperty("fin_type")] public string? FinType { get; set; }           // horizontal | vertical
        [JsonProperty("orientation")] public string? Orientation { get; set; }
        [JsonProperty("center_m")] public double[] Center { get; set; } = new double[3];
        [JsonProperty("width_m")] public double Width { get; set; }
        [JsonProperty("height_m")] public double Height { get; set; }
        [JsonProperty("depth_m")] public double? Depth { get; set; }
        [JsonProperty("sill_m")] public double? Sill { get; set; }
        [JsonProperty("angle_rad")] public double Angle { get; set; }
    }

    /// <summary>Reads and checks a handoff file. Anything outside sane limits is refused with a plain message.</summary>
    public static class ReaHandoffReader
    {
        public const string SchemaId = "rea-spacio-revit-handoff/1.0";
        public const int MaxBytes = 60 * 1024 * 1024;      // 60 MB of JSON
        public const double MaxCoordinate = 20000;          // metres from the project origin
        public const int MaxBuildings = 300, MaxLevels = 400, MaxOpeningsPerLevel = 20000;

        public static ReaHandoff Parse(string json)
        {
            if (string.IsNullOrWhiteSpace(json)) throw new ReaHandoffException("The file is empty.");
            if (json.Length > MaxBytes) throw new ReaHandoffException("The file is larger than 60 MB.");
            JObject root;
            try { root = JObject.Parse(json); }
            catch (JsonException) { throw new ReaHandoffException("This is not a valid REA handoff file (it is not JSON)."); }

            var schema = (string?)root["schema"];
            if (schema != SchemaId)
                throw new ReaHandoffException($"This is not a REA Spacio Revit handoff file (expected \"{SchemaId}\", found \"{schema ?? "nothing"}\").");
            if ((string?)root["units"] != "metres")
                throw new ReaHandoffException("The handoff file must be in metres.");

            ReaHandoff h;
            try { h = root.ToObject<ReaHandoff>(JsonSerializer.Create(new JsonSerializerSettings { MaxDepth = 64 }))!; }
            catch (JsonException ex) { throw new ReaHandoffException("The handoff file has a value of the wrong type: " + ex.Message); }
            Validate(h);
            return h;
        }

        public static void Validate(ReaHandoff h)
        {
            if (h.Buildings.Count == 0) throw new ReaHandoffException("The handoff file has no buildings.");
            if (h.Buildings.Count > MaxBuildings) throw new ReaHandoffException($"More than {MaxBuildings} buildings.");
            if (h.Levels.Count > MaxLevels) throw new ReaHandoffException($"More than {MaxLevels} levels.");
            foreach (var l in h.Levels) Num(l.Elevation, $"level {l.Name}");
            foreach (var b in h.Buildings)
            {
                if (string.IsNullOrWhiteSpace(b.Tag)) b.Tag = b.Id;
                b.Roof = ReaRoofRules.Read(b.RoofData, out var problem);
                b.RoofProblem = problem;
                b.FacadeSystem = ReaRoofRules.FacadeName(b.FacadeData);
                if (b.Grids != null)
                {
                    foreach (var g in b.Grids.XLines.Concat(b.Grids.YLines)) { Pt(g.Start, $"grid {g.Name}"); Pt(g.End, $"grid {g.Name}"); }
                    foreach (var c in b.Grids.Columns) Pt(c, $"column in {b.Tag}");
                }
                foreach (var lv in b.Levels)
                {
                    var where = $"{b.Tag} {lv.LevelName}";
                    Num(lv.Elevation, where);
                    if (lv.StoreyHeight <= 0 || lv.StoreyHeight > 30) throw new ReaHandoffException($"{where}: storey height {lv.StoreyHeight} m is not between 0 and 30 m.");
                    foreach (var w in lv.ExteriorWalls)
                    {
                        Pt(w.Start, where); Pt(w.End, where);
                        if (w.Thickness < 0 || w.Thickness > 3) throw new ReaHandoffException($"{where}: wall {w.Id} thickness {w.Thickness} m is not between 0 and 3 m.");
                    }
                    foreach (var loop in lv.FloorOutlines.Concat(lv.Cores).Concat(lv.Corridors)) Loop(loop, where);
                    foreach (var u in lv.Units)
                    {
                        foreach (var loop in u.Outline) Loop(loop, $"{where} {u.UnitId}");
                        foreach (var r in u.Rooms) foreach (var loop in r.Outline) Loop(loop, $"{where} {u.UnitId} {r.Name}");
                    }
                    if (lv.Openings.Count > MaxOpeningsPerLevel) throw new ReaHandoffException($"{where}: more than {MaxOpeningsPerLevel} openings.");
                    foreach (var o in lv.Openings)
                    {
                        if (o.Center == null || o.Center.Length < 3) throw new ReaHandoffException($"{where}: opening {o.Id} has no 3D centre.");
                        Num(o.Center[0], where); Num(o.Center[1], where); Num(o.Center[2], where);
                        if (o.Width < 0 || o.Width > 200 || o.Height < 0 || o.Height > 50) throw new ReaHandoffException($"{where}: opening {o.Id} has an impossible size.");
                    }
                }
            }
        }

        private static void Loop(ReaLoop loop, string where)
        {
            if (loop.Outer == null || loop.Outer.Count < 3) throw new ReaHandoffException($"{where}: an outline has fewer than 3 points.");
            foreach (var p in loop.Outer) Pt(p, where);
            foreach (var hole in loop.Holes ?? new List<List<double[]>>()) foreach (var p in hole) Pt(p, where);
        }

        private static void Pt(double[]? p, string where)
        {
            if (p == null || p.Length < 2) throw new ReaHandoffException($"{where}: a point is missing a coordinate.");
            Num(p[0], where); Num(p[1], where);
        }

        private static void Num(double v, string where)
        {
            if (double.IsNaN(v) || double.IsInfinity(v) || Math.Abs(v) > MaxCoordinate)
                throw new ReaHandoffException($"{where}: a value ({v}) is outside ±{MaxCoordinate} m.");
        }

        /// <summary>One-line summary for the import window.</summary>
        public static ReaSummary Summarise(ReaHandoff h)
        {
            var s = new ReaSummary { Project = h.Project.Name, Option = h.Project.AlternativeName ?? "", Buildings = h.Buildings.Count, Levels = h.Levels.Count };
            foreach (var b in h.Buildings)
                foreach (var lv in b.Levels)
                {
                    s.Homes += lv.Units.Count;
                    s.Rooms += lv.Units.Sum(u => u.Rooms.Count);
                    s.Windows += lv.Openings.Count(o => o.Kind == "window");
                    s.Doors += lv.Openings.Count(o => o.Kind == "door");
                    s.Fins += lv.Openings.Count(o => o.Kind == "shading_fin");
                    s.ExteriorWalls += lv.ExteriorWalls.Count;
                }
            s.GridLines = h.Buildings.Sum(b => (b.Grids?.XLines.Count ?? 0) + (b.Grids?.YLines.Count ?? 0));
            s.Columns = h.Buildings.Sum(b => b.Grids?.Columns.Count ?? 0) ;
            s.Roofs = h.Buildings.Count(b => b.Roof != null);
            s.AssumedThickness = h.Buildings.Any(b => b.WallThicknessAssumed || b.Levels.Any(l => l.ExteriorWalls.Any(w => w.ThicknessAssumed)));
            return s;
        }
    }

    public sealed class ReaSummary
    {
        public string Project = "", Option = "";
        public int Buildings, Levels, Homes, Rooms, Windows, Doors, Fins, ExteriorWalls, GridLines, Columns, Roofs;
        public bool AssumedThickness;

        public override string ToString() =>
            $"{Project}{(Option.Length > 0 ? " · " + Option : "")}: {Buildings} building(s), {Levels} levels, {Homes} homes, {Rooms} rooms, " +
            $"{ExteriorWalls} exterior wall segments, {Windows} windows, {Doors} doors, {Fins} shading fins, {GridLines} grid lines" +
            (Roofs > 0 ? $", {Roofs} shaped roof(s)." : ".");
    }

    public sealed class ReaHandoffException : Exception
    {
        public ReaHandoffException(string message) : base(message) { }
    }
}
