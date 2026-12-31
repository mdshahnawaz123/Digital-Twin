"""Phase 6: deleting an account (web version) or a project leaves no row and no file, takes nothing of anybody else, and cannot leave
something that a later person or project with the same number would inherit. Every table is filled, read from the models themselves."""
import io
import json
import zipfile
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, select

from app import erase
from app.config import settings
from app.database import get_session_factory
from app.main import app
from app.models import AuditEntry, Base, ConceptVersion, Invitation, Issue, IssueComment, Membership, ModelFile, Organisation, Project, ProjectGuest, ShareLink, User
from app.storage import get_storage
from tests.test_account_link import ACCOUNTS, KEY, signed_in, web  # noqa: F401 - web is a fixture

ANA, BEN = "a" * 32, "b" * 32
T = Base.metadata.tables


def fill(db, project_id, org_id, user_id, username, tag):
    """One row in every table, tied to this project, firm or person."""
    ids = {"projects": project_id, "organisations": org_id, "users": user_id}
    for t in Base.metadata.sorted_tables:
        if t.name in ids:
            continue
        row = {}
        for col in t.columns:
            fk = next(iter(col.foreign_keys), None)
            parent = fk.column.table.name if fk else {"project_id": "projects", "model_id": "model_files", "org_id": "organisations", "user_id": "users"}.get(col.name)
            if parent == t.name:
                continue
            if parent and parent in ids:
                row[col.name] = ids[parent]
            elif col.primary_key:
                if not isinstance(col.type, Integer):
                    row[col.name] = f"{tag}-{t.name}"
            elif col.name in ("username", "created_by", "imported_by", "author", "creation_author", "uploaded_by", "changed_by", "decided_by", "updated_by", "done_by", "user_name", "taken_by") and not isinstance(col.type, Integer):
                row[col.name] = username
            elif not col.nullable and col.default is None and col.server_default is None or col.name in ("sha256", "token_hash", "question"):
                row[col.name] = (True if isinstance(col.type, Boolean) else 1 if isinstance(col.type, (Integer, Float)) else datetime.utcnow() + timedelta(days=1) if isinstance(col.type, DateTime) else date.today() if isinstance(col.type, Date) else f"{tag}{t.name}"[:64])
        ids[t.name] = db.execute(t.insert().values(**row)).inserted_primary_key[0]
    db.commit()
    return ids


def files_of(db, ids, project_id, org_id, username, tag):
    """A file in every place where the Hub keeps something of a project."""
    d, sha = settings.data_dir, tag * 16
    m = db.get(ModelFile, ids["model_files"])
    m.sha256, m.ifc_path, m.frag_path = sha, str(settings.uploads_dir / f"{m.id}.ifc"), str(settings.frags_dir / f"{m.id}.frag")
    db.commit()
    paths = [settings.uploads_dir / f"{m.id}.ifc", settings.frags_dir / f"{m.id}.frag", d / "cache" / "materials" / f"mat1_{sha}.json", d / "cache" / "cost" / f"q1_{sha}.json",
             d / "cache" / "gis" / f"v1_{sha}.json", d / "cache" / f"space_geometry_v2_{sha}.json", d / "cache" / "import_report" / f"{m.id}.json",
             d / "unit_mappings" / f"{project_id}.json", d / "unit_register" / f"{project_id}_last_rebuild.json", d / "tours" / str(project_id) / "t1.json", d / "fix_pack" / f"{project_id}_history.json"]
    for p in paths:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{tag} {username}")
    for name in ("tours/x.json", "boards/saved.json", "handover/1_doc.pdf", "issues/1/photos/1.jpg"):
        get_storage().write_bytes(f"firms/{org_id}/projects/{project_id}/{name}", json.dumps({"saved_by": username, "tag": tag}).encode())
    get_storage().write_bytes(f"firms/{org_id}/cache/x.json", tag.encode())
    return paths


def tables(db):
    return {t.name: [dict(r._mapping) for r in db.execute(select(t))] for t in Base.metadata.sorted_tables}


def where(rows, text):
    """The places that hold this text: table and column."""
    return sorted({f"{n}.{k}" for n, lines in rows.items() for row in lines for k, v in row.items() if text in repr(v)})


def on_disk():
    return {str(p.relative_to(settings.data_dir)): p.read_bytes() for p in settings.data_dir.rglob("*") if p.is_file() and p.parent.name not in ("db", "logs")}


@pytest.fixture
def two(web):
    """Ana and Ben with a full project each. Ana also works in Ben's firm; Ben is a guest in hers; she has given out a share link."""
    out = {}
    for tok, uid, tag in (("tok-ana", ANA, "a1a1"), ("tok-ben", BEN, "bbbb")):
        c, h, _ = signed_in(tok)
        pid = c.post("/api/projects", json={"name": f"Project {tag}"}, headers=h).json()["id"]
        db = get_session_factory()()
        u = db.query(User).filter(User.username == f"rea:{uid}").one()
        ids = fill(db, pid, u.org_id, u.id, u.username, tag)
        out[tag] = dict(c=c, h=h, pid=pid, uid=u.id, org=u.org_id, name=u.username, ids=ids, files=files_of(db, ids, pid, u.org_id, u.username, tag))
        db.close()
    db = get_session_factory()()
    a, b = out["a1a1"], out["bbbb"]
    behind = Organisation(name=f"Share links: {db.get(Organisation, a['org']).name}")          # as api/share.py makes it
    db.add(behind)
    db.flush()
    hidden = User(username="share:x1", password_hash="!", role="viewer", org_id=behind.id)
    db.add(hidden)
    db.flush()
    db.query(ShareLink).filter(ShareLink.project_id == a["pid"]).update({"user_id": hidden.id})
    db.query(ProjectGuest).filter(ProjectGuest.project_id == a["pid"]).update({"user_id": b["uid"]})
    db.add(ProjectGuest(project_id=a["pid"], user_id=hidden.id, role="viewer"))
    db.query(Membership).filter(Membership.user_id.in_([a["uid"], b["uid"]])).delete()
    db.add_all([Membership(user_id=a["uid"], org_id=b["org"], role="editor"), AuditEntry(org_id=b["org"], user_id=a["uid"], username=a["name"], method="POST", action="/x", status=200, project_id=b["pid"]),
                IssueComment(guid="g-stair", issue_id=b["ids"]["issues"], author=a["name"], comment="check the stair")])
    pkg = {"created_by": "Ana Architect", "schema": "x"}
    get_storage().write_bytes(f"firms/{b['org']}/projects/{b['pid']}/concepts/9.json", json.dumps(pkg).encode())
    get_storage().write_bytes(f"firms/{b['org']}/projects/{b['pid']}/boards/saved.json", json.dumps({"saved_by": a["name"]}).encode())
    db.query(ConceptVersion).filter(ConceptVersion.project_id == b["pid"]).update({"imported_by": a["name"], "created_by": "Ana Architect", "storage_key": f"firms/{b['org']}/projects/{b['pid']}/concepts/9.json"})
    db.commit()
    hidden_id = hidden.id
    db.close()
    return {**out, "hidden": hidden_id}


def ask(path, uid=ANA, key=KEY):
    return TestClient(app, base_url="https://testserver").post(path, json={"user_id": uid}, headers={"X-Service-Key": key})


def test_the_summary_counts_and_changes_nothing(two):
    before = tables(get_session_factory()())
    assert ask("/internal/account-summary", key="x" * 40).status_code == 401
    r = ask("/internal/account-summary").json()
    assert r["counts"] == {"projects": 1, "models": 1, "links": 1, "elsewhere": 1}
    assert r["shared"] == [{"name": "Project a1a1", "people": 1}], "the account behind the share link is no person"
    assert ask("/internal/account-summary", "c" * 32).json()["counts"]["projects"] == 0
    assert tables(get_session_factory()()) == before


def test_nothing_of_the_person_is_left_and_nothing_of_others_is_lost(two):
    a, b = two["a1a1"], two["bbbb"]
    db = get_session_factory()()
    before, disk = tables(db), on_disk()
    empty = [n for n, rows in before.items() if not rows]
    assert not empty, f"the test must fill every table: {empty}"
    db.close()
    r = ask("/internal/delete-user")
    assert r.status_code == 200 and r.json()["deleted"] == 1, r.text       # also with a share link in the firm
    db = get_session_factory()()
    after = tables(db)
    for gone in (a["name"], ANA, "Ana Architect", "a1a1", "share:x1"):
        # two tables name nobody: how often a language model was used, and which role sees which field
        assert not [x for x in where(after, gone) if x not in ("llm_usage.provider", "llm_usage.model", "field_visibility_rules.role")], gone
    # no row that points to something that is gone: the next person or project may get the same number
    have = {n: {row[next(iter(T[n].primary_key)).name] for row in rows} for n, rows in after.items()}
    loose = {"project_id": "projects", "model_id": "model_files", "org_id": "organisations", "user_id": "users", "demo_project_id": "projects", "invited_by": "users", "accepted_user_id": "users", "active_org_id": "organisations"}
    for n, rows in after.items():
        for col in T[n].columns:
            fk = next(iter(col.foreign_keys), None)
            parent = fk.column.table.name if fk else loose.get(col.name)
            for row in rows if parent else []:
                assert row[col.name] is None or row[col.name] in have[parent], f"{n}.{col.name} still points to {parent} {row[col.name]}"
    # Ben has every row he had, except what was Ana's place in his firm and his place in her project
    for n, rows in before.items():
        his = [x for x in rows if "bbbb" in repr(x) or x.get("project_id") == b["pid"] or x.get("model_id") == b["ids"]["model_files"]]
        assert len([x for x in after[n] if x in his or x.get("id") in {y.get("id") for y in his}]) == len(his), n
    left = db.query(IssueComment).filter(IssueComment.comment == "check the stair").one()
    assert left.author == "deleted user", "what she wrote stays, without her number"
    entry = db.query(AuditEntry).filter(AuditEntry.action == "/x").one()
    assert (entry.username, entry.user_id) == ("deleted user", None)
    db.close()
    now = on_disk()
    for path, raw in now.items():
        for gone in (b"a1a1", a["name"].encode(), b"Ana Architect"):
            assert gone not in raw, path
    assert not [p for p in now if f"firms/{a['org']}/" in p]
    assert set(now) == {p for p in disk if b"a1a1" not in disk[p]}, "Ben's files are all there"
    assert b["c"].get(f"/api/projects/{b['pid']}").status_code == 200
    assert ask("/internal/delete-user").json() == {"ok": True, "deleted": 0}


def test_the_sign_in_ends_at_once(two):
    a = two["a1a1"]
    assert a["c"].get("/api/projects").status_code == 200
    ACCOUNTS_BEFORE = dict(ACCOUNTS)
    try:
        ask("/internal/delete-user")
        ACCOUNTS.pop("tok-ana")              # the account service knows the person no more
        assert a["c"].get("/api/projects").status_code == 401
        assert a["c"].get("/api/auth/rea").headers["location"].startswith("https://account.example.com/login")
    finally:
        ACCOUNTS.update(ACCOUNTS_BEFORE)


def test_a_firm_that_is_also_the_firm_of_others_stays(two):
    a = two["a1a1"]
    db = get_session_factory()()
    db.add(User(username="colleague", password_hash="x", role="editor", org_id=a["org"]))
    db.commit()
    db.close()
    assert ask("/internal/account-summary").json()["counts"]["projects"] == 0
    assert ask("/internal/delete-user").json()["deleted"] == 0
    db = get_session_factory()()
    assert db.get(Project, a["pid"]) is not None and db.get(Organisation, a["org"]).name == f"Firm {a['org']}"
    # her number is nowhere; her colleague's project keeps what she wrote and typed into it, without it
    assert not where(tables(db), ANA) and not where(tables(db), "Ana Architect")
    db.close()


def test_an_interrupted_deletion_can_be_finished(two, monkeypatch):
    real = erase._delete_rows
    monkeypatch.setattr(erase, "_delete_rows", lambda *a: (_ for _ in ()).throw(OSError("disk /data/secret")))
    r = ask("/internal/delete-user")
    assert r.status_code == 500 and "secret" not in r.text
    monkeypatch.setattr(erase, "_delete_rows", real)
    assert ask("/internal/delete-user").json()["deleted"] == 1
    db = get_session_factory()()
    assert ANA not in repr(tables(db)) and b"a1a1" not in b"".join(on_disk().values())
    db.close()


def test_a_deleted_project_takes_its_files_on_the_web_and_keeps_them_locally(two, monkeypatch):
    a, b = two["a1a1"], two["bbbb"]
    # the same model file in both projects: what was worked out from it stays for the other one
    db = get_session_factory()()
    db.query(ModelFile).filter(ModelFile.id == b["ids"]["model_files"]).update({"sha256": "a1a1" * 16})
    db.commit()
    db.close()
    assert a["c"].delete(f"/api/projects/{a['pid']}", headers=a["h"]).status_code == 200
    db = get_session_factory()()
    assert db.query(Issue).filter(Issue.project_id == a["pid"]).count() == 0 and db.query(ShareLink).filter(ShareLink.project_id == a["pid"]).count() == 0
    assert db.get(User, two["hidden"]) is None and db.get(User, a["uid"]) is not None
    db.close()
    assert not a["files"][0].exists() and not a["files"][1].exists() and a["files"][2].exists()
    assert not [p for p in on_disk() if f"firms/{a['org']}/projects/{a['pid']}/" in p]
    db = get_session_factory()()
    erase.erase_project(db, db.get(Project, b["pid"]), files=False)
    db.commit()
    db.close()
    assert b["files"][0].exists(), "a local install keeps the files of its owner"


def test_a_path_in_the_database_cannot_delete_elsewhere(two, tmp_path):
    victim = tmp_path / "important.txt"
    victim.write_text("keep")
    db = get_session_factory()()
    db.query(ModelFile).filter(ModelFile.id == two["a1a1"]["ids"]["model_files"]).update({"ifc_path": str(victim)})
    db.commit()
    db.close()
    ask("/internal/delete-user")
    assert victim.read_text() == "keep"


def test_the_copy_to_keep(two):
    a = two["a1a1"]
    r = a["c"].get("/api/account/copy.zip")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        names = z.namelist()
        assert z.testzip() is None and "README.txt" in names and any("/models/" in n for n in names)
        rec = json.loads(z.read(next(n for n in names if n.endswith("records.json"))))
        assert rec["projects"][0]["name"] == "Project a1a1" and rec["issues"] and "bbbb" not in json.dumps(rec) and "token_hash" not in json.dumps(rec)
    anon = TestClient(app, base_url="https://testserver")
    assert anon.get("/api/account/copy.zip").status_code == 401


def test_a_model_deleted_while_it_is_worked_on_leaves_no_file(two):
    a, mid = two["a1a1"], two["a1a1"]["ids"]["model_files"]
    ask("/internal/delete-user")
    settings.frags_dir.mkdir(parents=True, exist_ok=True)
    (settings.frags_dir / f"{mid}.frag").write_text("late")
    erase.drop_model_files([mid], set())
    assert not (settings.frags_dir / f"{mid}.frag").exists() and a["files"][0].exists() is False


def test_invitations_of_the_person_name_nobody(two):
    a, b = two["a1a1"], two["bbbb"]
    db = get_session_factory()()
    db.query(Invitation).filter(Invitation.org_id == b["org"]).update({"created_by": a["uid"], "accepted_user_id": a["uid"]})
    db.commit()
    db.close()
    ask("/internal/delete-user")
    db = get_session_factory()()
    inv = db.query(Invitation).filter(Invitation.org_id == b["org"]).one()
    assert inv.created_by is None and inv.accepted_user_id is None
    db.close()


def test_the_file_of_the_database_holds_nothing_either(two):
    """SQLite leaves the bytes of old rows in its file unless it is told not to."""
    ask("/internal/delete-user")
    raw = b"".join(p.read_bytes() for p in (settings.data_dir / "db").glob("*"))
    assert len(raw) > 10000 and ANA.encode() not in raw and b"Ana Architect" not in raw
