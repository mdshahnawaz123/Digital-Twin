"""Embodied carbon (A1–A3, product stage) from measured model quantities and published factors.

Factors are the ICE Database v3.0 values (Circular Ecology / University of Bath, Nov 2019), supplemented by
IStructE "How to calculate embodied carbon" (2020, Table 2) and standard material densities from EN 1991-1-1:2002
Annex A. Only materials with both a verified published factor and a sourced density are calculated:

- In-situ concrete: chosen ICE v3.0 mix (default C32/40 with 25% GGBS), 2400 kg/m³ (IStructE 2020 worked example);
- Reinforcement: ICE v3.0 worldwide rebar (1.99 kgCO2e/kg), at the IStructE 2020 guide's 90 kg/m³ of concrete (shown
  on its own line as an explicit assumption);
- Structural steel: ICE v3.0 worldwide sections (1.55 kgCO2e/kg), 7850 kg/m³ (EN 1991-1-1:2002 Annex A Table A.4);
- Float glass: ICE v3.0 Glass, General (Float) (1.44 kgCO2e/kg), 2500 kg/m³ (EN 1991-1-1:2002 Annex A Table A.6);
- Aluminium (general, worldwide): ICE v3.0 Aluminium, General — Worldwide (13.10 kgCO2e/kg, ~31% recycled content;
  European mix ~6.67 kgCO2e/kg), 2700 kg/m³ (EN 1991-1-1:2002 Annex A Table A.4) — applied ONLY where the model gives
  profile or material volume (never guessed from glass area);
- Aluminium (extruded profile, worldwide): ICE v3.0 Aluminium, Extruded Profile — Worldwide (13.18 kgCO2e/kg, ~31%
  recycled content; European mix ~6.83 kgCO2e/kg), 2700 kg/m³ (EN 1991-1-1:2002 Annex A Table A.4) — applied ONLY where
  the model gives profile or material volume (never guessed from glass area). Anodised aluminium has no separate
  universal surcharge in ICE v3.0 and is left counted, not calculated (requires supplier EPD);
- Clay brick: ICE v3.0 Brick, General Clay Brick (0.213 kgCO2e/kg, UK BDA generic average), 1800 kg/m³
  (EN 1991-1-1:2002 Annex A Table A.2);

Everything else (double-glazed units, concrete block of any density, stainless steel, anodised aluminium without EPD,
timber, gypsum, finishes, MEP) is counted, not calculated. T-037: the double-glazing and concrete-block factors used
before could not be traced to a row of the published ICE v3.0 workbook, so they were withdrawn rather than kept
unverified; add them back only with the workbook sheet and row cited beside the value.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from app.models import ModelFile, PropertyRecord

SOURCE = (
    "ICE database v3.0 (Circular Ecology / University of Bath, Nov 2019), IStructE 'How to calculate embodied carbon' "
    "(2020, Table 2), and EN 1991-1-1:2002 Annex A (densities). "
    "A1–A3 product stage only (no transport, construction, use or end of life); not a whole-life assessment; not certified."
)

HONESTY_NOTICE = (
    "Indicative A1–A3 product-stage embodied carbon only — not a whole-life carbon assessment and not certified. "
    "Based on generic published factors (ICE v3.0 / IStructE); supplier EPDs should be used for formal submissions."
)

METHODOLOGY_SOURCES = [
    "ICE Database v3.0 (Circular Ecology / University of Bath, November 2019), Modules A1–A3.",
    "IStructE, 'How to calculate embodied carbon' (2020), Table 2 & worked example (concrete mixes, 2400 kg/m³ concrete density, 90 kg/m³ rebar rate).",
    "EN 1991-1-1:2002 Annex A (Tables A.2, A.4, A.6): densities for structural steel (7850 kg/m³), aluminium (2700 kg/m³), float glass (2500 kg/m³), and clay brick masonry (1800 kg/m³).",
]

# ICE v3.0 in-situ concrete mixes (kgCO2e/kg), IStructE guide (2020) Table 2
CONCRETE_MIXES = {
    "C32/40, 25% GGBS": 0.120,
    "C32/40, 50% GGBS": 0.089,
    "C32/40, 75% GGBS": 0.063,
    "C40/50, 25% GGBS": 0.138,
    "C40/50, 50% GGBS": 0.102,
    "C40/50, 75% GGBS": 0.072,
}
DEFAULT_MIX = "C32/40, 25% GGBS"
CONCRETE_DENSITY = 2400.0            # kg/m³, IStructE guide (2020) worked example
REBAR_FACTOR = 1.99                  # kgCO2e/kg, ICE v3.0 reinforcement bar, worldwide
REBAR_RATE = 90.0                    # kg per m³ of concrete, IStructE guide (2020) worked example (incl. laps)
STEEL_FACTOR = 1.55                  # kgCO2e/kg, ICE v3.0 structural sections, worldwide
STEEL_DENSITY = 7850.0               # kg/m³, EN 1991-1-1:2002 Annex A Table A.4 (77–78.5 kN/m³)

# T-024: New published ICE v3.0 factors + sourced densities
FLOAT_GLASS_FACTOR = 1.44            # kgCO2e/kg, ICE v3.0 Glass, General (Float), A1–A3
GLASS_DENSITY = 2500.0               # kg/m³, EN 1991-1-1:2002 Annex A Table A.6 (glass in sheets, 25.0 kN/m³)

ALUMINIUM_GENERAL_FACTOR = 13.10     # kgCO2e/kg, ICE v3.0 Aluminium, General — Worldwide (~31% recycled content)
ALUMINIUM_EXTRUDED_FACTOR = 13.18    # kgCO2e/kg, ICE v3.0 Aluminium, Extruded Profile — Worldwide (~31% recycled content)
ALUMINIUM_DENSITY = 2700.0           # kg/m³, EN 1991-1-1:2002 Annex A Table A.4 (aluminium, 27.0 kN/m³)

CLAY_BRICK_FACTOR = 0.213            # kgCO2e/kg, ICE v3.0 Brick, General Clay Brick (UK BDA average), A1–A3
CLAY_BRICK_DENSITY = 1800.0          # kg/m³, EN 1991-1-1:2002 Annex A Table A.2 (clay masonry units, 18.0 kN/m³)


STRUCTURAL_CLASSES = {"IfcSlab", "IfcBeam", "IfcColumn", "IfcFooting", "IfcPile"}
GLAZING_CLASSES = {"IfcWindow", "IfcPlate", "IfcCurtainWall"}

CONCRETE_WORDS = (
    "concrete", "beton", "béton", "precast", "in situ", "insitu",
    "c30", "c32", "c35", "c40", "c45", "c50", "rc ", "rcc", "screed",
)
STEEL_WORDS = ("steel", "s275", "s355", "metal deck", "rebar")
DOUBLE_GLAZING_WORDS = ("double glaz", "double-glaz", "dgu", "igu", "insulated glass", "insulated glaz", "triple glaz")
GLASS_WORDS = ("glass", "glazing", "glaze", "float glass")
ALUMINIUM_WORDS = ("aluminium", "aluminum", "alumin")
ALUMINIUM_EXTRUDED_WORDS = ("extrud", "mullion", "transom", "curtain wall frame", "window frame", "profile")
CLAY_BRICK_WORDS = ("clay brick", "facing brick", "common brick", "engineering brick", "brickwork", "brick")
CONCRETE_BLOCK_WORDS = ("concrete block", "blockwork", "cmu", "masonry block", "solid block", "hollow block", "dense block")
EXCLUDED_BLOCK_WORDS = ("aac", "aerated", "autoclaved", "lightweight", "aircrete", "thermalite", "glass block")


def factor_table(mix: str = DEFAULT_MIX) -> List[Dict[str, Any]]:
    """Structured citation table of every active A1–A3 embodied carbon factor."""
    conc_val = CONCRETE_MIXES.get(mix, CONCRETE_MIXES[DEFAULT_MIX])
    return [
        {
            "key": "concrete",
            "category": "Concrete (in situ)",
            "value": conc_val,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": CONCRETE_DENSITY,
            "factor_kg_per_m3": round(CONCRETE_DENSITY * conc_val, 1),
            "source": f"ICE v3.0 (Circular Ecology, Nov 2019) via IStructE (2020) Table 2 — {mix}",
            "density_source": "IStructE (2020) worked example (2400 kg/m³)",
            "notes": "C32/40 and C40/50 mixes with 25% / 50% / 75% GGBS.",
        },
        {
            "key": "rebar",
            "category": "Reinforcement (assumed rate)",
            "value": REBAR_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": None,
            "factor_kg_per_m3": round(REBAR_RATE * REBAR_FACTOR, 1),
            "source": "ICE v3.0 (Nov 2019) — Reinforcement bar, Worldwide",
            "density_source": f"Assumed rate {REBAR_RATE:g} kg/m³ of concrete (IStructE 2020 worked example)",
            "notes": "Shown on its own line so the 90 kg/m³ frame assumption can be judged.",
        },
        {
            "key": "steel",
            "category": "Structural steel",
            "value": STEEL_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": STEEL_DENSITY,
            "factor_kg_per_m3": round(STEEL_DENSITY * STEEL_FACTOR, 1),
            "source": "ICE v3.0 (Nov 2019) — Structural steel sections, Worldwide",
            "density_source": "EN 1991-1-1:2002 Annex A Table A.4 (7850 kg/m³)",
            "notes": "Stainless steel excluded (different factor; requires specific EPD).",
        },
        {
            "key": "float_glass",
            "category": "Float glass",
            "value": FLOAT_GLASS_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": GLASS_DENSITY,
            "factor_kg_per_m3": round(GLASS_DENSITY * FLOAT_GLASS_FACTOR, 1),
            "source": "ICE v3.0 (Circular Ecology, Nov 2019) — Glass, General (Float)",
            "density_source": "EN 1991-1-1:2002 Annex A Table A.6 (2500 kg/m³)",
            "notes": "Applied only to measured glass volume (from quantity sets or layer thickness × area).",
        },
        {
            "key": "aluminium_general",
            "category": "Aluminium (general)",
            "value": ALUMINIUM_GENERAL_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": ALUMINIUM_DENSITY,
            "factor_kg_per_m3": round(ALUMINIUM_DENSITY * ALUMINIUM_GENERAL_FACTOR, 1),
            "source": "ICE v3.0 (Circular Ecology, Nov 2019) — Aluminium, General, Worldwide (~31% recycled content)",
            "density_source": "EN 1991-1-1:2002 Annex A Table A.4 (2700 kg/m³)",
            "notes": "Worldwide mix assumes ~31% recycled content (European mix ~6.67 kgCO2e/kg). Applied only when model gives volume; never guessed from glass area.",
        },
        {
            "key": "aluminium_extruded",
            "category": "Aluminium (extruded profile)",
            "value": ALUMINIUM_EXTRUDED_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": ALUMINIUM_DENSITY,
            "factor_kg_per_m3": round(ALUMINIUM_DENSITY * ALUMINIUM_EXTRUDED_FACTOR, 1),
            "source": "ICE v3.0 (Circular Ecology, Nov 2019) — Aluminium, Extruded Profile, Worldwide (~31% recycled content)",
            "density_source": "EN 1991-1-1:2002 Annex A Table A.4 (2700 kg/m³)",
            "notes": "Worldwide mix assumes ~31% recycled content (European mix ~6.83 kgCO2e/kg). Anodised aluminium is not separated because ICE v3.0 has no standalone anodising surcharge (requires supplier EPD). Applied only when model gives profile/material volume.",
        },
        {
            "key": "clay_brick",
            "category": "Clay brick",
            "value": CLAY_BRICK_FACTOR,
            "unit": "kgCO2e/kg",
            "stage": "A1–A3",
            "density_kg_m3": CLAY_BRICK_DENSITY,
            "factor_kg_per_m3": round(CLAY_BRICK_DENSITY * CLAY_BRICK_FACTOR, 1),
            "source": "ICE v3.0 (Circular Ecology, Nov 2019) — Brick, General Clay Brick (UK BDA average)",
            "density_source": "EN 1991-1-1:2002 Annex A Table A.2 (1800 kg/m³)",
            "notes": "Generic fired clay brick; reclaimed or specialty engineering bricks require specific EPDs.",
        },
    ]


def material_class(name: Optional[str]) -> Optional[str]:
    """Classify an IFC material name into a verified ICE v3.0 carbon class, or None if unverified."""
    n = f" {(name or '').lower()} "
    if not n.strip():
        return None
    # Explicit exclusions: materials with different / unverified factors stay counted, not calculated
    if any(w in n for w in ("stainless", "anodis", "anodiz", "galvanis", "galvaniz", "toughened", "laminated")):
        return None
    if any(w in n for w in EXCLUDED_BLOCK_WORDS):
        return None

    # Concrete block checked BEFORE generic concrete so "Concrete Block 200" is never priced as in-situ concrete.
    # T-037: no traced ICE v3.0 factor -> counted, not calculated.
    if any(w in n for w in CONCRETE_BLOCK_WORDS):
        return None
    if any(w in n for w in CLAY_BRICK_WORDS):
        return "clay_brick"

    # Double glazing checked BEFORE generic float glass so a DGU is never priced as float glass.
    # T-037: no traced ICE v3.0 factor -> counted, not calculated.
    if any(w in n for w in DOUBLE_GLAZING_WORDS):
        return None
    if any(w in n for w in GLASS_WORDS):
        return "float_glass"

    # Aluminium (extruded profile vs general)
    if any(w in n for w in ALUMINIUM_WORDS):
        if any(w in n for w in ALUMINIUM_EXTRUDED_WORDS):
            return "aluminium_extruded"
        return "aluminium_general"

    if any(w in n for w in STEEL_WORDS):
        return "steel"
    if any(w in n for w in CONCRETE_WORDS) and "block" not in n and "lightweight" not in n:
        return "concrete"
    return None


def _quantity_sets_used(db, model_ids: List[int]) -> List[str]:
    """Return sorted quantity-set names present in PropertyRecord for the given models."""
    if not model_ids:
        return []
    qsets = {
        ps
        for (ps,) in db.query(PropertyRecord.pset)
        .filter(
            PropertyRecord.model_id.in_(model_ids),
            PropertyRecord.value_num.isnot(None),
        )
        .distinct()
        if ps
        and (
            ps == "Dimensions"
            or ps == "BaseQuantities"
            or ps.startswith("Qto_")
        )
    }
    return sorted(qsets)


def compute(
    db,
    project_id: int,
    mix: str = DEFAULT_MIX,
    models: Optional[List[ModelFile]] = None,
) -> Dict[str, Any]:
    from app.cost import element_quantities
    from app.materials import NO_MATERIAL, _load, _models, _shares

    if mix not in CONCRETE_MIXES:
        raise ValueError(f"Unknown concrete mix '{mix}'. Choose one of: {', '.join(CONCRETE_MIXES)}")

    target_models = models if models is not None else _models(db, project_id)
    model_ids = [m.id for m in target_models]

    conc_per_m3 = CONCRETE_DENSITY * CONCRETE_MIXES[mix]
    rebar_per_m3 = REBAR_RATE * REBAR_FACTOR
    steel_per_m3 = STEEL_DENSITY * STEEL_FACTOR
    float_glass_per_m3 = GLASS_DENSITY * FLOAT_GLASS_FACTOR
    alu_gen_per_m3 = ALUMINIUM_DENSITY * ALUMINIUM_GENERAL_FACTOR
    alu_ext_per_m3 = ALUMINIUM_DENSITY * ALUMINIUM_EXTRUDED_FACTOR
    brick_per_m3 = CLAY_BRICK_DENSITY * CLAY_BRICK_FACTOR

    mats, missing = _load(target_models)
    items = element_quantities(db, project_id, models=target_models)

    cats = {
        "Concrete (in situ)": {
            "per": "m³",
            "factor": round(conc_per_m3, 1),
            "source": f"ICE v3.0 {mix}: {CONCRETE_MIXES[mix]} kgCO2e/kg × {CONCRETE_DENSITY:g} kg/m³ (IStructE 2020 Table 2)",
        },
        "Reinforcement (assumed rate)": {
            "per": "m³ of concrete",
            "factor": round(rebar_per_m3, 1),
            "source": f"ICE v3.0 rebar worldwide {REBAR_FACTOR} kgCO2e/kg × {REBAR_RATE:g} kg per m³ of concrete (assumed, IStructE 2020)",
        },
        "Structural steel": {
            "per": "m³",
            "factor": round(steel_per_m3, 1),
            "source": f"ICE v3.0 sections worldwide {STEEL_FACTOR} kgCO2e/kg × {STEEL_DENSITY:g} kg/m³ (EN 1991-1-1 Annex A)",
        },
        "Float glass": {
            "per": "m³",
            "factor": round(float_glass_per_m3, 1),
            "source": f"ICE v3.0 float glass {FLOAT_GLASS_FACTOR} kgCO2e/kg × {GLASS_DENSITY:g} kg/m³ (EN 1991-1-1 Annex A)",
        },
        "Aluminium (general)": {
            "per": "m³",
            "factor": round(alu_gen_per_m3, 1),
            "source": f"ICE v3.0 aluminium general worldwide (~31% recycled) {ALUMINIUM_GENERAL_FACTOR} kgCO2e/kg × {ALUMINIUM_DENSITY:g} kg/m³ (EN 1991-1-1 Annex A)",
        },
        "Aluminium (extruded profile)": {
            "per": "m³",
            "factor": round(alu_ext_per_m3, 1),
            "source": f"ICE v3.0 aluminium extruded worldwide (~31% recycled) {ALUMINIUM_EXTRUDED_FACTOR} kgCO2e/kg × {ALUMINIUM_DENSITY:g} kg/m³ (EN 1991-1-1 Annex A)",
        },
        "Clay brick": {
            "per": "m³",
            "factor": round(brick_per_m3, 1),
            "source": f"ICE v3.0 clay brick {CLAY_BRICK_FACTOR} kgCO2e/kg × {CLAY_BRICK_DENSITY:g} kg/m³ (EN 1991-1-1 Annex A)",
        },
    }

    CLASS_TO_CAT = {
        "steel": "Structural steel",
        "float_glass": "Float glass",
        "aluminium_general": "Aluminium (general)",
        "aluminium_extruded": "Aluminium (extruded profile)",
        "clay_brick": "Clay brick",
    }

    by_cat = {k: {"quantity": 0.0, "kg_co2e": 0.0, "count": 0, "unmeasured": 0} for k in cats}
    by_bldg: Dict[str, float] = defaultdict(float)
    unverified_mats: Dict[str, int] = defaultdict(int)
    slab_area = 0.0
    not_covered = 0
    assumed = 0
    by_material_elements = 0
    alu_no_qty = 0
    glass_no_qty = 0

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
                elif name and name != NO_MATERIAL:
                    unverified_mats[name] += 1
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
                if (not v or v <= 0) and c in ("aluminium_general", "aluminium_extruded"):
                    alu_no_qty += 1
                elif (not v or v <= 0) and c == "float_glass":
                    glass_no_qty += 1
                add(CLASS_TO_CAT[c], v, bldg)

    total_kg = round(sum(v["kg_co2e"] for v in by_cat.values()), 1)
    gfa = round(slab_area, 1) if slab_area > 0 else None
    rows = [
        {
            "category": k,
            "count": v["count"],
            "unmeasured": v["unmeasured"],
            "quantity": round(v["quantity"], 3),
            "unit": cats[k]["per"],
            "factor_kg_per_unit": cats[k]["factor"],
            "factor_source": cats[k]["source"],
            "kg_co2e": round(v["kg_co2e"], 1),
            "tonnes_co2e": round(v["kg_co2e"] / 1000.0, 2),
            "share_pct": round(v["kg_co2e"] / total_kg * 100.0, 1) if total_kg > 0 else 0.0,
        }
        for k, v in sorted(by_cat.items(), key=lambda kv: -kv[1]["kg_co2e"])
        if v["count"]
    ]
    bldgs = [
        {
            "building": b,
            "kg_co2e": round(kg, 1),
            "tonnes_co2e": round(kg / 1000.0, 2),
            "share_pct": round(kg / total_kg * 100.0, 1) if total_kg > 0 else 0.0,
        }
        for b, kg in sorted(by_bldg.items(), key=lambda kv: -kv[1])
    ]
    qsets_used = _quantity_sets_used(db, model_ids)
    basis = (
        f"{SOURCE} Calculated: in-situ concrete ({mix}), reinforcement at an assumed {REBAR_RATE:g} kg/m³, "
        "structural steel, float glass, aluminium (general & extruded, worldwide ~31% recycled) and clay brick. "
        "Not calculated (no traced factor or density — counted only): double-glazed units, concrete block, "
        "stainless steel, anodised aluminium without EPD, finishes, timber, MEP."
    )
    notes: List[str] = [HONESTY_NOTICE]
    if assumed:
        notes.append(
            f"{assumed} slab / beam / column / footing elements have no material read yet and are assumed to be concrete "
            "(Materials panel → Prepare reads the real materials)."
        )
    if alu_no_qty:
        notes.append(
            f"{alu_no_qty} aluminium element(s) had quantity not in model (no volume/profile mass); counted as unmeasured rather than estimated from glass area."
        )
    if glass_no_qty:
        notes.append(
            f"{glass_no_qty} glazing element(s) had quantity not in model (no glass volume or layer thickness); counted as unmeasured rather than assuming pane thickness."
        )
    if qsets_used:
        notes.append("Quantity sets present in models: " + ", ".join(qsets_used) + ".")
    if missing:
        notes.append("Materials not prepared yet for: " + ", ".join(missing))

    not_calc_list = [
        {"material": m, "count": cnt, "status": "counted, not calculated"}
        for m, cnt in sorted(unverified_mats.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    return {
        "project_id": project_id,
        "indicative": True,
        "scope": "A1–A3",
        "honesty_notice": HONESTY_NOTICE,
        "factors_basis": basis,
        "source": SOURCE,
        "methodology_sources": METHODOLOGY_SOURCES,
        "factor_table": factor_table(mix),
        "concrete_mix": mix,
        "concrete_mixes": list(CONCRETE_MIXES),
        "total_kg_co2e": total_kg,
        "total_tonnes_co2e": round(total_kg / 1000.0, 2),
        "gfa_m2": gfa,
        "gfa_basis": "sum of measured slab areas" if gfa else "no measured slab area",
        "intensity_kg_co2e_per_m2": round(total_kg / gfa, 1) if gfa else None,
        "elements_not_covered": not_covered,
        "elements_unmeasured": sum(v["unmeasured"] for v in by_cat.values()),
        "elements_by_material": by_material_elements,
        "elements_assumed_concrete": assumed,
        "quantity_sets_used": qsets_used,
        "not_calculated_materials": not_calc_list,
        "by_category": rows,
        "by_building": bldgs,
        "notes": notes,
    }


def diff_carbon_results(
    base_res: Dict[str, Any],
    target_res: Dict[str, Any],
    base_meta: Optional[Dict[str, Any]] = None,
    target_meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compare two computed carbon scorecards and return exact additive material-level deltas."""
    base_cats = {r["category"]: r for r in (base_res.get("by_category") or [])}
    target_cats = {r["category"]: r for r in (target_res.get("by_category") or [])}
    all_cat_names = sorted(set(base_cats) | set(target_cats))

    cat_diffs: List[Dict[str, Any]] = []
    for name in all_cat_names:
        b = base_cats.get(name) or {}
        t = target_cats.get(name) or {}
        b_kg = float(b.get("kg_co2e") or 0.0)
        t_kg = float(t.get("kg_co2e") or 0.0)
        d_kg = round(t_kg - b_kg, 1)
        b_qty = float(b.get("quantity") or 0.0)
        t_qty = float(t.get("quantity") or 0.0)
        cat_diffs.append(
            {
                "category": name,
                "unit": t.get("unit") or b.get("unit") or "m³",
                "base_quantity": round(b_qty, 3),
                "target_quantity": round(t_qty, 3),
                "delta_quantity": round(t_qty - b_qty, 3),
                "base_kg_co2e": round(b_kg, 1),
                "target_kg_co2e": round(t_kg, 1),
                "delta_kg_co2e": d_kg,
                "base_tonnes_co2e": round(b_kg / 1000.0, 3),
                "target_tonnes_co2e": round(t_kg / 1000.0, 3),
                "delta_tonnes_co2e": round(d_kg / 1000.0, 3),
                "factor_source": t.get("factor_source") or b.get("factor_source") or "",
            }
        )

    base_total_kg = round(sum(r["base_kg_co2e"] for r in cat_diffs), 1)
    target_total_kg = round(sum(r["target_kg_co2e"] for r in cat_diffs), 1)
    delta_kg = round(target_total_kg - base_total_kg, 1)

    return {
        "indicative": True,
        "scope": "A1–A3",
        "honesty_notice": HONESTY_NOTICE,
        "source": SOURCE,
        "methodology_sources": METHODOLOGY_SOURCES,
        "concrete_mix": target_res.get("concrete_mix") or base_res.get("concrete_mix") or DEFAULT_MIX,
        "base": {
            **(base_meta or {}),
            "total_kg_co2e": base_total_kg,
            "total_tonnes_co2e": round(base_total_kg / 1000.0, 3),
            "by_category": base_res.get("by_category") or [],
        },
        "target": {
            **(target_meta or {}),
            "total_kg_co2e": target_total_kg,
            "total_tonnes_co2e": round(target_total_kg / 1000.0, 3),
            "by_category": target_res.get("by_category") or [],
        },
        "delta_kg_co2e": delta_kg,
        "delta_tonnes_co2e": round(delta_kg / 1000.0, 3),
        "by_category": cat_diffs,
    }


def compare_carbon(
    db,
    base_model_id: int,
    target_model_id: int,
    mix: str = DEFAULT_MIX,
) -> Dict[str, Any]:
    """Compute A1–A3 embodied carbon for two model versions and their exact material-level delta."""
    base_model = db.get(ModelFile, base_model_id)
    target_model = db.get(ModelFile, target_model_id)
    if not base_model or not target_model:
        raise ValueError("Base or target model not found")
    base_res = compute(db, base_model.project_id, mix=mix, models=[base_model])
    target_res = compute(db, target_model.project_id, mix=mix, models=[target_model])
    return diff_carbon_results(
        base_res,
        target_res,
        base_meta={"model_id": base_model.id, "filename": base_model.filename, "version": base_model.version},
        target_meta={"model_id": target_model.id, "filename": target_model.filename, "version": target_model.version},
    )
