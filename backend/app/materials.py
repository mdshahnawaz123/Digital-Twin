"""Material quantities (Quantities (BOQ) → 🧱 Materials), 2026-11-10.

Materials are read from each model's IFC (IfcRelAssociatesMaterial, via the element or its type) in a background
thread and cached per file (data/cache/materials/mat1_<sha>.json): a 100 MB file takes a few seconds.
  IfcMaterialLayerSet(Usage)  each layer: volume = element area × layer thickness (the BOQ area: wall side, slab plan)
  IfcMaterialConstituentSet   each constituent: share = Fraction, or volume = area × its Width (Revit layer quantity);
                              with neither, the element volume goes to "A + B (no share given)" - not split by guess
  IfcMaterial / profile set   the whole element: its volume and area
  none                        "(no material)"
Element areas and volumes are the BOQ ones (app.cost via app.boq.collect), so the totals agree with the BOQ.
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.models import ModelFile

NO_MATERIAL = "(no material)"
_STATE: Dict[int, Dict[str, Any]] = {}   # project_id -> {running, done, total, error, started}
_LOCK = threading.Lock()


def _cache_dir() -> Path:
    from app.config import settings
    d = settings.data_dir / "cache" / "materials"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_file(m: ModelFile) -> Path:
    return _cache_dir() / f"mat1_{m.sha256 or m.id}.json"


def read_ifc_materials(path: str) -> Dict[str, Dict[str, Any]]:
    """{GlobalId: {"kind": layers|constituents|single|none, "parts": [[name, thickness_m|None, fraction|None]]}}."""
    import ifcopenshell
    import ifcopenshell.util.element as ue
    import ifcopenshell.util.unit as uu

    f = ifcopenshell.open(path)
    scale = uu.calculate_unit_scale(f) or 1.0
    out: Dict[str, Dict[str, Any]] = {}
    for el in f.by_type("IfcElement"):
        if el.is_a("IfcOpeningElement") or el.is_a("IfcVirtualElement"):
            continue
        try:
            m = ue.get_material(el, should_skip_usage=True)
        except Exception:  # noqa: BLE001
            m = None
        if m is None:
            out[el.GlobalId] = {"kind": "none", "parts": []}
            continue
        if m.is_a("IfcMaterialLayerSet"):
            parts = [[(ly.Material.Name if ly.Material else None) or "(unnamed)", float(ly.LayerThickness or 0) * scale, None]
                     for ly in (m.MaterialLayers or [])]
            out[el.GlobalId] = {"kind": "layers", "parts": parts}
        elif m.is_a("IfcMaterialConstituentSet"):
            widths = _constituent_widths(el, scale)
            parts = []
            for c in (m.MaterialConstituents or []):
                nm = (c.Material.Name if c.Material else None) or c.Name or "(unnamed)"
                key = c.Name or nm
                parts.append([nm, widths.get(key) if key in widths else widths.get(nm), float(c.Fraction) if getattr(c, "Fraction", None) else None])
            out[el.GlobalId] = {"kind": "constituents", "parts": parts}
        elif m.is_a("IfcMaterialProfileSet"):
            names = [(p.Material.Name if p.Material else None) or "(unnamed)" for p in (m.MaterialProfiles or [])]
            out[el.GlobalId] = {"kind": "single", "parts": [[names[0] if names else "(unnamed)", None, None]]}
        elif m.is_a("IfcMaterialList"):
            names = [x.Name or "(unnamed)" for x in (m.Materials or [])]
            out[el.GlobalId] = {"kind": "constituents", "parts": [[n, None, None] for n in names]}
        elif m.is_a("IfcMaterial"):
            out[el.GlobalId] = {"kind": "single", "parts": [[m.Name or "(unnamed)", None, None]]}
        else:
            out[el.GlobalId] = {"kind": "none", "parts": []}
    return out


def _constituent_widths(el, scale: float) -> Dict[str, float]:
    """Revit writes a layer's width as IfcPhysicalComplexQuantity(Name=constituent) > IfcQuantityLength(Width)."""
    widths: Dict[str, float] = {}
    for rel in getattr(el, "IsDefinedBy", None) or []:
        qs = getattr(rel, "RelatingPropertyDefinition", None)
        if qs is None or not qs.is_a("IfcElementQuantity"):
            continue
        for q in qs.Quantities or []:
            if q.is_a("IfcPhysicalComplexQuantity"):
                for sub in q.HasQuantities or []:
                    if sub.is_a("IfcQuantityLength") and (sub.Name or "").lower() in ("width", "thickness"):
                        widths[q.Name] = float(sub.LengthValue) * scale
    return widths


# ------------------------------------------------------------------ background preparation
def status(db: Session, project_id: int) -> Dict[str, Any]:
    models = _models(db, project_id)
    ready = sum(1 for m in models if _cache_file(m).exists())
    st = _STATE.get(project_id, {})
    return {"models": len(models), "ready": ready, "running": bool(st.get("running")), "error": st.get("error"),
            "current": st.get("current")}


def _models(db: Session, project_id: int) -> List[ModelFile]:
    return db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).order_by(ModelFile.id).all()


def prepare(db: Session, project_id: int, background: bool = True) -> Dict[str, Any]:
    from app.unit_rules import resolve_ifc_path
    jobs: List[Tuple[str, Path, str]] = []
    for m in _models(db, project_id):
        cf = _cache_file(m)
        if not cf.exists():
            p = resolve_ifc_path(m)
            jobs.append((m.name, cf, str(p) if p else ""))
    with _LOCK:
        st = _STATE.setdefault(project_id, {})
        if st.get("running") or not jobs:
            return status(db, project_id)
        st.update({"running": True, "error": None, "started": time.time()})

    def work():
        errors = []
        try:
            for name, cf, path in jobs:
                _STATE[project_id]["current"] = name
                if not path:
                    errors.append(f"{name}: IFC file not found")
                    continue
                try:
                    data = read_ifc_materials(path)
                    tmp = cf.with_suffix(".tmp")
                    tmp.write_text(json.dumps(data), encoding="utf-8")
                    tmp.replace(cf)
                except Exception as e:  # noqa: BLE001 - one bad file does not stop the rest
                    errors.append(f"{name}: {type(e).__name__}")
        finally:
            _STATE[project_id].update({"running": False, "current": None, "error": "; ".join(errors)[:500] or None})

    if background:
        threading.Thread(target=work, name=f"materials-{project_id}", daemon=True).start()
    else:
        work()
    return status(db, project_id)


def _load(models: List[ModelFile]) -> Tuple[Dict[Tuple[int, str], Dict[str, Any]], List[str]]:
    out, missing = {}, []
    for m in models:
        cf = _cache_file(m)
        if not cf.exists():
            missing.append(m.name)
            continue
        try:
            for gid, v in json.loads(cf.read_text(encoding="utf-8")).items():
                out[(m.id, gid)] = v
        except ValueError:
            missing.append(m.name)
    return out, missing


# ------------------------------------------------------------------ quantities by material and assemblies
def _shares(info: Optional[Dict[str, Any]], area: Optional[float], volume: Optional[float]) -> List[Tuple[str, Optional[float], Optional[float], Optional[float]]]:
    """[(material, thickness_m, area_m2, volume_m3)] for one element."""
    if not info or info["kind"] == "none" or not info["parts"]:
        return [(NO_MATERIAL, None, area, volume)]
    parts = info["parts"]
    if info["kind"] == "single":
        return [(parts[0][0], None, area, volume)]
    if info["kind"] == "layers":
        return [(n, t, area, (area * t) if (area is not None and t) else None) for n, t, _f in parts]
    # constituents
    if all(f for _n, _t, f in parts):
        return [(n, t, area, (volume * f) if volume is not None else None) for n, t, f in parts]
    if all(t for _n, t, _f in parts):
        return [(n, t, area, (area * t) if area is not None else None) for n, t, _f in parts]
    return [(" + ".join(dict.fromkeys(n for n, _t, _f in parts)) + " (no share given)", None, area, volume)]


def summary(db: Session, project_id: int, building: Optional[str] = None, keep_items: bool = False) -> Dict[str, Any]:
    from app.boq import collect
    data = collect(db, project_id, building)
    mats, missing = _load(_models(db, project_id))
    by_mat: Dict[str, Dict[str, Any]] = {}
    assemblies: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for r in data["rows"]:
        if r["source"] == "count only":
            continue
        info = mats.get((r["model_id"], r["global_id"]))
        if info is None and missing:
            continue  # model not read yet
        shares = _shares(info, r["area"], r["volume"])
        for name, t, a, v in shares:
            b = by_mat.setdefault(name, {"material": name, "elements": 0, "area": 0.0, "volume": 0.0, "no_volume": 0,
                                         "sections": defaultdict(float), "items": [] if keep_items else None})
            b["elements"] += 1
            b["area"] += a or 0.0
            if v is None:
                b["no_volume"] += 1
            else:
                b["volume"] += v
                b["sections"][r["section"]] += v
            if keep_items:
                b["items"].append((r["model_id"], r["global_id"]))
        if info and (info["kind"] == "layers" or (info["kind"] == "constituents" and len(info["parts"]) > 1)):
            key = (r["section"], r["type"])
            asm = assemblies.setdefault(key, {"section": r["section"], "type": r["type"], "elements": 0, "area": 0.0,
                                              "layers": [[n, round(t * 1000, 1) if t else None] for n, t, _f in info["parts"]]})
            asm["elements"] += 1
            asm["area"] += r["area"] or 0.0
    rows = []
    for b in sorted(by_mat.values(), key=lambda x: -(x["volume"] or 0)):
        rows.append({**{k: v for k, v in b.items() if k not in ("sections", "items")}, "area": round(b["area"], 2), "volume": round(b["volume"], 3),
                     "sections": {k: round(v, 3) for k, v in sorted(b["sections"].items(), key=lambda kv: -kv[1])},
                     **({"items": b["items"]} if keep_items else {})})
    asm_rows = []
    for a in sorted(assemblies.values(), key=lambda x: (x["section"], x["type"])):
        total = sum(t for _n, t in a["layers"] if t) if all(t for _n, t in a["layers"]) else None
        asm_rows.append({**a, "area": round(a["area"], 2), "total_mm": round(total, 1) if total else None})
    return {"materials": rows, "assemblies": asm_rows, "missing_models": missing, "elements": len(data["rows"])}


def material_items(db: Session, project_id: int, material: str, building: Optional[str] = None) -> Dict[str, List[str]]:
    s = summary(db, project_id, building, keep_items=True)
    row = next((m for m in s["materials"] if m["material"] == material), None)
    models: Dict[str, List[str]] = {}
    for mid, gid in (row["items"] if row else []):
        models.setdefault(str(mid), []).append(gid)
    return models


def xlsx(db: Session, project_id: int, building: Optional[str] = None) -> bytes:
    import io
    import openpyxl
    from openpyxl.styles import Font, PatternFill
    from app.models import Project
    s = summary(db, project_id, building)
    p = db.get(Project, project_id)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Materials"
    ws["A1"] = f"Material quantities · {p.name if p else ''}" + (f" · {building}" if building else "")
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Layer volume = element area × layer thickness; single material = element volume. "
                "'(no share given)': the model names several materials without their shares." +
                (f" Not read yet: {', '.join(s['missing_models'])}." if s["missing_models"] else ""))
    head = PatternFill("solid", fgColor="E2E8F0")
    ws.append([])
    ws.append(["Material", "Elements", "Area m²", "Volume m³", "Elements without volume", "Volume by section"])
    for c in ws[4]:
        c.font, c.fill = Font(bold=True), head
    for m in s["materials"]:
        ws.append([m["material"], m["elements"], m["area"], m["volume"], m["no_volume"],
                   "; ".join(f"{k} {v:,.2f}" for k, v in m["sections"].items())])
    try:
        from app.carbon import HONESTY_NOTICE, SOURCE

        ws.append([])
        ws.append(["Embodied carbon methodology (A1–A3, indicative, not certified):", HONESTY_NOTICE])
        ws.append(["Published factor sources:", SOURCE])
    except Exception:  # noqa: BLE001
        pass
    ws.column_dimensions["A"].width = 48
    ws.column_dimensions["F"].width = 70
    wa = wb.create_sheet("Assemblies")
    wa.append(["Section", "Type (Family: Type)", "Elements", "Area m²", "Total thickness mm", "Layers (material thickness mm)"])
    for c in wa[1]:
        c.font, c.fill = Font(bold=True), head
    for a in s["assemblies"]:
        wa.append([a["section"], a["type"], a["elements"], a["area"], a["total_mm"],
                   " | ".join(f"{n} {t:g}" if t else n for n, t in a["layers"])])
    wa.column_dimensions["B"].width = 46
    wa.column_dimensions["F"].width = 90
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
