"""REA for Revit: installer downloads, update list and the install page (in a temporary folder only)."""
import json

import pytest


@pytest.fixture
def downloads(tmp_path, monkeypatch, make_client):
    d = tmp_path / "rea-revit"
    d.mkdir()
    monkeypatch.setenv("REA_REVIT_DOWNLOADS", str(d))
    with make_client() as c:
        yield d, c


def test_downloads_and_update_list(downloads):
    d, client = downloads
    (d / "REA-for-Revit-Setup.exe").write_bytes(b"MZ fake")
    (d / "REA-for-Revit-Setup-1.0.0.exe").write_bytes(b"MZ fake")
    (d / "latest.json").write_text(json.dumps({"version": "1.0.0"}))
    r = client.get("/downloads/rea-revit/REA-for-Revit-Setup.exe")
    assert r.status_code == 200 and r.content == b"MZ fake"
    assert "attachment" in r.headers["content-disposition"]
    assert client.get("/downloads/rea-revit/REA-for-Revit-Setup-1.0.0.exe").status_code == 200
    j = client.get("/downloads/rea-revit/latest.json")
    assert j.status_code == 200 and j.json()["version"] == "1.0.0" and j.headers["cache-control"] == "no-store"
    page = client.get("/revit").text
    assert "Download REA for Revit 1.0.0" in page and "Run anyway" in page


def test_only_known_files_are_served(downloads):
    d, client = downloads
    (d / "evil.exe").write_bytes(b"x")
    for bad in ["../main.py", "evil.exe", "REA-for-Revit-Setup-1.0.exe", "latest.json.bak", "..%2Fmain.py"]:
        assert client.get(f"/downloads/rea-revit/{bad}").status_code == 404


def test_page_without_installer_says_so(downloads):
    _, client = downloads
    assert "being prepared" in client.get("/revit").text


def test_the_shipped_installer_files_are_present():
    """Guards the release itself: the real folder must hold the installer and a matching latest.json."""
    from pathlib import Path
    real = Path(__file__).resolve().parents[1] / "app" / "static" / "downloads" / "rea-revit"
    latest = json.loads((real / "latest.json").read_text())
    exe = real / f"REA-for-Revit-Setup-{latest['version']}.exe"
    assert exe.is_file() and (real / "REA-for-Revit-Setup.exe").is_file()
    import hashlib
    assert hashlib.sha256(exe.read_bytes()).hexdigest() == latest["sha256"]
