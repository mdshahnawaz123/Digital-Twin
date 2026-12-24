using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using Autodesk.Revit.DB;
using Autodesk.Revit.DB.Architecture;
using Autodesk.Revit.DB.ExtensibleStorage;
using Autodesk.Revit.DB.Structure;

namespace REA.Revit
{
    /// <summary>What to build from a REA scheme. Thicknesses in metres.</summary>
    public sealed class ReaBuildOptions
    {
        public bool Levels = true, Grids = true, Floors = true, RoofSlab = true, ExteriorWalls = true, CoreWalls = true;
        public bool HomeWalls = true, RoomWalls = true, Rooms = true, Windows = true, Doors = true, Fins = true;
        public bool Columns = false, Views = true;
        /// <summary>false (default) = update only what changed and keep edits made in Revit; true = delete the scheme's elements and build again.</summary>
        public bool Rebuild = false;
        public double ExteriorThickness = 0;           // 0 = use the thickness in the scheme
        public double PartyWallThickness = 0.20, PartitionThickness = 0.10, CoreWallThickness = 0.25, SlabThickness = 0.20;
        /// <summary>REA ids (or "prefix:" groups) to put back as REA has them even though they were changed in Revit ("Keep REA's version").</summary>
        public HashSet<string>? ForceRestore;

        public ReaBuildOptions Clone() => (ReaBuildOptions)MemberwiseClone();
    }

    public sealed class ReaBuildReport
    {
        public readonly SortedDictionary<string, int> Created = new SortedDictionary<string, int>();
        public readonly SortedDictionary<string, int> Updated = new SortedDictionary<string, int>();
        public readonly List<string> Notes = new List<string>();
        public int Removed, Unchanged, KeptRevitEdits, KeptRemoved, WarningsHidden, UnboundedRooms, OpeningsSkipped, AcceptedRevitEdits, Restored;
        public bool FirstBuild;

        public void Add(string what, int n = 1) { Created.TryGetValue(what, out var c); Created[what] = c + n; }
        public void Upd(string what) { Updated.TryGetValue(what, out var c); Updated[what] = c + 1; }
        public void Note(string s) { if (!Notes.Contains(s)) Notes.Add(s); }
        public int Changes => Created.Values.Sum() + Updated.Values.Sum() + Removed;

        public string Short() => Changes == 0
            ? "No changes."
            : string.Join(" · ", new[]
            {
                Created.Count > 0 ? $"{Created.Values.Sum()} added" : null,
                Updated.Count > 0 ? $"{Updated.Values.Sum()} updated" : null,
                Removed > 0 ? $"{Removed} removed" : null,
                KeptRevitEdits > 0 ? $"{KeptRevitEdits} kept (edited in Revit)" : null,
            }.Where(x => x != null));

        public override string ToString()
        {
            var lines = new List<string>();
            lines.Add(Created.Count == 0 ? "Added: nothing." : "Added: " + string.Join(", ", Created.Select(kv => $"{kv.Value} {kv.Key}")) + ".");
            if (Updated.Count > 0) lines.Add("Updated: " + string.Join(", ", Updated.Select(kv => $"{kv.Value} {kv.Key}")) + ".");
            if (Removed > 0) lines.Add($"Removed {Removed} elements that are no longer in the REA scheme.");
            if (Unchanged > 0) lines.Add($"{Unchanged} elements were already up to date.");
            if (KeptRevitEdits > 0) lines.Add($"{KeptRevitEdits} elements were changed in Revit, so REA left them as they are (REA Spacio can accept or undo these changes).");
            if (AcceptedRevitEdits > 0) lines.Add($"{AcceptedRevitEdits} changes made in Revit are now part of the REA design.");
            if (Restored > 0) lines.Add($"{Restored} elements changed in Revit were put back as REA has them.");
            if (KeptRemoved > 0) lines.Add($"{KeptRemoved} elements are no longer in REA but were changed in Revit, so they were kept.");
            if (UnboundedRooms > 0) lines.Add($"{UnboundedRooms} rooms are not fully enclosed; check them in the room schedule.");
            if (OpeningsSkipped > 0) lines.Add($"{OpeningsSkipped} windows/doors were skipped (no exterior wall within 1 m, or no family loaded).");
            if (WarningsHidden > 0) lines.Add($"{WarningsHidden} Revit warnings were accepted automatically (for example walls joining).");
            lines.AddRange(Notes);
            return string.Join(Environment.NewLine, lines);
        }
    }

    /// <summary>
    /// Builds and keeps up to date native Revit elements from a REA Spacio scheme: levels, grids, floors, roof slab,
    /// exterior / core / party / partition walls, room separation lines, rooms with home data, windows and doors hosted
    /// in the walls, shading fins, optional structural columns, plans and a 3D view.
    /// Each run is one undo step. Elements carry their REA id, the last REA values (hash) and a fingerprint of what the
    /// add-in wrote, so a later run updates only what changed and leaves anything edited in Revit alone.
    /// </summary>
    public sealed class ReaModelBuilder
    {
        private const double M = 0.3048;
        internal static readonly Guid SchemaGuid = new Guid("4d1c8e2b-97a3-4b6f-8e05-c3a9f1d27b64");   // REA for Revit element tags

        private readonly Document _doc;
        private readonly ReaHandoff _h;
        private readonly ReaBuildOptions _o;
        private readonly ReaBuildReport _r = new ReaBuildReport();
        private readonly Dictionary<string, Level> _levels = new Dictionary<string, Level>();
        private readonly Dictionary<ElementId, ViewPlan> _plans = new Dictionary<ElementId, ViewPlan>();
        private readonly Dictionary<string, Element> _existing = new Dictionary<string, Element>();
        private readonly HashSet<string> _seen = new HashSet<string>();
        private readonly HashSet<ElementId> _touched = new HashSet<ElementId>();
        private readonly List<(Element e, string id, string kind, string hash)> _pendingTags = new List<(Element, string, string, string)>();
        private Schema? _schema;

        public ReaModelBuilder(Document doc, ReaHandoff handoff, ReaBuildOptions options)
        {
            _doc = doc; _h = handoff; _o = options;
        }

        private static double F(double metres) => metres / M;
        private static XYZ P(double[] p, double zMetres = 0) => new XYZ(F(p[0]), F(p[1]), F(zMetres));

        public ReaBuildReport Build(string undoName = "REA import")
        {
            if (_doc.IsFamilyDocument) throw new InvalidOperationException("Open a project (not a family) to import a REA scheme.");
            using (var group = new TransactionGroup(_doc, undoName))
            {
                group.Start();
                _schema = GetSchema();
                LoadExisting();
                _r.FirstBuild = _existing.Count == 0;
                if (_o.Rebuild) Step("Remove earlier REA elements", RemoveAll);
                Step("REA levels", CreateLevels);
                if (_o.Views) Step("REA views", CreateViews);
                if (_o.Grids) Step("REA grids", CreateGrids);
                if (_o.Floors) Step("REA floors", CreateFloors);
                var hosts = new Dictionary<(string b, int lv, int w), Wall>();
                if (_o.RoofSlab) CreateShapedRoofs();           // its own transactions: a roof Revit refuses never stops the import
                if (_o.ExteriorWalls) Step("REA exterior walls", () => CreateExteriorWalls(hosts));
                if (_o.CoreWalls) Step("REA core walls", CreateCoreWalls);
                if (_o.HomeWalls || _o.RoomWalls || _o.Rooms) Step("REA interior walls", CreateInteriorWalls);
                if (_o.Rooms) Step("REA rooms", CreateRooms);
                if (_o.Windows || _o.Doors) Step("REA windows and doors", () => CreateOpenings(hosts));
                if (_o.Fins) Step("REA shading fins", CreateFins);
                if (_o.Columns) Step("REA columns", CreateColumns);
                Step("REA clean up", RemoveStale);
                Step("REA project information", ProjectInfo);
                group.Assimilate();
            }
            if (_r.FirstBuild || _o.Rebuild)
            {
                if (_h.Buildings.Any(b => b.WallThicknessAssumed) && _o.ExteriorThickness <= 0)
                    _r.Note("Exterior wall thickness was an assumption in REA Spacio; change the REA Exterior wall type to the real build-up.");
                if (Math.Abs(_h.Project.TrueNorthDeg) > 0.01)
                    _r.Note($"True north in REA Spacio is {_h.Project.TrueNorthDeg:0.##}°; set it under Manage > Location > Rotate True North.");
                _r.Note("This is a concept model to start design development: check structure, fire strategy, MEP and specifications before construction documents.");
            }
            return _r;
        }

        // ------------------------------------------------------------------ transactions
        private void Step(string name, Action work)
        {
            using (var t = new Transaction(_doc, name))
            {
                var opts = t.GetFailureHandlingOptions();
                opts.SetFailuresPreprocessor(new AcceptWarnings(_r));
                t.SetFailureHandlingOptions(opts);
                t.Start();
                work();
                FlushTags();
                t.Commit();
            }
        }

        private sealed class AcceptWarnings : IFailuresPreprocessor
        {
            private readonly ReaBuildReport _r;
            public AcceptWarnings(ReaBuildReport r) { _r = r; }
            public FailureProcessingResult PreprocessFailures(FailuresAccessor a)
            {
                foreach (var f in a.GetFailureMessages())
                    if (f.GetSeverity() == FailureSeverity.Warning) { a.DeleteWarning(f); _r.WarningsHidden++; }
                return FailureProcessingResult.Continue;
            }
        }

        // ------------------------------------------------------------------ tags, fingerprints and the sync rule
        private Schema GetSchema()
        {
            var s = Schema.Lookup(SchemaGuid);
            if (s != null) return s;
            var b = new SchemaBuilder(SchemaGuid);
            b.SetReadAccessLevel(AccessLevel.Public);
            b.SetWriteAccessLevel(AccessLevel.Public);
            b.SetSchemaName("REA_ForRevit_v1");
            b.SetDocumentation("Elements made by REA for Revit: REA scheme, REA id, last REA values (hash) and a fingerprint of what the add-in wrote.");
            foreach (var f in new[] { "Scheme", "SourceId", "Kind", "Hash", "Fp" }) b.AddSimpleField(f, typeof(string));
            return b.Finish();
        }

        private string Field(Element e, string name)
        {
            try { var ent = e.GetEntity(_schema!); return ent.IsValid() ? ent.Get<string>(name) ?? "" : ""; }
            catch { return ""; }
        }

        private void LoadExisting()
        {
            foreach (var e in new FilteredElementCollector(_doc).WherePasses(new ExtensibleStorageFilter(SchemaGuid)).ToElements())
                if (Field(e, "Scheme") == _h.SchemeKey)
                {
                    var id = Field(e, "SourceId");
                    if (!string.IsNullOrEmpty(id) && !_existing.ContainsKey(id)) _existing[id] = e;
                }
        }

        /// <summary>
        /// The one rule for every element: create it, leave it, update it in place, or replace it,
        /// and never overwrite an element someone changed in Revit.
        /// </summary>
        private T? Upsert<T>(string sourceId, string kind, string hash, Func<T?> create, Func<T, bool>? update = null, bool hostWasTouched = false,
                             Func<T, bool>? matches = null) where T : Element
        {
            _seen.Add(sourceId);
            if (_existing.TryGetValue(sourceId, out var e) && e.IsValidObject && e is T cur)
            {
                bool editedInRevit = !hostWasTouched && Fp(e) != Field(e, "Fp");
                bool forced = editedInRevit && ReaChanges.MatchesPrefix(_o.ForceRestore, sourceId);
                if (Field(e, "Hash") == hash && !forced) { _r.Unchanged++; return cur; }
                if (editedInRevit && !forced)
                {
                    // REA now asks for what Revit already shows (the change was accepted in REA Spacio): adopt it
                    if (matches != null && matches(cur)) { _pendingTags.Add((cur, sourceId, kind, hash)); _r.AcceptedRevitEdits++; return cur; }
                    _r.KeptRevitEdits++; return cur;
                }
                if (update != null && update(cur))
                {
                    _touched.Add(cur.Id);
                    _pendingTags.Add((cur, sourceId, kind, hash));
                    if (forced) _r.Restored++; else _r.Upd(kind + (kind.EndsWith("s") ? "" : "s"));
                    return cur;
                }
                _doc.Delete(e.Id);
                _r.Removed++;
            }
            var n = create();
            if (n != null)
            {
                _touched.Add(n.Id);
                _pendingTags.Add((n, sourceId, kind, hash));
            }
            return n;
        }

        /// <summary>Writes tags after Revit has regenerated, so the fingerprint is what the model really shows.</summary>
        private void FlushTags()
        {
            if (_pendingTags.Count == 0) return;
            _doc.Regenerate();
            foreach (var (e, id, kind, hash) in _pendingTags)
            {
                if (!e.IsValidObject) continue;
                try
                {
                    var ent = new Entity(_schema!);
                    ent.Set("Scheme", _h.SchemeKey);
                    ent.Set("SourceId", id);
                    ent.Set("Kind", kind);
                    ent.Set("Hash", hash);
                    ent.Set("Fp", Fp(e));
                    e.SetEntity(ent);
                    _existing[id] = e;
                }
                catch (Exception) { /* a few element kinds refuse entities; the element still exists */ }
            }
            _pendingTags.Clear();
        }

        private static string R(double ft) => Math.Round(ft * M, 3).ToString("0.###", CultureInfo.InvariantCulture);

        /// <summary>What an element looks like in Revit now, ignoring heights that move with levels.</summary>
        private string Fp(Element e)
        {
            switch (e)
            {
                case Wall w when w.Location is LocationCurve lc:
                    var a = lc.Curve.GetEndPoint(0); var b = lc.Curve.GetEndPoint(1);
                    return $"W|{R(a.X)},{R(a.Y)},{R(b.X)},{R(b.Y)}|{w.WallType?.Name}|{w.LevelId}|{w.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)?.AsElementId()}|{w.Flipped}";
                case Room rm:
                    return $"R|{rm.Number}|{rm.get_Parameter(BuiltInParameter.ROOM_NAME)?.AsString()}|{rm.get_Parameter(BuiltInParameter.ROOM_DEPARTMENT)?.AsString()}";
                case FamilyInstance fi when fi.Location is LocationPoint lp:
                    return $"I|{R(lp.Point.X)},{R(lp.Point.Y)}|{fi.Symbol?.Name}|{fi.Host?.Id}|{R(fi.get_Parameter(BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM)?.AsDouble() ?? 0)}";
                case Grid g:
                    var c0 = g.Curve.GetEndPoint(0); var c1 = g.Curve.GetEndPoint(1);
                    return $"G|{R(c0.X)},{R(c0.Y)},{R(c1.X)},{R(c1.Y)}|{g.Name}";
                case Level lv:
                    return $"L|{R(lv.Elevation)}|{lv.Name}";
                case FootPrintRoof roof:
                    var rb = roof.get_BoundingBox(null);                  // heights count: a slope changed in Revit is an edit
                    return rb == null ? $"F|{roof.GetTypeId()}" : $"F|{R(rb.Min.X)},{R(rb.Min.Y)},{R(rb.Max.X)},{R(rb.Max.Y)}|{R(rb.Max.Z - rb.Min.Z)}|{roof.GetTypeId()}";
                default:
                    var bb = e.get_BoundingBox(null);
                    return bb == null ? $"E|{e.GetTypeId()}" : $"E|{R(bb.Min.X)},{R(bb.Min.Y)},{R(bb.Max.X)},{R(bb.Max.Y)}|{e.GetTypeId()}|{e.LevelId}";
            }
        }

        private void RemoveAll()
        {
            var ids = _existing.Values.Where(e => e.IsValidObject && !(e is Level) && !(e is View)).Select(e => e.Id).ToList();
            if (ids.Count > 0) _doc.Delete(ids);
            _r.Removed += ids.Count;
            _existing.Clear();
        }

        /// <summary>Removes REA elements that are no longer in the scheme, unless they were changed in Revit.</summary>
        private void RemoveStale()
        {
            var stale = _existing.Where(kv => !_seen.Contains(kv.Key) && kv.Value.IsValidObject && !(kv.Value is Level) && !(kv.Value is View)).ToList();
            var del = new List<ElementId>();
            foreach (var kv in stale)
            {
                if (Fp(kv.Value) != Field(kv.Value, "Fp")) { _r.KeptRemoved++; continue; }
                del.Add(kv.Value.Id);
            }
            if (del.Count > 0)
            {
                foreach (var id in del) { try { if (_doc.GetElement(id) != null) { _doc.Delete(id); _r.Removed++; } } catch { } }
            }
        }

        // ------------------------------------------------------------------ levels, views, grids
        private void CreateLevels()
        {
            var existing = new FilteredElementCollector(_doc).OfClass(typeof(Level)).Cast<Level>().ToList();
            double tol = F(0.001);
            Level? Find(double elev) => existing.FirstOrDefault(l => Math.Abs(l.Elevation - F(elev)) < tol);

            void Resolve(string id, string name, double elevation)
            {
                _seen.Add(id);
                Level? lv = null;
                if (_existing.TryGetValue(id, out var mine) && mine is Level reaLevel && reaLevel.IsValidObject)
                {
                    // the level REA made earlier for this datum
                    bool edited = Fp(reaLevel) != Field(reaLevel, "Fp");
                    bool forced = edited && ReaChanges.MatchesPrefix(_o.ForceRestore, id);
                    bool atTarget = Math.Abs(reaLevel.Elevation - F(elevation)) < tol;
                    if (!edited || forced)
                    {
                        if (!atTarget || forced)
                        {
                            reaLevel.Elevation = F(elevation);          // everything on it moves with it
                            TryName(reaLevel, $"REA {name} +{elevation:0.00}");
                            _pendingTags.Add((reaLevel, id, "level", ReaSync.Hash(elevation)));
                            if (forced) _r.Restored++; else _r.Upd("levels");
                        }
                    }
                    else if (atTarget)
                    {
                        // moved in Revit and REA now asks for the same height (accepted in REA Spacio)
                        TryName(reaLevel, $"REA {name} +{elevation:0.00}");
                        _pendingTags.Add((reaLevel, id, "level", ReaSync.Hash(elevation)));
                        _r.AcceptedRevitEdits++;
                    }
                    else _r.KeptRevitEdits++;                          // moved in Revit: keep it and its contents where the user put them
                    lv = reaLevel;
                }
                lv ??= Find(elevation);
                if (lv == null && _o.Levels)
                {
                    lv = Level.Create(_doc, F(elevation));
                    TryName(lv, $"REA {name} +{elevation:0.00}");
                    existing.Add(lv);
                    _pendingTags.Add((lv, id, "level", ReaSync.Hash(elevation)));
                    _r.Add("levels");
                }
                if (lv != null) { _levels[id] = lv; _levelByAsked[Math.Round(elevation, 3)] = lv; }
            }

            foreach (var rl in _h.Levels.OrderBy(l => l.Elevation)) Resolve(rl.Id, rl.Name, rl.Elevation);
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                    if (!_levels.ContainsKey(bl.LevelId))
                    {
                        Resolve(bl.LevelId, bl.LevelName, bl.Elevation);
                        if (!_levels.ContainsKey(bl.LevelId)) _r.Note($"No level at +{bl.Elevation:0.00} m and Levels is unticked; {b.Tag} {bl.LevelName} was skipped.");
                    }
        }

        /// <summary>The Revit level for a height REA asked for (also when that level was moved in Revit and kept there).</summary>
        private Level? LevelAt(double elevationMetres) =>
            _levelByAsked.TryGetValue(Math.Round(elevationMetres, 3), out var asked) && asked.IsValidObject ? asked
            : _levels.Values.Distinct().FirstOrDefault(l => Math.Abs(l.Elevation - F(elevationMetres)) < F(0.001));

        private readonly Dictionary<double, Level> _levelByAsked = new Dictionary<double, Level>();

        private void CreateViews()
        {
            var plans = new FilteredElementCollector(_doc).OfClass(typeof(ViewPlan)).Cast<ViewPlan>().Where(v => !v.IsTemplate).ToList();
            var vft = new FilteredElementCollector(_doc).OfClass(typeof(ViewFamilyType)).Cast<ViewFamilyType>().FirstOrDefault(t => t.ViewFamily == ViewFamily.FloorPlan);
            foreach (var lv in _levels.Values.Distinct().OrderBy(l => l.Elevation))
            {
                var name = $"REA - {lv.Name}";
                var plan = plans.FirstOrDefault(v => v.GenLevel?.Id == lv.Id && v.Name.StartsWith("REA - "))
                        ?? plans.FirstOrDefault(v => v.GenLevel?.Id == lv.Id && v.ViewType == ViewType.FloorPlan);
                if (plan == null && vft != null)
                {
                    plan = ViewPlan.Create(_doc, vft.Id, lv.Id);
                    TryName(plan, name);
                    plan.Scale = 100;
                    plans.Add(plan);
                    _r.Add("floor plans");
                }
                if (plan != null) _plans[lv.Id] = plan;
            }
            var v3 = new FilteredElementCollector(_doc).OfClass(typeof(ViewFamilyType)).Cast<ViewFamilyType>().FirstOrDefault(t => t.ViewFamily == ViewFamily.ThreeDimensional);
            var name3 = $"REA 3D - {_h.Project.Name}";
            if (v3 != null && !new FilteredElementCollector(_doc).OfClass(typeof(View3D)).Cast<View3D>().Any(v => v.Name == name3))
            {
                var view = View3D.CreateIsometric(_doc, v3.Id);
                TryName(view, name3);
                _r.Add("3D view");
            }
        }

        private void CreateGrids()
        {
            var names = new HashSet<string>(new FilteredElementCollector(_doc).OfClass(typeof(Grid)).Select(g => g.Name));
            foreach (var b in _h.Buildings)
            {
                if (b.Grids == null) continue;
                foreach (var g in b.Grids.XLines.Concat(b.Grids.YLines))
                {
                    var a = P(g.Start); var c = P(g.End);
                    if (a.DistanceTo(c) < F(0.5)) continue;
                    var id = $"{b.Id}:grid:{g.Name}";
                    Upsert<Grid>(id, "grid", ReaSync.Hash(g.Start, g.End, g.Name), () =>
                    {
                        // read the names now: an old copy of this grid may just have been deleted
                        names = new HashSet<string>(new FilteredElementCollector(_doc).OfClass(typeof(Grid)).Select(x => x.Name));
                        var dir = (c - a).Normalize();
                        var grid = Grid.Create(_doc, Line.CreateBound(a - dir * F(2), c + dir * F(2)));   // 2 m past the building for the heads
                        var name = g.Name;
                        for (int i = 2; names.Contains(name); i++) name = $"{g.Name} ({i})";
                        TryName(grid, name); names.Add(name);
                        _r.Add("grid lines");
                        return grid;
                    });
                }
            }
        }

        // ------------------------------------------------------------------ types
        private readonly Dictionary<string, ElementId> _types = new Dictionary<string, ElementId>();

        private ElementId WallTypeFor(string label, double thicknessM, MaterialFunctionAssignment fn)
        {
            var name = $"REA {label} {Math.Round(thicknessM * 1000):0}";
            if (_types.TryGetValue(name, out var id)) return id;
            var all = new FilteredElementCollector(_doc).OfClass(typeof(WallType)).Cast<WallType>().ToList();
            var wt = all.FirstOrDefault(t => t.Name == name);
            if (wt == null)
            {
                var basic = all.FirstOrDefault(t => t.Kind == WallKind.Basic) ?? throw new InvalidOperationException("The project has no basic wall type to copy.");
                wt = (WallType)basic.Duplicate(name);
                SetSingleLayer(wt, fn, F(thicknessM), MaterialFor(label), name);
                _r.Add("wall types");
            }
            return _types[name] = wt.Id;
        }

        private ElementId FloorTypeFor(double thicknessM)
        {
            var name = $"REA Slab {Math.Round(thicknessM * 1000):0}";
            if (_types.TryGetValue(name, out var id)) return id;
            var all = new FilteredElementCollector(_doc).OfClass(typeof(FloorType)).Cast<FloorType>().Where(t => !t.IsFoundationSlab).ToList();
            var ft = all.FirstOrDefault(t => t.Name == name);
            if (ft == null)
            {
                var src = all.FirstOrDefault() ?? throw new InvalidOperationException("The project has no floor type to copy.");
                ft = (FloorType)src.Duplicate(name);
                SetSingleLayer(ft, MaterialFunctionAssignment.Structure, F(thicknessM), MaterialFor("Concrete"), name);
                _r.Add("floor types");
            }
            return _types[name] = ft.Id;
        }

        /// <summary>
        /// Gives a copied wall or floor type one layer of the REA thickness. Starts from the type's own structure, so the
        /// settings Revit checks for that kind of type (end caps, wrapping) stay valid; a new structure is the fallback.
        /// If Revit refuses both, the type keeps the copied structure and the report says so.
        /// </summary>
        private void SetSingleLayer(HostObjAttributes type, MaterialFunctionAssignment fn, double widthFt, ElementId material, string name)
        {
            var old = type.GetCompoundStructure();
            if (old != null)
            {
                try
                {
                    var cs = type.GetCompoundStructure();
                    cs.SetLayers(new List<CompoundStructureLayer> { new CompoundStructureLayer(widthFt, fn, material) });
                    try { cs.SetNumberOfShellLayers(ShellLayerType.Exterior, 0); cs.SetNumberOfShellLayers(ShellLayerType.Interior, 0); } catch { }
                    if (fn == MaterialFunctionAssignment.Structure) { try { cs.StructuralMaterialIndex = 0; } catch { } }
                    type.SetCompoundStructure(cs);
                    return;
                }
                catch (Exception) { /* try a new structure below */ }
            }
            try
            {
                var fresh = CompoundStructure.CreateSingleLayerCompoundStructure(fn, widthFt, material);
                if (old != null) { try { fresh.EndCap = old.EndCap; } catch { } try { fresh.OpeningWrapping = old.OpeningWrapping; } catch { } }
                type.SetCompoundStructure(fresh);
            }
            catch (Exception)
            {
                _r.Note($"Revit did not accept a one-layer structure for \"{name}\", so it keeps the structure of the type it was copied from.");
            }
        }

        private ElementId MaterialFor(string hint)
        {
            var mats = new FilteredElementCollector(_doc).OfClass(typeof(Material)).Cast<Material>().ToList();
            string[] wanted = hint.StartsWith("Partition") ? new[] { "Gypsum", "Plasterboard", "Partition" }
                            : hint.StartsWith("Exterior") || hint.StartsWith("Party") ? new[] { "Masonry", "Concrete Masonry", "Block", "Concrete" }
                            : new[] { "Concrete" };
            foreach (var w in wanted)
            {
                var m = mats.FirstOrDefault(x => x.Name.IndexOf(w, StringComparison.OrdinalIgnoreCase) >= 0);
                if (m != null) return m.Id;
            }
            return ElementId.InvalidElementId;
        }

        // ------------------------------------------------------------------ floors and walls
        private static CurveLoop? LoopOf(IList<double[]> raw, double z)
        {
            var pts = ReaGeometry.Clean(raw);
            if (pts.Count < 3) return null;
            var loop = new CurveLoop();
            for (int i = 0; i < pts.Count; i++)
            {
                var a = P(pts[i], z); var b = P(pts[(i + 1) % pts.Count], z);
                if (a.DistanceTo(b) < F(0.005)) continue;
                loop.Append(Line.CreateBound(a, b));
            }
            return loop.IsOpen() ? null : loop;
        }

        private void CreateFloors()
        {
            var type = FloorTypeFor(_o.SlabThickness);
            foreach (var b in _h.Buildings)
            {
                foreach (var bl in b.Levels)
                    foreach (var (fo, i) in bl.FloorOutlines.Select((x, i) => (x, i)))
                        MakeFloor(fo, bl.Elevation, type, $"{b.Id}:{bl.LevelId}:floor{i}", "floor", "floors");
                if (_o.RoofSlab && b.Levels.Count > 0 && b.Roof == null)        // a shaped roof takes the place of the flat slab
                {
                    var top = b.Levels.OrderBy(l => l.Elevation).Last();
                    foreach (var (fo, i) in top.FloorOutlines.Select((x, i) => (x, i)))
                        MakeFloor(fo, b.Top, type, $"{b.Id}:roof{i}", "roof slab", "roof slabs");
                }
            }
        }

        private void MakeFloor(ReaLoop fo, double elevation, ElementId type, string sourceId, string kind, string countAs)
        {
            var level = LevelAt(elevation);
            if (level == null) { _r.Note($"No level at +{elevation:0.00} m for a {kind}; it was skipped."); return; }
            // floors are replaced when their outline changes (editing a floor sketch is not reliable through the API)
            Upsert<Floor>(sourceId, kind, ReaSync.Hash(fo, elevation, _o.SlabThickness), () =>
            {
                var loops = new List<CurveLoop>();
                var outer = LoopOf(fo.Outer, 0);
                if (outer == null) return null;
                loops.Add(outer);
                foreach (var hole in fo.Holes ?? new List<List<double[]>>()) { var hl = LoopOf(hole, 0); if (hl != null) loops.Add(hl); }
                try
                {
                    var f = Floor.Create(_doc, loops, type, level.Id);
                    _r.Add(countAs);
                    return f;
                }
                catch (Exception ex) { _r.Note($"A {kind} at +{elevation:0.00} m could not be created: {ex.Message}"); return null; }
            });
        }

        private Wall? MakeWall(Seg s, double baseElevation, double height, ElementId type, string sourceId, string kind, string countAs,
                               double topOffsetM = 0, Action<Wall>? after = null)
        {
            var level = LevelAt(baseElevation);
            if (level == null || s.Length < ReaGeometry.MinPiece) return null;
            var above = LevelAt(baseElevation + height);
            var line = Line.CreateBound(new XYZ(F(s.X1), F(s.Y1), level.Elevation), new XYZ(F(s.X2), F(s.Y2), level.Elevation));
            void Constrain(Wall w)
            {
                w.get_Parameter(BuiltInParameter.WALL_KEY_REF_PARAM)?.Set(0);           // location line: wall centreline
                if (above != null)
                {
                    w.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)?.Set(above.Id);    // top constraint: the level above
                    w.get_Parameter(BuiltInParameter.WALL_TOP_OFFSET)?.Set(F(topOffsetM));
                }
                else
                {
                    w.get_Parameter(BuiltInParameter.WALL_HEIGHT_TYPE)?.Set(ElementId.InvalidElementId);
                    w.get_Parameter(BuiltInParameter.WALL_USER_HEIGHT_PARAM)?.Set(F(height));
                }
            }
            return Upsert<Wall>(sourceId, kind, ReaSync.Hash(s, baseElevation, height, _doc.GetElement(type)?.Name, topOffsetM),
                create: () =>
                {
                    var w = Wall.Create(_doc, line, type, level.Id, F(height), 0, false, false);
                    Constrain(w);
                    after?.Invoke(w);
                    _r.Add(countAs);
                    return w;
                },
                update: w =>
                {
                    // moved in place, so windows and doors hosted in it are kept
                    if (!(w.Location is LocationCurve lc)) return false;
                    lc.Curve = line;
                    if (w.LevelId != level.Id) w.get_Parameter(BuiltInParameter.WALL_BASE_CONSTRAINT)?.Set(level.Id);
                    if (w.WallType.Id != type) w.WallType = (WallType)_doc.GetElement(type);
                    Constrain(w);
                    after?.Invoke(w);
                    return true;
                },
                matches: w => w.Location is LocationCurve cur && ReaChanges.SameLine(s, SegOf(cur.Curve)));
        }

        private static Seg SegOf(Curve c)
        {
            var a = c.GetEndPoint(0); var b = c.GetEndPoint(1);
            return new Seg(a.X * M, a.Y * M, b.X * M, b.Y * M);
        }

        private void CreateExteriorWalls(Dictionary<(string b, int lv, int w), Wall> hosts)
        {
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                    for (int i = 0; i < bl.ExteriorWalls.Count; i++)
                    {
                        var rw = bl.ExteriorWalls[i];
                        double t = _o.ExteriorThickness > 0 ? _o.ExteriorThickness : (rw.Thickness > 0 ? rw.Thickness : (_h.Assumptions?.DefaultExteriorWallThickness ?? 0.3));
                        var type = WallTypeFor("Exterior", t, MaterialFunctionAssignment.Structure);
                        var seg = new Seg(rw.Start[0], rw.Start[1], rw.End[0], rw.End[1]);
                        var w = MakeWall(seg, bl.Elevation, rw.Height > 0 ? rw.Height : bl.StoreyHeight, type, $"{b.Id}:{bl.LevelId}:ext:{rw.Id}", "exterior wall", "exterior walls",
                                         after: wall =>
                                         {
                                             _doc.Regenerate();
                                             FaceOutwards(wall, bl);
                                             wall.get_Parameter(BuiltInParameter.FUNCTION_PARAM)?.Set(1);   // Exterior
                                         });
                        if (w != null) { hosts[(b.Id, bl.Index, i)] = w; NameFacade(w, b.FacadeSystem); }
                    }
        }

        /// <summary>The facade system chosen in REA Spacio, noted in the wall's comments (a comment typed in Revit is left alone).</summary>
        private static void NameFacade(Wall w, string system)
        {
            var p = w.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS);
            if (p == null || p.IsReadOnly) return;
            var now = p.AsString() ?? "";
            if (now.Length > 0 && !now.StartsWith("REA facade: ")) return;
            var want = system.Length > 0 ? "REA facade: " + system : "";
            if (now != want) p.Set(want);
        }

        /// <summary>Revit's exterior face is on the Orientation side; flip the wall if that side points into the building.</summary>
        private static void FaceOutwards(Wall w, ReaBuildingLevel bl)
        {
            if (!(w.Location is LocationCurve lc)) return;
            var mid = lc.Curve.Evaluate(0.5, true);
            var o = w.Orientation;
            double x = (mid.X + o.X * F(0.6)) * M, y = (mid.Y + o.Y * F(0.6)) * M;
            if (bl.FloorOutlines.Any(f => ReaGeometry.InsideLoop(f, x, y))) w.Flip();
        }

        private void CreateCoreWalls()
        {
            var type = WallTypeFor("Core wall", _o.CoreWallThickness, MaterialFunctionAssignment.Structure);
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                    foreach (var core in bl.Cores)
                        foreach (var e in ReaGeometry.Edges(ReaGeometry.Clean(core.Outer)))
                            MakeWall(e, bl.Elevation, bl.StoreyHeight, type, $"{b.Id}:{bl.LevelId}:core:{ReaSync.SegKey(e)}", "core wall", "core walls");
        }

        private void CreateInteriorWalls()
        {
            var party = WallTypeFor("Party wall", _o.PartyWallThickness, MaterialFunctionAssignment.Structure);
            var part = WallTypeFor("Partition", _o.PartitionThickness, MaterialFunctionAssignment.Structure);
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                {
                    var level = LevelAt(bl.Elevation);
                    if (level == null) continue;
                    foreach (var p in ReaGeometry.InteriorPlan(bl))
                    {
                        // ids come from the geometry, so walls that did not move keep their id (and stay untouched)
                        var key = ReaSync.SegKey(p.Seg);
                        if (p.Kind == PieceKind.UnitWall && _o.HomeWalls)
                            MakeWall(p.Seg, bl.Elevation, bl.StoreyHeight, party, $"{b.Id}:{bl.LevelId}:hw:{key}", "home wall", "party and corridor walls", -_o.SlabThickness);
                        else if (p.Kind == PieceKind.RoomWall && _o.RoomWalls)
                            MakeWall(p.Seg, bl.Elevation, bl.StoreyHeight, part, $"{b.Id}:{bl.LevelId}:rw:{key}", "partition", "partitions", -_o.SlabThickness);
                        else if (p.Kind == PieceKind.RoomSeparation && _o.Rooms)
                        {
                            if (!_plans.TryGetValue(level.Id, out var plan)) { _r.Note("Open-plan room separation lines need the REA floor plans; tick Views to create them."); continue; }
                            var seg = p.Seg;
                            Upsert<ModelCurve>($"{b.Id}:{bl.LevelId}:sep:{key}", "room separation", ReaSync.Hash(seg, bl.Elevation), () =>
                            {
                                var arr = new CurveArray();
                                arr.Append(Line.CreateBound(new XYZ(F(seg.X1), F(seg.Y1), level.Elevation), new XYZ(F(seg.X2), F(seg.Y2), level.Elevation)));
                                var sp = SketchPlane.Create(_doc, Plane.CreateByNormalAndOrigin(XYZ.BasisZ, new XYZ(0, 0, level.Elevation)));
                                var lines = _doc.Create.NewRoomBoundaryLines(sp, arr, plan);
                                _r.Add("room separation lines");
                                return lines.Size > 0 ? lines.get_Item(0) : null;
                            });
                        }
                    }
                }
        }

        // ------------------------------------------------------------------ rooms
        private readonly List<Room> _placedRooms = new List<Room>();

        private void CreateRooms()
        {
            _doc.Regenerate();
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                {
                    var level = LevelAt(bl.Elevation);
                    if (level == null) continue;
                    foreach (var u in bl.Units)
                    {
                        var dept = string.IsNullOrEmpty(u.TypeLabel) ? u.UnitId : $"{u.UnitId} {u.TypeLabel}";
                        if (u.Rooms.Count == 0 && u.Outline.Count > 0)
                            PlaceRoom(level, u.Outline[0], u.UnitId, u.TypeLabel ?? "Home", dept, u.Nia, $"{b.Id}:room:{u.UnitId}");
                        foreach (var r in u.Rooms)
                            if (r.Outline.Count > 0)
                                PlaceRoom(level, r.Outline[0], $"{u.UnitId}-{r.Id}", r.Name, dept, r.Area, $"{b.Id}:room:{u.UnitId}:{r.Id}");
                    }
                    foreach (var (c, i) in bl.Corridors.Select((c, i) => (c, i)))
                        PlaceRoom(level, c, $"{b.Tag}-L{bl.Index:00}-C{i + 1}", "Corridor", "Circulation", c.Area, $"{b.Id}:room:{bl.LevelId}:corr{i}");
                }
            _doc.Regenerate();
            _r.UnboundedRooms = _placedRooms.Count(r => r.IsValidObject && r.Area <= 1e-6);
        }

        private void PlaceRoom(Level level, ReaLoop outline, string number, string name, string department, double? sourceArea, string sourceId)
        {
            var pt = ReaGeometry.InteriorPoint(outline);
            var where = new XYZ(F(pt[0]), F(pt[1]), level.Elevation);
            void Write(Room room)
            {
                room.get_Parameter(BuiltInParameter.ROOM_NUMBER)?.Set(number);
                room.get_Parameter(BuiltInParameter.ROOM_NAME)?.Set(name);
                room.get_Parameter(BuiltInParameter.ROOM_DEPARTMENT)?.Set(department);
                if (sourceArea.HasValue) room.get_Parameter(BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)?.Set($"REA area {sourceArea.Value:0.0} m²");
            }
            var rm = Upsert<Room>(sourceId, "room", ReaSync.Hash(number, name, department, sourceArea, pt, level.Name),
                create: () =>
                {
                    Room room;
                    try { room = _doc.Create.NewRoom(level, new UV(where.X, where.Y)); }
                    catch (Exception ex) { _r.Note($"Room {number} could not be placed: {ex.Message}"); return null; }
                    Write(room);
                    _r.Add("rooms");
                    return room;
                },
                update: room =>
                {
                    if (room.LevelId != level.Id || !(room.Location is LocationPoint lp)) return false;
                    lp.Point = where;
                    Write(room);
                    return true;
                });
            if (rm != null) _placedRooms.Add(rm);
        }

        // ------------------------------------------------------------------ windows, doors, fins, columns
        private FamilySymbol? FirstSymbol(BuiltInCategory cat, params string[] prefer)
        {
            var syms = new FilteredElementCollector(_doc).OfClass(typeof(FamilySymbol)).OfCategory(cat).Cast<FamilySymbol>().ToList();
            foreach (var p in prefer)
            {
                var s = syms.FirstOrDefault(x => (x.FamilyName + " " + x.Name).IndexOf(p, StringComparison.OrdinalIgnoreCase) >= 0);
                if (s != null) return s;
            }
            return syms.FirstOrDefault();
        }

        private FamilySymbol SizedType(FamilySymbol baseType, double widthM, double heightM, bool door)
        {
            var name = $"REA {Math.Round(widthM * 1000):0} x {Math.Round(heightM * 1000):0}";
            var existing = new FilteredElementCollector(_doc).OfClass(typeof(FamilySymbol)).Cast<FamilySymbol>()
                .FirstOrDefault(s => s.Family.Id == baseType.Family.Id && s.Name == name);
            if (existing != null) return existing;
            var t = (FamilySymbol)baseType.Duplicate(name);
            bool w = SetLength(t, F(widthM), door ? BuiltInParameter.DOOR_WIDTH : BuiltInParameter.WINDOW_WIDTH, BuiltInParameter.FAMILY_WIDTH_PARAM, "Width", "Rough Width");
            bool h = SetLength(t, F(heightM), door ? BuiltInParameter.DOOR_HEIGHT : BuiltInParameter.WINDOW_HEIGHT, BuiltInParameter.FAMILY_HEIGHT_PARAM, "Height", "Rough Height");
            if (!w || !h) _r.Note($"The {(door ? "door" : "window")} family \"{baseType.FamilyName}\" has fixed sizes; REA sizes were kept in the type name only.");
            return t;
        }

        private static bool SetLength(Element e, double ft, BuiltInParameter bip1, BuiltInParameter bip2, params string[] names)
        {
            foreach (var p in new[] { e.get_Parameter(bip1), e.get_Parameter(bip2) }.Concat(names.Select(e.LookupParameter)))
                if (p != null && !p.IsReadOnly && p.StorageType == StorageType.Double) { p.Set(ft); return true; }
            return false;
        }

        private void CreateOpenings(Dictionary<(string b, int lv, int w), Wall> hosts)
        {
            var winBase = _o.Windows ? FirstSymbol(BuiltInCategory.OST_Windows, "Fixed", "Window") : null;
            var doorBase = _o.Doors ? FirstSymbol(BuiltInCategory.OST_Doors, "Single", "Door") : null;
            if (_o.Windows && winBase == null) _r.Note("No window family is loaded in this project; load one and update again to get windows.");
            if (_o.Doors && doorBase == null) _r.Note("No door family is loaded in this project; load one and update again to get doors.");
            var sized = new Dictionary<string, FamilySymbol>();
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                    foreach (var o in bl.Openings)
                    {
                        bool door = o.Kind == "door";
                        if (o.Kind != "window" && !door) continue;
                        if ((door && !_o.Doors) || (!door && !_o.Windows)) continue;
                        var baseType = door ? doorBase : winBase;
                        if (baseType == null) { _r.OpeningsSkipped++; continue; }
                        var (wi, dist) = ReaGeometry.NearestWall(bl.ExteriorWalls, o.Center[0], o.Center[1]);
                        if (wi < 0 || dist > 1.0 || !hosts.TryGetValue((b.Id, bl.Index, wi), out var host)) { _r.OpeningsSkipped++; continue; }
                        var key = $"{baseType.Id}|{Math.Round(o.Width, 3)}|{Math.Round(o.Height, 3)}";
                        if (!sized.TryGetValue(key, out var sym)) sized[key] = sym = SizedType(baseType, o.Width, o.Height, door);
                        if (!sym.IsActive) { sym.Activate(); _doc.Regenerate(); }
                        var level = LevelAt(bl.Elevation)!;
                        var lc = (LocationCurve)host.Location;
                        var onWall = lc.Curve.Project(new XYZ(F(o.Center[0]), F(o.Center[1]), level.Elevation))?.XYZPoint ?? new XYZ(F(o.Center[0]), F(o.Center[1]), level.Elevation);
                        var at = new XYZ(onWall.X, onWall.Y, level.Elevation);
                        double sill = F(door ? 0 : (o.Sill ?? Math.Max(0, o.Center[2] - bl.Elevation - o.Height / 2)));
                        Upsert<FamilyInstance>($"{b.Id}:{o.Kind}:{o.Id}", o.Kind, ReaSync.Hash(o.Center, o.Width, o.Height, o.Sill, sym.Name, host.UniqueId),
                            create: () =>
                            {
                                try
                                {
                                    var fi = _doc.Create.NewFamilyInstance(at, sym, host, level, StructuralType.NonStructural);
                                    fi.get_Parameter(BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM)?.Set(sill);
                                    _r.Add(door ? "doors" : "windows");
                                    return fi;
                                }
                                catch (Exception) { _r.OpeningsSkipped++; return null; }
                            },
                            update: fi =>
                            {
                                if (fi.Host?.Id != host.Id || !(fi.Location is LocationPoint lp)) return false;
                                if (fi.Symbol.Id != sym.Id) fi.Symbol = sym;
                                lp.Point = at;
                                fi.get_Parameter(BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM)?.Set(sill);
                                return true;
                            },
                            hostWasTouched: _touched.Contains(host.Id));
                    }
        }

        private void CreateFins()
        {
            var cat = new ElementId(BuiltInCategory.OST_GenericModel);
            foreach (var b in _h.Buildings)
                foreach (var bl in b.Levels)
                    foreach (var o in bl.Openings.Where(x => x.Kind == "shading_fin"))
                    {
                        double w = o.Width, d = o.Depth ?? 0.3, ht = o.Height;
                        if (w <= 0.01 || d <= 0.01 || ht <= 0.005) continue;
                        Solid? Shape()
                        {
                            double ux = Math.Cos(o.Angle), uy = Math.Sin(o.Angle), vx = -uy, vy = ux;
                            double cx = o.Center[0], cy = o.Center[1], z0 = o.Center[2] - ht / 2;
                            XYZ Q(double a, double c) => new XYZ(F(cx + ux * a + vx * c), F(cy + uy * a + vy * c), F(z0));
                            var loop = new CurveLoop();
                            var pts = new[] { Q(-w / 2, -d / 2), Q(w / 2, -d / 2), Q(w / 2, d / 2), Q(-w / 2, d / 2) };
                            for (int i = 0; i < 4; i++) loop.Append(Line.CreateBound(pts[i], pts[(i + 1) % 4]));
                            try { return GeometryCreationUtilities.CreateExtrusionGeometry(new List<CurveLoop> { loop }, XYZ.BasisZ, F(ht)); }
                            catch (Exception ex) { _r.Note("A shading fin could not be shaped: " + ex.Message); return null; }
                        }
                        Upsert<DirectShape>($"{b.Id}:fin:{o.Id}", "shading fin", ReaSync.Hash(o.Center, w, d, ht, o.Angle, o.FinType),
                            create: () =>
                            {
                                var solid = Shape(); if (solid == null) return null;
                                var ds = DirectShape.CreateElement(_doc, cat);
                                ds.ApplicationId = "REA for Revit";
                                ds.ApplicationDataId = o.Id;
                                ds.SetShape(new List<GeometryObject> { solid });
                                ds.Name = $"REA shading fin ({o.FinType ?? "fin"}, {o.Orientation})";
                                _r.Add("shading fins");
                                return ds;
                            },
                            update: ds =>
                            {
                                var solid = Shape(); if (solid == null) return false;
                                ds.SetShape(new List<GeometryObject> { solid });
                                return true;
                            });
                    }
        }

        // ------------------------------------------------------------------ shaped roofs
        /// <summary>
        /// Hip, gable and one-slope roofs as Revit roofs by footprint; a cut hip, or anything Revit will not make, as a
        /// DirectShape in the Roofs category. If even that fails, the flat roof slab is made and the report says why.
        /// </summary>
        private void CreateShapedRoofs()
        {
            foreach (var b in _h.Buildings)
            {
                if (b.RoofProblem.Length > 0) _r.Note($"{b.Name}: the roof was left flat because {b.RoofProblem}.");
                var roof = b.Roof;
                if (roof == null) continue;
                var id = $"{b.Id}:shaperoof";
                var hash = ReaSync.Hash(Newtonsoft.Json.JsonConvert.SerializeObject(roof));
                bool made = false;
                if (ReaRoofRules.UsesFootprint(roof))
                {
                    made = true;
                    for (int i = 0; made && i < roof.Footprint.Count; i++) made = TryRoofStep(b.Name, () => FootprintRoof(b, roof, roof.Footprint[i], $"{id}:foot{i}", hash));
                    if (made && roof.Faces.Any(f => f.Wall))
                        TryRoofStep(b.Name, () => FacesShape($"{id}:ends", hash, roof.Faces.Where(f => f.Wall), "#e9e2d6", BuiltInCategory.OST_Walls, "REA roof end wall", "roof end walls"));
                    // some parts made natively and then one refused: take those away before shaping the whole roof
                    if (!made) TryRoofStep(b.Name, () => { for (int i = 0; i < roof.Footprint.Count; i++) Drop($"{id}:foot{i}"); return true; });
                }
                if (!made) made = TryRoofStep(b.Name, () => FacesShape($"{id}:shape", hash, roof.Faces, roof.Colour, BuiltInCategory.OST_Roofs, $"REA {roof.Kind} roof", "roofs (shaped from faces)"));
                if (made && roof.Skylights.Count > 0)
                    TryRoofStep(b.Name, () => FacesShape($"{id}:windows", hash, roof.Skylights.Select(s => new ReaRoofFace { Points = s.Points }),
                                                         "#7fa8c4", BuiltInCategory.OST_GenericModel, "REA roof window", "roof windows (simple shapes)"));
                if (!made)
                {
                    _r.Note($"{b.Name}: Revit could not make the {roof.Kind} roof, so a flat roof slab was made instead.");
                    var top = b.Levels.OrderBy(l => l.Elevation).LastOrDefault();
                    if (top != null) TryRoofStep(b.Name, () =>
                    {
                        var type = FloorTypeFor(_o.SlabThickness);
                        foreach (var (fo, i) in top.FloorOutlines.Select((x, i) => (x, i))) MakeFloor(fo, b.Top, type, $"{b.Id}:roof{i}", "roof slab", "roof slabs");
                        return true;
                    });
                }
            }
        }

        /// <summary>One transaction that is rolled back, not thrown, when Revit refuses it.</summary>
        private bool TryRoofStep(string building, Func<bool> work)
        {
            var added = new Dictionary<string, int>(_r.Created);
            int removed = _r.Removed;
            using (var t = new Transaction(_doc, "REA roof"))
            {
                try
                {
                    var opts = t.GetFailureHandlingOptions();
                    opts.SetFailuresPreprocessor(new RollBackErrors(_r));
                    opts.SetClearAfterRollback(true);
                    t.SetFailureHandlingOptions(opts);
                    t.Start();
                    bool ok = work();
                    if (ok) { FlushTags(); if (t.Commit() == TransactionStatus.Committed) return true; }
                }
                catch (Exception ex) { _r.Note($"{building}: part of the roof was not made: {ex.Message}"); }
                _pendingTags.Clear();
                if (t.GetStatus() == TransactionStatus.Started) t.RollBack();
                // nothing of this step is in the model: put the counts back
                _r.Created.Clear(); foreach (var kv in added) _r.Created[kv.Key] = kv.Value;
                _r.Removed = removed;
                return false;
            }
        }

        private sealed class RollBackErrors : IFailuresPreprocessor
        {
            private readonly AcceptWarnings _warnings;
            public RollBackErrors(ReaBuildReport r) { _warnings = new AcceptWarnings(r); }
            public FailureProcessingResult PreprocessFailures(FailuresAccessor a)
            {
                if (a.GetFailureMessages().Any(f => f.GetSeverity() != FailureSeverity.Warning)) return FailureProcessingResult.ProceedWithRollBack;
                return _warnings.PreprocessFailures(a);
            }
        }

        private void Drop(string sourceId)
        {
            if (_existing.TryGetValue(sourceId, out var e) && e.IsValidObject && Fp(e) == Field(e, "Fp")) _doc.Delete(e.Id);
        }

        private bool FootprintRoof(ReaBuilding b, ReaRoof roof, ReaRoofOutline outline, string sourceId, string hash)
        {
            var level = LevelAt(roof.TopOfWalls) ?? LevelAt(b.Top);
            if (level == null) return false;
            var type = RoofTypeFor(roof.Colour);
            var made = Upsert<FootPrintRoof>(sourceId, "roof", hash, () =>
            {
                var curves = new CurveArray();
                var slopes = new List<bool>();
                foreach (var (edge, sloped) in outline.Edges())
                {
                    curves.Append(Line.CreateBound(new XYZ(F(edge.X1), F(edge.Y1), level.Elevation), new XYZ(F(edge.X2), F(edge.Y2), level.Elevation)));
                    slopes.Add(sloped);
                }
                var mapping = new ModelCurveArray();
                var fp = _doc.Create.NewFootPrintRoof(curves, level, type, out mapping);
                for (int i = 0; i < mapping.Size; i++)
                {
                    var mc = mapping.get_Item(i);
                    // match by place: Revit may hand the curves back in another order
                    var mid = mc.GeometryCurve.Evaluate(0.5, true);
                    bool sloped = outline.Edges().Where(e => ReaGeometry.DistToSeg(mid.X * M, mid.Y * M, e.edge.X1, e.edge.Y1, e.edge.X2, e.edge.Y2) < 0.02).Any(e => e.slopes);
                    fp.set_DefinesSlope(mc, sloped);
                    if (sloped) fp.set_SlopeAngle(mc, ReaRoofRules.SlopeRatio(roof.Slope));
                }
                fp.get_Parameter(BuiltInParameter.ROOF_LEVEL_OFFSET_PARAM)?.Set(F(roof.EavesElevation) - level.Elevation);
                _doc.Regenerate();
                var box = fp.get_BoundingBox(null);
                if (roof.Footprint.Count == 1 && (box == null || !ReaRoofRules.HeightMatches(roof, box.Max.Z * M)))
                    throw new InvalidOperationException("the Revit roof does not reach the height REA Spacio shows");
                _r.Add("roofs");
                return fp;
            });
            return made != null;
        }

        private readonly Dictionary<string, ElementId> _roofMaterials = new Dictionary<string, ElementId>();

        private ElementId RoofMaterial(string? colour)
        {
            var hex = colour != null && colour.Length == 7 && colour[0] == '#' && int.TryParse(colour.Substring(1), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out _) ? colour.ToLowerInvariant() : "#8a5a44";
            var name = $"REA Roof {hex}";
            if (_roofMaterials.TryGetValue(name, out var id)) return id;
            var mat = new FilteredElementCollector(_doc).OfClass(typeof(Material)).Cast<Material>().FirstOrDefault(m => m.Name == name);
            if (mat == null)
            {
                mat = (Material)_doc.GetElement(Material.Create(_doc, name));
                byte Part(int at) => byte.Parse(hex.Substring(at, 2), NumberStyles.HexNumber, CultureInfo.InvariantCulture);
                mat.Color = new Color(Part(1), Part(3), Part(5));
            }
            return _roofMaterials[name] = mat.Id;
        }

        private RoofType RoofTypeFor(string? colour)
        {
            var material = RoofMaterial(colour);
            var name = $"REA Roof 150 {_doc.GetElement(material).Name.Substring("REA Roof ".Length)}";
            var all = new FilteredElementCollector(_doc).OfClass(typeof(RoofType)).Cast<RoofType>().ToList();
            var rt = all.FirstOrDefault(t => t.Name == name);
            if (rt != null) return rt;
            var src = all.FirstOrDefault(t => t.GetCompoundStructure() != null) ?? throw new InvalidOperationException("The project has no basic roof type to copy.");
            rt = (RoofType)src.Duplicate(name);
            SetSingleLayer(rt, MaterialFunctionAssignment.Structure, F(0.15), material, name);
            _r.Add("roof types");
            return rt;
        }

        /// <summary>The faces as REA Spacio drew them, as one DirectShape (a surface: no thickness, not editable as a roof).</summary>
        private bool FacesShape(string sourceId, string hash, IEnumerable<ReaRoofFace> faces, string? colour, BuiltInCategory category, string name, string countAs)
        {
            var list = faces.ToList();
            if (list.Count == 0) return true;
            var made = Upsert<DirectShape>(sourceId, "roof shape", hash, () =>
            {
                var material = RoofMaterial(colour);
                var builder = new TessellatedShapeBuilder { Target = TessellatedShapeBuilderTarget.Mesh, Fallback = TessellatedShapeBuilderFallback.Salvage };
                builder.OpenConnectedFaceSet(false);
                foreach (var face in list)
                    foreach (var t in ReaRoofRules.Triangles(face.Points))
                    {
                        var tri = new TessellatedFace(t.Select(p => new XYZ(F(p[0]), F(p[1]), F(p[2]))).ToList(), material);
                        if (builder.DoesFaceHaveEnoughLoopsAndVertices(tri)) builder.AddFace(tri);
                    }
                builder.CloseConnectedFaceSet();
                builder.Build();
                var ds = DirectShape.CreateElement(_doc, new ElementId(category));
                ds.ApplicationId = "REA for Revit";
                ds.ApplicationDataId = sourceId;
                ds.SetShape(builder.GetBuildResult().GetGeometricalObjects());
                ds.Name = name;
                _r.Add(countAs);
                return ds;
            });
            return made != null;
        }

        private void CreateColumns()
        {
            var sym = FirstSymbol(BuiltInCategory.OST_StructuralColumns, "Concrete", "Rectangular");
            if (sym == null) { _r.Note("No structural column family is loaded; columns were skipped."); return; }
            if (!sym.IsActive) { sym.Activate(); _doc.Regenerate(); }
            foreach (var b in _h.Buildings)
            {
                if (b.Grids == null) continue;
                foreach (var bl in b.Levels)
                {
                    var level = LevelAt(bl.Elevation); var top = LevelAt(bl.Elevation + bl.StoreyHeight);
                    if (level == null) continue;
                    foreach (var c in b.Grids.Columns)
                    {
                        var at = new XYZ(F(c[0]), F(c[1]), level.Elevation);
                        Upsert<FamilyInstance>($"{b.Id}:{bl.LevelId}:col:{Math.Round(c[0] * 100):0}_{Math.Round(c[1] * 100):0}", "column", ReaSync.Hash(c, bl.Elevation, bl.StoreyHeight),
                            create: () =>
                            {
                                var fi = _doc.Create.NewFamilyInstance(at, sym, level, StructuralType.Column);
                                if (top != null) fi.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)?.Set(top.Id);
                                _r.Add("indicative columns");
                                return fi;
                            },
                            update: fi =>
                            {
                                if (fi.LevelId != level.Id) return false;
                                if (top != null) fi.get_Parameter(BuiltInParameter.FAMILY_TOP_LEVEL_PARAM)?.Set(top.Id);
                                return true;
                            });
                    }
                }
            }
            if (_r.FirstBuild) _r.Note("Columns follow REA Spacio's indicative grid; sizes and positions need a structural engineer.");
        }

        private void ProjectInfo()
        {
            var pi = _doc.ProjectInformation;
            if (pi == null) return;
            var nameP = pi.get_Parameter(BuiltInParameter.PROJECT_NAME);
            if (nameP != null && !nameP.IsReadOnly && (string.IsNullOrWhiteSpace(nameP.AsString()) || nameP.AsString() == "Project Name"))
                nameP.Set(_h.Project.Name);
            var addrP = pi.get_Parameter(BuiltInParameter.PROJECT_ADDRESS);
            if (addrP != null && !addrP.IsReadOnly && !string.IsNullOrWhiteSpace(_h.Project.Address) && string.IsNullOrWhiteSpace(addrP.AsString()))
                addrP.Set(_h.Project.Address);
        }

        private static void TryName(Element e, string name)
        {
            if (e.Name == name) return;
            for (int i = 0; i < 20; i++)
            {
                try { e.Name = i == 0 ? name : $"{name} ({i + 1})"; return; }
                catch (Autodesk.Revit.Exceptions.ArgumentException) { }
            }
        }
    }
}
