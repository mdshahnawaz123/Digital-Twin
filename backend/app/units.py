"""Length / area unit of an uploaded IFC model, read from its header (read-only, cached in memory).

Property values in IFC are stored in the file's project units (Revit exports usually use millimetres for length
and square metres for area). The viewer needs those factors to show every value in metres / m².
The original IFC is scanned as text (units are declared near the start of the file), so no 100 MB parse is needed
and nothing is written to the database.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Dict, Tuple

SI_PREFIX = {
    "EXA": 1e18, "PETA": 1e15, "TERA": 1e12, "GIGA": 1e9, "MEGA": 1e6, "KILO": 1e3, "HECTO": 1e2, "DECA": 1e1,
    "DECI": 1e-1, "CENTI": 1e-2, "MILLI": 1e-3, "MICRO": 1e-6, "NANO": 1e-9,
}
_SI = re.compile(rb"IFCSIUNIT\(\*,\.(LENGTHUNIT|AREAUNIT)\.,(?:\.([A-Z]+)\.|\$),\.(METRE|SQUARE_METRE)\.\)")
_CONV = re.compile(rb"IFCCONVERSIONBASEDUNIT\(#\d+,\.(LENGTHUNIT|AREAUNIT)\.,'([^']*)'")
_FOOT = {b"FOOT": (0.3048, 0.09290304), b"INCH": (0.0254, 0.00064516)}

_cache: Dict[Tuple[str, float], Tuple[float, float]] = {}
_lock = threading.Lock()


def scan_units(data: bytes) -> Tuple[float, float]:
    """Return (length_to_m, area_to_m2) from IFC text; defaults (1.0, 1.0)."""
    length, area = 1.0, 1.0
    for kind, prefix, _base in _SI.findall(data):
        factor = SI_PREFIX.get(prefix.decode(), 1.0) if prefix else 1.0
        if kind == b"LENGTHUNIT":
            length = factor
        else:
            area = factor * factor
    for kind, name in _CONV.findall(data):
        for key, (lf, af) in _FOOT.items():
            if key in name.upper():
                if kind == b"LENGTHUNIT":
                    length = lf
                else:
                    area = af
    return length, area


def model_units(ifc_path: str | None) -> Tuple[float, float]:
    """(length_to_m, area_to_m2) for a stored model IFC file; (1.0, 1.0) if unknown."""
    if not ifc_path:
        return 1.0, 1.0
    p = Path(ifc_path)
    try:
        key = (str(p.resolve()), p.stat().st_mtime)
    except OSError:
        return 1.0, 1.0
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        with open(p, "rb") as f:
            head = f.read(8 * 1024 * 1024)
        result = scan_units(head)
    except OSError:
        result = (1.0, 1.0)
    with _lock:
        _cache[key] = result
    return result
