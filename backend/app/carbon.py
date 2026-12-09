"""Embodied carbon (A1–A3, product stage) from measured model quantities and published factors.

Factors are the ICE database v3.0 values (Circular Ecology / University of Bath, 2019) as tabulated in the
Institution of Structural Engineers' "How to calculate embodied carbon" guide (2020, Table 2). Only materials with
both a published factor and a sourced density are calculated:

- in-situ concrete: the chosen ICE v3 mix (default C32/40 with 25% GGBS), 2400 kg/m³ (the IStructE guide's figure);
- reinforcement: ICE v3 worldwide rebar, at the IStructE guide's 90 kg per m³ of concrete. That rate is an assumption
  for a typical reinforced frame, shown on its own line so it can be judged;
- structural steel: ICE v3 worldwide sections, 7850 kg/m³ (EN 1991-1-1 Annex A, steel 77–78.5 kN/m³).

Everything else (masonry, blockwork, glass, aluminium, finishes, MEP) is counted but not calculated: either no
factor was verified for it or no density for converting the model's volume to mass. Glass and aluminium in
particular are left out until a verified ICE value is entered. The material of an element comes from the model's
material assignments (Materials panel → Prepare); until those are read, slabs, beams, columns and footings are
assumed to be concrete, and that is reported.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

SOURCE = ("ICE database v3.0 (Circular Ecology, 2019), as tabulated in IStructE, 'How to calculate embodied carbon' "
          "(2020), Table 2. A1–A3 only (no transport, construction, use or end of life).")

# ICE v3 in-situ concrete mixes (kgCO2e/kg), IStructE guide Table 2
CONCRETE_MIXES = {
    "C32/40, 25% GGBS": 0.120,
    "C32/40, 50% GGBS": 0.089,
    "C32/40, 75% GGBS": 0.063,
    "C40/50, 25% GGBS": 0.138,
    "C40/50, 50% GGBS": 0.102,
    "C40/50, 75% GGBS": 0.072,
}
DEFAULT_MIX = "C32/40, 25% GGBS"
CONCRETE_DENSITY = 2400.0       # kg/m³, IStructE guide worked example
REBAR_FACTOR = 1.99             # kgCO2e/kg, ICE v3 reinforcement bar, worldwide
REBAR_RATE = 90.0               # kg per m³ of concrete, IStructE guide worked example (incl. laps)
STEEL_FACTOR = 1.55             # kgCO2e/kg, ICE v3 structural sections, worldwide
STEEL_DENSITY = 7850.0          # kg/m³, EN 1991-1-1 Annex A (77–78.5 kN/m³)

STRUCTURAL_CLASSES = {"IfcSlab", "IfcBeam", "IfcColumn", "IfcFooting", "IfcPile"}

CONCRETE_WORDS = ("concrete", "beton", "béton", "precast", "in situ", "insitu", "c30", "c32", "c35", "c40", "c45", "c50",
                  "rc ", "rcc", "screed")
STEEL_WORDS = ("steel", "s275", "s355", "metal deck", "rebar")


def material_class(name: Optional[str]) -> Optional[str]:
    n = f" {(name or '').lower()} "
    if any(w in n for w in ("stainless",)):
        return None  # different factor; not verified here
    if any(w in n for w in STEEL_WORDS):
        return "steel"
    if any(w in n for w in CONCRETE_WORDS) and "block" not in n and "lightweight" not in n:
        return "concrete"
    return None


def compute(db, project_id: int, mix: str = DEFAULT_MIX) -> Dict[str, Any]:
    from app.cost import element_quantities
    from app.materials import _load, _models, _shares

    if mix not in CONCRETE_MIXES:
        raise ValueError(f"Unknown concrete mix '{mix}'. Choose one of: {', '.join(CONCRETE_MIXES)}")
    conc_per_m3 = CONCRETE_DENSITY * CONCRETE_MIXES[mix]
    rebar_per_m3 = REBAR_RATE * REBAR_FACTOR
    steel_per_m3 = STEEL_DENSITY * STEEL_FACTOR

    mats, missing = _load(_models(db, project_id))
    items = element_quantities(db, project_id)
    cats = {
        "Concrete (in situ)": {"per": "m³", "factor": round(conc_per_m3, 1),
                               "source": f"ICE v3 {mix}: {CONCRETE_MIXES[mix]} kgCO2e/kg × {CONCRETE_DENSITY:g} kg/m³"},
        "Reinforcement (assumed rate)": {"per": "m³ of concrete", "factor": round(rebar_per_m3, 1),
                                         "source": f"ICE v3 rebar worldwide {REBAR_FACTOR} kgCO2e/kg × {REBAR_RATE:g} kg per m³ of concrete (assumed)"},
        "Structural steel": {"per": "m³", "factor": round(steel_per_m3, 1),
                             "source": f"ICE v3 sections worldwide {STEEL_FACTOR} kgCO2e/kg × {STEEL_DENSITY:g} kg/m³"},
    }
    by_cat = {k: {"quantity": 0.0, "kg_co2e": 0.0, "count": 0, "unmeasured": 0} for k in cats}
    by_bldg: Dict[str, float] = defaultdict(float)
    slab_area = 0.0
    not_covered = 0
    assumed = 0
    by_material_elements = 0

    def add(cat: str, volume: Optional[float], bldg: str):
        row = by_cat[cat]
        row["count"] += 1
        if not volume or volume <= 0:
            row["unmeasured"] += 1
            return
        kg = volume * cats[cat]["factor"]
        row["quantity"] += volume
        row["kg_co2e"] += kg
        by_bldg[bldg] += kg

    for it in items:
        t = str(it.get("ifc_type") or "")
        if t == "IfcSlab":
            slab_area += float(it.get("area") or 0.0)
        bldg = str(it.get("series") or "Building")
        key = (it.get("model_id"), it.get("global_id"))
        info = mats.get(key)
        shares = []
        if info is not None and info.get("kind") != "none":
            for name, _t, _a, v in _shares(info, it.get("area"), it.get("volume")):
                c = material_class(name)
                if c:
                    shares.append((c, v))
            if shares:
                by_material_elements += 1
        elif t in STRUCTURAL_CLASSES and (info is None or info.get("kind") == "none"):
            shares = [("concrete", it.get("volume"))]
            assumed += 1
        if not shares:
            not_covered += 1
            continue
        for c, v in shares:
            if c == "concrete":
                add("Concrete (in situ)", v, bldg)
                add("Reinforcement (assumed rate)", v, bldg)
            else:
                add("Structural steel", v, bldg)

    total_kg = round(sum(v["kg_co2e"] for v in by_cat.values()), 1)
    gfa = round(slab_area, 1) if slab_area > 0 else None
    rows = [{"category": k, "count": v["count"], "unmeasured": v["unmeasured"], "quantity": round(v["quantity"], 2),
             "unit": cats[k]["per"], "factor_kg_per_unit": cats[k]["factor"], "factor_source": cats[k]["source"],
             "kg_co2e": round(v["kg_co2e"], 1), "tonnes_co2e": round(v["kg_co2e"] / 1000.0, 2),
             "share_pct": round(v["kg_co2e"] / total_kg * 100.0, 1) if total_kg > 0 else 0.0}
            for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]["kg_co2e"]) if v["count"]]
    bldgs = [{"building": b, "kg_co2e": round(kg, 1), "tonnes_co2e": round(kg / 1000.0, 2),
              "share_pct": round(kg / total_kg * 100.0, 1) if total_kg > 0 else 0.0}
             for b, kg in sorted(by_bldg.items(), key=lambda kv: -kv[1])]
    basis = (f"{SOURCE} Calculated: in-situ concrete ({mix}), reinforcement at an assumed {REBAR_RATE:g} kg/m³, structural "
             "steel. Not calculated (no verified factor or density): masonry, blocks, glass, aluminium, finishes, MEP.")
    notes: List[str] = []
    if assumed:
        notes.append(f"{assumed} slab / beam / column / footing elements have no material read yet and are assumed to be concrete "
                     "(Materials panel → Prepare reads the real materials).")
    if missing:
        notes.append("Materials not prepared yet for: " + ", ".join(missing))
    return {
        "project_id": project_id, "indicative": True, "scope": "A1–A3", "factors_basis": basis, "source": SOURCE,
        "concrete_mix": mix, "concrete_mixes": list(CONCRETE_MIXES),
        "total_kg_co2e": total_kg, "total_tonnes_co2e": round(total_kg / 1000.0, 2),
        "gfa_m2": gfa, "gfa_basis": "sum of measured slab areas" if gfa else "no measured slab area",
        "intensity_kg_co2e_per_m2": round(total_kg / gfa, 1) if gfa else None,
        "elements_not_covered": not_covered, "elements_unmeasured": sum(v["unmeasured"] for v in by_cat.values()),
        "elements_by_material": by_material_elements, "elements_assumed_concrete": assumed,
        "by_category": rows, "by_building": bldgs, "notes": notes,
    }
