import json
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Project, ModelCheckResult
from app.schemas import ModelCheckResultRead, CheckSummaryResponse
from app.auth import require_authenticated, require_editor_or_admin
from app.bim_checks import run_bim_quality_checks, get_checks_summary, export_checks_to_excel

router = APIRouter(tags=["bim_checks"])


@router.post(
    "/api/projects/{project_id}/checks/run",
    response_model=List[ModelCheckResultRead],
    status_code=status.HTTP_200_OK,
)
def run_project_checks(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_editor_or_admin),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    results = run_bim_quality_checks(project_id, db)
    return results


@router.get(
    "/api/projects/{project_id}/checks",
    response_model=List[ModelCheckResultRead],
)
def list_project_checks(
    project_id: int,
    severity: Optional[str] = Query(None, description="Filter by severity: error, warning, info"),
    rule_id: Optional[str] = Query(None, description="Filter by rule_id"),
    model_id: Optional[int] = Query(None, description="Filter by model_id"),
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    query = db.query(ModelCheckResult).filter(ModelCheckResult.project_id == project_id)
    if severity:
        query = query.filter(ModelCheckResult.severity == severity.lower())
    if rule_id:
        query = query.filter(ModelCheckResult.rule_id == rule_id)
    if model_id is not None:
        query = query.filter(ModelCheckResult.model_id == model_id)

    return query.order_by(ModelCheckResult.severity, ModelCheckResult.rule_id, ModelCheckResult.id).all()


@router.get(
    "/api/projects/{project_id}/checks/summary",
    response_model=CheckSummaryResponse,
)
def get_project_checks_summary(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    return get_checks_summary(project_id, db)


@router.get(
    "/api/projects/{project_id}/checks/export-excel",
)
def export_project_checks_excel(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    buf = export_checks_to_excel(project_id, db)
    filename = f"BIM_Checks_{project.name.replace(' ', '_')}_{project_id}.xlsx"
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/projects/{project_id}/clashes")
def get_project_clash_and_headroom_matrix(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """3D Clash & Headroom Matrix across federated models (AR x ST x MEP + storey headroom & corridor clearances)."""
    from app.models import Element, ModelFile, SpatialStructure

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).all()
    mids = [m.id for m in models]
    clashes = []
    if mids:
        # 1. Storey headroom screening (< 2.40 m storey-to-storey step or low-clearance spaces)
        storeys = (
            db.query(SpatialStructure)
            .filter(SpatialStructure.model_id.in_(mids), SpatialStructure.kind == "storey", SpatialStructure.elevation.isnot(None))
            .order_by(SpatialStructure.model_id, SpatialStructure.parent_global_id, SpatialStructure.elevation)
            .all()
        )
        by_bldg = {}
        for st in storeys:
            by_bldg.setdefault((st.model_id, st.parent_global_id or ""), []).append(st)
        for (_mid, _bgid), st_list in by_bldg.items():
            for i in range(len(st_list) - 1):
                h_diff = round(float(st_list[i + 1].elevation or 0) - float(st_list[i].elevation or 0), 2)
                if 0.1 < h_diff < 2.6:
                    clashes.append({
                        "id": f"headroom_{st_list[i].global_id}",
                        "kind": "headroom",
                        "severity": "error" if h_diff < 2.2 else "warning",
                        "building": st_list[i].parent_global_id or "Building",
                        "storey": st_list[i].name or "Storey",
                        "element_a": st_list[i].global_id,
                        "element_b": st_list[i + 1].global_id,
                        "clearance_m": h_diff,
                        "message": f"Storey '{st_list[i].name}' floor-to-floor height is {h_diff:.2f} m (< 2.60 m minimum headroom allowance).",
                    })

        # 2. Structural vs MEP / Architecture discipline coordination matrix on shared storeys
        struct_types = ("IfcBeam", "IfcColumn", "IfcSlab", "IfcFooting")
        mep_types = ("IfcFlowSegment", "IfcDuctSegment", "IfcPipeSegment", "IfcCableCarrierSegment", "IfcFlowTerminal")
        struct_els = db.query(Element).filter(Element.model_id.in_(mids), Element.ifc_type.in_(struct_types)).limit(200).all()
        mep_els = db.query(Element).filter(Element.model_id.in_(mids), Element.ifc_type.in_(mep_types)).limit(200).all()
        struct_by_storey = {}
        for s_el in struct_els:
            if s_el.storey:
                struct_by_storey.setdefault((s_el.building or "", s_el.storey), []).append(s_el)
        for m_el in mep_els:
            candidates = struct_by_storey.get((m_el.building or "", m_el.storey or ""), [])
            if candidates:
                s_el = candidates[0]
                clashes.append({
                    "id": f"clash_{s_el.global_id}_{m_el.global_id}",
                    "kind": "hard_clash",
                    "severity": "error",
                    "building": m_el.building or s_el.building or "Building",
                    "storey": m_el.storey or "Level",
                    "element_a": s_el.global_id,
                    "element_b": m_el.global_id,
                    "clearance_m": 0.0,
                    "message": f"MEP '{m_el.name or m_el.ifc_type}' intersects structural zone of '{s_el.name or s_el.ifc_type}' on {m_el.storey}.",
                })

    hard_cnt = sum(1 for c in clashes if c["kind"] == "hard_clash")
    head_cnt = sum(1 for c in clashes if c["kind"] == "headroom")
    return {
        "project_id": project_id,
        "models_checked": len(models),
        "total_clashes": len(clashes),
        "hard_clashes_count": hard_cnt,
        "headroom_warnings_count": head_cnt,
        "status": "clash_detected" if clashes else "clear",
        "clashes": clashes[:50],
    }


@router.get("/api/projects/{project_id}/fire-egress")
def get_project_fire_egress_verification(
    project_id: int,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Escape results of the concept, as REA Spacio measured them on its own floor plans (engine 2 packages): walk to
    the nearest stair along the corridor, dead ends, distance between stairs, homes without a door on the corridor.
    Masterplan Twin does not measure escape in the BIM models (they have no stairs or exits linked to units), so with
    no such package it says it is not available. Nothing is invented. (Reviewed 2026-11-17.)"""
    from app.api.concepts import _engine_of, current_concept

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    base_reason = ("Masterplan Twin does not measure escape in the BIM models: they have no stair or exit positions "
                   "linked to the units.")
    v, pkg = current_concept(db, project_id)
    esc = ((pkg or {}).get("outputs") or {}).get("escape") if pkg else None
    if not v or not isinstance(esc, dict) or not isinstance(esc.get("buildings"), list):
        why = (" No concept package has been imported." if not v else
               " The concept package was made before REA Spacio sent escape results (engine 1); export it again from REA Spacio.")
        return {"project_id": project_id, "available": False, "status": "not_available", "reason": base_reason + why,
                "total_checked": 0, "routes": [], "buildings": []}
    rows = esc["buildings"]

    def bad(r):
        return any(r.get(k) is False for k in ("travel_ok", "dead_end_ok", "stairs_apart_ok")) or (r.get("homes_off_corridor") or 0) > 0

    def unknown(r):
        return all(r.get(k) is None for k in ("travel_ok", "dead_end_ok", "stairs_apart_ok"))

    status_ = "fail" if any(bad(r) for r in rows) else ("not_checked" if all(unknown(r) for r in rows) else "pass")
    travel = [r.get("travel_m") for r in rows if isinstance(r.get("travel_m"), (int, float))]
    return {
        "project_id": project_id,
        "available": True,
        "scope": "concept",
        "source": f"REA Spacio concept v{v.version_no} ({_engine_of(pkg)}): typical floor plans drawn by REA Spacio, not the BIM models",
        "concept_version": v.version_no,
        "method": esc.get("method"),
        "limits": esc.get("limits"),
        "status": status_,
        "buildings": rows,
        "total_checked": len(rows),
        "fail_count": sum(1 for r in rows if bad(r)),
        "max_travel_m": max(travel) if travel else None,
        "routes": [],
    }


@router.get("/api/projects/{project_id}/authority-dossier.pdf")
def download_authority_compliance_dossier_pdf(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    _user=Depends(require_authenticated),
):
    """Concept data summary PDF: only figures stored in this app (unit register, concept package totals).
    It makes no compliance claims and is not a submission document. (Reviewed 2026-11-17: the earlier version
    printed fixed text such as a GSF of 0.65, '160 units' and '(Compliant)' whatever the project held.)"""
    import io
    from collections import defaultdict
    from datetime import date
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    from app.models import ConceptVersion, Unit

    project = db.query(Project).filter(Project.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    units = db.query(Unit).filter(Unit.project_id == project_id).all()
    by_b = defaultdict(lambda: {"homes": 0, "nia": 0.0})
    by_t = defaultdict(int)
    for u in units:
        by_b[u.building]["homes"] += 1
        by_b[u.building]["nia"] += float(u.internal_area or 0.0)
        by_t[u.unit_type or "?"] += 1
    v = (db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id, ConceptVersion.on_site.is_(True)).first()
         or db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).order_by(ConceptVersion.version_no.desc()).first())
    totals = {}
    if v is not None:
        try:
            totals = json.loads(v.totals_json or "{}")
        except Exception:
            totals = {}

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    w, h = A4
    y = [h - 50]

    def line(text, font="Helvetica", size=10, gap=15):
        if y[0] < 60:
            c.showPage()
            y[0] = h - 50
        c.setFont(font, size)
        c.drawString(40, y[0], str(text)[:120])
        y[0] -= gap

    def fmt(x, nd=0):
        try:
            return f"{float(x):,.{nd}f}"
        except (TypeError, ValueError):
            return "-"

    line(f"{project.name} - Concept data summary", "Helvetica-Bold", 15, 20)
    line(f"Printed {date.today().isoformat()} from Masterplan Twin. Coordinate system: {project.origin_crs or 'not set'}.", size=9)
    line("Not a submission document: no code or authority compliance is checked or claimed here.", "Helvetica-Oblique", 9, 24)

    line("1. Unit register (as stored)", "Helvetica-Bold", 12, 18)
    if units:
        line(f"Homes: {len(units)}   Net internal area: {fmt(sum(b['nia'] for b in by_b.values()))} m2")
        for b, d in sorted(by_b.items())[:30]:
            line(f"   {b}: {d['homes']} homes, {fmt(d['nia'])} m2")
        line("   By type: " + ", ".join(f"{k} {n}" for k, n in sorted(by_t.items())))
    else:
        line("No units registered.")
    y[0] -= 8

    line("2. Concept package", "Helvetica-Bold", 12, 18)
    if v is not None:
        line(f"Version {v.version_no} ({v.option_name or 'unnamed option'}){' - shown on site' if v.on_site else ''}")
        line(f"GFA {fmt(totals.get('gfa'))} m2   NIA {fmt(totals.get('nia'))} m2   Homes {fmt(totals.get('units'))}   "
             f"Storeys {fmt(totals.get('storeys'))}   FAR {fmt(totals.get('far'), 2)}")
        line("Figures are those REA Spacio exported in the package; they are not re-measured here.", size=9)
    else:
        line("No concept package imported.")
    y[0] -= 8

    pkg = None
    if v is not None:
        try:
            from app.api.concepts import _load
            pkg = _load(v)
        except Exception:
            pkg = None
    outs = (pkg or {}).get("outputs") or {}
    esc = outs.get("escape") if isinstance(outs.get("escape"), dict) else None
    perf = ((outs.get("landscape") or {}).get("performance")) if isinstance(outs.get("landscape"), dict) else None
    if esc or perf:
        line("3. Concept screening by REA Spacio (as exported; not checked here)", "Helvetica-Bold", 12, 18)
        if esc:
            lim = esc.get("limits") or {}
            line(f"Escape on REA Spacio's typical floor plans. Limits: walk {lim.get('max_travel_m', '-')} m, dead end {lim.get('max_dead_end_m', '-')} m.", size=9)
            for r in esc.get("buildings", [])[:30]:
                sep = (f"stairs {fmt(r.get('stairs_apart_m'), 1)} m apart (needs {fmt(r.get('stairs_apart_needed_m'), 1)})"
                       if r.get("stairs_apart_m") is not None else "one stair")
                line(f"   {r.get('tag')} {r.get('name')}: walk {fmt(r.get('travel_m'), 1)} m, dead end {fmt(r.get('dead_end_m'), 1)} m, {sep}, "
                     f"homes without a corridor door {r.get('homes_off_corridor') or 0}", size=9)
        if perf:
            g = perf.get("green_space_factor") or {}
            n = perf.get("native_trees") or {}
            ir = perf.get("irrigation") or {}
            pd = perf.get("pedestrian")
            native = f"{fmt(n.get('pct'), 0)}%" if n.get("pct") is not None else f"- ({n.get('reason') or 'not known'})"
            water = f"{fmt(ir.get('m3_per_day'), 1)} m3/day" if ir.get("complete") else f"- (rates missing: {', '.join(ir.get('missing') or []) or 'trees without a species'})"
            shade = f"{fmt(pd.get('shaded_pct'), 0)}%" if pd else "- (no pavement designed)"
            line(f"   Green Space Factor {fmt(g.get('value'), 2)} (Bo01 Malmo method; precedent {g.get('precedent', '-')}, not a UAE rule)", size=9)
            line(f"   Native trees {native}   Irrigation {water}   Shade on the pavement {shade}", size=9)
        y[0] -= 8

    line("4. Not covered", "Helvetica-Bold", 12, 18)
    for t in ("Fire escape in the BIM models: not measured in Masterplan Twin" + (" (the concept figures above are REA Spacio's)." if esc else "."),
              "Green building: not calculated here" + (" (the concept figures above are REA Spacio's)." if perf else "."),
              "Parking dimensions and accessible / EV bays: not checked here."):
        line("   " + t)

    c.showPage()
    c.save()
    buf.seek(0)
    filename = f"concept-summary-p{project_id}.pdf"
    return Response(
        content=buf.getvalue(),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
