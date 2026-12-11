"""ISO 19650 information status: codes and revisions on models and handover documents, admin-only authorisation,
append-only history, published-only handover lists and COBie ApprovalBy."""
import io

from openpyxl import load_workbook

from tests.test_handover import _c, _upload, hp  # noqa: F401  (fixture)
from app.info_status import StatusError, meaning_of, normalise_code, normalise_revision, state_of


def test_code_and_revision_rules():
    assert normalise_code(" s2 ") == "S2" and state_of("S2") == "shared"
    assert state_of("S0") == "wip" and state_of("A3") == "published" and state_of("CR") == "published"
    assert meaning_of("A3") == "Authorised and accepted (stage 3)"
    assert normalise_code("") is None
    for bad in ("S5", "S9", "A0", "X1", "AA"):
        try:
            normalise_code(bad)
            raise AssertionError(bad)
        except StatusError:
            pass
    assert normalise_revision("p01") == "P01" and normalise_revision("C02.1") == "C02.1"
    for bad in ("P1", "R01", "C001"):
        try:
            normalise_revision(bad)
            raise AssertionError(bad)
        except StatusError:
            pass


def test_status_on_models_and_documents(hp):
    pid, mid = hp["project"], hp["model"]
    ed, eh = _c(hp, "editor")
    ad, ah = _c(hp, "admin")
    vw, vh = _c(hp, "viewer")

    r = ed.get(f"/api/projects/{pid}/info-status")
    assert r.status_code == 200
    body = r.json()
    assert "UK National Annex" in body["source"] and body["counts"]["not_set"] >= 1
    assert any(c["code"] == "A1…" and c["admin_only"] for c in body["codes"])

    # editor shares the model for coordination
    r = ed.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=eh, json={"code": "S1", "revision": "P01", "note": "for MEP"})
    assert r.status_code == 200, r.text
    assert r.json()["cde_state"] == "shared" and r.json()["info_revision"] == "P01"
    m = ed.get(f"/api/models/{mid}").json()
    assert m["info_status"] == "S1" and m["cde_state"] == "shared"

    # bad code, viewer, and editor authorising are refused
    assert ed.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=eh, json={"code": "S5"}).status_code == 400
    assert vw.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=vh, json={"code": "S2"}).status_code == 403
    r = ed.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=eh, json={"code": "A1"})
    assert r.status_code == 403 and "admin" in r.json()["detail"]
    assert ad.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=ah, json={"code": "A1", "revision": "C01"}).status_code == 200
    # once authorised, an editor cannot take it back
    assert ed.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=eh, json={"code": "S2"}).status_code == 403
    # a model of another project is not reachable through this project
    assert ed.patch(f"/api/projects/{pid + 999}/info-status/models/{mid}", headers=eh, json={"code": "S2"}).status_code in (403, 404)

    # documents: one authorised, one only shared
    a = _upload(ed, eh, pid, [], name="om_manual.pdf", title="O&M manual").json()
    b = _upload(ed, eh, pid, [], name="draft.pdf", title="Draft datasheet").json()
    assert a["info_status"] is None and a["cde_state"] is None
    assert ed.patch(f"/api/projects/{pid}/info-status/documents/{b['id']}", headers=eh, json={"code": "S3"}).status_code == 200
    assert ad.patch(f"/api/projects/{pid}/info-status/documents/{a['id']}", headers=ah, json={"code": "CR", "revision": "C02"}).status_code == 200

    every = vw.get(f"/api/projects/{pid}/handover/documents").json()
    pub = vw.get(f"/api/projects/{pid}/handover/documents?published_only=true").json()
    assert {d["id"] for d in every} >= {a["id"], b["id"]}
    assert [d["id"] for d in pub] == [a["id"]] and pub[0]["info_status"] == "CR"
    summ = vw.get(f"/api/projects/{pid}/handover/summary").json()
    assert summ["by_state"]["published"] == 1 and summ["by_state"]["shared"] == 1

    # COBie: ApprovalBy is the admin who authorised it; status and revision in the Description; published_only filters
    x = vw.get(f"/api/projects/{pid}/handover/cobie.xlsx?published_only=true")
    assert x.status_code == 200
    ws = load_workbook(io.BytesIO(x.content), read_only=True)["Document"]
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    head, data = rows[0], rows[1:]
    mine = [r for r in data if r[head.index("ExtObject")] == "HandoverDocument"]
    assert len(mine) == 1 and mine[0][head.index("ApprovalBy")] == "ho_admin"
    assert mine[0][head.index("Description")] == "Status CR revision C02"

    # history: append-only, newest first, who / from / to
    hist = vw.get(f"/api/projects/{pid}/info-status/history?kind=model&object_id={mid}").json()
    assert [(h["from_code"], h["to_code"]) for h in hist] == [("S1", "A1"), (None, "S1")]
    assert hist[0]["changed_by"] == "ho_admin" and hist[1]["note"] == "for MEP"
    # setting the same values again records nothing
    r = ad.patch(f"/api/projects/{pid}/info-status/models/{mid}", headers=ah, json={"code": "A1", "revision": "C01"})
    assert r.json()["changed"] is False
    assert len(vw.get(f"/api/projects/{pid}/info-status/history?kind=model").json()) == 2
