using System.Collections.Generic;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.ExtensibleStorage;

namespace REA.Revit
{
    /// <summary>Reads the REA levels and facade walls as Revit has them now and compares them with what REA asked for.</summary>
    public static class ReaChangeScanner
    {
        private const double M = 0.3048;

        public static List<ReaChange> Scan(Document doc, ReaHandoff h)
        {
            var schema = Schema.Lookup(ReaModelBuilder.SchemaGuid);
            if (schema == null) return new List<ReaChange>();
            var levels = new List<ReaObservedLevel>();
            var walls = new List<ReaObservedWall>();
            foreach (var e in new FilteredElementCollector(doc).WherePasses(new ExtensibleStorageFilter(ReaModelBuilder.SchemaGuid)).ToElements())
            {
                Entity ent;
                try { ent = e.GetEntity(schema); } catch { continue; }
                if (!ent.IsValid() || ent.Get<string>("Scheme") != h.SchemeKey) continue;
                var kind = ent.Get<string>("Kind");
                var sid = ent.Get<string>("SourceId");
                if (kind == "level" && e is Level lv)
                    levels.Add(new ReaObservedLevel { SourceId = sid, Elevation = lv.Elevation * M });
                else if (kind == "exterior wall" && e is Wall w && w.Location is LocationCurve lc)
                {
                    var a = lc.Curve.GetEndPoint(0); var b = lc.Curve.GetEndPoint(1);
                    walls.Add(new ReaObservedWall { SourceId = sid, Line = new Seg(a.X * M, a.Y * M, b.X * M, b.Y * M) });
                }
            }
            return ReaChanges.Diff(h, levels, walls);
        }
    }
}
