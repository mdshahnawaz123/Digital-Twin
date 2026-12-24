using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace REA.Revit
{
    // The optional "roof" and "facade_system" of a building in the handoff file, and the pure decisions about how to build
    // a roof. No Revit types: unit-tested on its own. A roof that cannot be read is left out with a note; it never stops an import.

    public sealed class ReaRoof
    {
        [JsonProperty("kind")] public string Kind { get; set; } = "";             // gable | hip | mansard | shed
        [JsonProperty("slope_deg")] public double Slope { get; set; }
        [JsonProperty("colour")] public string? Colour { get; set; }
        [JsonProperty("eaves_m")] public double Eaves { get; set; }
        [JsonProperty("top_of_walls_m")] public double TopOfWalls { get; set; }
        [JsonProperty("eaves_elevation_m")] public double EavesElevation { get; set; }
        [JsonProperty("footprint")] public List<ReaRoofOutline> Footprint { get; set; } = new List<ReaRoofOutline>();
        [JsonProperty("faces")] public List<ReaRoofFace> Faces { get; set; } = new List<ReaRoofFace>();
        [JsonProperty("skylights")] public List<ReaSkylight> Skylights { get; set; } = new List<ReaSkylight>();

        /// <summary>The highest point of the roof surface (metres).</summary>
        [JsonIgnore] public double Highest => Faces.SelectMany(f => f.Points).Max(p => p[2]);
    }

    public sealed class ReaRoofOutline
    {
        [JsonProperty("outer")] public List<double[]> Outer { get; set; } = new List<double[]>();
        [JsonProperty("outer_slopes")] public List<bool> OuterSlopes { get; set; } = new List<bool>();
        [JsonProperty("holes")] public List<List<double[]>> Holes { get; set; } = new List<List<double[]>>();
        [JsonProperty("hole_slopes")] public List<List<bool>> HoleSlopes { get; set; } = new List<List<bool>>();

        /// <summary>Every edge of the outline and its courtyards, with whether a slope rises from it.</summary>
        public IEnumerable<(Seg edge, bool slopes)> Edges()
        {
            var rings = new[] { (Outer, OuterSlopes) }.Concat(Holes.Select((h, i) => (h, HoleSlopes[i])));
            foreach (var (ring, slopes) in rings)
                for (int i = 0; i < ring.Count; i++)
                {
                    var a = ring[i]; var b = ring[(i + 1) % ring.Count];
                    var s = new Seg(a[0], a[1], b[0], b[1]);
                    if (s.Length > 0.005) yield return (s, slopes[i]);
                }
        }
    }

    public sealed class ReaRoofFace
    {
        [JsonProperty("points")] public List<double[]> Points { get; set; } = new List<double[]>();
        [JsonProperty("wall")] public bool Wall { get; set; }                    // a gable or side end wall, not roof covering
    }

    public sealed class ReaSkylight
    {
        [JsonProperty("points")] public List<double[]> Points { get; set; } = new List<double[]>();
        [JsonProperty("width_m")] public double Width { get; set; }
        [JsonProperty("length_m")] public double Length { get; set; }
    }

    public static class ReaRoofRules
    {
        private const int MaxFaces = 5000, MaxPoints = 1000;

        /// <summary>The roof, or null and why it cannot be used. Never throws.</summary>
        public static ReaRoof? Read(JToken? token, out string problem)
        {
            problem = "";
            if (token == null || token.Type == JTokenType.Null) return null;
            try
            {
                var r = token.ToObject<ReaRoof>()!;
                problem = Problem(r);
                return problem.Length == 0 ? r : null;
            }
            catch (Exception) { problem = "it has a value of the wrong type"; return null; }
        }

        private static string Problem(ReaRoof r)
        {
            if (!(r.Kind == "gable" || r.Kind == "hip" || r.Kind == "mansard" || r.Kind == "shed")) return $"the roof kind \"{r.Kind}\" is not known";
            if (!(r.Slope >= 1 && r.Slope <= 80)) return "the slope is not between 1 and 80 degrees";
            if (!Ok(r.TopOfWalls) || !Ok(r.EavesElevation)) return "a height is missing";
            if (r.Faces == null || r.Faces.Count == 0 || r.Faces.Count > MaxFaces) return "it has no faces, or too many";
            if (r.Faces.Any(f => f?.Points == null || !Points(f.Points, 3, 3))) return "a face is not valid";
            r.Skylights = (r.Skylights ?? new List<ReaSkylight>()).Where(s => s?.Points != null && Points(s.Points, 3, 3)).ToList();
            r.Footprint ??= new List<ReaRoofOutline>();
            foreach (var o in r.Footprint)
            {
                if (o?.Outer == null || !Points(o.Outer, 3, 2) || o.OuterSlopes == null || o.OuterSlopes.Count != o.Outer.Count) return "an outline is not valid";
                o.Holes ??= new List<List<double[]>>(); o.HoleSlopes ??= new List<List<bool>>();
                if (o.HoleSlopes.Count != o.Holes.Count || o.Holes.Where((h, i) => h == null || !Points(h, 3, 2) || o.HoleSlopes[i] == null || o.HoleSlopes[i].Count != h.Count).Any())
                    return "a courtyard outline is not valid";
            }
            return "";
        }

        private static bool Ok(double v) => !double.IsNaN(v) && !double.IsInfinity(v) && Math.Abs(v) <= ReaHandoffReader.MaxCoordinate;
        private static bool Points(List<double[]> pts, int least, int size) =>
            pts.Count >= least && pts.Count <= MaxPoints && pts.All(p => p != null && p.Length >= size && p.Take(size).All(Ok));

        /// <summary>
        /// A native Revit roof by footprint: hip, gable and one slope, when a slope rises from at least one edge. A cut hip
        /// (flat top) is shaped from its faces instead.
        /// </summary>
        public static bool UsesFootprint(ReaRoof r) =>
            (r.Kind == "hip" || r.Kind == "gable" || r.Kind == "shed") && r.Footprint.Count > 0 && r.Footprint.All(o => o.Edges().Any(e => e.slopes));

        /// <summary>What Revit's footprint roof takes as its slope: rise over run.</summary>
        public static double SlopeRatio(double degrees) => Math.Tan(degrees * Math.PI / 180);

        /// <summary>A built roof is accepted only if it reaches about the height REA Spacio shows (its own thickness sits above).</summary>
        public static bool HeightMatches(ReaRoof r, double builtTopMetres) => builtTopMetres >= r.Highest - 0.15 && builtTopMetres <= r.Highest + 0.8;

        /// <summary>Triangles of a convex face (REA Spacio sends roof faces convex or already cut into triangles).</summary>
        public static IEnumerable<double[][]> Triangles(IList<double[]> face)
        {
            for (int i = 1; i + 1 < face.Count; i++) yield return new[] { face[0], face[i], face[i + 1] };
        }

        public static string FacadeName(JToken? token)
        {
            try
            {
                var name = (token as JObject)?["name"];
                var s = name != null && name.Type == JTokenType.String ? ((string?)name ?? "").Trim() : "";
                return s.Length > 120 ? s.Substring(0, 120) : s;
            }
            catch (Exception) { return ""; }
        }
    }
}
