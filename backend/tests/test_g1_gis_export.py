"""G1: GIS package (IFC + .prj/.wld3 + GeoPackage) checked with GDAL (pyogrio) and PROJ (pyproj) - no ArcGIS needed."""
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

try:  # a missing package must fail the suite, never skip it silently (hard rule: no skipped tests)
    import pyogrio  # noqa: E402
except ImportError as e:  # pragma: no cover
    raise ImportError("G1 needs the GIS packages: run backend\\.venv\\Scripts\\pip install -r backend\\requirements.txt") from e
import shapely  # noqa: E402
from pyproj import CRS  # noqa: E402

from app.database import get_session_factory  # noqa: E402
from app.gis_export import build_package, crs_transform  # noqa: E402
from app.models import Element, ModelFile, Project, Unit  # noqa: E402
from app.sample_generator import generate_all_samples  # noqa: E402
from app.unit_register import build_unit_register, import_commercial_data  # noqa: E402
from app.worker import process_model_job  # noqa: E402


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="G1 project")
        db.add(p)
        db.commit()
        for k in ("A", "B"):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"g1_{k}",
                          status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
        build_unit_register(db, p.id)
        import_commercial_data(db, p.id, b"unit_key,status,price\nA-Unit 101,sold,1500000\n", "c.csv", mode="commit")
        return p.id, samples
    finally:
        db.close()


def _gpkg(zip_path: Path, tmp_path: Path) -> Path:
    with zipfile.ZipFile(zip_path) as z:
        z.extract("masterplan.gpkg", tmp_path)
    return tmp_path / "masterplan.gpkg"


def test_package_contents_crs_counts_geometry(project, tmp_path):
    pid, samples = project
    db = get_session_factory()()
    try:
        out = tmp_path / "pkg.zip"
        manifest = build_package(db, pid, 3997, out, role=None, include_prices=True)
        with zipfile.ZipFile(out) as z:
            names = set(z.namelist())
            # every file listed in the manifest is in the zip with the same sha256
            for k, h in manifest["files"].items():
                assert hashlib.sha256(z.read(k)).hexdigest() == h, k
            prj = z.read("ifc/sample_building_a.prj").decode()
            wld3 = z.read("ifc/sample_building_a.wld3").decode()
        assert {"masterplan.gpkg", "README.txt", "manifest.json", "ifc/sample_building_a.ifc", "ifc/sample_building_b.ifc"} <= names
        assert CRS.from_wkt(prj).equals(CRS.from_epsg(3997), ignore_axis_order=True)

        g = _gpkg(out, tmp_path)
        assert set(n for n, _t in pyogrio.list_layers(g)) == {"buildings", "storeys", "units", "rooms"}
        for lay in ("buildings", "storeys", "units", "rooms"):
            assert pyogrio.read_info(g, layer=lay)["crs"] == "EPSG:3997"
        n_units = db.query(Unit).filter(Unit.project_id == pid).count()
        model_ids = [m.id for m in db.query(ModelFile).filter(ModelFile.project_id == pid)]
        n_spaces = db.query(Element).filter(Element.model_id.in_(model_ids), Element.ifc_type == "IfcSpace").count()
        assert manifest["layers"]["units"] == n_units and manifest["layers"]["rooms"] == n_spaces
        assert manifest["layers"]["buildings"] == 2

        _m, _f, ugeom, ufields = pyogrio.raw.read(g, layer="units")[:4]
        info = pyogrio.read_info(g, layer="units")
        col = {name: ufields[i] for i, name in enumerate(info["fields"])}
        units = {k: shapely.from_wkb(w) for k, w in zip(col["unit_key"], ugeom)}
        _m, _f, bgeom, bfields = pyogrio.raw.read(g, layer="buildings")[:4]
        bcol = {name: bfields[i] for i, name in enumerate(pyogrio.read_info(g, layer="buildings")["fields"])}
        bld = {f: shapely.from_wkb(w) for f, w in zip(bcol["model_file"], bgeom)}
        a101 = units["A-Unit 101"]
        # sample A rooms are 6.75 m x 9.5 m = 64.125 m² (one room per unit)
        assert abs(a101.area - 64.125) / 64.125 < 0.01
        assert bld["sample_building_a.ifc"].contains(a101.centroid)
        assert shapely.get_coordinates(a101, include_z=True)[:, 2].std() < 1e-6  # flat outline at the room's floor
        # Sample A is placed at E 500000 / N 4000000 by its IfcMapConversion; sample B 120 m east, rotated 30°
        ea = samples["A"]
        assert abs(bld["sample_building_a.ifc"].bounds[0] - ea["easting"]) < 30
        cb = bld["sample_building_b.ifc"].centroid
        assert abs(cb.x - samples["B"]["easting"]) < 40 and abs(cb.y - samples["B"]["northing"]) < 40
        assert col["price"][list(col["unit_key"]).index("A-Unit 101")] == 1500000

        # the .wld3 maps the model origin to the map conversion origin
        first = wld3.splitlines()[0].split()
        assert [float(v) for v in first[1].split(",")][:2] == pytest.approx([ea["easting"], ea["northing"]], abs=0.01)
        m_a = db.query(ModelFile).filter(ModelFile.project_id == pid, ModelFile.filename == "sample_building_a.ifc").one()
        t = crs_transform(m_a, db.get(Project, pid))
        assert t(0, 0, 0)[:2] == pytest.approx((ea["easting"], ea["northing"]), abs=0.01)
    finally:
        db.close()


def test_viewer_role_never_gets_prices(project, tmp_path):
    pid, _ = project
    db = get_session_factory()()
    try:
        out = tmp_path / "v.zip"
        manifest = build_package(db, pid, 3997, out, role="viewer", include_prices=True)
        assert manifest["prices_included"] is False
        g = _gpkg(out, tmp_path)
        assert "price" not in pyogrio.read_info(g, layer="units")["fields"]
    finally:
        db.close()


def test_api_requires_editor_and_returns_a_zip(project, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User

    pid, _ = project
    c = TestClient(app)
    r = c.post(f"/api/projects/{pid}/export/gis", params={"epsg": 3997, "include_ifc": False})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    (tmp_path / "api.zip").write_bytes(r.content)
    with zipfile.ZipFile(tmp_path / "api.zip") as z:
        assert "masterplan.gpkg" in z.namelist() and not any(n.endswith(".ifc") for n in z.namelist())
        assert json.loads(z.read("manifest.json"))["crs"] == "EPSG:3997"
    assert c.post(f"/api/projects/{pid}/export/gis", params={"epsg": 999999}).status_code == 400

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="g1_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    assert v.post(f"/api/projects/{pid}/export/gis", params={"epsg": 3997}, headers={"X-CSRF-Token": sess.csrf_token}).status_code == 403
