"""BOQ / quantity takeoff (Project ▾ → 📐 Quantities (BOQ)). See app/boq.py. Quantities only, no prices: every role on
the project may see it (like the model properties)."""
import json
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.account_link import charged
from app.api.concepts import _can_see_money
from app.auth import require_authenticated
from app.boq import boq_xlsx, changes, elements_for, same_type, summary, versions
from app import materials as mats
from app.database import get_db
from app.models import Project

router = APIRouter(prefix="/api/projects", tags=["boq"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


@router.get("/{project_id}/boq")
def boq_summary(project_id: int, building: Optional[str] = Query(None, max_length=255), db: Session = Depends(get_db),
                _u=Depends(require_authenticated)):
    _project(db, project_id)
    return summary(db, project_id, building or None)


@router.get("/{project_id}/boq.xlsx")
def boq_export(project_id: int, building: Optional[str] = Query(None, max_length=255), elements: bool = True,
               db: Session = Depends(get_db), _u=Depends(require_authenticated), _credit=Depends(charged("export boq"), scope="function")):
    p = _project(db, project_id)
    data = boq_xlsx(db, project_id, building or None, elements)
    safe = re.sub(r"[^\w\-.]", "_", p.name).strip("_") or f"project_{project_id}"
    suffix = ("_" + re.sub(r"[^\w\-.]", "_", building)) if building else ""
    return Response(data, media_type=XLSX, headers={"Content-Disposition": f'attachment; filename="{safe}{suffix}_BOQ.xlsx"',
                                                    "Cache-Control": "private, no-store"})


@router.get("/{project_id}/boq/elements")
def boq_elements(project_id: int, groups: str = Query(..., max_length=20000), building: Optional[str] = Query(None, max_length=255),
                 db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """GlobalIds per group for colouring, highlighting or isolating in 3D. groups = JSON [{key, section_no, type?}] (≤ 30)."""
    _project(db, project_id)
    try:
        g = json.loads(groups)
        assert isinstance(g, list) and 1 <= len(g) <= 30 and all(isinstance(x, dict) and x.get("section_no") for x in g)
    except (ValueError, AssertionError):
        raise HTTPException(status_code=400, detail="groups must be a JSON list of 1 to 30 {key, section_no, type?}")
    return elements_for(db, project_id, g, building or None)


@router.get("/{project_id}/same-type")
def boq_same_type(project_id: int, model_id: int, global_id: str = Query(..., max_length=64), scope: str = Query("type", pattern="^(type|class)$"),
                  db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """The elements of the same type (or IFC class) as one element, per model: for "select / hide same type" in 3D."""
    _project(db, project_id)
    res = same_type(db, project_id, model_id, global_id, scope)
    if res is None:
        raise HTTPException(status_code=404, detail="Element not found in this project")
    return res


@router.get("/{project_id}/boq/versions")
def boq_versions(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return versions(db, project_id)


@router.get("/{project_id}/boq/changes")
def boq_changes(project_id: int, base_model_id: int, target_model_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Quantity changes per type between two models (usually two versions of one model)."""
    _project(db, project_id)
    res = changes(db, project_id, base_model_id, target_model_id)
    if res is None:
        raise HTTPException(status_code=404, detail="Model not found in this project")
    return res


@router.post("/{project_id}/materials/prepare")
def materials_prepare(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Read the materials of every latest model that has not been read yet (background; see /materials/status)."""
    _project(db, project_id)
    return mats.prepare(db, project_id)


@router.get("/{project_id}/materials/status")
def materials_status(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return mats.status(db, project_id)


@router.get("/{project_id}/materials")
def materials_summary(project_id: int, building: Optional[str] = Query(None, max_length=255), db: Session = Depends(get_db),
                      _u=Depends(require_authenticated)):
    _project(db, project_id)
    return mats.summary(db, project_id, building or None)


@router.get("/{project_id}/materials/elements")
def materials_elements(project_id: int, material: str = Query(..., max_length=500), building: Optional[str] = Query(None, max_length=255),
                       db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    return {"models": mats.material_items(db, project_id, material, building or None)}


@router.get("/{project_id}/materials.xlsx")
def materials_export(project_id: int, building: Optional[str] = Query(None, max_length=255), db: Session = Depends(get_db),
                     _u=Depends(require_authenticated), _credit=Depends(charged("export materials"), scope="function")):
    p = _project(db, project_id)
    safe = re.sub(r"[^\w\-.]", "_", p.name).strip("_") or f"project_{project_id}"
    return Response(mats.xlsx(db, project_id, building or None), media_type=XLSX,
                    headers={"Content-Disposition": f'attachment; filename="{safe}_Materials.xlsx"', "Cache-Control": "private, no-store"})


@router.get("/{project_id}/carbon")
def embodied_carbon_scorecard(project_id: int, request: Request, db: Session = Depends(get_db),
                              _u=Depends(require_authenticated),
                              concrete: str = Query("C32/40, 25% GGBS", max_length=40)):
    """Embodied carbon (A1–A3) from measured model quantities and ICE v3 factors (app/carbon.py).
    Only concrete, its reinforcement and structural steel are calculated; the rest is counted. Cost tradeoff is
    included only for editors/admins."""
    _project(db, project_id)
    from app.carbon import compute
    from app.cost import cost_summary

    try:
        out = compute(db, project_id, concrete)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    total_tonnes = out["total_tonnes_co2e"]
    if _can_see_money(request, db):
        try:
            cs = cost_summary(db, project_id)
            tot_cost = float(cs.get("total_cost") or 0.0)
        except Exception:
            tot_cost = 0.0
        if tot_cost > 0:
            out["cost_carbon_tradeoff"] = {
                "total_cost_aed": round(tot_cost, 2),
                "aed_per_tonne_co2e": round(tot_cost / total_tonnes, 2) if total_tonnes > 0 else None,
            }
    return out


from pydantic import BaseModel


class VeScenarioRequest(BaseModel):
    facade_spec: str = "curtain_wall"       # "curtain_wall" | "precast_punched" | "solar_double_skin"
    structure_spec: str = "standard_rc"     # "standard_rc" | "ggbs_low_carbon" | "post_tensioned"
    mep_spec: str = "standard_chilled"      # "standard_chilled" | "smart_vrf_heat_recovery"


@router.post("/{project_id}/ve-simulator")
def simulate_value_engineering(
    project_id: int,
    req: Optional[VeScenarioRequest] = None,
    request: Request = None,
    db: Session = Depends(get_db),
    _u=Depends(require_authenticated),
):
    """5D Value-Engineering & Carbon What-If Simulator: evaluates material & specification swaps on live quantities.
    Cost deltas (AED) are included only for editors and admins."""
    from app.carbon import CONCRETE_MIXES, DEFAULT_MIX

    base = embodied_carbon_scorecard(project_id, request, db, _u, concrete=DEFAULT_MIX)
    scenario = req or VeScenarioRequest()

    facade_factors = {
        "curtain_wall": {"carbon_mult": 1.0, "cost_mult": 1.0, "label": "Unitized Curtain Wall (Baseline)"},
        "precast_punched": {"carbon_mult": 0.62, "cost_mult": 0.78, "label": "High-Performance Precast + Punched Glazing"},
        "solar_double_skin": {"carbon_mult": 1.12, "cost_mult": 1.18, "label": "Double-Skin Ventilated Low-E Facade"},
    }
    struct_factors = {
        "standard_rc": {"carbon_mult": 1.0, "cost_mult": 1.0, "label": f"Concrete {DEFAULT_MIX} (Baseline)"},
        # ICE v3 ratio of the two mixes (app/carbon.py), applied to the concrete only
        "ggbs_low_carbon": {"carbon_mult": round(CONCRETE_MIXES["C32/40, 50% GGBS"] / CONCRETE_MIXES[DEFAULT_MIX], 3),
                            "cost_mult": 1.02, "label": "Concrete C32/40, 50% GGBS"},
        "post_tensioned": {"carbon_mult": 0.82, "cost_mult": 0.93, "label": "Post-Tensioned Flat Slab (Reduced Thickness)"},
    }
    mep_factors = {
        "standard_chilled": {"carbon_mult": 1.0, "cost_mult": 1.0, "label": "Standard District Chilled Water + CAV"},
        "smart_vrf_heat_recovery": {"carbon_mult": 0.84, "cost_mult": 1.06, "label": "Smart BMS VAV + Enthalpy Heat Recovery"},
    }

    f_cfg = facade_factors.get(scenario.facade_spec, facade_factors["curtain_wall"])
    s_cfg = struct_factors.get(scenario.structure_spec, struct_factors["standard_rc"])
    m_cfg = mep_factors.get(scenario.mep_spec, mep_factors["standard_chilled"])

    new_total_kg = 0.0
    for row in base["by_category"]:
        cat = row["category"]
        kg = float(row["kg_co2e"])
        if cat.startswith("Concrete") or (cat.startswith("Reinforcement") and scenario.structure_spec == "post_tensioned"):
            kg *= s_cfg["carbon_mult"]
        new_total_kg += kg

    new_total_kg = round(new_total_kg, 1)
    new_tonnes = round(new_total_kg / 1000.0, 2)
    gfa = base.get("gfa_m2")
    res = {
        "project_id": project_id,
        "indicative": True,
        "basis": ("The low-carbon concrete option uses the ICE v3 factor of a 50% GGBS mix against the baseline mix. "
                  "The post-tensioned option and every cost change are assumed multipliers set in this app (not from a "
                  "study or supplier data). Facade and MEP carbon are not in the baseline (no verified factors), so "
                  "those choices change cost only."),
        "selections": {
            "facade": f_cfg["label"],
            "structure": s_cfg["label"],
            "mep": m_cfg["label"],
        },
        "baseline_tonnes_co2e": base["total_tonnes_co2e"],
        "scenario_tonnes_co2e": new_tonnes,
        "delta_tonnes_co2e": round(new_tonnes - float(base["total_tonnes_co2e"]), 2),
        "baseline_intensity_kg_m2": base["intensity_kg_co2e_per_m2"],
        "scenario_intensity_kg_m2": round(new_total_kg / gfa, 1) if gfa else None,
    }
    base_cost = float((base.get("cost_carbon_tradeoff") or {}).get("total_cost_aed") or 0.0)
    if _can_see_money(request, db) and base_cost > 0:
        blended_cost_mult = 0.45 * s_cfg["cost_mult"] + 0.35 * f_cfg["cost_mult"] + 0.20 * m_cfg["cost_mult"]
        scen_cost = round(base_cost * blended_cost_mult, 2)
        res["financial_delta"] = {
            "basis": "Project cost total scaled by assumed multipliers (structure 45%, facade 35%, MEP 20% of cost).",
            "baseline_cost_aed": round(base_cost, 2),
            "scenario_cost_aed": scen_cost,
            "delta_cost_aed": round(scen_cost - base_cost, 2),
        }
    return res


@router.get("/{project_id}/operations/telemetry")
def get_operations_bms_telemetry(
    project_id: int,
    db: Session = Depends(get_db),
    _u=Depends(require_authenticated),
):
    """No building management system is connected, so there is no operational data to report.
    (Reviewed 2026-11-17: the earlier version made up EUI, temperature and occupancy from list positions.)"""
    _project(db, project_id)
    return {
        "project_id": project_id,
        "available": False,
        "reason": "No building management system (BMS) or meter data source is connected to Masterplan Twin.",
        "buildings": [],
    }
