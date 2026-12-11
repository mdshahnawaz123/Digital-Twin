"""Build backend/app/demo_assets/duplex/demo_manifest.json from the two Duplex Apartment IFC models.

The web version's demo project (app/demo_project.py) reads this file, so seeding a demo for a new user needs no
geometry work on the server. Everything here is measured from the models:
- bounding boxes (world coordinates, metres) of a few elements used by the sample issues and the FM asset;
- room centres on Level 1 of home A, for the saved walk tour;
- overlaps between MEP pipes / ducts and architecture walls / slabs, found by intersecting the elements' bounding
  boxes (an approximate clash check: an overlap deeper than MIN_DEPTH on all three axes counts).

Run:  python tools/build_duplex_demo.py      (needs ifcopenshell and numpy, both in backend/requirements.txt)
"""
from __future__ import annotations

import hashlib
import json
import multiprocessing
from pathlib import Path

import ifcopenshell
import ifcopenshell.geom
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "backend" / "app" / "demo_assets" / "duplex"
ARCH = ASSETS / "Duplex_A_20110907.ifc"
MEP = ASSETS / "Duplex_MEP_20110907.ifc"
OUT = ASSETS / "demo_manifest.json"

MIN_DEPTH = 0.02          # metres: overlaps thinner than this on any axis are touching, not clashing
MAX_CLASHES = 6
ARCH_HOSTS = ("IfcWallStandardCase", "IfcWall", "IfcSlab", "IfcBeam")


def _boxes(path: Path, types) -> dict:
    model = ifcopenshell.open(str(path))
    settings = ifcopenshell.geom.settings()
    settings.set("use-world-coords", True)
    elems = [e for t in types for e in model.by_type(t)]
    out = {}
    it = ifcopenshell.geom.iterator(settings, model, max(1, multiprocessing.cpu_count()), include=elems)
    if it.initialize():
        while True:
            shape = it.get()
            verts = np.array(shape.geometry.verts).reshape(-1, 3)
            if len(verts):
                e = model.by_id(shape.id)
                out[e.GlobalId] = {"ifc_type": e.is_a(), "name": e.Name, "long_name": getattr(e, "LongName", None),
                                   "min": [round(v, 4) for v in verts.min(0)], "max": [round(v, 4) for v in verts.max(0)]}
            if not it.next():
                break
    return out


def _centre(b: dict) -> list:
    return [round((a + c) / 2, 4) for a, c in zip(b["min"], b["max"])]


def main() -> None:
    arch = _boxes(ARCH, ARCH_HOSTS + ("IfcDoor", "IfcSpace"))
    mep = _boxes(MEP, ("IfcFlowSegment",))

    # Overlaps between MEP segments and architecture hosts (one per host element, deepest first)
    found = []
    for mg, m in mep.items():
        for ag, a in arch.items():
            if a["ifc_type"] not in ARCH_HOSTS:
                continue
            lo = np.maximum(m["min"], a["min"])
            hi = np.minimum(m["max"], a["max"])
            depth = hi - lo
            if (depth > MIN_DEPTH).all():
                found.append((float(np.prod(depth)), float(depth.min()), ag, mg, ((lo + hi) / 2).round(4).tolist()))
    found.sort(reverse=True)
    clashes, used = [], set()
    for vol, depth, ag, mg, point in found:
        if ag in used or mg in used:
            continue
        used.update((ag, mg))
        a, m = arch[ag], mep[mg]
        clashes.append({"arch_global_id": ag, "arch_type": a["ifc_type"], "arch_name": a["name"],
                        "mep_global_id": mg, "mep_name": m["name"], "point": point, "depth_m": round(depth, 3),
                        "overlap_m3": round(vol, 4)})
        if len(clashes) >= MAX_CLASHES:
            break

    spaces = {g: b for g, b in arch.items() if b["ifc_type"] == "IfcSpace"}
    by_name = {b["name"]: dict(b, global_id=g) for g, b in spaces.items()}
    tour_rooms = [r for r in ("A101", "A102", "A103") if r in by_name]

    doors = sorted(((g, b) for g, b in arch.items() if b["ifc_type"] == "IfcDoor"), key=lambda gb: gb[1]["name"] or "")
    slabs = sorted(((g, b) for g, b in arch.items() if b["ifc_type"] == "IfcSlab" and "Floor" in (b["name"] or "")),
                   key=lambda gb: -gb[1]["max"][2])
    door_g, door_b = doors[0]
    slab_g, slab_b = slabs[0]

    manifest = {
        "source": "BSI (2020) \"Duplex Apartment Test Files,\" buildingSMART International (CC BY 4.0)",
        "coordinates": "IFC world coordinates in metres (x east, y north, z up)",
        "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ARCH, MEP)},
        "clash_check": {"method": "bounding-box overlap between MEP segments and architecture walls, slabs and beams",
                        "min_depth_m": MIN_DEPTH, "clashes": clashes},
        "elements": {
            "door": {"global_id": door_g, "name": door_b["name"], "centre": _centre(door_b)},
            "slab": {"global_id": slab_g, "name": slab_b["name"], "centre": _centre(slab_b)},
        },
        "tour_rooms": [{"name": r, "long_name": by_name[r]["long_name"], "global_id": by_name[r]["global_id"],
                        "centre": _centre(by_name[r]), "floor_z": by_name[r]["min"][2]} for r in tour_rooms],
        "model_box": {"min": np.min([b["min"] for b in arch.values()], 0).round(4).tolist(),
                      "max": np.max([b["max"] for b in arch.values()], 0).round(4).tolist()},
    }
    OUT.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} with {len(clashes)} clashes")


if __name__ == "__main__":
    main()
