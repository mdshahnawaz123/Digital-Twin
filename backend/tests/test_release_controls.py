"""Release test, 1 Jan 2027: every control was pressed once more; these are the faults found and corrected."""
import io

import openpyxl
import pytest

from app import account_link as al
from tests.test_t018_hosted_guards import MINIMAL_IFC, _signed_in_client, hosted_env  # noqa: F401


def _project(c, h, name="Release"):
    return c.post("/api/projects", json={"name": name}, headers=h).json()["id"]


def _upload(c, h, pid, name, data=MINIMAL_IFC):
    return c.post("/api/models/upload", data={"project_id": str(pid)}, files={"file": (name, data, "application/octet-stream")}, headers=h)


def test_web_version_keeps_no_shared_autodesk_key(hosted_env, tmp_path):
    from app import acc

    c, h = _signed_in_client()
    r = c.put("/api/acc/app", json={"client_id": "A" * 32, "client_secret": "s" * 20}, headers=h)
    assert r.status_code == 403 and "desktop version" in r.json()["detail"]
    acc._write(acc.acc_dir() / "aps_app.json", {"client_id": "B" * 32, "client_secret": "t" * 20})     # one that was saved earlier
    st = c.get("/api/acc/status").json()
    assert st["configured"] is False and "B" * 32 not in str(st)
    assert c.get("/api/acc/hubs").status_code == 403


def test_web_version_hides_the_server_from_its_users(hosted_env):
    c, h = _signed_in_client()
    assert c.get("/api/health/details").status_code == 403
    r = c.post("/api/users", json={"username": "extra", "password": "invented-1", "role": "viewer"}, headers=h)
    assert r.status_code == 403 and "invite" in r.json()["detail"]


def test_several_uploads_are_queued_up_to_the_credits(hosted_env):
    hosted_env["credits"] = 2
    c, h = _signed_in_client()
    pid = _project(c, h)
    codes = [_upload(c, h, pid, f"m{i}.ifc", MINIMAL_IFC + b" " * (i + 1)).status_code for i in range(3)]
    assert codes == [202, 202, 402]
    assert not al._heavy_slot.locked()


def test_empty_file_is_refused_before_it_becomes_a_model(hosted_env):
    c, h = _signed_in_client()
    pid = _project(c, h)
    r = _upload(c, h, pid, "empty.ifc", b"")
    assert r.status_code == 400 and "empty" in r.json()["detail"]
    assert c.get(f"/api/projects/{pid}/models").json() == []


def test_rename_and_delete_a_project_and_a_version(hosted_env):
    c, h = _signed_in_client()
    pid = _project(c, h)
    assert c.patch(f"/api/projects/{pid}", json={"name": "  Palm block  "}, headers=h).json()["name"] == "Palm block"
    assert c.patch(f"/api/projects/{pid}", json={"name": " "}, headers=h).status_code == 400
    v = [_upload(c, h, pid, "tower.ifc", MINIMAL_IFC + b" " * (i + 1)).json()["id"] for i in range(3)]
    now = lambda: {m["id"]: (m["version"], m["is_latest"]) for m in c.get(f"/api/projects/{pid}/models").json()}  # noqa: E731
    assert now() == {v[0]: (1, False), v[1]: (2, False), v[2]: (3, True)}
    assert c.delete(f"/api/models/{v[2]}", headers=h).status_code == 204
    assert now() == {v[0]: (1, False), v[1]: (2, True)}
    assert c.delete(f"/api/models/{v[0]}", headers=h).status_code == 204       # the head of the family
    assert now() == {v[1]: (2, True)}
    assert _upload(c, h, pid, "tower.ifc", MINIMAL_IFC + b" " * 9).json()["version"] == 3
    assert c.delete(f"/api/projects/{pid}", headers=h).status_code == 200
    assert c.get(f"/api/projects/{pid}").status_code in (403, 404)


@pytest.mark.parametrize("url,form", [
    ("live-import", {"key_col": "Name"}), ("units/excel-schedule", {}), ("commercial/import", {})])
def test_a_wrong_spreadsheet_is_named_as_such(hosted_env, url, form):
    c, h = _signed_in_client()
    pid = _project(c, h)
    r = c.post(f"/api/projects/{pid}/{url}", data=form, files={"file": ("photo.xlsx", b"\x89PNG not a workbook", "application/octet-stream")}, headers=h)
    assert r.status_code == 400 and "Excel" in r.json()["detail"]


def test_live_data_without_the_key_column_changes_nothing(hosted_env):
    c, h = _signed_in_client()
    pid = _project(c, h)
    r = c.post(f"/api/projects/{pid}/live-import", data={"key_col": "Name"}, files={"file": ("junk.csv", b"a,b\n1,2\n", "text/csv")}, headers=h)
    assert r.status_code == 400 and "no column 'Name'" in r.json()["detail"] and "a, b" in r.json()["detail"]
    wb = openpyxl.Workbook(); wb.active.append(["Name", "Status"]); wb.active.append(["R1", "sold"])
    f = io.BytesIO(); wb.save(f)
    assert c.post(f"/api/projects/{pid}/live-import", data={"key_col": "Name"}, files={"file": ("ok.xlsx", f.getvalue())}, headers=h).status_code == 200


def test_concept_link_never_points_at_the_visitors_own_computer(hosted_env, monkeypatch):
    c, _h = _signed_in_client()
    monkeypatch.delenv("MT_DESIGN_STUDIO_URL", raising=False)
    assert "127.0.0.1" not in c.get("/api/design-options/config").text
    monkeypatch.setenv("MT_DESIGN_STUDIO_URL", "https://spacio.example.test/")
    assert c.get("/api/design-options/config").json()["url"] == "https://spacio.example.test/"


def test_people_have_names_and_not_account_numbers(hosted_env):
    c, _h = _signed_in_client()
    got = c.get("/api/people").json()
    assert got and all(k.startswith("rea:") and v and "(" not in v for k, v in got.items())


def test_sign_out_ends_the_account_session_too(hosted_env, monkeypatch):
    c, h = _signed_in_client()
    asked = []
    real = al._post
    monkeypatch.setattr(al, "_post", lambda path, body: (asked.append(path) or (503, {})) if path == "/internal/sign-out" else real(path, body))
    assert c.post("/api/auth/logout", headers=h).status_code == 503          # said so, and still signed in
    monkeypatch.setattr(al, "_post", lambda path, body: (asked.append(path) or (200, {"ok": True})) if path == "/internal/sign-out" else real(path, body))
    assert c.post("/api/auth/logout", headers=h).status_code == 200
    assert asked == ["/internal/sign-out"] * 2
