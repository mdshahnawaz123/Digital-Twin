using System;
using System.Globalization;
using System.Linq;
using System.Security.Cryptography;
using System.Text;

namespace REA.Revit
{
    /// <summary>
    /// Keys and hashes for the live link (pure; unit-tested).
    /// Each Revit element made from REA remembers (Extensible Storage):
    ///  - SourceId: what it is in REA ("B1:LVL-00:W1", or for derived walls a key from their geometry),
    ///  - Hash: what REA asked for last time (geometry, type, height…),
    ///  - Fp: what Revit looked like right after the add-in wrote it.
    /// On each update: same Hash → leave it; different Hash and Revit still equals Fp → update it;
    /// Revit differs from Fp → someone edited it in Revit, so it is kept and reported.
    /// </summary>
    public static class ReaSync
    {
        private static string N(double v) => Math.Round(v, 3).ToString("0.###", CultureInfo.InvariantCulture);   // millimetres

        /// <summary>Order-independent key of a segment, 10 mm grid, so the same wall keeps its id when nothing about it changed.</summary>
        public static string SegKey(Seg s)
        {
            string P(double x, double y) => $"{Math.Round(x * 100):0}_{Math.Round(y * 100):0}";
            var a = P(s.X1, s.Y1); var b = P(s.X2, s.Y2);
            return string.CompareOrdinal(a, b) <= 0 ? $"{a}~{b}" : $"{b}~{a}";
        }

        /// <summary>A short hash of the values REA asked for (numbers rounded to the millimetre).</summary>
        public static string Hash(params object?[] parts)
        {
            var sb = new StringBuilder();
            foreach (var p in parts)
            {
                switch (p)
                {
                    case null: sb.Append('∅'); break;
                    case double d: sb.Append(N(d)); break;
                    case float f: sb.Append(N(f)); break;
                    case double[] arr: sb.Append(string.Join(",", arr.Select(N))); break;
                    case Seg s: sb.Append($"{N(s.X1)},{N(s.Y1)},{N(s.X2)},{N(s.Y2)}"); break;
                    case ReaLoop l: sb.Append(string.Join(";", l.Outer.Select(q => string.Join(",", q.Select(N)))));
                        foreach (var h in l.Holes ?? new System.Collections.Generic.List<System.Collections.Generic.List<double[]>>())
                            sb.Append("|").Append(string.Join(";", h.Select(q => string.Join(",", q.Select(N)))));
                        break;
                    case IFormattable fm: sb.Append(fm.ToString(null, CultureInfo.InvariantCulture)); break;
                    default: sb.Append(p); break;
                }
                sb.Append('§');
            }
            using (var sha = SHA1.Create())
                return BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(sb.ToString())), 0, 10).Replace("-", "").ToLowerInvariant();
        }
    }
}
