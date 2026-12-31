"""Concepts: versions of a design handed over from REA Spacio (Project ▾ → Concepts).

Import (editors) keeps the package file unchanged in project storage and verifies it with the Spacio engine. Everyone on
the project sees the versions, figures and 3D massing; the finance block, the inputs and the file itself are for editors
and admins only (they hold the firm's commercial assumptions). Packages are never sent to any AI.
"""
import json
import math
import tempfile
from typing import Optional
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import get_effective_role, require_admin, require_authenticated, require_editor_or_admin, verify_csrf
from app.concepts import (MAX_BYTES, UNIT_LABELS, PackageError, auto_placement, compare, parse_package, project_epsg, units_of,
                          verify_with_spacio)
from app.database import get_db
from app.models import ConceptVersion, Project, Unit, UnitCommercial
from app.storage import get_storage, project_key

router = APIRouter(prefix="/api/projects", tags=["concepts"])


def _project(db: Session, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Project not found")
    return p


def _version(db: Session, project_id: int, concept_id: int) -> ConceptVersion:
    v = db.get(ConceptVersion, concept_id)
    if v is None or v.project_id != project_id:  # concept_id is not checked by the firm guard
        raise HTTPException(status_code=404, detail="Not found")
    return v


def _can_see_money(request: Request, db: Session) -> bool:
    role = get_effective_role(request, db)
    return role is None or role in ("editor", "admin")


def _summary(v: ConceptVersion, money: bool) -> dict:
    d = {"id": v.id, "version_no": v.version_no, "package_id": v.package_id, "parent_package_id": v.parent_package_id,
         "option_name": v.option_name, "source_project": v.source_project, "created_by": v.created_by, "exported_at": v.exported_at,
         "imported_by": v.imported_by, "imported_at": v.imported_at, "verified": v.verified, "verify_note": v.verify_note,
         "totals": json.loads(v.totals_json or "{}"), "unit_count": v.unit_count, "file_size": v.file_size,
         "on_site": bool(v.on_site),
         "placement": {"x": v.place_x or 0.0, "y": v.place_y or 0.0, "rot_deg": v.place_rot_deg or 0.0,
                       "source": v.placement_source or "none", "note": v.placement_note or ""}}
    if money:
        d["finance"] = json.loads(v.finance_json or "{}")
    return d


def _apply_placement(v: ConceptVersion, pl: dict) -> None:
    v.place_x, v.place_y, v.place_rot_deg = float(pl["x"]), float(pl["y"]), float(pl["rot_deg"])
    v.placement_source, v.placement_note = pl["source"], pl["note"]


def _load(v: ConceptVersion) -> dict:
    data = get_storage().read_bytes(v.storage_key)
    if data is None:
        raise HTTPException(status_code=404, detail="The package file is missing from storage")
    return json.loads(data.decode("utf-8"))


def _ingest_concept_bytes(db: Session, project: Project, data: bytes, user, show_on_site: bool = False) -> dict:
    project_id = project.id
    try:
        pkg = parse_package(data)
    except PackageError as e:
        raise HTTPException(status_code=413 if "20 MB" in str(e) else 400, detail=str(e))
    # ArchiTwin Concept marks the package of a confidential project; it stays where people and AI are kept out the same way
    if (pkg["project"] if isinstance(pkg["project"], dict) else {}).get("confidential") is True and not project.is_confidential:
        raise HTTPException(status_code=409, detail="This design is from a confidential project. Choose a project that was made as confidential.")
    pid = str(pkg["package_id"])
    if db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id, ConceptVersion.package_id == pid).first():
        raise HTTPException(status_code=409, detail="This package is already in the project")
    with tempfile.NamedTemporaryFile(delete=False, suffix=".concept.json") as tmp:
        tmp.write(data)
        tmp_path = Path(tmp.name)
    try:
        verified, note = verify_with_spacio(tmp_path)
        last = db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).order_by(ConceptVersion.version_no.desc()).first()
        if show_on_site and verified is not False:
            db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).update({ConceptVersion.on_site: False})
        v = ConceptVersion(project_id=project_id, version_no=(last.version_no + 1) if last else 1, package_id=pid,
                           parent_package_id=pkg.get("parent_package_id"), option_name=str(pkg["project"].get("alternative_name") or "")[:255],
                           source_project=str(pkg["project"].get("name") or "")[:255], created_by=str(pkg.get("created_by") or "")[:100],
                           exported_at=str(pkg.get("created_at") or "")[:40], imported_by=getattr(user, "username", "") or "",
                           imported_at=datetime.utcnow(), storage_key="", file_size=len(data),
                           inputs_hash=pkg["hashes"]["inputs"], outputs_hash=pkg["hashes"]["outputs"], verified=verified, verify_note=note,
                           totals_json=json.dumps(pkg["outputs"]["totals"]), finance_json=json.dumps(pkg.get("finance") or {}),
                           unit_count=len(units_of(pkg)), on_site=bool(show_on_site and verified is not False))
        _apply_placement(v, auto_placement(pkg, project))  # from the plot's map location, when the project grid is known
        db.add(v)
        db.flush()
        v.storage_key = project_key(db, project_id, "concepts", f"{v.id}_{pid}.concept.json")
        get_storage().put_file(v.storage_key, tmp_path)
        db.commit()
        db.refresh(v)
        return _summary(v, True)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        tmp_path.unlink(missing_ok=True)


@router.post("/{project_id}/concepts", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
async def import_concept(project_id: int, request: Request, file: UploadFile = File(...), db: Session = Depends(get_db),
                         user=Depends(require_editor_or_admin)):
    project = _project(db, project_id)
    data = await file.read(MAX_BYTES + 1)
    return _ingest_concept_bytes(db, project, data, user, show_on_site=False)


class LiveSyncRequest(BaseModel):
    spacio_project_id: Optional[str] = None
    alternative_id: Optional[str] = None
    show_on_site: bool = True
    package: Optional[dict] = None


@router.post("/{project_id}/concepts/pull-live", status_code=status.HTTP_201_CREATED, dependencies=[Depends(verify_csrf)])
def pull_live_concept(project_id: int, req: Optional[LiveSyncRequest] = None, db: Session = Depends(get_db),
                      user=Depends(require_editor_or_admin)):
    """One-click live sync: pull the active/latest concept option from the local REA Spacio studio (or accept a direct
    package payload) and place it in Masterplan Twin without manual file export/import."""
    project = _project(db, project_id)
    body = req or LiveSyncRequest()
    if body.package is not None:
        raw_bytes = json.dumps(body.package).encode("utf-8")
        return _ingest_concept_bytes(db, project, raw_bytes, user, show_on_site=body.show_on_site)

    from urllib.error import HTTPError, URLError
    from urllib.parse import urlencode, urljoin, urlparse
    from urllib.request import Request as UrlRequest, urlopen
    from app.api.design_options import STATUS_HOST_DISALLOWED_DETAIL, _is_allowed_status_host, _studio_config
    from app.config import settings

    cfg = _studio_config()
    if not cfg.get("enabled") or not cfg.get("url"):
        raise HTTPException(status_code=400, detail=cfg.get("error") or "REA Spacio Design Studio URL is not configured")
    parsed = urlparse(cfg["url"])
    if not _is_allowed_status_host(parsed.hostname):
        raise HTTPException(status_code=400, detail=STATUS_HOST_DISALLOWED_DETAIL)

    spacio_pid = (body.spacio_project_id or "latest").strip()
    if spacio_pid != "latest" and not spacio_pid.isalnum():
        raise HTTPException(status_code=400, detail="Invalid REA Spacio project ID")
    rel_path = f"api/projects/{spacio_pid}/concept-package"
    if body.alternative_id:
        rel_path += "?" + urlencode({"alt": body.alternative_id.strip()})
    target_url = urljoin(cfg["url"].rstrip("/") + "/", rel_path)
    try:
        http_req = UrlRequest(target_url, headers={"Accept": "application/json"})
        with urlopen(http_req, timeout=max(10.0, float(settings.design_studio_timeout_seconds))) as resp:  # noqa: S310
            raw_bytes = resp.read(MAX_BYTES + 1)
    except HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            pass
        raise HTTPException(status_code=502, detail=f"REA Spacio returned HTTP {exc.code}: {err_body[:200]}")
    except (URLError, TimeoutError, OSError) as exc:
        raise HTTPException(status_code=502, detail=f"REA Spacio studio is not reachable at {cfg['url']} ({getattr(exc, 'reason', exc)})")

    return _ingest_concept_bytes(db, project, raw_bytes, user, show_on_site=body.show_on_site)


@router.get("/{project_id}/concepts/context")
def get_concept_context(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Surrounding buildings for REA Spacio: real footprints read from each latest ready model (union of slab
    outlines, the same reader as the model bridge), placed with the model's site placement, and heights from the
    model. A model whose footprint cannot be read is listed with the reason, never given an invented box.
    (Reviewed 2026-11-17: the earlier version drew a 32 x 24 m box at made-up positions for every building and
    fell back to a fixed GPS point.)"""
    project = _project(db, project_id)
    from app.concept_outline import OutlineError, concept_outline
    from app.drift import live_unit_buildings
    from app.models import ModelFile

    units = live_unit_buildings(db, project_id)
    models = db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True)).order_by(ModelFile.id).all()
    buildings, context_buildings, skipped = [], [], []
    for m in models:
        name = m.name or m.filename
        try:
            o = concept_outline(db, m, spaces=False, units=False)
        except OutlineError as exc:
            skipped.append({"model": name, "reason": str(exc)})
            continue
        region = (o.get("building") or {}).get("outline") or []
        if not region:
            skipped.append({"model": name, "reason": "No slab outlines to make a footprint from"})
            continue
        ox, oy = o["origin"]["model_x"], o["origin"]["model_y"]
        pl = o["placement"]
        ca, sa = math.cos(math.radians(pl["rot_deg"])), math.sin(math.radians(pl["rot_deg"]))

        def place(pt):
            x, y = pt[0] + ox, pt[1] + oy
            return [round(ca * x - sa * y + pl["x"], 2), round(sa * x + ca * y + pl["y"], 2)]

        h = (o.get("building") or {}).get("height")
        storeys = (o.get("building") or {}).get("storeys") or 0
        un = next((v for k, v in units.items() if k and (k.lower() in (name or "").lower())), {}) if units else {}
        buildings.append({"name": name, "model_id": m.id, "storeys": storeys, "height_m": h,
                          "homes": un.get("homes", 0), "nia_m2": un.get("nia", 0.0)})
        for i, r in enumerate(region):
            context_buildings.append({"name": name if len(region) == 1 else f"{name} ({i + 1})", "h": h, "storeys": storeys,
                                      "outer": [place(pt) for pt in r["outer"]],
                                      "holes": [[place(pt) for pt in hole] for hole in r.get("holes", [])]})

    origin_gps = None
    epsg = project_epsg(project.origin_crs)
    if epsg and project.origin_easting is not None and project.origin_northing is not None:
        try:
            import pyproj
            lon, lat = pyproj.Transformer.from_crs(epsg, "EPSG:4326", always_xy=True).transform(
                float(project.origin_easting), float(project.origin_northing)
            )
            if math.isfinite(lat) and math.isfinite(lon):
                origin_gps = {"lat": round(float(lat), 6), "lon": round(float(lon), 6)}
        except Exception:
            origin_gps = None

    return {
        "project_id": project.id,
        "project_name": project.name,
        "origin_crs": project.origin_crs,
        "epsg": epsg,
        "origin_easting": project.origin_easting,
        "origin_northing": project.origin_northing,
        "origin_elevation": project.origin_elevation,
        "origin_gps": origin_gps,
        "coordinates": "metres in the project site frame (model coordinates with each model's site placement)",
        "buildings": buildings,
        "context_buildings": context_buildings,
        "skipped": skipped,
    }


@router.get("/{project_id}/concepts/context/download", status_code=status.HTTP_200_OK)
def download_concept_context(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Download surrounding Masterplan Twin 3D BIM context as an offline JSON file for direct import into REA Spacio."""
    ctx = get_concept_context(project_id, db, _u)
    content = json.dumps(ctx, indent=2).encode("utf-8")
    return Response(
        content=content,
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="masterplan-context-p{project_id}.json"'},
    )


@router.post("/{project_id}/concepts/seed-studio", status_code=status.HTTP_200_OK, dependencies=[Depends(verify_csrf)])
def seed_spacio_studio_with_context(project_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    """Create or seed a REA Spacio project pre-populated with this Masterplan Twin project's GPS origin and surrounding
    3D BIM buildings as context obstacles for shadow, daylight, view, and wind analysis."""
    ctx = get_concept_context(project_id, db, _u)
    spacio_doc = {
        "name": f"{ctx['project_name']} — Masterplan Context",
        "confidential": True,
        "site": {
            "address": ctx["project_name"],
            "origin": ctx["origin_gps"],
            "plot": [],   # no plot is known here; REA Spacio asks for one rather than using an invented rectangle
            "context": {
                "buildings": ctx["context_buildings"],
                "roads": [],
                "greens": [],
                "waters": [],
            },
        },
    }
    from urllib.parse import urljoin, urlparse
    from urllib.request import Request as UrlRequest, urlopen
    from app.api.design_options import _is_allowed_status_host, _studio_config
    from app.config import settings

    cfg = _studio_config()
    seeded = False
    spacio_pid = None
    launch_url = cfg.get("url") or "http://127.0.0.1:8777/"
    if cfg.get("enabled") and cfg.get("url"):
        parsed = urlparse(cfg["url"])
        if _is_allowed_status_host(parsed.hostname):
            try:
                target = urljoin(cfg["url"].rstrip("/") + "/", "api/projects")
                payload = json.dumps({"name": spacio_doc["name"], "project": spacio_doc}).encode("utf-8")
                req = UrlRequest(target, data=payload, method="POST", headers={"Content-Type": "application/json", "Origin": cfg["url"].rstrip("/")})
                with urlopen(req, timeout=float(settings.design_studio_timeout_seconds)) as resp:  # noqa: S310
                    created = json.loads(resp.read().decode("utf-8"))
                    spacio_pid = created.get("id")
                    if spacio_pid:
                        seeded = True
                        launch_url = urljoin(cfg["url"].rstrip("/") + "/", f"app.html?id={spacio_pid}")
            except Exception:
                seeded = False

    return {
        "seeded": seeded,
        "spacio_project_id": spacio_pid,
        "launch_url": launch_url,
        "context_buildings_count": len(ctx["context_buildings"]),
        "project_doc": spacio_doc,
    }


@router.get("/{project_id}/concepts")
def list_concepts(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    _project(db, project_id)
    money = _can_see_money(request, db)
    rows = db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).order_by(ConceptVersion.version_no.desc()).all()
    return [_summary(v, money) for v in rows]


@router.get("/{project_id}/concepts/{concept_id}")
def get_concept(project_id: int, concept_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    v = _version(db, project_id, concept_id)
    money = _can_see_money(request, db)
    pkg = _load(v)
    d = _summary(v, money)
    d.update({"outputs": pkg.get("outputs"), "validation": pkg.get("validation"), "decisions": pkg.get("decisions") or [],
              "source": pkg.get("source")})
    return d


@router.get("/{project_id}/concepts/{concept_id}/compare")
def compare_concepts(project_id: int, concept_id: int, request: Request, to: int, db: Session = Depends(get_db),
                     _u=Depends(require_authenticated)):
    a, b = _version(db, project_id, concept_id), _version(db, project_id, to)
    return {"from": a.version_no, "to": b.version_no, **compare(_load(a), _load(b), _can_see_money(request, db))}


@router.get("/{project_id}/concepts/{concept_id}/file")
def download_concept(project_id: int, concept_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    v = _version(db, project_id, concept_id)
    data = get_storage().read_bytes(v.storage_key)
    if data is None:
        raise HTTPException(status_code=404, detail="The package file is missing from storage")
    return Response(content=data, media_type="application/json", headers={
        "Content-Disposition": f'attachment; filename="concept_v{v.version_no}.concept.json"', "Cache-Control": "private, no-store"})


@router.post("/{project_id}/concepts/{concept_id}/to-register", dependencies=[Depends(verify_csrf)])
def to_register(project_id: int, concept_id: int, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    """Put this version's homes into the unit register (source 'concept') so sales can start before the IFC exists.
    Units from models or Excel are never overwritten. Concept homes no longer in this version are removed, unless they
    already have sales data (then they are kept and listed)."""
    v = _version(db, project_id, concept_id)
    if v.verified is False:
        raise HTTPException(status_code=400, detail="This version does not verify; fix it in REA Spacio and import it again")
    units = units_of(_load(v))
    existing = {u.unit_key: u for u in db.query(Unit).filter(Unit.project_id == project_id).all()}
    with_sales = {c.unit_key for c in db.query(UnitCommercial).filter(UnitCommercial.project_id == project_id).all()}
    added = updated = skipped = 0
    for u in units:
        key, cur = u["unit_id"], existing.get(u["unit_id"])
        area = float(u["nia"] or 0)
        fields = dict(sort_key=key, building=str(u["building"])[:100], storey=f"L{int(u['floor'] or 0):02d}",
                      unit_type=UNIT_LABELS.get(u["type"], str(u["type"] or "")), internal_area=area, balcony_area=0.0, total_area=area,
                      source_note=f"Concept v{v.version_no} from REA Spacio")
        if cur is None:
            db.add(Unit(project_id=project_id, unit_key=key, key_source="concept", member_element_guids="[]", **fields))
            added += 1
        elif cur.key_source == "concept":
            for k, val in fields.items():
                setattr(cur, k, val)
            updated += 1
        else:
            skipped += 1  # a unit from the models or an Excel schedule: never overwritten
    keep = {u["unit_id"] for u in units}
    removed, kept_with_sales = 0, []
    for key, cur in existing.items():
        if cur.key_source == "concept" and key not in keep:
            if key in with_sales:
                kept_with_sales.append(key)
            else:
                db.delete(cur)
                removed += 1
    db.commit()
    return {"version_no": v.version_no, "added": added, "updated": updated, "removed": removed,
            "skipped_existing_non_concept": skipped, "kept_with_sales": sorted(kept_with_sales)}


class SiteToggle(BaseModel):
    on: bool


@router.post("/{project_id}/concepts/{concept_id}/site", dependencies=[Depends(verify_csrf)])
def set_on_site(project_id: int, concept_id: int, req: SiteToggle, db: Session = Depends(get_db), _u=Depends(require_editor_or_admin)):
    """Show this version on the site for everyone who opens the project (one at a time), or take it off."""
    v = _version(db, project_id, concept_id)
    if req.on and v.verified is False:
        raise HTTPException(status_code=400, detail="This version does not verify; it cannot be shown on the site")
    db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).update({ConceptVersion.on_site: False})
    v.on_site = bool(req.on)
    db.commit()
    return {"id": v.id, "version_no": v.version_no, "on_site": v.on_site}


class PlacementRequest(BaseModel):
    mode: str  # "map": from the plot's map location; "manual": the values below
    x: Optional[float] = None
    y: Optional[float] = None
    rot_deg: Optional[float] = None


@router.post("/{project_id}/concepts/{concept_id}/placement", dependencies=[Depends(verify_csrf)])
def set_placement(project_id: int, concept_id: int, req: PlacementRequest, db: Session = Depends(get_db),
                  _u=Depends(require_editor_or_admin)):
    """Place the concept on the site: from the plot's map location ("map"), or by hand ("manual": metres east/north of
    the project origin and a turn in degrees). The package itself never changes."""
    project = _project(db, project_id)
    v = _version(db, project_id, concept_id)
    if req.mode == "map":
        pl = auto_placement(_load(v), project)
        if pl["source"] == "none":
            raise HTTPException(status_code=400, detail=pl["note"])
    elif req.mode == "manual":
        vals = (req.x, req.y, req.rot_deg)
        if any(t is None or not math.isfinite(t) for t in vals):
            raise HTTPException(status_code=400, detail="Give x, y (metres) and rot_deg (degrees) as numbers")
        if abs(req.x) > 50000 or abs(req.y) > 50000:
            raise HTTPException(status_code=400, detail="x and y must be within 50 km of the project origin")
        rot = ((req.rot_deg + 180.0) % 360.0) - 180.0
        pl = {"x": round(req.x, 3), "y": round(req.y, 3), "rot_deg": round(rot, 4), "source": "manual",
              "note": f"Placed by hand: {req.x:,.1f} m east and {req.y:,.1f} m north of the project origin, turned {rot:+.2f}°."}
    else:
        raise HTTPException(status_code=400, detail="mode must be 'map' or 'manual'")
    _apply_placement(v, pl)
    db.commit()
    return {"id": v.id, "placement": _summary(v, False)["placement"]}


class GridRequest(BaseModel):
    crs: str  # e.g. "EPSG:3997" (Dubai Local TM)


@router.get("/{project_id}/grid")
def get_grid(project_id: int, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    p = _project(db, project_id)
    return {"crs": p.origin_crs, "epsg": project_epsg(p.origin_crs), "has_origin": p.origin_easting is not None}


@router.post("/{project_id}/grid", dependencies=[Depends(verify_csrf)])
def set_grid(project_id: int, req: GridRequest, db: Session = Depends(get_db), _u=Depends(require_admin)):
    """Admins name the coordinate system the project origin is in (the origin numbers stay as they are). Used to place
    concepts from their map location; the location for sun studies and the GIS export read it too."""
    p = _project(db, project_id)
    epsg = project_epsg(req.crs)
    if epsg is None:
        raise HTTPException(status_code=400, detail="Give an EPSG code, e.g. EPSG:3997 (Dubai Local TM)")
    try:
        import pyproj
        crs = pyproj.CRS.from_user_input(epsg)
        if p.origin_easting is not None and p.origin_northing is not None:
            lon, lat = pyproj.Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(p.origin_easting, p.origin_northing)
            aou = crs.area_of_use
            if aou and not (aou.west - 1 <= lon <= aou.east + 1 and aou.south - 1 <= lat <= aou.north + 1):
                raise HTTPException(status_code=400, detail=f"The project origin is outside the area {epsg} covers ({aou.name}); check the code")
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=400, detail=f"{epsg} is not a coordinate system known here")
    p.origin_crs = epsg
    db.commit()
    return {"crs": p.origin_crs, "epsg": epsg, "name": crs.name}


def current_concept(db: Session, project_id: int):
    """The concept shown on site, else the latest imported one: (version, package) or (None, None)."""
    v = db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id, ConceptVersion.on_site.is_(True)).first()
    if not v:
        v = db.query(ConceptVersion).filter(ConceptVersion.project_id == project_id).order_by(ConceptVersion.version_no.desc()).first()
    if not v:
        return None, None
    return v, _load(v)


def _engine_of(pkg: dict) -> str:
    return str(((pkg or {}).get("source") or {}).get("engine_version") or "unknown engine")


@router.get("/{project_id}/landscape/metrics", status_code=status.HTTP_200_OK)
def get_landscape_metrics(project_id: int, request: Request, db: Session = Depends(get_db), _u=Depends(require_authenticated)):
    """Landscape figures of the concept on site (or the latest concept), exactly as REA Spacio sent them in the package.
    Nothing is invented: a figure the package does not carry is null. Packages from REA Spacio engine 2 also carry the
    performance figures (Green Space Factor, native trees, irrigation, shade on the pavement), each with its method.
    (Reviewed 2026-11-17: an earlier version returned demo values and constants with no source.)"""
    project = _project(db, project_id)
    v, pkg = current_concept(db, project_id)
    if not v:
        raise HTTPException(status_code=404, detail="No concept package has been imported for this project")
    pkg_landscape = (pkg.get("outputs") or {}).get("landscape")
    if not pkg_landscape:
        raise HTTPException(status_code=404, detail="The concept package has no landscape figures")

    def num(key, cast=float):
        val = pkg_landscape.get(key)
        try:
            return cast(val) if val is not None else None
        except (TypeError, ValueError):
            return None

    trees = num("trees", int)
    if trees is None and isinstance(pkg_landscape.get("tree_list"), list):
        trees = len(pkg_landscape["tree_list"])
    perf = pkg_landscape.get("performance") if isinstance(pkg_landscape.get("performance"), dict) else None
    return {
        "project_id": project_id,
        "project_name": project.name,
        "concept_version": v.version_no,
        "concept_on_site": bool(v.on_site),
        "source": f"REA Spacio concept package ({_engine_of(pkg)}), not re-measured here",
        "open_area_m2": num("open_area"),
        "softscape_m2": num("soft"),
        "hardscape_m2": num("hard"),
        "water_features_m2": num("water"),
        "green_roof_m2": num("roof"),
        "unassigned_m2": num("unassigned"),
        "green_pct": num("green_pct"),
        "canopy_pct": num("canopy_pct"),
        "trees_count": trees,
        "zones_count": len(pkg_landscape.get("zones") or []),
        "performance": perf,
        "not_in_package": [] if perf else ["green space factor", "native trees", "irrigation demand", "path shading"],
        "performance_note": None if perf else "This package was made before REA Spacio sent landscape performance (engine 1). Export the concept again from REA Spacio.",
    }
