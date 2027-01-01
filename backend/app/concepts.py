"""Concept Packages from REA Spacio (docs/platform/CONCEPT_PACKAGE_V0.md): checks, verification, version comparison.

Verification uses REA Spacio's own engine (`tools/verify-concept-package.mjs` in the Spacio folder, run with Node), so
Masterplan Twin never keeps a second copy of the formulas. Where Spacio or Node is not available, the version is
stored as "not verified here" (verified = None), never as verified.
"""
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCHEMA = "concept-package/0"
MAX_BYTES = 20 * 1024 * 1024
UNIT_LABELS = {"studio": "Studio", "b1": "1 Bed", "b2": "2 Bed", "b3": "3 Bed", "b4": "4 Bed"}
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class PackageError(ValueError):
    pass


def parse_package(data: bytes) -> Dict[str, Any]:
    """Shape checks only (the numbers are checked by the Concept engine)."""
    if len(data) > MAX_BYTES:
        raise PackageError("The file is larger than 20 MB")
    try:
        pkg = json.loads(data.decode("utf-8"))
    except Exception:
        raise PackageError("This is not a concept package (not JSON)")
    if not isinstance(pkg, dict) or pkg.get("schema") != SCHEMA:
        raise PackageError("This is not a concept-package/0 file from REA Spacio")
    for key in ("package_id", "inputs", "outputs", "hashes", "project"):
        if key not in pkg:
            raise PackageError(f"The package has no '{key}'")
    h = pkg["hashes"]
    if not isinstance(h, dict) or not _HEX64.match(str(h.get("inputs", ""))) or not _HEX64.match(str(h.get("outputs", ""))):
        raise PackageError("The package fingerprints are missing or malformed")
    if not re.match(r"^[0-9a-fA-F-]{8,64}$", str(pkg["package_id"])):
        raise PackageError("The package id is malformed")
    out = pkg["outputs"]
    if not isinstance(out, dict) or not isinstance(out.get("totals"), dict) or not isinstance(out.get("buildings"), list):
        raise PackageError("The package has no buildings or totals")
    return pkg


def spacio_dir() -> Optional[Path]:
    d = os.getenv("MT_SPACIO_DIR", "").strip() or (r"C:\3EH\rea_spacio" if os.name == "nt" else "")
    if d and (Path(d) / "tools" / "verify-concept-package.mjs").exists():
        return Path(d)
    return None


def verify_with_spacio(path: Path, timeout: int = 90) -> Tuple[Optional[bool], str]:
    """(True, note) verified · (False, why) the engine disagrees · (None, why) could not verify on this computer."""
    d = spacio_dir()
    node = shutil.which("node")
    if d is None:
        return None, "Not verified here: these are the figures as ArchiTwin Concept exported them."
    if node is None:
        return None, "Not verified here: Node.js is not installed."
    cmd = [node, "--experimental-default-type=module", "--loader", "./tests/vendor-loader.mjs",
           "tools/verify-concept-package.mjs", str(path)]
    try:
        p = subprocess.run(cmd, cwd=str(d), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return None, "Not verified here: the Concept engine took too long."
    line = next((ln for ln in reversed(p.stdout.splitlines()) if ln.startswith("{")), "")
    try:
        res = json.loads(line)
    except Exception:
        return None, "Not verified here: the Concept engine gave no result."
    if res.get("ok"):
        return True, f"Verified with {res.get('engine_version', 'the Concept engine')}: the inputs re-run to the same figures."
    if res.get("error"):
        return None, f"Not verified here: {res['error'][:300]}"
    why = "; ".join(res.get("differences") or []) or "the figures do not match the inputs"
    return False, f"Does not verify: {why[:500]}"


def units_of(pkg: Dict[str, Any]) -> List[Dict[str, Any]]:
    out = []
    for b in pkg.get("outputs", {}).get("buildings", []):
        for u in b.get("unit_list", []) or []:
            out.append({"unit_id": str(u.get("unit_id")), "type": u.get("type"), "floor": u.get("floor"), "nia": u.get("nia"),
                        "building": b.get("name") or b.get("tag") or "Building"})
    return out


def compare(a: Dict[str, Any], b: Dict[str, Any], with_finance: bool) -> Dict[str, Any]:
    """What changed from package a (older) to package b (newer)."""
    ta, tb = a["outputs"]["totals"], b["outputs"]["totals"]
    keys = ["gfa", "gia", "nia", "units", "storeys", "height", "far", "coverage", "efficiency_pct"]
    totals = [{"key": k, "before": ta.get(k), "after": tb.get(k),
               "delta": (tb.get(k) - ta.get(k)) if isinstance(ta.get(k), (int, float)) and isinstance(tb.get(k), (int, float)) else None}
              for k in keys if ta.get(k) != tb.get(k)]
    pa, pb = a["outputs"].get("parking", {}), b["outputs"].get("parking", {})
    parking = [{"key": k, "before": pa.get(k), "after": pb.get(k)} for k in ("required", "provided", "basements") if pa.get(k) != pb.get(k)]
    ua = {u["unit_id"]: u for u in units_of(a)}
    ub = {u["unit_id"]: u for u in units_of(b)}
    changed = [{"unit_id": k, "before": ua[k], "after": ub[k]} for k in sorted(ua.keys() & ub.keys())
               if ua[k]["type"] != ub[k]["type"] or abs((ua[k]["nia"] or 0) - (ub[k]["nia"] or 0)) > 0.5]
    res = {"totals": totals, "parking": parking, "units_added": sorted(ub.keys() - ua.keys()),
           "units_removed": sorted(ua.keys() - ub.keys()), "units_changed": changed}
    if with_finance:
        fa, fb = a.get("finance") or {}, b.get("finance") or {}
        res["finance"] = [{"key": k, "before": fa.get(k), "after": fb.get(k)} for k in ("construction", "total_cost", "revenue", "profit", "margin_pct", "landscape_cost") if fa.get(k) != fb.get(k)]
    return res


# ------------------------------------------------------------------ placement on the site (georeference)
# REA Spacio works in metres east (x) and north (y) of the plot's map location site.origin {lat, lon}
# (equirectangular, web/js/geo.js). Masterplan Twin's scene is metres east/north of the project origin in the project's
# coordinate system (origin_crs, e.g. EPSG:3997 Dubai Local TM). So: map location → project grid, minus the origin,
# plus the small turn between true north at the plot and grid north.
EARTH_R = 6378137.0  # the radius Spacio's geo.js uses
FAR_M = 20000.0


def project_epsg(origin_crs: Optional[str]) -> Optional[str]:
    """'EPSG:3997', '3997' or a DLTM name → 'EPSG:3997'. Anything else (e.g. 'Revit Shared Coordinates') → None:
    the project grid is unknown, so the concept is not placed automatically."""
    s = str(origin_crs or "").strip()
    if not s:
        return None
    if "DLTM" in s.upper() or "DUBAI LOCAL" in s.upper():
        return "EPSG:3997"
    m = re.fullmatch(r"(?:EPSG:)?(\d{4,5})", s, flags=re.IGNORECASE)
    return f"EPSG:{m.group(1)}" if m else None


def site_origin(pkg: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    o = (((pkg.get("inputs") or {}).get("project") or {}).get("site") or {}).get("origin")
    if not isinstance(o, dict):
        return None
    lat, lon = o.get("lat"), o.get("lon")
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (lat, lon)):
        return None
    if not (-85 <= lat <= 85 and -180 <= lon <= 180):
        return None
    return float(lat), float(lon)


def auto_placement(pkg: Dict[str, Any], project: Any) -> Dict[str, Any]:
    """{x, y, rot_deg, source: 'map'|'none', note}. x/y: metres east/north of the project origin; rot_deg: CCW from grid."""
    def none(note: str) -> Dict[str, Any]:
        return {"x": 0.0, "y": 0.0, "rot_deg": 0.0, "source": "none", "note": note}
    org = site_origin(pkg)
    if org is None:
        return none("Not placed: the plot in REA Spacio has no map location (drawn by hand or from CAD without one). "
                    "Place it by hand, or pick the plot on the map in REA Spacio and export again.")
    if project.origin_easting is None or project.origin_northing is None:
        return none("Not placed: this project has no origin yet (it comes from the first georeferenced model).")
    epsg = project_epsg(project.origin_crs)
    if epsg is None:
        return none(f"Not placed: the project's coordinate system is '{project.origin_crs or 'not set'}', not a known grid. "
                    "An admin can set it (e.g. EPSG:3997, Dubai Local TM) in the project settings; then press 'Place from map location'.")
    try:
        import pyproj
        t = pyproj.Transformer.from_crs("EPSG:4326", epsg, always_xy=True)
    except Exception as e:  # unknown EPSG or pyproj missing
        return none(f"Not placed: the coordinate system {epsg} could not be used here ({type(e).__name__}).")
    lat, lon = org
    e0, n0 = t.transform(lon, lat)
    lat_n = lat + math.degrees(100.0 / EARTH_R)  # 100 m north in Spacio's frame
    e1, n1 = t.transform(lon, lat_n)
    if not all(math.isfinite(v) for v in (e0, n0, e1, n1)):
        return none(f"Not placed: the plot's map location falls outside {epsg}.")
    rot = math.degrees(math.atan2(-(e1 - e0), n1 - n0))
    x, y = e0 - float(project.origin_easting), n0 - float(project.origin_northing)
    note = (f"Placed from the plot's map location ({lat:.6f}, {lon:.6f}) in {epsg}: {x:,.1f} m east and {y:,.1f} m north of the "
            f"project origin, turned {rot:+.3f}° to grid north.")
    if math.hypot(x, y) > FAR_M:
        note += f" Check: this is {math.hypot(x, y) / 1000:,.1f} km from the project origin; the coordinate system may be wrong."
    return {"x": round(x, 3), "y": round(y, 3), "rot_deg": round(rot, 4), "source": "map", "note": note}
