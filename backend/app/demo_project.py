"""T-022: Ready-made demo project seeder for hosted mode (MT_HOSTED=1).

The demo is a real Revit model: the Duplex Apartment (two homes, A and B, on two storeys) from buildingSMART's
sample files, CC BY 4.0, with its architecture and its MEP model (see app/demo_assets/duplex/NOTICE.md). Each new
account gets a firm-isolated, read-write copy with:
- both models, extracted by the normal pipeline (real elements, rooms, storeys and quantities);
- sample review issues on real elements, and clash issues for real overlaps between the MEP and architecture
  models (found by a bounding-box check, tools/build_duplex_demo.py, stored in demo_manifest.json);
- 4D dates on the model's own storeys, sample BOQ rates against quantities measured from the model, an ISO 19650
  status, a sample FM asset on a real MEP element, and a saved walk tour through home A.

Rules:
- Hosted mode only (MT_HOSTED=1); in-house install creates nothing.
- Never uses client data.
- Costs zero credits.
- Every sample figure / record is clearly labelled "Sample project, sample figures".
- Runs once per user (tracked in `user_onboarding`); user can delete the demo project freely.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import shutil
import threading
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app import account_link as al
from app.config import settings
from app.models import (
    CostRate,
    Element,
    FmAsset,
    InfoStatusHistory,
    Issue,
    ModelFile,
    ProgrammeActivity,
    ProgrammeImport,
    Project,
    User,
    UserOnboarding,
)

logger = logging.getLogger("masterplan_twin.demo")

DEMO_LABEL = "Sample project, sample figures"
DEMO_PROJECT_NAME = f"Duplex Apartment ({DEMO_LABEL})"
DEMO_PROJECT_DESC = (
    f"{DEMO_LABEL}. A real Revit model to explore every feature: the Duplex Apartment (two homes on two storeys), "
    "architecture and MEP models. Try 3D viewing, filters, schedules, rooms and units, BCF issues, clashes between "
    "the MEP and architecture models, 4D progress, BOQ, FM assets, walk tours and rendering. "
    "Model: BSI (2020) \"Duplex Apartment Test Files,\" buildingSMART International, CC BY 4.0. "
    "Costs no credits; you can delete this project at any time."
)

ASSETS_DIR = Path(__file__).resolve().parent / "demo_assets" / "duplex"
MANIFEST = ASSETS_DIR / "demo_manifest.json"
# (source file, name in the project, file name shown in the project)
DEMO_MODELS = (
    ("Duplex_A_20110907.ifc", "Duplex Apartment - Architecture", "Duplex_A_20110907_Architecture.ifc"),
    ("Duplex_MEP_20110907.ifc", "Duplex Apartment - MEP", "Duplex_MEP_20110907.ifc"),
)
STOREY_PLAN = (  # (storey name in the model, activity, planned start, planned finish, actual start, actual finish, %)
    ("T/FDN", "Foundations", date(2026, 1, 5), date(2026, 2, 13), date(2026, 1, 5), date(2026, 2, 12), 100.0),
    ("Level 1", "Level 1 walls, slab and services", date(2026, 2, 16), date(2026, 4, 10), date(2026, 2, 18), date(2026, 4, 14), 100.0),
    ("Level 2", "Level 2 walls, slab and services", date(2026, 4, 13), date(2026, 6, 5), date(2026, 4, 20), None, 60.0),
    ("Roof", "Roof and roof plant", date(2026, 6, 8), date(2026, 7, 17), None, None, 0.0),
)

DEMO_UNIT_MAPPING: Dict[str, Any] = {
    "name_field": "PSet_Revit_Identity Data.Name",
    "number_fields": ["PSet_Revit_Identity Data.Number", "Identity Data.Number"],
    "area_fields": ["PSet_Revit_Dimensions.Area", "Dimensions.Area"],
    "rules": [{"kind": "room_number", "models": "Architecture", "number_pattern": "^(?P<home>[AB])[12]\\d\\d$",
               "key_format": "Home {home}", "building": "Duplex Apartment", "unit_type": "Duplex home (2 storeys)"}],
}

_template_lock = threading.Lock()


def load_manifest() -> Dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def to_viewer(p: List[float]) -> Dict[str, float]:
    """IFC world coordinates (z up) to the 3D viewer's (y up): (x, y, z) -> (x, z, -y)."""
    return {"x": round(p[0], 3), "y": round(p[2], 3), "z": round(-p[1], 3)}


def _viewpoint(centre: List[float], offset: Tuple[float, float, float] = (6.0, 5.0, 6.0)) -> str:
    target = to_viewer(centre)
    pos = {"x": target["x"] + offset[0], "y": target["y"] + offset[1], "z": target["z"] + offset[2]}
    return json.dumps({"camera_position": pos, "camera_target": target})


def _ensure_demo_template() -> List[Tuple[str, str, Path, Path, str, Dict[str, float]]]:
    """Copy and convert the two Duplex models once per MT_DATA_DIR, cached for fast per-user copies.
    Returns (name, shown file name, ifc path, frag path, sha256, fragment coordinate offset) per model."""
    from app.worker import convert_ifc_to_frag_subprocess

    out = []
    with _template_lock:
        tpl_dir = settings.data_dir / "_demo_template" / "duplex"
        tpl_dir.mkdir(parents=True, exist_ok=True)
        for src_name, name, shown in DEMO_MODELS:
            src = ASSETS_DIR / src_name
            ifc_path = tpl_dir / src_name
            frag_path = ifc_path.with_suffix(".frag")
            offset_path = ifc_path.with_suffix(".offset.json")
            if not ifc_path.exists() or ifc_path.stat().st_size != src.stat().st_size:
                shutil.copy2(src, ifc_path)
                frag_path.unlink(missing_ok=True)
            if not frag_path.exists() or not offset_path.exists():
                result = convert_ifc_to_frag_subprocess(ifc_path, frag_path)
                offset = result.get("coordOffset") if isinstance(result, dict) else None
                offset_path.write_text(json.dumps(offset or {"x": 0.0, "y": 0.0, "z": 0.0}), encoding="utf-8")
            offset = json.loads(offset_path.read_text(encoding="utf-8"))
            out.append((name, shown, ifc_path, frag_path, hashlib.sha256(ifc_path.read_bytes()).hexdigest(), offset))
    return out


def get_or_create_onboarding(db: Session, user_id: int) -> UserOnboarding:
    rec = db.query(UserOnboarding).filter(UserOnboarding.user_id == user_id).first()
    if rec:
        return rec
    rec = UserOnboarding(
        user_id=user_id,
        demo_project_id=None,
        demo_seeded=False,
        guide_dismissed=False,
        guide_step=0,
        updated_at=datetime.utcnow(),
    )
    db.add(rec)
    db.flush()
    return rec


def _add_model(db: Session, project: Project, name: str, shown: str, tpl_ifc: Path, tpl_frag: Path, sha256: str,
               offset: Dict[str, float]) -> ModelFile:
    from app.worker import process_model_job

    model = ModelFile(project_id=project.id, name=name, filename=shown, ifc_path="", frag_path=None, sha256=sha256,
                      status="uploaded", version=1, is_latest=True, info_status="S2", info_revision="P01")
    db.add(model)
    db.flush()
    dest_ifc = settings.uploads_dir / f"{model.id}.ifc"
    dest_frag = settings.frags_dir / f"{model.id}.frag"
    shutil.copy2(tpl_ifc, dest_ifc)
    shutil.copy2(tpl_frag, dest_frag)
    model.ifc_path = str(dest_ifc)
    model.frag_path = str(dest_frag)
    db.commit()
    # The real IFC extraction pipeline, reusing the cached .frag (no credit charge, real quantities)
    process_model_job(model.id, db, reuse_existing_frag=True)
    # The converter stores each model's geometry around its own centre (the offset it reports): place both models
    # back on the IFC origin they share, so the MEP sits inside the architecture and the sample viewpoints and walk
    # tour (IFC coordinates) land where they should. Same rule as the worker's site placement, project origin 0.
    model.georef_source = "site_placement"
    model.place_x = -float(offset.get("x") or 0.0)
    model.place_y = float(offset.get("z") or 0.0)
    model.place_z = -float(offset.get("y") or 0.0)
    model.place_rot_deg = 0.0
    db.commit()
    return model


def create_demo_project_for_user(db: Session, user: User) -> Project:
    """Create a complete, firm-isolated demo project for `user` in hosted mode. Costs 0 credits."""
    if not al.hosted():
        raise RuntimeError("Demo project seeding is only available in hosted mode (MT_HOSTED=1).")

    settings.ensure_directories()
    templates = _ensure_demo_template()
    manifest = load_manifest()

    project = Project(name=DEMO_PROJECT_NAME, description=DEMO_PROJECT_DESC, is_confidential=False, org_id=user.org_id)
    db.add(project)
    db.flush()

    models = [_add_model(db, project, *t) for t in templates]
    mep = models[1]
    model_of = {}  # global id -> model id, for the elements the demo links to
    wanted = {manifest["elements"]["door"]["global_id"], manifest["elements"]["slab"]["global_id"]}
    for c in manifest["clash_check"]["clashes"]:
        wanted.update((c["arch_global_id"], c["mep_global_id"]))
    for mid, gid in db.query(Element.model_id, Element.global_id).filter(
            Element.model_id.in_([m.id for m in models]), Element.global_id.in_(list(wanted))):
        model_of[gid] = mid

    for m in models:  # ISO 19650 status history record
        db.add(InfoStatusHistory(project_id=project.id, kind="model", object_id=m.id, from_code=None, to_code="S2",
                                 from_revision=None, to_revision="P01", changed_by=user.username,
                                 note=f"{DEMO_LABEL}: ISO 19650 Shared (For Information)"))

    # Homes A and B into the unit register: the rooms A101..A205 form Home A, B101..B205 Home B (room Numbers and
    # areas as the architecture model gives them); the MEP model's copies of the rooms are left out
    try:
        from app.unit_register import build_unit_register
        from app.unit_rules import save_mapping

        save_mapping(db, project.id, DEMO_UNIT_MAPPING)
        build_unit_register(db, project.id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Demo unit register rebuild skipped: %s", exc)

    def links(*gids: str) -> Optional[str]:
        found = [{"model_id": model_of[g], "global_id": g} for g in gids if g in model_of]
        return json.dumps(found) if found else None

    door, slab = manifest["elements"]["door"], manifest["elements"]["slab"]
    db.add(Issue(
        guid=str(uuid.uuid4()), project_id=project.id,
        title=f"Check the clear opening of this 762 mm door ({DEMO_LABEL})",
        description=f"{DEMO_LABEL}. The door type is {door['name']}. Check the clear opening against the access "
                    "requirements that apply to the project before the design is frozen.",
        status="open", priority="high", topic_type="Issue", stage="Design Review", creation_author=user.username,
        assigned_to="Architect", viewpoint_data=_viewpoint(door["centre"], (4.0, 2.5, 4.0)), linked_elements=links(door["global_id"]),
    ))
    db.add(Issue(
        guid=str(uuid.uuid4()), project_id=project.id,
        title=f"Level 2 floor finish: confirm the build-up at the stair ({DEMO_LABEL})",
        description=f"{DEMO_LABEL}. Floor {slab['name']}: confirm the finish build-up and the level at the stair "
                    "landing with the structure.",
        status="in_progress", priority="normal", topic_type="Issue", stage="Coordination", creation_author=user.username,
        assigned_to="Structure", viewpoint_data=_viewpoint(slab["centre"]), linked_elements=links(slab["global_id"]),
    ))
    check = manifest["clash_check"]
    for i, c in enumerate(check["clashes"], start=1):
        host = "roof" if c["arch_type"] == "IfcSlab" and "Roof" in (c["arch_name"] or "") else (
            "slab" if c["arch_type"] == "IfcSlab" else "beam" if c["arch_type"] == "IfcBeam" else "wall")
        mep_kind = "Duct" if "Duct" in (c["mep_name"] or "") else "Pipe"
        db.add(Issue(
            guid=str(uuid.uuid4()), project_id=project.id,
            title=f"Clash {i}: {mep_kind} passes through a {host} with no opening ({DEMO_LABEL})",
            description=(f"{DEMO_LABEL}. Found by a {check['method']} (overlap deeper than {check['min_depth_m']} m on "
                         f"every axis). MEP: {c['mep_name']}. Architecture: {c['arch_name']}. Overlap {c['depth_m']} m deep "
                         f"at x {c['point'][0]}, y {c['point'][1]}, z {c['point'][2]} (model coordinates, metres). "
                         "Add a sleeve or opening, or re-route."),
            status="open", priority="high" if i <= 2 else "normal", topic_type="Clash", stage="Clash Detection",
            creation_author=user.username, assigned_to="MEP Engineer" if mep_kind == "Pipe" else "BIM Coordinator",
            viewpoint_data=_viewpoint(c["point"], (3.0, 2.0, 3.0)), linked_elements=links(c["mep_global_id"], c["arch_global_id"]),
        ))

    # Sample 4D programme dates on the model's own storeys
    db.add(ProgrammeImport(
        project_id=project.id, user_name=user.username, filename=f"demo_programme_sample.csv ({DEMO_LABEL})",
        file_sha256=hashlib.sha256(b"demo_programme_duplex_v1").hexdigest(), data_date=date(2026, 5, 15),
        rows_total=len(STOREY_PLAN), rows_valid=len(STOREY_PLAN), rows_error=0, status="committed",
        report_json=json.dumps({"note": DEMO_LABEL, "linked_elements": sum(m.element_count or 0 for m in models)}),
    ))
    for seq, (level, name, ps, pf, as_, af, pct) in enumerate(STOREY_PLAN, start=1):
        db.add(ProgrammeActivity(
            project_id=project.id, seq=seq, activity_id=f"DEMO-{seq:02d}", name=f"{name} ({DEMO_LABEL})", building="",
            level=level, category="", global_ids="[]", planned_start=ps, planned_finish=pf, actual_start=as_,
            actual_finish=af, percent_complete=pct, linked_count=0,
        ))

    # Sample BOQ rates: the rates are sample figures, the quantities are measured from the model
    for seq, (code, desc, category, measure, rate) in enumerate((
        ("DEMO-WALL", "Walls, all types", "IfcWallStandardCase", "area", 260.0),
        ("DEMO-SLAB", "Floor and roof slabs", "IfcSlab", "area", 340.0),
        ("DEMO-DOOR", "Doors, supply and fix", "IfcDoor", "count", 2400.0),
        ("DEMO-WIN", "Windows, supply and fix", "IfcWindow", "count", 3100.0),
        ("DEMO-PIPE", "Pipes and ducts", "IfcFlowSegment", "length", 95.0),
    ), start=1):
        db.add(CostRate(project_id=project.id, seq=seq, code=code, description=f"{desc} ({DEMO_LABEL})", category=category,
                        type_filter="", building="", level="", measure=measure, rate=rate, currency="AED",
                        imported_by=user.username, filename="demo_sample_rates.csv"))

    # Sample facility-management asset on a real piece of MEP equipment
    plant = (db.query(Element).filter(Element.model_id == mep.id, Element.ifc_type == "IfcEnergyConversionDevice")
             .order_by(Element.id.asc()).first())
    db.add(FmAsset(
        project_id=project.id, global_id=plant.global_id if plant else door["global_id"],
        asset_tag="SAMPLE-MEP-01", serial_number="SN-SAMPLE-2026-01", installation_date=date(2026, 6, 1),
        warranty_start=date(2026, 6, 1), warranty_end=date(2029, 6, 1), service_interval_months=6,
        last_service_date=date(2026, 12, 1), condition="good",
        notes=f"{DEMO_LABEL}: example facility-management record with warranty dates"
              + (f" on {plant.name}." if plant and plant.name else "."),
        updated_by=user.username,
    ))
    db.commit()

    # Saved walk tour through home A on Level 1 (room centres from the model, eye height 1.6 m)
    try:
        from app import tours

        rooms = manifest["tour_rooms"]
        points = []
        for i, r in enumerate(rooms):
            eye = [r["centre"][0], r["centre"][1], r["floor_z"] + 1.6]
            nxt = rooms[i + 1]["centre"] if i + 1 < len(rooms) else None
            yaw = 0.0
            if nxt:
                v_now, v_next = to_viewer(eye), to_viewer([nxt[0], nxt[1], eye[2]])
                yaw = round(math.atan2(-(v_next["x"] - v_now["x"]), -(v_next["z"] - v_now["z"])), 3)
            elif points:
                yaw = points[-1]["yaw"]
            points.append({**to_viewer(eye), "yaw": yaw, "pitch": 0.0, "t": float(i * 3)})
        tours.save(project.id, {"name": f"Home A, ground floor walk ({DEMO_LABEL})", "points": points}, user.username)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Demo walk tour creation skipped: %s", exc)

    db.refresh(project)
    return project


def is_outdated_demo(project: Optional[Project]) -> bool:
    """An account's demo made before the Duplex Apartment (the generated "Demo Residence")."""
    return project is not None and project.name != DEMO_PROJECT_NAME


def ensure_demo_for_user(db: Session, user: User, *, recreate: bool = False, upgrade: bool = False) -> Dict[str, Any]:
    """Ensure the demo project exists once for a hosted user (never recreated if deleted unless recreate=True).
    upgrade=True gives an account whose demo is outdated the current one; the old project stays as it is (the user
    may have worked in it) and can be deleted by the user."""
    if not al.hosted():
        return {"hosted": False, "created": False, "project_id": None}

    rec = get_or_create_onboarding(db, user.id)
    existing = db.get(Project, rec.demo_project_id) if rec.demo_project_id else None
    if upgrade and existing is not None and existing.org_id == user.org_id and is_outdated_demo(existing):
        existing = None
        recreate = True
    if existing is not None and existing.org_id == user.org_id:
        if not rec.demo_seeded:
            rec.demo_seeded = True
            rec.updated_at = datetime.utcnow()
            db.commit()
        return {"hosted": True, "created": False, "project_id": existing.id, "project_name": existing.name}

    if rec.demo_seeded and not recreate:
        return {"hosted": True, "created": False, "project_id": None, "project_name": None}

    proj = create_demo_project_for_user(db, user)
    rec.demo_project_id = proj.id
    rec.demo_seeded = True
    rec.updated_at = datetime.utcnow()
    db.commit()
    return {"hosted": True, "created": True, "project_id": proj.id, "project_name": proj.name}
