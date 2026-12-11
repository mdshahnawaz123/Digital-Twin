"""REA for Revit: installer downloads, update list and the install page."""
import json

from tests.conftest import ACCOUNT  # noqa: F401  (fixtures come from conftest)


def _put(app_dir, name, data):
    d = app_dir / "static" / "downloads" / "rea-revit"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return d / name


def test_downloads_and_update_list(client, tmp_path):
    from app import main as m
    app_dir = __import__("pathlib").Path(m.__file__).parent
    made = []
    try:
        made.append(_put(app_dir, "REA-for-Revit-Setup.exe", b"MZ fake"))
        made.append(_put(app_dir, "REA-for-Revit-Setup-1.0.0.exe", b"MZ fake"))
        made.append(_put(app_dir, "latest.json", json.dumps({"version": "1.0.0"}).encode()))
        r = client.get("/downloads/rea-revit/REA-for-Revit-Setup.exe")
        assert r.status_code == 200 and r.content == b"MZ fake"
        assert "attachment" in r.headers["content-disposition"]
        assert client.get("/downloads/rea-revit/REA-for-Revit-Setup-1.0.0.exe").status_code == 200
        j = client.get("/downloads/rea-revit/latest.json")
        assert j.status_code == 200 and j.json()["version"] == "1.0.0" and j.headers["cache-control"] == "no-store"
        page = client.get("/revit").text
        assert "Download REA for Revit 1.0.0" in page and "Run anyway" in page
    finally:
        for f in made:
            if f.name != "REA-for-Revit-Setup.exe" or f.read_bytes() == b"MZ fake":
                f.unlink(missing_ok=True)


def test_only_known_files_are_served(client):
    for bad in ["../main.py", "evil.exe", "REA-for-Revit-Setup-1.0.exe", "latest.json.bak", "..%2Fmain.py"]:
        assert client.get(f"/downloads/rea-revit/{bad}").status_code == 404


def test_page_without_installer_says_so(client):
    from app import main as m
    p = __import__("pathlib").Path(m.__file__).parent / "static" / "downloads" / "rea-revit" / "latest.json"
    if p.exists():
        return
    assert "being prepared" in client.get("/revit").text
