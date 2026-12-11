"""C2: 4D construction progress - programme import, element linking, status rules, S-curve, API roles."""
import io
from datetime import date, timedelta
from pathlib import Path

import openpyxl
import pytest

from app.database import get_session_factory
from app.models import Element, ModelFile, ProgrammeActivity, Project
from app.programme import (
    PHYSICAL_TYPES, activity_progress, categories_of, activity_status, import_programme, parse_date, programme_links, s_curve,
    status_at, template_rows, template_xlsx,
)
from app.sample_generator import generate_all_samples
from app.worker import process_model_job

D0 = date(2027, 1, 4)  # programme start (a Monday)


@pytest.fixture
def project(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    db = get_session_factory()()
    try:
        p = Project(name="C2 project")
        db.add(p)
        db.commit()
        for k in ("A", "B"):
            fp = Path(samples[k]["filepath"])
            m = ModelFile(project_id=p.id, name=k, filename=fp.name, ifc_path=str(fp.resolve()), sha256=f"c2_{k}", status="uploaded")
            db.add(m)
            db.commit()
            process_model_job(m.id, db)
        return p.id
    finally:
        db.close()


def _physical(db, pid):
    mids = [m.id for m in db.query(ModelFile).filter(ModelFile.project_id == pid)]
    return db.query(Element).filter(Element.model_id.in_(mids), Element.ifc_type.in_(PHYSICAL_TYPES)).count()


def _csv(rows):
    head = "Activity ID,Activity Name,Building,Level,Category,Planned Start,Planned Finish,Actual Start,Actual Finish,% Complete,GlobalIds"
    return (head + "\n" + "\n".join(",".join("" if v is None else str(v) for v in r) for r in rows) + "\n").encode()


def _programme_from_template(db, pid):
    """Every template row gets 2 planned weeks, staggered by 1 week; the first third finished, the next row started."""
    rows = []
    trs = template_rows(db, pid)
    for i, r in enumerate(trs):
        ps = D0 + timedelta(weeks=i)
        pf = ps + timedelta(days=13)
        as_ = af = pct = None
        if i < len(trs) // 3:
            as_, af, pct = ps + timedelta(days=2), pf + timedelta(days=3), 100
        elif i == len(trs) // 3:
            as_, pct = ps + timedelta(days=5), 40
        rows.append([r["activity_id"], r["name"], r["building"], r["level"], r["category"], ps.isoformat(), pf.isoformat(),
                     as_ and as_.isoformat(), af and af.isoformat(), pct, ""])
    return rows, trs


def test_dates_in_programme_formats():
    assert parse_date("2027-03-15") == (date(2027, 3, 15), False)
    assert parse_date("15/03/2027") == (date(2027, 3, 15), False)  # UAE day/month order
    assert parse_date("15-Mar-27") == (date(2027, 3, 15), False)
    assert parse_date("15-Mar-27 08:00 A") == (date(2027, 3, 15), True)  # P6 actual flag
    assert parse_date("2027-03-15 17:00") == (date(2027, 3, 15), False)
    with pytest.raises(ValueError):
        parse_date("next week")


def test_status_rules():
    a = {"planned_start": date(2027, 1, 10), "planned_finish": date(2027, 1, 20), "actual_start": date(2027, 1, 12),
         "actual_finish": None, "percent_complete": 50.0}
    dd = date(2027, 1, 18)
    assert activity_status(a, date(2027, 1, 9), "planned", dd) == "not_started"
    assert activity_status(a, date(2027, 1, 10), "planned", dd) == "in_progress"
    assert activity_status(a, date(2027, 1, 20), "planned", dd) == "complete"
    assert activity_status(a, date(2027, 1, 11), "actual", dd) == "delayed"  # planned start passed, not started
    assert activity_status(a, date(2027, 1, 9), "actual", dd) == "not_started"
    assert activity_status(a, date(2027, 1, 15), "actual", dd) == "in_progress"
    # after the data date the actual view stays at the data date (unknown future): still in progress, not delayed
    assert activity_status(a, date(2027, 3, 1), "actual", dd) == "in_progress"
    late = dict(a, planned_finish=date(2027, 1, 16))
    assert activity_status(late, date(2027, 1, 17), "actual", dd) == "delayed"
    done = dict(a, actual_finish=date(2027, 1, 17), percent_complete=100.0)
    assert activity_status(done, date(2027, 1, 17), "actual", dd) == "complete"
    assert activity_progress(a, dd, "actual", dd) == 50.0
    assert activity_progress(a, date(2027, 1, 15), "actual", dd) == pytest.approx(50 * 3 / 6)
    assert activity_progress(a, date(2027, 1, 15), "planned", dd) == pytest.approx(50.0)


def test_template_covers_every_physical_element_once(project):
    db = get_session_factory()()
    try:
        rows = template_rows(db, project)
        assert rows and sum(r["elements"] for r in rows) == _physical(db, project)
        assert {r["building"] for r in rows} == {"sample_building_a", "sample_building_b"}
        assert len({(r["building"], r["level"], r["category"]) for r in rows}) == len(rows)
        wb = openpyxl.load_workbook(io.BytesIO(template_xlsx(db, project)))
        assert wb["Programme"].max_row == len(rows) + 1 and "How to use" in wb.sheetnames
    finally:
        db.close()


def test_preview_saves_nothing_errors_block_commit_and_commit_links_every_element(project):
    db = get_session_factory()()
    try:
        rows, trs = _programme_from_template(db, project)
        bad = rows + [["", "no id", "", "", "", "2027-01-01", "2027-01-02", None, None, None, ""],
                      ["X1", "finish before start", "", "", "", "2027-02-01", "2027-01-02", None, None, None, ""],
                      ["X2", "bad category", "", "", "Plumbingish", "2027-02-01", "2027-02-02", None, None, None, ""]]
        pv = import_programme(db, project, _csv(bad), "p.csv", "preview", D0 + timedelta(weeks=6), with_links=True)
        assert len(pv["activities"]) == len(trs) and sum(len(v) for a in pv["links"].values() for v in a.values()) == _physical(db, project)
        assert pv["status"] == "preview" and pv["rows_error"] == 3 and pv["rows_valid"] == len(trs)
        assert {e["row"] for e in pv["errors"]} == {len(rows) + 2, len(rows) + 3, len(rows) + 4}
        assert db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project).count() == 0
        with pytest.raises(Exception, match="3 row"):
            import_programme(db, project, _csv(bad), "p.csv", "commit", D0)
        assert db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project).count() == 0

        res = import_programme(db, project, _csv(rows), "p.csv", "commit", D0 + timedelta(weeks=6))
        assert res["status"] == "committed" and res["linked_elements"] == _physical(db, project)
        assert res["overlapping_elements"] == 0 and res["unlinked_activities"] == []
        acts = db.query(ProgrammeActivity).filter(ProgrammeActivity.project_id == project).all()
        assert {a.activity_id: a.linked_count for a in acts} == {r["activity_id"]: r["elements"] for r in trs}
    finally:
        db.close()


def test_most_specific_row_wins_and_globalids_win_over_rules(project):
    db = get_session_factory()()
    try:
        trs = template_rows(db, project)
        one = max(trs, key=lambda r: r["elements"])  # a row with several elements
        assert one["elements"] >= 3
        mid = db.query(ModelFile).filter(ModelFile.project_id == project, ModelFile.filename.like(one["building"] + "%")).one().id
        pinned = db.query(Element).filter(Element.model_id == mid, Element.ifc_type.in_(categories_of(one["category"])),
                                          Element.storey == one["level"]).first().global_id
        rows = [
            ["ALL", "everything", "", "", "All", "2027-01-01", "2027-06-30", None, None, None, ""],
            ["L1", "level row", one["building"], one["level"], one["category"], "2027-01-01", "2027-01-31", None, None, None, ""],
            ["PIN", "one element", "", "", "", "2027-02-01", "2027-02-02", None, None, None, pinned],
        ]
        res = import_programme(db, project, _csv(rows), "s.csv", "commit", date(2027, 1, 15))
        links = programme_links(db, project)["links"]
        assert pinned in links["PIN"][mid] and pinned not in links.get("L1", {}).get(mid, [])
        assert res["overlapping_elements"] == one["elements"] - 1  # L1 elements also match ALL
        assert len(links["L1"][mid]) == one["elements"] - 1
        assert sum(len(v) for a in links.values() for v in a.values()) == _physical(db, project)
    finally:
        db.close()


def test_status_counts_buildings_and_s_curve(project):
    db = get_session_factory()()
    try:
        rows, trs = _programme_from_template(db, project)
        dd = D0 + timedelta(weeks=len(trs) // 3, days=10)  # after the last actual finish (+16 d of row n-1)
        import_programme(db, project, _csv(rows), "p.csv", "commit", dd)
        total = _physical(db, project)
        before = status_at(db, project, D0 - timedelta(days=1), "planned")
        assert before["element_counts"] == {"not_started": total} and before["overall"]["planned_pct"] == 0
        end = status_at(db, project, D0 + timedelta(weeks=len(trs) + 2), "planned")
        assert end["element_counts"] == {"complete": total} and end["overall"]["planned_pct"] == 100
        now = status_at(db, project, dd, "actual")
        n_done = len(trs) // 3
        assert now["activity_counts"]["complete"] == n_done
        assert now["activities"][trs[n_done]["activity_id"]] == "in_progress"
        assert now["activity_counts"].get("delayed", 0) >= 1  # the row after the started one is past its planned start
        assert sum(now["element_counts"].values()) == total
        assert {b["building"] for b in now["buildings"]} == {"sample_building_a", "sample_building_b"}
        assert 0 < now["overall"]["actual_pct"] < now["overall"]["planned_pct"] <= 100
        sc = s_curve(db, project)
        p = [x["planned_pct"] for x in sc["points"]]
        assert p == sorted(p) and p[0] == 0 and p[-1] == 100
        assert all(x["actual_pct"] is None for x in sc["points"] if x["date"] > dd.isoformat())
        a = [x["actual_pct"] for x in sc["points"] if x["actual_pct"] is not None]
        assert a == sorted(a)
    finally:
        db.close()


def test_api_roles_and_endpoints(project, monkeypatch):
    from fastapi.testclient import TestClient

    from app.auth import create_user_session, hash_password
    from app.main import app
    from app.models import User

    db = get_session_factory()()
    try:
        rows, trs = _programme_from_template(db, project)
    finally:
        db.close()
    c = TestClient(app)
    t = c.get(f"/api/projects/{project}/programme/template")
    assert t.status_code == 200 and t.content[:2] == b"PK"
    assert c.get(f"/api/projects/{project}/programme").json() == {"imported": False, "activities": []}
    assert c.get(f"/api/projects/{project}/programme/status", params={"date": "2027-01-10"}).status_code == 400
    r = c.post(f"/api/projects/{project}/programme/import", params={"mode": "commit", "data_date": "2027-02-01"},
               files={"file": ("p.csv", _csv(rows), "text/csv")})
    assert r.status_code == 200, r.text
    assert c.post(f"/api/projects/{project}/programme/import", params={"data_date": "soon"},
                  files={"file": ("p.csv", _csv(rows), "text/csv")}).status_code == 400
    g = c.get(f"/api/projects/{project}/programme").json()
    assert g["imported"] and len(g["activities"]) == len(trs) and g["data_date"] == "2027-02-01"
    s = c.get(f"/api/projects/{project}/programme/status", params={"date": "2027-01-20", "mode": "planned"}).json()
    assert set(s["activities"]) == {r["activity_id"] for r in trs}
    links = c.get(f"/api/projects/{project}/programme/links").json()["links"]
    assert sum(len(v) for a in links.values() for v in a.values()) == sum(r["elements"] for r in trs)
    assert c.get(f"/api/projects/{project}/programme/scurve").status_code == 200

    monkeypatch.setenv("MT_AUTH_ENABLED", "true")
    db = get_session_factory()()
    try:
        u = User(username="c2_viewer", password_hash=hash_password("Passw0rd!x"), role="viewer")
        db.add(u)
        db.commit()
        sess = create_user_session(db, u)
    finally:
        db.close()
    v = TestClient(app)
    v.cookies.set("session_id", sess.id)
    h = {"X-CSRF-Token": sess.csrf_token}
    assert v.get(f"/api/projects/{project}/programme/status", params={"date": "2027-01-20"}).status_code == 200
    assert v.post(f"/api/projects/{project}/programme/import", files={"file": ("p.csv", _csv(rows), "text/csv")}, headers=h).status_code == 403
    assert v.delete(f"/api/projects/{project}/programme", headers=h).status_code == 403
    assert v.get(f"/api/projects/{project}/programme/template").status_code == 403
