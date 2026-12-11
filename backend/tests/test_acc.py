"""ACC connector: GlobalId conversions, linking NWD objects to IFC elements (IfcGUID, GUID, Revit UniqueId, Element
ID = Tag), APS app settings (secret never returned), sign-in with state check, browsing and reading parameters through a
mocked Autodesk API, IFC import as a model version, element parameters with viewer masking."""
from pathlib import Path

import json

import httpx
import ifcopenshell.guid
import pytest
from fastapi.testclient import TestClient

from app import acc
from app.api import acc as acc_api
from app.database import get_session_factory
from app.main import app
from app.models import Element, Job, ModelFile
from app.sample_generator import generate_all_samples
from tests.test_schedules import project  # noqa: F401  (fixture)

CID = "A" * 32
SECRET = "s3cretValue_1234567890"


@pytest.fixture(autouse=True)
def _no_real_env(tmp_path, monkeypatch):
    """Never read the owner's .env or APS_* variables in tests."""
    monkeypatch.setenv("MT_ACC_ENV_FILE", str(tmp_path / "no.env"))
    for k in acc.ENV_KEYS:
        monkeypatch.delenv(k, raising=False)
    acc._app_token.clear()


def test_guid_conversions_match_ifcopenshell_and_revit_rule():
    for _ in range(50):
        g = ifcopenshell.guid.new()
        hexg = ifcopenshell.guid.expand(g).replace("-", "")
        assert acc.compress_guid(hexg) == g
        assert acc.guid_to_ifc("{" + ifcopenshell.guid.expand(g).upper() + "}") == g
    # Revit: export GUID = episode GUID with its last 8 hex digits XOR the element id (0x7b73f3da ^ 0x0001fd0b = 0x7b720ed1)
    uid = "60f91daf-3dd7-4283-a86d-24137b73f3da-0001fd0b"
    assert acc.revit_uniqueid_to_ifc(uid) == ifcopenshell.guid.compress("60f91daf3dd74283a86d24137b720ed1")
    assert acc.revit_uniqueid_to_ifc("not-a-unique-id") is None


def _uid_for(gid: str, eid: int) -> str:
    """A Revit UniqueId whose IFC export GlobalId is gid."""
    h = ifcopenshell.guid.expand(gid).replace("-", "")
    ep = h[:-8] + f"{int(h[-8:], 16) ^ eid:08x}"
    ep = f"{ep[:8]}-{ep[8:12]}-{ep[12:16]}-{ep[16:20]}-{ep[20:]}"
    return f"{ep}-{eid:08x}"


def test_match_by_every_method_and_report():
    g = [ifcopenshell.guid.new() for _ in range(6)]
    models = [{"model_id": 1, "name": "ARC-Tower.ifc", "global_ids": set(g[:3]), "tags": {"101": g[2]}},
              {"model_id": 2, "name": "STR-Tower.ifc", "global_ids": set(g[3:]), "tags": {"101": g[5]}}]
    objs = [
        {"name": "Wall", "properties": {"Revit Element": {"IfcGUID": g[0]}}},
        {"name": "Door", "properties": {"Item": {"GUID": ifcopenshell.guid.expand(g[1])}}},
        {"name": "Floor", "externalId": "x", "properties": {"Element": {"Id": 101}, "Item": {"Source File": "ARC-Tower.rvt"}}},
        {"name": "Column", "properties": {"Element": {"UniqueId": _uid_for(g[3], 4242)}}},
        {"name": "Beam (same id, other file)", "properties": {"Element": {"Id": "101"}, "Item": {"Source File": "STR-Tower.nwc"}}},
        {"name": "Group node", "properties": {}},
        {"name": "Orphan", "properties": {"Element": {"Id": "999"}, "Item": {"Source File": "MEP.rvt"}}},
        {"name": "Wall (child, fewer params)", "properties": {"Item": {"IfcGUID": g[0]}}},
    ]
    r = acc.match(objs, models)
    assert r["links"]["1"] == {g[0]: 0, g[1]: 1, g[2]: 2}
    assert r["links"]["2"] == {g[3]: 3, g[5]: 4}
    st = r["stats"]
    assert st["linked_ifc_elements"] == 5 and st["ifc_elements"] == 6 and st["nwd_with_parameters"] == 7
    assert st["by_method"] == {"IFC GlobalId": 1, "GUID": 1, "Revit Element ID = IFC Tag": 2, "Revit UniqueId": 1}
    assert [u["name"] for u in r["unmatched"]] == ["Orphan"]


def test_app_settings_secret_is_never_returned():
    c = TestClient(app)
    assert c.get("/api/acc/status").json()["configured"] is False
    assert c.put("/api/acc/app", json={"client_id": "short"}).status_code == 400
    assert c.put("/api/acc/app", json={"client_id": CID, "callback_url": "https://evil.example/api/acc/callback"}).status_code == 400
    r = c.put("/api/acc/app", json={"client_id": CID, "client_secret": SECRET})
    assert r.status_code == 200 and SECRET not in r.text and r.json()["secret_set"] is True
    s = c.get("/api/acc/status")
    assert SECRET not in s.text and s.json()["configured"] is True
    assert s.json()["access"] == "app" and s.json()["connected"] is True  # the app's own access: no sign-in needed
    assert c.post("/api/acc/login").status_code == 409
    assert c.put("/api/acc/app", json={"client_id": CID, "access": "user"}).json()["access"] == "user"
    assert c.get("/api/acc/status").json()["connected"] is False
    assert c.put("/api/acc/app", json={"client_id": CID, "access": "both"}).status_code == 400
    # saving again without a secret keeps it
    assert c.put("/api/acc/app", json={"client_id": CID}).json()["secret_set"] is True
    assert c.post("/api/projects/1/acc/sets/x/read-parameters").status_code in (404, 409)


# ------------------------------------------------------------------------------------------------ mocked Autodesk
class FakeAps:
    def __init__(self, objects, ifc_bytes=b"", db_bytes=None, db_size=1024):
        self.objects, self.ifc_bytes, self.prop_calls, self.posted_jobs = objects, ifc_bytes, 0, 0
        self.db_bytes, self.db_size, self.db_downloads = db_bytes, db_size, 0
        self.version, self.ifc_downloads, self.folder = 3, 0, []

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/authentication/v2/token":
            assert req.headers["Authorization"].startswith("Basic ")
            self.token_grants = getattr(self, "token_grants", []) + [dict(httpx.QueryParams(req.content.decode()))["grant_type"]]
            return httpx.Response(200, json={"access_token": "tok", "refresh_token": "ref", "expires_in": 3600})
        assert req.url.host in ("s3.example", "cdn.example") or req.headers.get("Authorization") == "Bearer tok"
        if p == "/project/v1/hubs":
            return httpx.Response(200, json={"data": [{"id": "b.hub", "attributes": {"name": "6GI Hub", "region": "EMEA"}}]})
        if p.endswith("/items/i.nwd/tip") or p.endswith("/items/i.ifc/tip"):
            name = p.split("/items/")[1].split("/")[0]
            return httpx.Response(200, json={"data": {"id": f"urn:v:{name}?version=3", "attributes": {"versionNumber": self.version},
                                                      "relationships": {"derivatives": {"data": {"id": "dXJu"}},
                                                                        "storage": {"data": {"id": "urn:adsk.objects:os.object:wip/obj.ifc"}}}}})
        if p.endswith("/designdata/dXJu/manifest"):
            return httpx.Response(200, json={"status": "success", "derivatives": [{"outputType": "svf", "children": [
                {"type": "resource", "role": "Autodesk.CloudPlatform.PropertyDatabase", "urn": "urn:adsk.viewing:fs.file:dXJu/output/0/properties.db"}]}]})
        if p.endswith("/signedcookies"):
            assert "properties.db" in p
            return httpx.Response(200, json={"size": self.db_size, "url": "https://cdn.example/properties.db"},
                                  headers=[("set-cookie", "CloudFront-Policy=pol; Path=/"), ("set-cookie", "CloudFront-Signature=sig; Path=/")])
        if req.url.host == "cdn.example":
            assert "CloudFront-Signature=sig" in req.headers.get("cookie", "") and "authorization" not in req.headers
            self.db_downloads += 1
            return httpx.Response(200, content=self.db_bytes)
        if "/designdata/dXJu/metadata" in p:
            if p.endswith("/metadata"):
                return httpx.Response(200, json={"data": {"metadata": [{"guid": "v3d", "role": "3d", "isMasterView": True}]}})
            if p.endswith("/v3d/properties"):
                self.prop_calls += 1
                if self.prop_calls == 1:
                    return httpx.Response(202, json={"result": "success"})
                return httpx.Response(200, json={"data": {"collection": self.objects}})
        if "/signeds3download" in p:
            return httpx.Response(200, json={"url": "https://s3.example/file"})
        if req.url.host == "s3.example":
            self.ifc_downloads += 1
            return httpx.Response(200, content=self.ifc_bytes)
        if p.endswith("/folders/f.ifc/contents"):
            return httpx.Response(200, json={"data": [{"type": "items", "id": i, "attributes": {"displayName": n},
                                                       "relationships": {"tip": {"data": {"id": "t"}}}} for i, n in self.folder]})
        if req.method == "POST" and "/job" in p:
            self.posted_jobs += 1
        return httpx.Response(404, json={})


def _connect(monkeypatch, fake):
    monkeypatch.setattr(acc, "_transport", httpx.MockTransport(fake))
    monkeypatch.setattr("app.acc.time.sleep", lambda s: None)
    acc.save_app_settings(CID, SECRET, None, "user")
    url = TestClient(app).post("/api/acc/login").json()["url"]
    assert "client_id=" + CID in url and "redirect_uri=http%3A%2F%2Flocalhost%3A8810%2Fapi%2Facc%2Fcallback" in url
    state = url.split("state=")[1].split("&")[0]
    c = TestClient(app)
    assert c.get("/api/acc/callback", params={"code": "c", "state": "wrong"}).status_code == 400
    r = c.get("/api/acc/callback", params={"code": "c", "state": state}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?acc=connected"
    assert c.get("/api/acc/status").json()["connected"] is True
    tok = (acc.acc_dir() / "tokens" / "local.json").read_text()
    assert "ref" in tok and SECRET not in tok


def test_read_parameters_link_and_element_view(project, monkeypatch):  # noqa: F811
    pid = project["id"]
    db = get_session_factory()()
    m = db.query(ModelFile).filter(ModelFile.project_id == pid).order_by(ModelFile.id).first()
    m.status = "ready"
    db.commit()
    walls = [w.global_id for w in db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").order_by(Element.id)]
    total = db.query(Element).filter(Element.model_id == m.id).count()
    mid = m.id
    db.close()
    objects = [{"objectid": i + 1, "name": f"Wall {i}", "externalId": f"e{i}",
                "properties": {"Element": {"IfcGUID": g, "Fire Rating": "120 MIN"}, "Pricing": {"Unit Cost": 12.5}, "__internal__": {"x": 1}}}
               for i, g in enumerate(walls)] + [{"objectid": 999, "name": "Site", "properties": {"Item": {"Name": "Site"}}}]
    fake = FakeAps(objects)
    _connect(monkeypatch, fake)
    c = TestClient(app)
    assert c.get("/api/acc/hubs").json() == [{"id": "b.hub", "name": "6GI Hub", "region": "EMEA"}]
    body = {"name": "GID federated", "hub": {"id": "b.hub", "name": "6GI Hub", "region": "EMEA"}, "acc_project": {"id": "b.p", "name": "6GI"},
            "geometry": [{"id": "i.ifc", "name": "ARC.ifc"}], "params": {"id": "i.nwd", "name": "P3001-MDL.nwd"}}
    assert c.post(f"/api/projects/{pid}/acc/sets", json={**body, "params": {"id": "x", "name": "model.rvt"}}).status_code == 400
    s = c.post(f"/api/projects/{pid}/acc/sets", json=body).json()
    acc.update_link(pid, s["id"], geometry=[{"item_id": "i.ifc", "name": "ARC.ifc", "version": 3, "model_id": mid}])
    acc_api._do_params(pid, s["id"], "local")
    assert fake.prop_calls == 2 and fake.posted_jobs == 0  # waited on 202, never started a translation job
    rep = c.get(f"/api/projects/{pid}/acc/sets/{s['id']}/report").json()
    assert rep["stats"]["linked_ifc_elements"] == len(walls) and rep["stats"]["ifc_elements"] == total
    assert rep["stats"]["by_method"] == {"IFC GlobalId": len(walls)} and rep["set"]["params"]["version"] == 3
    e = c.get(f"/api/projects/{pid}/acc/element", params={"model_id": mid, "global_id": walls[0]}).json()
    assert e[0]["object"] == "Wall 0" and e[0]["groups"]["Element"]["Fire Rating"] == "120 MIN" and "__internal__" not in e[0]["groups"]
    assert e[0]["groups"]["Pricing"]["Unit Cost"] == 12.5  # editors/admins (auth off) see cost
    monkeypatch.setattr(acc_api, "get_effective_role", lambda request, db: "viewer")
    v = c.get(f"/api/projects/{pid}/acc/element", params={"model_id": mid, "global_id": walls[0]}).json()
    assert "Pricing" not in v[0]["groups"] and v[0]["groups"]["Element"]["Fire Rating"] == "120 MIN"
    assert c.get(f"/api/projects/{pid}/acc/element", params={"model_id": mid, "global_id": "nope"}).json() == []
    assert c.delete(f"/api/projects/{pid}/acc/sets/{s['id']}").status_code == 200
    assert c.get(f"/api/projects/{pid}/acc/sets").json() == []
    assert c.get(f"/api/projects/{pid}/acc/element", params={"model_id": mid, "global_id": walls[0]}).json() == []


def test_import_geometry_makes_model_versions(project, monkeypatch, tmp_path):  # noqa: F811
    pid = project["id"]
    ifc = Path(generate_all_samples(tmp_path / "s")["A"]["filepath"]).read_bytes() + b"\n/* changed in ACC */\n"
    fake = FakeAps([], ifc)
    _connect(monkeypatch, fake)
    monkeypatch.setattr("app.worker.notify_new_job", lambda: None)
    c = TestClient(app)
    # IFC only (no NWD): geometry and data both come from the IFC
    body = {"name": "Geo", "hub": {"id": "b.hub", "region": "US"}, "acc_project": {"id": "b.p"},
            "geometry": [{"id": "i.ifc", "name": "ARC-Tower.ifc"}]}
    assert c.post(f"/api/projects/{pid}/acc/sets", json={**body, "geometry": []}).status_code == 400
    s = c.post(f"/api/projects/{pid}/acc/sets", json=body).json()
    assert s["params"] is None
    with pytest.raises(acc.AccError):
        acc_api._do_params(pid, s["id"], "local")
    acc_api._do_import(pid, s["id"], "local")
    g = acc.get_link(pid, s["id"])["geometry"][0]
    db = get_session_factory()()
    m = db.get(ModelFile, g["model_id"])
    assert m.name == "ARC-Tower" and m.version == 1 and g["version"] == 3 and Path(m.ifc_path).read_bytes() == ifc
    assert db.query(Job).filter(Job.model_id == m.id, Job.kind == "process_ifc").count() == 1
    db.close()
    # the same ACC version again: not even downloaded
    assert fake.ifc_downloads == 1
    acc_api._do_import(pid, s["id"], "local")
    assert fake.ifc_downloads == 1 and acc.get_link(pid, s["id"])["geometry"][0]["model_id"] == g["model_id"]
    assert "1 unchanged" in acc.get_link(pid, s["id"])["state"]["message"]
    # a new ACC version with a changed file: version 2 of that model
    fake.version, fake.ifc_bytes = 4, ifc + b"/* v4 */\n"
    acc_api._do_import(pid, s["id"], "local")
    db = get_session_factory()()
    g2 = acc.get_link(pid, s["id"])["geometry"][0]
    m2 = db.get(ModelFile, g2["model_id"])
    assert fake.ifc_downloads == 2 and g2["version"] == 4
    assert m2.version == 2 and m2.name == "ARC-Tower" and m2.parent_model_id == g["model_id"] and m2.is_latest
    assert db.get(ModelFile, g["model_id"]).is_latest is False
    db.close()
    sets = c.get(f"/api/projects/{pid}/acc/sets").json()
    assert sets[0]["geometry"][0]["status"] == "uploaded" and sets[0]["geometry"][0]["report"] is None
    # not an IFC: that file is reported, the job itself finishes
    fake.version, fake.ifc_bytes = 5, b"PK\x03\x04 not an ifc"
    acc_api._do_import(pid, s["id"], "local")
    st = acc.get_link(pid, s["id"])["state"]
    assert st["error"] is True and "not an IFC file" in st["message"]


def test_follow_folder_imports_new_ifc_files(project, monkeypatch, tmp_path):  # noqa: F811
    pid = project["id"]
    fake = FakeAps([], Path(generate_all_samples(tmp_path / "s")["A"]["filepath"]).read_bytes() + b"\n/* acc */\n")
    fake.folder = [("i.ifc", "ARC-Tower.ifc"), ("i.pdf", "Notes.pdf")]
    _connect(monkeypatch, fake)
    monkeypatch.setattr("app.worker.notify_new_job", lambda: None)
    c = TestClient(app)
    s = c.post(f"/api/projects/{pid}/acc/sets", json={"name": "IFC folder", "hub": {"id": "b.hub", "region": "US"},
                                                      "acc_project": {"id": "b.p"}, "folder": {"id": "f.ifc", "name": "IFC"}}).json()
    assert s["geometry"] == [] and s["folder"]["id"] == "f.ifc"
    acc_api._do_import(pid, s["id"], "local")
    geo = acc.get_link(pid, s["id"])["geometry"]
    assert [g["name"] for g in geo] == ["ARC-Tower.ifc"] and geo[0]["model_id"] and fake.ifc_downloads == 1


def test_import_prep_report(project):  # noqa: F811
    """After processing: every IFC product is in the store; quantities and materials are counted and cached."""
    from app.import_prep import load_report, prepare_model

    db = get_session_factory()()
    m = db.query(ModelFile).filter(ModelFile.project_id == project["id"]).order_by(ModelFile.id).first()
    rep = prepare_model(db, m)
    assert rep["ok"] is True and rep["missing_in_store"] == 0 and rep["ifc_products"] > 0
    assert rep["stored_elements"] >= rep["ifc_products"] and rep["elements_with_properties"] > 0
    q = rep["quantities"]
    assert q["from_model"] + q["from_geometry"] + q["none"] == rep["physical_elements"] > 0
    assert load_report(m.id)["ok"] is True
    # the worker hands preparation to a background queue (own session; the job is not held up)
    from app.import_prep import queue_prepare, report_file, wait_idle

    report_file(m.id).unlink()
    queue_prepare(m.id)
    assert wait_idle(60) and load_report(m.id)["ok"] is True
    # an element removed from the store is caught
    w = db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").first()
    db.delete(w)
    db.commit()
    assert prepare_model(db, m)["missing_in_store"] == 1 and load_report(m.id)["ok"] is False
    db.close()


def test_env_file_and_app_access(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# ACC\nAPS_CLIENT_ID=" + "B" * 32 + "\nAPS_CLIENT_SECRET=\"" + SECRET + "\"\nAPS_ACCESS=app\nOTHER=1\n", "utf-8")
    monkeypatch.setenv("MT_ACC_ENV_FILE", str(env))
    c = TestClient(app)
    st = c.get("/api/acc/status").json()
    assert st["configured"] and st["connected"] and st["app"]["client_id"] == "B" * 32 and SECRET not in json.dumps(st)
    assert set(st["app"]["from_env"]) == {"access", "client_id", "client_secret"}
    fake = FakeAps([])
    monkeypatch.setattr(acc, "_transport", httpx.MockTransport(fake))
    assert c.get("/api/acc/hubs").json()[0]["id"] == "b.hub"
    assert c.get("/api/acc/hubs").status_code == 200
    assert fake.token_grants == ["client_credentials"]  # one app token, cached in memory, nothing written to disk
    assert not (acc.acc_dir() / "tokens").exists() or not list((acc.acc_dir() / "tokens").glob("*.json"))
    # a real environment variable wins over the file
    monkeypatch.setenv("APS_ACCESS", "user")
    assert c.get("/api/acc/status").json()["connected"] is False


def test_big_model_downloads_the_property_database(project, monkeypatch, tmp_path):  # noqa: F811
    """A big NWD: properties.db downloaded once (gzip unpacked), linked by Revit UniqueId; same version not downloaded again."""
    import gzip as _gz
    pid = project["id"]
    db = get_session_factory()()
    m = db.query(ModelFile).filter(ModelFile.project_id == pid).order_by(ModelFile.id).first()
    m.status = "ready"
    db.commit()
    walls = [w.global_id for w in db.query(Element).filter(Element.model_id == m.id, Element.ifc_type == "IfcWall").order_by(Element.id)]
    mid = m.id
    db.close()
    objects = [{"objectid": 100 + i, "name": f"Wall {i}", "externalId": f"/0/{i}",
                "properties": {"Element": {"UniqueId": _uid_for(g, 300000 + i), "Id": 300000 + i, "Mark": f"W-{i}"},
                               "Item": {"Source File": "ARC.rvt"}, "__parent__": {"parent": 1}}} for i, g in enumerate(walls)]
    src = tmp_path / "properties.db"
    acc.objects_to_db(objects, src)
    fake = FakeAps([], db_bytes=_gz.compress(src.read_bytes()), db_size=acc.BIG_DB_BYTES + 1)
    _connect(monkeypatch, fake)
    c = TestClient(app)
    body = {"name": "Big", "hub": {"id": "b.hub", "region": "US"}, "acc_project": {"id": "b.p"},
            "geometry": [{"id": "i.ifc", "name": "ARC.ifc"}], "params": {"id": "i.nwd", "name": "fed.nwd"}}
    s = c.post(f"/api/projects/{pid}/acc/sets", json=body).json()
    acc.update_link(pid, s["id"], geometry=[{"item_id": "i.ifc", "name": "ARC.ifc", "version": 1, "model_id": mid}])
    acc_api._do_params(pid, s["id"], "local")
    assert fake.db_downloads == 1 and fake.prop_calls == 0  # straight to the database, no JSON request
    rep = c.get(f"/api/projects/{pid}/acc/sets/{s['id']}/report").json()
    assert rep["stats"]["linked_ifc_elements"] == len(walls) and rep["stats"]["by_method"] == {"Revit UniqueId": len(walls)}
    e = c.get(f"/api/projects/{pid}/acc/element", params={"model_id": mid, "global_id": walls[1]}).json()
    assert e[0]["object"] == "Wall 1" and e[0]["groups"]["Element"]["Mark"] == "W-1" and "__parent__" not in e[0]["groups"]
    assert e[0]["groups"]["Item"]["Source File"] == "ARC.rvt"
    acc_api._do_params(pid, s["id"], "local")  # same version: no second download
    assert fake.db_downloads == 1


def test_import_waits_for_a_busy_database(project, monkeypatch, tmp_path):  # noqa: F811
    """Another writer holds the database for longer than SQLite's old 5 s default: the import waits and succeeds."""
    import sqlite3
    import threading
    import time as _t

    from app.config import settings as cfg

    if not cfg.is_sqlite:
        pytest.skip("SQLite only")
    pid = project["id"]
    fake = FakeAps([], Path(generate_all_samples(tmp_path / "s")["A"]["filepath"]).read_bytes() + b"\n/* busy */\n")
    _connect(monkeypatch, fake)
    monkeypatch.setattr("app.worker.notify_new_job", lambda: None)
    s = TestClient(app).post(f"/api/projects/{pid}/acc/sets", json={"name": "Busy", "hub": {"id": "b.hub", "region": "US"},
                                                                    "acc_project": {"id": "b.p"}, "geometry": [{"id": "i.ifc", "name": "ARC.ifc"}]}).json()
    held = threading.Event()

    def hold():
        con = sqlite3.connect(str(cfg.database_file))
        con.execute("BEGIN IMMEDIATE")
        held.set()
        _t.sleep(7)
        con.commit()
        con.close()

    t = threading.Thread(target=hold)
    t.start()
    held.wait(5)
    acc_api._do_import(pid, s["id"], "local")
    t.join()
    link = acc.get_link(pid, s["id"])
    assert link["state"]["error"] is False and link["geometry"][0]["model_id"]


def test_move_set_to_its_own_project(project, monkeypatch, tmp_path):  # noqa: F811
    """Real-world models far from the sample models: the set moves to a new project whose origin is its first model;
    absolute positions are kept; the link set and its files follow."""
    from app.models import Project as P

    pid = project["id"]
    fake = FakeAps([], Path(generate_all_samples(tmp_path / "s")["A"]["filepath"]).read_bytes() + b"\n/* far */\n")
    _connect(monkeypatch, fake)
    monkeypatch.setattr("app.worker.notify_new_job", lambda: None)
    c = TestClient(app)
    s = c.post(f"/api/projects/{pid}/acc/sets", json={"name": "Far", "hub": {"id": "b.hub", "region": "US"},
                                                      "acc_project": {"id": "b.p", "name": "2VA - Sample Valley Views"},
                                                      "geometry": [{"id": "i.ifc", "name": "ARC.ifc"}]}).json()
    acc_api._do_import(pid, s["id"], "local")
    mid = acc.get_link(pid, s["id"])["geometry"][0]["model_id"]
    db = get_session_factory()()
    pr, m = db.get(P, pid), db.get(ModelFile, mid)
    pr.origin_easting, pr.origin_northing, pr.origin_elevation = 1000.0, 2000.0, 0.0
    m.place_x, m.place_y, m.place_z = 64000.0, -500.0, 25.0     # 64 km from the other models
    db.commit()
    db.close()
    (acc._props_dir(pid) / f"{s['id']}.match.json").write_text("{}")
    r = c.post(f"/api/projects/{pid}/acc/sets/{s['id']}/own-project", json={"name": "P1001 Sample Valley Views"})
    assert r.status_code == 200
    new_id = r.json()["project_id"]
    db = get_session_factory()()
    np_, m = db.get(P, new_id), db.get(ModelFile, mid)
    assert m.project_id == new_id and (m.place_x, m.place_y, m.place_z) == (0.0, 0.0, 0.0)
    assert (np_.origin_easting, np_.origin_northing, np_.origin_elevation) == (65000.0, 1500.0, 25.0)  # same absolute spot
    assert db.query(ModelFile).filter(ModelFile.project_id == pid, ModelFile.id == mid).count() == 0
    db.close()
    assert c.get(f"/api/projects/{pid}/acc/sets").json() == []
    moved = c.get(f"/api/projects/{new_id}/acc/sets").json()
    assert moved[0]["id"] == s["id"] and (acc._props_dir(new_id) / f"{s['id']}.match.json").exists()
    # a set with nothing imported cannot move
    s2 = c.post(f"/api/projects/{pid}/acc/sets", json={"name": "Empty", "hub": {"id": "b.hub"}, "acc_project": {"id": "b.p"},
                                                       "geometry": [{"id": "i.x", "name": "X.ifc"}]}).json()
    assert c.post(f"/api/projects/{pid}/acc/sets/{s2['id']}/own-project", json={}).status_code == 409


def test_move_distant_uploaded_model_cluster_to_own_project(project):  # noqa: F811
    """Models uploaded manually with shared coordinates far from the project origin can be moved to their own project
    together with co-located sibling models within 5 km, while near-origin models stay behind."""
    from app.models import Project as P

    pid = project["id"]
    c = TestClient(app)
    db = get_session_factory()()
    pr = db.get(P, pid)
    pr.origin_easting, pr.origin_northing, pr.origin_elevation, pr.origin_crs = 500000.0, 2700000.0, 10.0, "EPSG:3997"
    near = ModelFile(project_id=pid, name="SampleA", filename="sample_a.ifc", ifc_path="a.ifc", sha256="a",
                     status="ready", georef_source="ifc", place_x=0.0, place_y=0.0, place_z=0.0)
    far1 = ModelFile(project_id=pid, name="P1001-AR", filename="P1001-AR.ifc", ifc_path="ar.ifc", sha256="ar",
                     status="ready", georef_source="site_placement", place_x=-15772.0, place_y=62000.0, place_z=24.0)
    far2 = ModelFile(project_id=pid, name="P1001-ST", filename="P1001-ST.ifc", ifc_path="st.ifc", sha256="st",
                     status="ready", georef_source="site_placement", place_x=-15804.0, place_y=62018.0, place_z=26.5)
    db.add_all([near, far1, far2])
    db.commit()
    near_id, far1_id, far2_id = near.id, far1.id, far2.id
    db.close()

    r = c.post(f"/api/models/{far1_id}/own-project", json={"name": "P1001 Site"})
    assert r.status_code == 200
    new_id = r.json()["project_id"]
    assert set(r.json()["moved_model_ids"]) == {far1_id, far2_id}

    db = get_session_factory()()
    np_ = db.get(P, new_id)
    m_near, m_far1, m_far2 = db.get(ModelFile, near_id), db.get(ModelFile, far1_id), db.get(ModelFile, far2_id)
    assert m_near.project_id == pid
    assert m_far1.project_id == new_id and (m_far1.place_x, m_far1.place_y, m_far1.place_z) == (0.0, 0.0, 0.0)
    assert m_far2.project_id == new_id and (m_far2.place_x, m_far2.place_y, m_far2.place_z) == (-32.0, 18.0, 2.5)
    assert (np_.origin_easting, np_.origin_northing, np_.origin_elevation) == (484228.0, 2762000.0, 34.0)
    db.close()

    # Now m_near is alone at (0, 0, 0) in pid -> moving it to its own project is rejected with 409
    assert c.post(f"/api/models/{near_id}/own-project", json={}).status_code == 409
