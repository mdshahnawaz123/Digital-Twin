"""Concepts from REA Spacio: import (with Spacio verification), versions, compare, unit register, roles."""
import io
import json
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.auth import create_user_session, hash_password
from app.database import get_session_factory
from app.main import app
from app.models import Project, Unit, UnitCommercial, User

FIX = Path(__file__).parent / "fixtures" / "concepts"
V1, V2 = (FIX / "tower_v1.concept.json").read_bytes(), (FIX / "tower_v2.concept.json").read_bytes()
_default = r"C:\3EH\rea_spacio" if os.name == "nt" else ""
SPACIO = os.getenv("MT_TEST_SPACIO_DIR") or (_default if _default and Path(_default, "tools", "verify-concept-package.mjs").exists() else "")


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    monkeypatch.setenv("MT_SPACIO_DIR", SPACIO or "/nonexistent-spacio")
    db = get_session_factory()()
    try:
        users = {}
        for role in ("admin", "editor", "viewer"):
            u = User(username=f"cc_{role}", password_hash=hash_password("CcPassw0rd!"), role=role)
            db.add(u)
            db.commit()
            s = create_user_session(db, u)
            users[role] = {"sid": s.id, "csrf": s.csrf_token}
        p = Project(name="Concept project")
        q = Project(name="Other project")
        db.add_all([p, q])
        db.commit()
        return {"project": p.id, "other": q.id, "users": users}
    finally:
        db.close()


def _c(env, role):
    c = TestClient(app)
    c.cookies.set("session_id", env["users"][role]["sid"])
    return c, {"X-CSRF-Token": env["users"][role]["csrf"]}


def _import(c, h, pid, data, name="x.concept.json"):
    return c.post(f"/api/projects/{pid}/concepts", headers=h, files={"file": (name, io.BytesIO(data), "application/json")})


def test_import_verify_versions_and_roles(env):
    pid = env["project"]
    c, h = _c(env, "editor")
    r = _import(c, h, pid, V1)
    assert r.status_code == 201, r.text
    v1 = r.json()
    assert v1["version_no"] == 1 and v1["option_name"] == "Option B" and v1["source_project"] == "Sample Concept Tower"
    assert v1["unit_count"] == 180 and v1["totals"]["units"] == 180
    if SPACIO:
        assert v1["verified"] is True, v1["verify_note"]
        assert "Verified with spacio-engine/3" in v1["verify_note"]   # fixtures re-run with REA Spacio engine 3 (tools/rerun-concept-package.mjs)
    else:
        assert v1["verified"] is None and "as ArchiTwin Concept exported them" in v1["verify_note"]
    assert "finance" in v1 and v1["finance"]["confidential"] is True

    assert _import(c, h, pid, V1).status_code == 409  # the same package twice
    assert _import(c, h, pid, b"not json").status_code == 400
    assert _import(c, h, pid, json.dumps({"schema": "other"}).encode()).status_code == 400
    cv, hv = _c(env, "viewer")
    assert _import(cv, hv, pid, V2).status_code == 403

    v2 = _import(c, h, pid, V2).json()
    assert v2["version_no"] == 2 and v2["parent_package_id"] == v1["package_id"] and v2["unit_count"] == 160

    # viewers see versions and figures, never the finance block or the file
    rows = cv.get(f"/api/projects/{pid}/concepts", headers=hv).json()
    assert [x["version_no"] for x in rows] == [2, 1] and all("finance" not in x for x in rows)
    d = cv.get(f"/api/projects/{pid}/concepts/{v1['id']}", headers=hv).json()
    assert "finance" not in d and d["outputs"]["buildings"][0]["tag"] == "B1"
    assert len(d["outputs"]["buildings"][0]["unit_list"]) == 180 and d["outputs"]["landscape"]["trees"] == 6
    assert cv.get(f"/api/projects/{pid}/concepts/{v1['id']}/file", headers=hv).status_code == 403
    f = c.get(f"/api/projects/{pid}/concepts/{v1['id']}/file", headers=h)
    assert f.status_code == 200 and f.content == V1
    assert "finance" in c.get(f"/api/projects/{pid}/concepts/{v1['id']}", headers=h).json()

    # what changed from v1 to v2
    cmp_v = cv.get(f"/api/projects/{pid}/concepts/{v1['id']}/compare", params={"to": v2["id"]}, headers=hv).json()
    units = next(t for t in cmp_v["totals"] if t["key"] == "units")
    assert (units["before"], units["after"], units["delta"]) == (180, 160, -20)
    assert len(cmp_v["units_removed"]) == 20 and all(u.startswith("B1-L1") for u in cmp_v["units_removed"])
    assert cmp_v["units_added"] == [] and "finance" not in cmp_v
    assert any(p["key"] == "required" for p in cmp_v["parking"])
    assert "finance" in c.get(f"/api/projects/{pid}/concepts/{v1['id']}/compare", params={"to": v2["id"]}, headers=h).json()

    # a version id from another project is not found
    assert c.get(f"/api/projects/{env['other']}/concepts/{v1['id']}", headers=h).status_code == 404
    assert c.get(f"/api/projects/{pid}/concepts/{v1['id']}/compare", params={"to": 999999}, headers=h).status_code == 404


def test_concept_escape_and_landscape_figures_come_from_the_package(env):
    """Escape and landscape performance are shown exactly as REA Spacio exported them, with their source; never invented."""
    pid = env["project"]
    c, h = _c(env, "editor")
    cv, hv = _c(env, "viewer")
    none = cv.get(f"/api/projects/{pid}/fire-egress", headers=hv).json()
    assert none["available"] is False and "No concept package" in none["reason"] and none["buildings"] == []
    assert _import(c, h, pid, V1).status_code == 201
    pkg = json.loads(V1)
    fe = cv.get(f"/api/projects/{pid}/fire-egress", headers=hv).json()
    assert fe["available"] is True and fe["scope"] == "concept" and "not the BIM models" in fe["source"]
    assert fe["buildings"] == pkg["outputs"]["escape"]["buildings"], "the figures are REA Spacio's, unchanged"
    assert fe["limits"] == pkg["outputs"]["escape"]["limits"] and "Not a fire-engineering assessment" in fe["method"]
    b = fe["buildings"][0]
    assert fe["max_travel_m"] == b["travel_m"] and fe["status"] == ("pass" if b["travel_ok"] and b["dead_end_ok"] and b["stairs_apart_ok"] is not False and not b["homes_off_corridor"] else "fail")
    land = cv.get(f"/api/projects/{pid}/landscape/metrics", headers=hv).json()
    perf = pkg["outputs"]["landscape"]["performance"]
    assert land["performance"] == perf and land["not_in_package"] == [] and "spacio-engine/3" in land["source"]
    assert land["performance"]["green_space_factor"]["value"] == perf["green_space_factor"]["value"]
    # the concept summary PDF carries them, labelled as REA Spacio's concept screening
    pdf = c.get(f"/api/projects/{pid}/authority-dossier.pdf", headers=h)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    # a package from engine 1 (no escape, no performance) says so instead of showing anything
    old = json.loads(V2)
    old["outputs"].pop("escape", None)
    old["outputs"]["landscape"].pop("performance", None)
    old["package_id"] = "11111111-2222-3333-4444-555555555555"
    old["parent_package_id"] = None
    assert _import(c, h, env["other"], json.dumps(old).encode()).status_code == 201
    fe_old = cv.get(f"/api/projects/{env['other']}/fire-egress", headers=hv).json()
    assert fe_old["available"] is False and "engine 1" in fe_old["reason"]
    land_old = cv.get(f"/api/projects/{env['other']}/landscape/metrics", headers=hv).json()
    assert land_old["performance"] is None and "engine 1" in land_old["performance_note"]


def test_tampered_package_does_not_verify(env):
    if not SPACIO:
        pytest.skip("REA Spacio is not available to verify (set MT_TEST_SPACIO_DIR)")
    pkg = json.loads(V1)
    pkg["package_id"] = "11111111-2222-3333-4444-555555555555"
    pkg["outputs"]["totals"]["gfa"] += 1000  # someone edits the figures by hand
    c, h = _c(env, "editor")
    r = _import(c, h, env["project"], json.dumps(pkg).encode())
    assert r.status_code == 201
    assert r.json()["verified"] is False and "Does not verify" in r.json()["verify_note"]
    assert c.post(f"/api/projects/{env['project']}/concepts/{r.json()['id']}/to-register", headers=h).status_code == 400


def test_homes_go_to_the_unit_register_and_survive_a_rebuild(env):
    pid = env["project"]
    c, h = _c(env, "editor")
    v1 = _import(c, h, pid, V1).json()
    r = c.post(f"/api/projects/{pid}/concepts/{v1['id']}/to-register", headers=h).json()
    assert (r["added"], r["updated"], r["removed"]) == (180, 0, 0)
    db = get_session_factory()()
    try:
        units = db.query(Unit).filter(Unit.project_id == pid).all()
        assert len(units) == 180 and all(u.key_source == "concept" for u in units)
        u = next(x for x in units if x.unit_key == "B1-L17-U001")
        assert u.building == "Tower A" and u.storey == "L17" and u.unit_type in ("Studio", "1 Bed", "2 Bed", "3 Bed")
        # a home that will disappear in v2 already has sales data
        db.add(UnitCommercial(project_id=pid, unit_key="B1-L17-U001", status="reserved", price=1.0))
        db.add(Unit(project_id=pid, unit_key="B1-L01-U001-X", sort_key="x", building="Tower A", storey="L01", unit_type="Studio",
                    key_source="excel"))
        db.commit()
    finally:
        db.close()
    v2 = _import(c, h, pid, V2).json()
    r2 = c.post(f"/api/projects/{pid}/concepts/{v2['id']}/to-register", headers=h).json()
    assert r2["updated"] == 160 and r2["removed"] == 19 and r2["kept_with_sales"] == ["B1-L17-U001"]
    # rebuilding the register from the models keeps concept homes (there are no models in this project)
    from app.unit_register import build_unit_register
    db = get_session_factory()()
    try:
        build_unit_register(db, pid)
        db.commit()
        left = db.query(Unit).filter(Unit.project_id == pid).all()
        assert sum(1 for x in left if x.key_source == "concept") == 161 and any(x.key_source == "excel" for x in left)
    finally:
        db.close()
    cv, hv = _c(env, "viewer")
    assert cv.post(f"/api/projects/{pid}/concepts/{v2['id']}/to-register", headers=hv).status_code == 403


def test_without_spacio_the_version_is_stored_as_not_verified(env, monkeypatch):
    monkeypatch.setenv("MT_SPACIO_DIR", "/nonexistent-spacio")
    c, h = _c(env, "editor")
    r = _import(c, h, env["project"], V1).json()
    assert r["verified"] is None and "Not verified here" in r["verify_note"]
    # not verified is not the same as failed: homes can still go to the register
    assert c.post(f"/api/projects/{env['project']}/concepts/{r['id']}/to-register", headers=h).status_code == 200


def test_one_version_on_site_for_everyone(env):
    pid = env["project"]
    c, h = _c(env, "editor")
    v1 = _import(c, h, pid, V1).json()
    v2 = _import(c, h, pid, V2).json()
    assert all(not x["on_site"] for x in c.get(f"/api/projects/{pid}/concepts", headers=h).json())
    assert c.post(f"/api/projects/{pid}/concepts/{v1['id']}/site", json={"on": True}, headers=h).json()["on_site"] is True
    assert c.post(f"/api/projects/{pid}/concepts/{v2['id']}/site", json={"on": True}, headers=h).status_code == 200
    cv, hv = _c(env, "viewer")
    rows = {x["version_no"]: x["on_site"] for x in cv.get(f"/api/projects/{pid}/concepts", headers=hv).json()}
    assert rows == {1: False, 2: True}, "only one version is on the site, and viewers see which"
    assert cv.post(f"/api/projects/{pid}/concepts/{v1['id']}/site", json={"on": True}, headers=hv).status_code == 403
    assert c.post(f"/api/projects/{pid}/concepts/{v2['id']}/site", json={"on": False}, headers=h).json()["on_site"] is False
    assert c.post(f"/api/projects/{env['other']}/concepts/{v2['id']}/site", json={"on": True}, headers=h).status_code == 404


def test_spacio_ifc_roundtrip_replaces_concept_units_and_matches_drift(env, tmp_path, monkeypatch):
    if not SPACIO:
        pytest.skip("REA Spacio is not available to export IFC (set MT_TEST_SPACIO_DIR)")
    import shutil
    import subprocess
    from app.bim_checks import run_bim_quality_checks
    from app.data_health import calculate_data_health
    from app.models import ModelFile
    from app.unit_register import build_unit_register
    from app.worker import process_model_job

    pid = env["project"]
    c, h = _c(env, "editor")
    ca, ha = _c(env, "admin")

    v1 = _import(c, h, pid, V1).json()
    v2 = _import(c, h, pid, V2).json()

    # 1. Approve v2 in the Decision Room
    dec = c.post(f"/api/projects/{pid}/decisions", json={"title": "Approve Tower A Option B", "concept_ids": [v1["id"], v2["id"]]}, headers=h).json()
    decided = ca.post(
        f"/api/projects/{pid}/decisions/{dec['id']}/decide",
        json={"concept_id": v2["id"], "reason": "Approved 16-storey Option B for BIM development", "show_on_site": True},
        headers=ha,
    )
    assert decided.status_code == 200

    # 2. Add concept homes to unit register and attach a sale to B1-L00-U001
    reg = c.post(f"/api/projects/{pid}/concepts/{v2['id']}/to-register", headers=h).json()
    assert reg["added"] == 160
    db = get_session_factory()()
    try:
        db.add(UnitCommercial(project_id=pid, unit_key="B1-L00-U001", status="sold", price=1250000.0))
        db.commit()
    finally:
        db.close()

    # 3. Export IFC4 and Excel directly from REA Spacio's toIFC / toXLSX engines using v2's inputs + Dubai map origin
    ifc_out = tmp_path / "tower_v2_spacio.ifc"
    xlsx_out = tmp_path / "tower_v2_spacio.xlsx"
    node = shutil.which("node")
    script = (
        "import fs from 'node:fs'; import vm from 'node:vm'; "
        "globalThis.self = globalThis; globalThis.window = globalThis; "
        "vm.runInThisContext(fs.readFileSync('./web/vendor/clipper.js', 'utf8')); "
        "vm.runInThisContext(fs.readFileSync('./web/vendor/xlsx.full.min.js', 'utf8')); "
        "const { computeDesign } = await import('./web/js/metrics.js'); "
        "const { toIFC, toXLSX } = await import('./web/js/exports.js'); "
        f"const pkg = JSON.parse(fs.readFileSync({json.dumps(str(FIX / 'tower_v2.concept.json'))}, 'utf8')); "
        "pkg.inputs.project.site.origin = { lat: 24.960882, lon: 55.150691 }; "
        "const D = computeDesign(pkg.inputs.project, pkg.inputs.alt); "
        "const ifc = toIFC(pkg.inputs.project, D, pkg.project.alternative_name); "
        "const xlsx = toXLSX(pkg.inputs.project, D, pkg.project.alternative_name, {}); "
        f"fs.writeFileSync({json.dumps(str(ifc_out))}, ifc); "
        f"fs.writeFileSync({json.dumps(str(xlsx_out))}, Buffer.from(xlsx));"
    )
    subprocess.run(
        [node, "--experimental-default-type=module", "--loader", "./tests/vendor-loader.mjs", "-e", script],
        cwd=SPACIO,
        check=True,
    )
    assert ifc_out.exists() and ifc_out.stat().st_size > 1000
    assert xlsx_out.exists() and xlsx_out.stat().st_size > 1000

    # Verify REA Spacio's Excel export imports cleanly into merge_excel_schedule and upgrades concept -> excel
    from app.unit_register import merge_excel_schedule
    db = get_session_factory()()
    try:
        proj = db.get(Project, pid)
        proj.origin_easting = 480000.0
        proj.origin_northing = 2760000.0
        proj.origin_elevation = 0.0
        proj.origin_crs = "EPSG:3997"
        db.commit()

        xl_res = merge_excel_schedule(db, pid, xlsx_out.read_bytes(), "tower_v2_spacio.xlsx")
        assert xl_res["status"] == "success", xl_res
        xl_units = db.query(Unit).filter(Unit.project_id == pid).all()
        assert len(xl_units) == 160 and all(u.key_source == "excel" for u in xl_units)
    finally:
        db.close()

    # 4. Ingest the REA Spacio IFC into Masterplan Twin (mock frag conversion for speed)
    monkeypatch.setattr(
        "app.worker.convert_ifc_to_frag_subprocess",
        lambda ifc_p, frag_p: (frag_p.parent.mkdir(parents=True, exist_ok=True), frag_p.write_bytes(b"FRAG"), {"wall_time_ms": 1.0})[2],
    )
    db = get_session_factory()()
    try:
        m = ModelFile(
            project_id=pid,
            name="Tower A",
            filename="tower_v2_spacio.ifc",
            ifc_path=str(ifc_out),
            sha256="spacio_v2_sha256",
            status="uploaded",
            is_latest=True,
        )
        db.add(m)
        db.commit()
        db.refresh(m)

        process_model_job(m.id, db)
        db.refresh(m)
        from app.concepts import auto_placement
        pkg_with_origin = json.loads(V2)
        pkg_with_origin["inputs"]["project"]["site"]["origin"] = {"lat": 24.960882, "lon": 55.150691}
        expected_pl = auto_placement(pkg_with_origin, db.get(Project, pid))
        assert m.georef_source == "gps"
        assert abs((m.place_x or 0.0) - expected_pl["x"]) < 0.05
        assert abs((m.place_y or 0.0) - expected_pl["y"]) < 0.05
        assert abs((m.place_rot_deg or 0.0) - expected_pl["rot_deg"]) < 0.01

        chk_results = run_bim_quality_checks(pid, db)
        reg_after = build_unit_register(db, pid)
        health = calculate_data_health(db, pid)

        # Verify all 160 concept units were upgraded to model-explicit, no Core/Corridor pollution
        assert reg_after["explicit_count"] == 160
        assert reg_after["missing_count"] == 0
        units = db.query(Unit).filter(Unit.project_id == pid).all()
        assert len(units) == 160
        assert all(u.key_source == "model-explicit" for u in units)
        u0 = next(u for u in units if u.unit_key == "B1-L00-U001")
        assert u0.building == "Tower A"
        assert u0.internal_area > 0

        # Commercial sale on B1-L00-U001 survived the concept -> IFC transition
        comm = db.query(UnitCommercial).filter(UnitCommercial.project_id == pid, UnitCommercial.unit_key == "B1-L00-U001").first()
        assert comm is not None and comm.status == "sold" and comm.price == 1250000.0

        # Data Health is 100% green
        assert len(health) == 1
        assert health[0]["status"] == "green", health[0]
        assert health[0]["rooms_with_unit_number_pct"] == 100.0
        assert health[0]["units_explicit"] == 160

        # BIM Quality Checks: zero errors/warnings on space numbers, containers, storeys, or walls
        bad_rules = {r.rule_id for r in chk_results if r.rule_id in ("duplicate_space_number", "unnamed_spatial_container", "duplicate_storey_name", "element_without_storey", "wall_missing_is_external")}
        assert bad_rules == set(), [(r.rule_id, r.message) for r in chk_results]
    finally:
        db.close()

    # 5. Verify Concept Drift matches the approved concept with 0 drift + Gatekeeper & Viewer money masking
    drift_res = c.get(f"/api/projects/{pid}/drift", headers=h).json()
    assert drift_res["status"] == "same", drift_res
    assert drift_res["drift_count"] == 0
    assert drift_res["buildings"][0]["units_building"] == "Tower A"
    assert drift_res["buildings"][0]["levels_building"] == "Tower A"
    assert drift_res["gatekeeper"]["verdict"] == "PASS"
    assert drift_res["gatekeeper"]["delta_homes"] == 0
    assert "financial_impact" in drift_res
    cv, hv = _c(env, "viewer")
    cv_drift = cv.get(f"/api/projects/{pid}/drift", headers=hv).json()
    assert "financial_impact" not in cv_drift
    assert cv_drift["gatekeeper"]["verdict"] == "PASS"

    # 6. Verify 1-click Live Sync (pull-live), Context Seed (seed-studio), Clash Matrix, and Embodied Carbon Scorecard
    ctx = c.get(f"/api/projects/{pid}/concepts/context", headers=h).json()
    assert ctx["epsg"] == "EPSG:3997"
    assert len(ctx["buildings"]) == 1 and ctx["buildings"][0]["name"] == "Tower A" and ctx["buildings"][0]["homes"] == 160
    assert len(ctx["context_buildings"]) == 1 and len(ctx["context_buildings"][0]["outer"]) == 4

    ctx_dl = c.get(f"/api/projects/{pid}/concepts/context/download", headers=h)
    assert ctx_dl.status_code == 200
    assert "application/json" in ctx_dl.headers.get("content-type", "")
    assert f"masterplan-context-p{pid}.json" in ctx_dl.headers.get("content-disposition", "")
    dl_data = ctx_dl.json()
    assert dl_data["epsg"] == "EPSG:3997"
    assert len(dl_data["context_buildings"]) == 1

    seed_res = c.post(f"/api/projects/{pid}/concepts/seed-studio", json={}, headers=h).json()
    assert seed_res["context_buildings_count"] == 1
    assert seed_res["project_doc"]["site"]["context"]["buildings"][0]["name"] == "Tower A"

    clashes_res = c.get(f"/api/projects/{pid}/clashes", headers=h).json()
    assert clashes_res["models_checked"] == 1
    assert isinstance(clashes_res["clashes"], list)

    carbon_ed = c.get(f"/api/projects/{pid}/carbon", headers=h).json()
    # indicative only: factors are ICE v3 (sourced, see app/carbon.py), unmeasured elements are counted (never estimated),
    # no letter rating
    assert carbon_ed["indicative"] is True and "ICE database v3.0" in carbon_ed["factors_basis"]
    assert carbon_ed["scope"] == "A1–A3" and all(row["factor_source"].startswith("ICE v3") for row in carbon_ed["by_category"])
    assert "rating" not in carbon_ed
    assert carbon_ed["total_kg_co2e"] >= 0
    for row in carbon_ed["by_category"]:
        assert abs(row["kg_co2e"] - row["quantity"] * row["factor_kg_per_unit"]) <= 0.01 * row["factor_kg_per_unit"] + 0.1
    carbon_vw = cv.get(f"/api/projects/{pid}/carbon", headers=hv).json()
    assert "cost_carbon_tradeoff" not in carbon_vw

    # 7. Verify Wave 4: Fire Egress (DCD), Unit Reservation PDF Sheet (with viewer price masking), 5D VE Simulator, and BMS Telemetry
    fire_res = c.get(f"/api/projects/{pid}/fire-egress", headers=h).json()
    # the BIM models carry no stairs linked to units; the escape shown is REA Spacio's own, from the concept package
    assert fire_res["routes"] == []
    assert (fire_res["available"] is True and fire_res["scope"] == "concept" and fire_res["buildings"]) or (fire_res["available"] is False and fire_res["reason"])

    pdf_ed = c.get(f"/api/projects/{pid}/units/B1-L00-U001/sheet.pdf", headers=h)
    assert pdf_ed.status_code == 200 and pdf_ed.content.startswith(b"%PDF")
    pdf_vw = cv.get(f"/api/projects/{pid}/units/B1-L00-U001/sheet.pdf", headers=hv)
    assert pdf_vw.status_code == 200 and pdf_vw.content.startswith(b"%PDF")
    assert b"1,250,000" not in pdf_vw.content

    ve_ed = c.post(
        f"/api/projects/{pid}/ve-simulator",
        json={"facade_spec": "precast_punched", "structure_spec": "ggbs_low_carbon", "mep_spec": "smart_vrf_heat_recovery"},
        headers=h,
    ).json()
    assert ve_ed["scenario_tonnes_co2e"] <= ve_ed["baseline_tonnes_co2e"]
    assert ve_ed["indicative"] is True and "assumed multipliers" in ve_ed["basis"].lower()
    # a cost delta is only given when the project has a cost total; never from an assumed rate per m2
    assert ("financial_delta" in ve_ed) == ("cost_carbon_tradeoff" in carbon_ed)
    ve_vw = cv.post(f"/api/projects/{pid}/ve-simulator", json={}, headers=hv).json()
    assert "financial_delta" not in ve_vw

    ops_res = c.get(f"/api/projects/{pid}/operations/telemetry", headers=h).json()
    assert ops_res["available"] is False and ops_res["buildings"] == []   # no BMS connected: nothing to report

    # 8. Verify Move 1: Landscape Microclimate & Green Space Factor (GSF) metrics
    land = c.get(f"/api/projects/{pid}/landscape/metrics", headers=h)
    if land.status_code == 200:
        land_res = land.json()
        assert land_res["project_id"] == pid and land_res["source"].startswith("REA Spacio")
        assert "water_budget" not in land_res and "microclimate" not in land_res   # the old invented blocks are gone
    else:
        assert land.status_code == 404   # no landscape in the package: no demo values
    assert c.get("/api/projects/999999/landscape/metrics", headers=h).status_code == 404

    # 9. Verify Move 2: Authority Compliance Dossier PDF (DCD, Al Sa'fat, RTA, RERA)
    dossier_ed = c.get(f"/api/projects/{pid}/authority-dossier.pdf", headers=h)
    assert dossier_ed.status_code == 200 and dossier_ed.content.startswith(b"%PDF")
    dossier_vw = cv.get(f"/api/projects/{pid}/authority-dossier.pdf", headers=hv)
    assert dossier_vw.status_code == 200 and dossier_vw.content.startswith(b"%PDF")
    assert b"Compliant" not in dossier_ed.content and b"COMPLIANT" not in dossier_ed.content

    # 10. Verify Move 3: 4D Phasing & Handover Simulation (Timeline, Elevation filters, Financial Tranches)
    phase_ed = c.get(f"/api/projects/{pid}/phasing/timeline", headers=h).json()
    # phasing comes from the imported programme (4D Progress), not a fixed timeline
    assert phase_ed["project_id"] == pid and phase_ed["available"] is False and phase_ed["phases"] == []
    phase_vw = cv.get(f"/api/projects/{pid}/phasing/timeline", headers=hv).json()
    assert phase_vw["available"] is False and "financial_summary" not in phase_vw

    pkg_live = json.loads(V1)
    pkg_live["package_id"] = "99999999-8888-7777-6666-555555555555"
    live_res = c.post(f"/api/projects/{pid}/concepts/pull-live", json={"package": pkg_live, "show_on_site": True}, headers=h)
    assert live_res.status_code == 201, live_res.text
    assert live_res.json()["version_no"] == 3
    assert live_res.json()["on_site"] is True


def test_a_design_of_a_confidential_project_stays_in_confidential_projects(env):
    """ArchiTwin Concept marks such a package; by file and by direct sending it is refused in any other project."""
    pkg = json.loads(V1)
    pkg["project"]["confidential"] = True
    c, h = _c(env, "editor")
    r = _import(c, h, env["project"], json.dumps(pkg).encode())
    assert r.status_code == 409 and "confidential" in r.json()["detail"]
    r = c.post(f"/api/projects/{env['project']}/concepts/pull-live", headers=h, json={"package": pkg})
    assert r.status_code == 409
    assert c.get(f"/api/projects/{env['project']}/concepts", headers=h).json() == []
    db = get_session_factory()()
    try:
        db.get(Project, env["project"]).is_confidential = True
        db.commit()
    finally:
        db.close()
    assert _import(c, h, env["project"], json.dumps(pkg).encode()).status_code == 201
