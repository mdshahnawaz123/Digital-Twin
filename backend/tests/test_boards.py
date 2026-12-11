"""Boards: bar/donut by a parameter, totals and ratios, board filters (on/off), slice elements, value suggestions,
saved boards and firm templates, roles. Same data as test_schedules."""
from fastapi.testclient import TestClient

from app.main import app
from tests.test_schedules import SEP, _viewer, project  # noqa: F401  (fixture)

FT = "b:family_type"
FIRE = f"p:Identity Data{SEP}Fire Rating"
COST = f"p:Identity Data{SEP}Cost"


def test_bar_chart_by_type_and_total(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    r = c.post(f"/api/projects/{pid}/boards/chart", json={"card": {"kind": "bar", "category": "rvt:Walls", "group_by": FT}}).json()
    assert {g["value"] for g in r["groups"]} == {"Basic Wall: 200mm Block", "Basic Wall: 250mm RC"}
    assert sum(g["measure"] for g in r["groups"]) == r["total"] == project["walls"] and r["unit"] == "elements"
    a = c.post(f"/api/projects/{pid}/boards/chart", json={"card": {"kind": "donut", "category": "rvt:Walls", "group_by": FT, "measure": "q:area"}}).json()
    assert a["unit"] == "Area (m²)" and a["total"] > 0 and a["groups"][0]["measure"] >= a["groups"][-1]["measure"]
    t = c.post(f"/api/projects/{pid}/boards/chart", json={"card": {"kind": "total", "category": "rvt:Walls", "measure": COST}}).json()
    assert t["total"] == sum(100.0 + i for i in range(project["walls"]))


def test_ratio_and_board_filters(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    card = {"kind": "ratio", "category": "rvt:Walls", "measure": "b:count", "condition": {"field": FIRE, "op": "equals", "value": "60 MIN"}}
    r = c.post(f"/api/projects/{pid}/boards/chart", json={"card": card}).json()
    assert r["part"] == (project["walls"] + 2) // 3 and abs(r["ratio"] - r["part"] / project["walls"]) < 1e-9
    # board filter: only 200mm; switched off it does nothing
    flt = [{"field": FT, "op": "contains", "value": "200mm", "enabled": True}]
    bar = {"kind": "bar", "category": "rvt:Walls", "group_by": FIRE}
    on = c.post(f"/api/projects/{pid}/boards/chart", json={"card": bar, "filters": flt}).json()
    off = c.post(f"/api/projects/{pid}/boards/chart", json={"card": bar, "filters": [{**flt[0], "enabled": False}]}).json()
    assert on["total"] == (project["walls"] + 1) // 2 and off["total"] == project["walls"]
    assert "(no value)" in {g["value"] for g in off["groups"]}


def test_slice_elements_and_value_suggestions(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    card = {"kind": "bar", "category": "rvt:Walls", "group_by": FT}
    one = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card, "values": ["Basic Wall: 250mm RC"]}).json()["groups"]
    assert list(one) == ["Basic Wall: 250mm RC"] and sum(len(v) for v in one["Basic Wall: 250mm RC"].values()) == project["walls"] // 2
    allg = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card}).json()["groups"]
    assert sum(len(v) for g in allg.values() for v in g.values()) == project["walls"]
    sug = c.get(f"/api/projects/{pid}/boards/values", params={"category": "rvt:Walls", "field": FT, "q": "rc"}).json()
    assert [s["value"] for s in sug] == ["Basic Wall: 250mm RC"]


def test_saved_boards_templates_and_roles(project, monkeypatch):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    board = {"name": "Walls QC", "cards": [{"kind": "bar", "category": "rvt:Walls", "group_by": FT}], "filters": []}
    b = c.post(f"/api/projects/{pid}/boards", json=board).json()
    c.post(f"/api/projects/{pid}/boards", json={**board, "id": b["id"], "name": "Walls QC v2"})  # same id: renamed, not added
    lst = c.get(f"/api/projects/{pid}/boards").json()
    assert [x["name"] for x in lst["boards"]] == ["Walls QC v2"]
    t = c.post(f"/api/projects/{pid}/boards/templates", json={**board, "name": "Firm walls template"}).json()
    assert [x["name"] for x in c.get(f"/api/projects/{pid}/boards").json()["templates"]] == ["Firm walls template"]
    assert c.delete(f"/api/projects/{pid}/boards/templates/{t['id']}").status_code == 200
    assert c.delete(f"/api/projects/{pid}/boards/{b['id']}").status_code == 200
    assert c.post(f"/api/projects/{pid}/boards", json={**board, "name": ""}).status_code == 400
    v, h = _viewer(monkeypatch)
    assert v.post(f"/api/projects/{pid}/boards", json=board, headers=h).status_code == 403
    ok = v.post(f"/api/projects/{pid}/boards/chart", json={"card": board["cards"][0]}, headers=h)
    assert ok.status_code == 200
    bad = v.post(f"/api/projects/{pid}/boards/chart", json={"card": {"kind": "total", "category": "rvt:Walls", "measure": COST}}, headers=h)
    assert bad.status_code == 400, "viewers get no cost totals"


def test_rule_check_pass_fail_and_failing_elements(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    n = project["walls"]
    fire_ok = (n + 2) // 3  # every third wall has "60 MIN"
    card = {"kind": "rule", "category": "rvt:Walls", "rules": [{"field": FIRE, "op": "has_value", "value": ""}]}
    r = c.post(f"/api/projects/{pid}/boards/chart", json={"card": card}).json()
    assert (r["total"], r["pass"], r["fail"]) == (n, fire_ok, n - fire_ok) and abs(r["pct"] - fire_ok / n) < 1e-9
    assert sum(g["count"] for g in r["fail_by_type"]) == n - fire_ok and all(g["count"] <= g["of"] for g in r["fail_by_type"])
    fail = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card}).json()["groups"]["selected"]
    ok = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card, "which": "pass"}).json()["groups"]["selected"]
    fs, ps = {g for v in fail.values() for g in v}, {g for v in ok.values() for g in v}
    assert len(fs) == n - fire_ok and len(ps) == fire_ok and not fs & ps
    t = r["fail_by_type"][0]
    one = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card, "type_value": t["value"]}).json()["groups"]["selected"]
    assert sum(len(v) for v in one.values()) == t["count"]
    # two conditions (AND) plus a board filter
    card2 = {**card, "rules": card["rules"] + [{"field": COST, "op": "gt", "value": "105"}]}
    flt = [{"field": FT, "op": "contains", "value": "200mm", "enabled": True}]
    r2 = c.post(f"/api/projects/{pid}/boards/chart", json={"card": card2, "filters": flt}).json()
    assert r2["total"] == (n + 1) // 2 and r2["pass"] <= r["pass"]


def test_missing_values_by_type(project):  # noqa: F811
    c = TestClient(app)
    pid = project["id"]
    n = project["walls"]
    card = {"kind": "missing", "category": "rvt:Walls", "field": FIRE}
    r = c.post(f"/api/projects/{pid}/boards/chart", json={"card": card}).json()
    assert r["missing"] == n - (n + 2) // 3 and r["total"] == n and sum(g["count"] for g in r["groups"]) == r["missing"]
    sel = c.post(f"/api/projects/{pid}/boards/elements", json={"card": card}).json()["groups"]["selected"]
    assert sum(len(v) for v in sel.values()) == r["missing"]


def test_board_export_lists_elements_to_fix(project):  # noqa: F811
    import io
    import openpyxl
    c = TestClient(app)
    pid = project["id"]
    cards = [{"kind": "bar", "category": "rvt:Walls", "group_by": FT, "title": "Walls by type"},
             {"kind": "rule", "category": "rvt:Walls", "rules": [{"field": FIRE, "op": "has_value", "value": ""}], "title": "Fire rating set"},
             {"kind": "missing", "category": "rvt:Walls", "field": FIRE, "title": "Fire rating missing"}]
    x = c.post(f"/api/projects/{pid}/boards/export.xlsx", json={"name": "QC board", "cards": cards})
    assert x.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(x.content))
    assert wb.sheetnames == ["Board", "Walls by type", "Fire rating set", "Fire rating missing"]
    rows = [r for r in wb["Fire rating set"].iter_rows(values_only=True)]
    gi = next(i for i, r in enumerate(rows) if r[0] == "GlobalId")
    assert len(rows) - gi - 1 == project["walls"] - (project["walls"] + 2) // 3, "every failing wall listed"
    summary = [r for r in wb["Board"].iter_rows(min_row=5, values_only=True)]
    assert summary[1][2].endswith("pass ({:.1%})".format(((project["walls"] + 2) // 3) / project["walls"]))
