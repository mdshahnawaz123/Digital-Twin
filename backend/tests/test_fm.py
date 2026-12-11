"""Facility management: register from the model's managed assets, model values used first, warranty / service
states from recorded dates (nothing estimated), service log, maintenance tickets as issues, roles, Excel."""
import io
from datetime import date, timedelta

from openpyxl import load_workbook

from tests.test_handover import _c, hp  # noqa: F401  (fixture)
from app.database import get_session_factory
from app.fm import add_months, service_due, service_state, warranty_state
from app.models import PropertyRecord

P1, P2, DOOR, WALL = "PUMP0000000000000000001", "PUMP0000000000000000002", "DOOR0000000000000000001", "WALL0000000000000000009"


def test_rules():
    t = date(2026, 12, 8)
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert warranty_state(None, t) == "unknown" and warranty_state(t - timedelta(days=1), t) == "expired"
    assert warranty_state(t + timedelta(days=30), t) == "expiring" and warranty_state(t + timedelta(days=400), t) == "active"
    assert service_due(date(2026, 1, 1), None, 6) == date(2026, 7, 1) and service_due(None, None, 6) is None
    assert service_state(None, None, t) == "no_plan" and service_state(None, 6, t) == "no_start_date"
    assert service_state(t - timedelta(days=1), 6, t) == "overdue" and service_state(t + timedelta(days=10), 6, t) == "due_soon"


def test_register_and_workflow(hp):
    pid = hp["project"]
    db = get_session_factory()()
    try:
        db.add(PropertyRecord(model_id=hp["model"], global_id=P2, pset="Pset_Warranty", name="WarrantyEndDate",
                              value_text=(date.today() + timedelta(days=45)).isoformat()))
        db.commit()
    finally:
        db.close()
    ed, eh = _c(hp, "editor")
    vw, vh = _c(hp, "viewer")
    reg = vw.get(f"/api/projects/{pid}/fm/assets").json()
    by = {r["global_id"]: r for r in reg["assets"]}
    assert P1 in by and DOOR in by and WALL not in by  # a wall is not a managed asset
    assert by[P1]["serial_number"] == "SN-1" and by[P1]["serial_source"] == "model"
    assert by[P1]["warranty_state"] == "unknown" and by[P1]["service_state"] == "no_plan"
    assert by[P2]["warranty_state"] == "expiring"  # from the model's Pset_Warranty
    assert "Cost" not in str(by[P1]) and "99000" not in str(reg)

    # viewer cannot record; editor records installation, warranty and a 6-month plan -> overdue
    assert vw.patch(f"/api/projects/{pid}/fm/assets/{P1}", headers=vh, json={"asset_tag": "X"}).status_code == 403
    installed = date.today() - timedelta(days=400)
    r = ed.patch(f"/api/projects/{pid}/fm/assets/{P1}", headers=eh, json={
        "asset_tag": "PMP-01", "installation_date": installed.isoformat(), "warranty_start": installed.isoformat(),
        "warranty_end": (installed + timedelta(days=365)).isoformat(), "service_interval_months": 6, "condition": "fair"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["asset_tag"] == "PMP-01" and d["warranty_state"] == "expired" and d["service_state"] == "overdue"
    assert ed.patch(f"/api/projects/{pid}/fm/assets/{P1}", headers=eh, json={"condition": "broken"}).status_code == 400
    assert ed.patch(f"/api/projects/{pid}/fm/assets/{P1}", headers=eh,
                    json={"warranty_start": "2026-05-01", "warranty_end": "2026-01-01"}).status_code == 400
    assert ed.patch(f"/api/projects/{pid}/fm/assets/{WALL}", headers=eh, json={"asset_tag": "W"}).status_code == 404

    # a reactive repair does not reset the plan; a planned service does
    s = ed.post(f"/api/projects/{pid}/fm/assets/{P1}/service", headers=eh,
                json={"service_date": date.today().isoformat(), "kind": "reactive", "note": "seal replaced"}).json()
    assert s["service_state"] == "overdue" and s["service_log"][0]["note"] == "seal replaced"
    s = ed.post(f"/api/projects/{pid}/fm/assets/{P1}/service", headers=eh,
                json={"service_date": date.today().isoformat(), "kind": "planned"}).json()
    assert s["service_state"] == "ok" and s["last_service_date"] == date.today().isoformat() and len(s["service_log"]) == 2
    future = (date.today() + timedelta(days=3)).isoformat()
    assert ed.post(f"/api/projects/{pid}/fm/assets/{P1}/service", headers=eh, json={"service_date": future}).status_code == 400

    # maintenance ticket = issue linked to the element
    t = ed.post(f"/api/projects/{pid}/fm/assets/{P2}/ticket", headers=eh, json={"title": "Pump noisy", "priority": "high"})
    assert t.status_code == 201 and t.json()["topic_type"] == "Maintenance"
    issue = next(i for i in vw.get(f"/api/projects/{pid}/issues").json() if i["title"] == "Pump noisy")
    assert issue["linked_elements"][0]["global_id"] == P2
    det = vw.get(f"/api/projects/{pid}/fm/assets/{P2}").json()
    assert det["open_tickets"] == 1 and det["tickets"][0]["title"] == "Pump noisy"
    assert [r["global_id"] for r in vw.get(f"/api/projects/{pid}/fm/assets?state=tickets").json()["assets"]] == [P2]
    assert vw.get(f"/api/projects/{pid}/fm/assets").json()["counts"]["open_tickets"] == 1

    x = vw.get(f"/api/projects/{pid}/fm/assets.xlsx")
    ws = load_workbook(io.BytesIO(x.content), read_only=True)["Asset register"]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    assert rows[0][0] == "Global id" and any(r[0] == P1 and "PMP-01" in r for r in rows)
