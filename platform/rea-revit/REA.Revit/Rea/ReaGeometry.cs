using System;
using System.Collections.Generic;
using System.Linq;

namespace REA.Revit
{
    /// <summary>A straight line segment in plan, metres.</summary>
    public readonly struct Seg
    {
        public readonly double X1, Y1, X2, Y2;
        public Seg(double x1, double y1, double x2, double y2) { X1 = x1; Y1 = y1; X2 = x2; Y2 = y2; }
        public double Length => Math.Sqrt((X2 - X1) * (X2 - X1) + (Y2 - Y1) * (Y2 - Y1));
        public double MidX => (X1 + X2) / 2;
        public double MidY => (Y1 + Y2) / 2;
        public override string ToString() => $"({X1:0.###},{Y1:0.###})-({X2:0.###},{Y2:0.###})";
    }

    /// <summary>What a piece of interior boundary becomes in Revit.</summary>
    public enum PieceKind { UnitWall, RoomWall, RoomSeparation }

    public sealed class PlanPiece
    {
        public Seg Seg;
        public PieceKind Kind;
        public string Note = "";
    }

    /// <summary>Plan geometry for the import (pure maths; no Revit types, unit-tested).</summary>
    public static class ReaGeometry
    {
        public const double Tol = 0.002;          // 2 mm: points closer than this are the same point
        public const double MinPiece = 0.25;      // pieces shorter than this are not worth a wall
        /// <summary>Room kinds that normally share one open space: their shared edge is a room separation line, not a wall.</summary>
        public static readonly HashSet<string> OpenKinds = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
            { "living", "kitchen", "dining", "entry", "hall", "lounge", "studio", "open" };

        public static List<double[]> Clean(IEnumerable<double[]> pts)
        {
            var list = pts.Where(p => p != null && p.Length >= 2).Select(p => new[] { p[0], p[1] }).ToList();
            var outp = new List<double[]>();
            foreach (var p in list)
                if (outp.Count == 0 || Dist(outp[outp.Count - 1], p) > Tol) outp.Add(p);
            if (outp.Count > 1 && Dist(outp[0], outp[outp.Count - 1]) <= Tol) outp.RemoveAt(outp.Count - 1);
            // drop collinear middle points
            bool changed = true;
            while (changed && outp.Count > 3)
            {
                changed = false;
                for (int i = 0; i < outp.Count; i++)
                {
                    var a = outp[(i - 1 + outp.Count) % outp.Count]; var b = outp[i]; var c = outp[(i + 1) % outp.Count];
                    if (Math.Abs(Cross(a, b, c)) <= Tol * Math.Max(1, Dist(a, c)))
                    {
                        outp.RemoveAt(i); changed = true; break;
                    }
                }
            }
            return outp;
        }

        public static double SignedArea(IList<double[]> p)
        {
            double a = 0;
            for (int i = 0; i < p.Count; i++) { var q = p[i]; var r = p[(i + 1) % p.Count]; a += q[0] * r[1] - r[0] * q[1]; }
            return a / 2;
        }

        public static IEnumerable<Seg> Edges(IList<double[]> loop)
        {
            for (int i = 0; i < loop.Count; i++)
            {
                var a = loop[i]; var b = loop[(i + 1) % loop.Count];
                if (Dist(a, b) > Tol) yield return new Seg(a[0], a[1], b[0], b[1]);
            }
        }

        public static bool Inside(IList<double[]> poly, double x, double y)
        {
            bool c = false;
            for (int i = 0, j = poly.Count - 1; i < poly.Count; j = i++)
            {
                var pi = poly[i]; var pj = poly[j];
                if (((pi[1] > y) != (pj[1] > y)) && (x < (pj[0] - pi[0]) * (y - pi[1]) / (pj[1] - pi[1]) + pi[0])) c = !c;
            }
            return c;
        }

        public static bool InsideLoop(ReaLoop loop, double x, double y) =>
            Inside(loop.Outer, x, y) && !(loop.Holes ?? new List<List<double[]>>()).Any(h => h.Count >= 3 && Inside(h, x, y));

        /// <summary>A point well inside the outline (also for L and U shapes, where the centroid can fall outside).</summary>
        public static double[] InteriorPoint(ReaLoop loop)
        {
            var o = loop.Outer;
            double minY = o.Min(p => p[1]), maxY = o.Max(p => p[1]);
            double[]? best = null; double bestW = -1;
            for (int k = 1; k <= 15; k++)
            {
                double y = minY + (maxY - minY) * k / 16.0;
                var xs = new List<double>();
                foreach (var ring in new[] { o }.Concat(loop.Holes ?? new List<List<double[]>>()))
                    for (int i = 0; i < ring.Count; i++)
                    {
                        var a = ring[i]; var b = ring[(i + 1) % ring.Count];
                        if ((a[1] > y) != (b[1] > y)) xs.Add(a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1]));
                    }
                xs.Sort();
                for (int i = 0; i + 1 < xs.Count; i += 2)
                {
                    double w = xs[i + 1] - xs[i];
                    if (w > bestW) { bestW = w; best = new[] { (xs[i] + xs[i + 1]) / 2, y }; }
                }
            }
            return best ?? new[] { o.Average(p => p[0]), o.Average(p => p[1]) };
        }

        /// <summary>
        /// Parts of <paramref name="s"/> that are NOT running alongside any of <paramref name="cover"/>
        /// (parallel within 2°, closer than <paramref name="offset"/>). Used to drop unit edges that sit on an exterior or core wall.
        /// </summary>
        public static List<Seg> Subtract(Seg s, IEnumerable<Seg> cover, double offset)
        {
            double len = s.Length;
            if (len <= Tol) return new List<Seg>();
            double ux = (s.X2 - s.X1) / len, uy = (s.Y2 - s.Y1) / len;
            var removed = new List<(double a, double b)>();
            foreach (var c in cover)
            {
                double cl = c.Length; if (cl <= Tol) continue;
                double cx = (c.X2 - c.X1) / cl, cy = (c.Y2 - c.Y1) / cl;
                if (Math.Abs(ux * cy - uy * cx) > 0.035) continue;               // not parallel (~2°)
                // perpendicular distance of the cover line from s's line
                double d1 = Math.Abs((c.X1 - s.X1) * -uy + (c.Y1 - s.Y1) * ux);
                double d2 = Math.Abs((c.X2 - s.X1) * -uy + (c.Y2 - s.Y1) * ux);
                if (Math.Max(d1, d2) > offset) continue;
                double t1 = (c.X1 - s.X1) * ux + (c.Y1 - s.Y1) * uy;
                double t2 = (c.X2 - s.X1) * ux + (c.Y2 - s.Y1) * uy;
                double a = Math.Max(0, Math.Min(t1, t2) - 0.05), b = Math.Min(len, Math.Max(t1, t2) + 0.05);
                if (b > a) removed.Add((a, b));
            }
            var keep = Remaining(len, removed);
            return keep.Where(k => k.b - k.a >= MinPiece)
                       .Select(k => new Seg(s.X1 + ux * k.a, s.Y1 + uy * k.a, s.X1 + ux * k.b, s.Y1 + uy * k.b)).ToList();
        }

        private static List<(double a, double b)> Remaining(double len, List<(double a, double b)> removed)
        {
            var r = removed.OrderBy(x => x.a).ToList();
            var outp = new List<(double, double)>();
            double cur = 0;
            foreach (var (a, b) in r)
            {
                if (a > cur) outp.Add((cur, a));
                cur = Math.Max(cur, b);
            }
            if (cur < len) outp.Add((cur, len));
            return outp;
        }

        /// <summary>Merges collinear overlapping segments (the shared edge of two neighbouring homes appears twice).</summary>
        public static List<Seg> Merge(IEnumerable<Seg> segs, double tol = 0.03)
        {
            var list = segs.Where(s => s.Length > Tol).ToList();
            var used = new bool[list.Count];
            var outp = new List<Seg>();
            for (int i = 0; i < list.Count; i++)
            {
                if (used[i]) continue;
                var s = list[i]; double len = s.Length;
                double ux = (s.X2 - s.X1) / len, uy = (s.Y2 - s.Y1) / len;
                double lo = 0, hi = len;
                bool grew = true;
                used[i] = true;
                while (grew)
                {
                    grew = false;
                    for (int j = 0; j < list.Count; j++)
                    {
                        if (used[j]) continue;
                        var c = list[j]; double cl = c.Length;
                        double cx = (c.X2 - c.X1) / cl, cy = (c.Y2 - c.Y1) / cl;
                        if (Math.Abs(ux * cy - uy * cx) > 0.01) continue;
                        double d1 = Math.Abs((c.X1 - s.X1) * -uy + (c.Y1 - s.Y1) * ux);
                        double d2 = Math.Abs((c.X2 - s.X1) * -uy + (c.Y2 - s.Y1) * ux);
                        if (Math.Max(d1, d2) > tol) continue;
                        double t1 = (c.X1 - s.X1) * ux + (c.Y1 - s.Y1) * uy, t2 = (c.X2 - s.X1) * ux + (c.Y2 - s.Y1) * uy;
                        double a = Math.Min(t1, t2), b = Math.Max(t1, t2);
                        if (b < lo - tol || a > hi + tol) continue;             // collinear but not touching
                        lo = Math.Min(lo, a); hi = Math.Max(hi, b); used[j] = true; grew = true;
                    }
                }
                outp.Add(new Seg(s.X1 + ux * lo, s.Y1 + uy * lo, s.X1 + ux * hi, s.Y1 + uy * hi));
            }
            return outp;
        }

        /// <summary>
        /// Interior walls and room separation lines for one building level, from the home and room outlines.
        /// Exterior walls and core walls are created separately, so edges lying on them are left out here.
        /// </summary>
        public static List<PlanPiece> InteriorPlan(ReaBuildingLevel lv)
        {
            var exterior = lv.ExteriorWalls.Select(w => new Seg(w.Start[0], w.Start[1], w.End[0], w.End[1])).ToList();
            double extOffset = Math.Max(0.6, lv.ExteriorWalls.Select(w => w.Thickness).DefaultIfEmpty(0.3).Max() + 0.35);
            var cores = lv.Cores.SelectMany(c => Edges(Clean(c.Outer))).ToList();

            var pieces = new List<PlanPiece>();

            // 1. walls around each home (party walls between homes and walls to the corridor)
            var unitEdges = lv.Units.SelectMany(u => u.Outline).SelectMany(l => Edges(Clean(l.Outer))).ToList();
            var unitWalls = Merge(unitEdges.SelectMany(e => Subtract(e, exterior, extOffset))
                                           .SelectMany(e => Subtract(e, cores, 0.35)));
            pieces.AddRange(unitWalls.Select(s => new PlanPiece { Seg = s, Kind = PieceKind.UnitWall, Note = "home boundary" }));

            // 2. room divisions inside each home: walls, except between rooms that share an open space
            foreach (var u in lv.Units)
            {
                var ownEdges = u.Outline.SelectMany(l => Edges(Clean(l.Outer))).ToList();
                var roomEdges = u.Rooms.SelectMany(r => r.Outline).SelectMany(l => Edges(Clean(l.Outer)));
                var inner = Merge(roomEdges.SelectMany(e => Subtract(e, ownEdges, 0.05))
                                           .SelectMany(e => Subtract(e, exterior, extOffset)));
                foreach (var s in inner)
                {
                    var (a, b) = RoomsEitherSide(u, s);
                    bool open = a != null && b != null && OpenKinds.Contains(a.Kind ?? "") && OpenKinds.Contains(b.Kind ?? "");
                    pieces.Add(new PlanPiece
                    {
                        Seg = s,
                        Kind = open ? PieceKind.RoomSeparation : PieceKind.RoomWall,
                        Note = $"{u.UnitId}: {a?.Name ?? "?"} / {b?.Name ?? "?"}",
                    });
                }
            }
            // 3. home and room outlines stop short of the exterior wall (REA measures homes to the inner finish);
            //    run each piece on to the wall centreline so rooms close against the exterior walls.
            foreach (var p in pieces) p.Seg = ExtendToWalls(p.Seg, exterior, extOffset);
            return pieces;
        }

        /// <summary>Moves either end of <paramref name="s"/> onto the nearest wall centreline straight ahead, if it lies within <paramref name="reach"/>.</summary>
        public static Seg ExtendToWalls(Seg s, IList<Seg> walls, double reach)
        {
            double len = s.Length;
            if (len <= Tol || walls.Count == 0) return s;
            double ux = (s.X2 - s.X1) / len, uy = (s.Y2 - s.Y1) / len;
            double x1 = s.X1, y1 = s.Y1, x2 = s.X2, y2 = s.Y2;
            double? Ahead(double px, double py, double dx, double dy)
            {
                double best = double.MaxValue;
                foreach (var w in walls)
                {
                    double wx = w.X2 - w.X1, wy = w.Y2 - w.Y1;
                    double den = dx * wy - dy * wx;
                    if (Math.Abs(den) < 1e-9) continue;                              // parallel
                    double t = ((w.X1 - px) * wy - (w.Y1 - py) * wx) / den;          // distance ahead along (dx,dy)
                    double u = ((w.X1 - px) * dy - (w.Y1 - py) * dx) / den;          // position along the wall
                    if (t < -Tol || t > reach || u < -0.01 || u > 1.01) continue;
                    best = Math.Min(best, Math.Max(0, t));
                }
                return best == double.MaxValue ? (double?)null : best;
            }
            var e2 = Ahead(x2, y2, ux, uy);
            if (e2.HasValue) { x2 += ux * e2.Value; y2 += uy * e2.Value; }
            var e1 = Ahead(x1, y1, -ux, -uy);
            if (e1.HasValue) { x1 -= ux * e1.Value; y1 -= uy * e1.Value; }
            return new Seg(x1, y1, x2, y2);
        }

        private static (ReaRoom? a, ReaRoom? b) RoomsEitherSide(ReaUnit u, Seg s)
        {
            double len = s.Length; double nx = -(s.Y2 - s.Y1) / len, ny = (s.X2 - s.X1) / len;
            ReaRoom? Find(double x, double y) => u.Rooms.FirstOrDefault(r => r.Outline.Any(l => InsideLoop(l, x, y)));
            return (Find(s.MidX + nx * 0.2, s.MidY + ny * 0.2), Find(s.MidX - nx * 0.2, s.MidY - ny * 0.2));
        }

        /// <summary>Nearest exterior wall to a point (for hosting a window or door), with the distance in metres.</summary>
        public static (int index, double distance) NearestWall(IList<ReaWall> walls, double x, double y)
        {
            int best = -1; double bd = double.MaxValue;
            for (int i = 0; i < walls.Count; i++)
            {
                var w = walls[i];
                double d = DistToSeg(x, y, w.Start[0], w.Start[1], w.End[0], w.End[1]);
                if (d < bd) { bd = d; best = i; }
            }
            return (best, bd);
        }

        public static double DistToSeg(double px, double py, double ax, double ay, double bx, double by)
        {
            double dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
            double t = l2 <= 0 ? 0 : Math.Max(0, Math.Min(1, ((px - ax) * dx + (py - ay) * dy) / l2));
            double cx = ax + t * dx - px, cy = ay + t * dy - py;
            return Math.Sqrt(cx * cx + cy * cy);
        }

        private static double Dist(double[] a, double[] b) => Math.Sqrt((a[0] - b[0]) * (a[0] - b[0]) + (a[1] - b[1]) * (a[1] - b[1]));
        private static double Cross(double[] a, double[] b, double[] c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
    }
}
