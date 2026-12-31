"""Deleting for good (web version: a person's account, or one project): every row and every file, also the ones that a database without
foreign-key checks (SQLite) would leave behind. Which rows belong to a project is read from the models, so a new table is covered by itself.

Order: files first, then rows. When something fails half-way the rows still say what is left, and asking again finishes it."""
import logging
import shutil
from pathlib import Path
from typing import Dict, Iterable, List, Set

from sqlalchemy import String, Text, delete, false, func, or_, select, update
from sqlalchemy.orm import Session

from app.models import Base, ConceptVersion, HandoverDocument, Membership, ModelFile, Organisation, Project, ProjectGuest, ShareLink, User

logger = logging.getLogger("masterplan.erase")
GONE = "deleted user"
KEEP = {"audit_log", "llm_usage", "pending_credit_charges"}      # who did what, and what is still to be paid: handled by name below
BIG = {"elements", "spatial", "property", "live_value"}    # read from the model file: they hold no names of our users
_LOOSE = {"project_id": "projects", "model_id": "model_files", "org_id": "organisations", "user_id": "users"}     # columns that name a row without a foreign key


def _belonging(roots: Dict[str, object]) -> Dict[str, object]:
    """{table: condition} for all rows that belong to these rows, however deep."""
    out: Dict[str, object] = {}
    for t in Base.metadata.sorted_tables:                   # parents come first
        parts = [roots[t.name]] if t.name in roots else []
        if t.name not in KEEP:
            linked = set()
            for col in t.columns:
                for fk in col.foreign_keys:
                    linked.add(col.name)
                    parent = fk.column.table
                    if parent.name in out and parent is not t and fk.ondelete != "SET NULL":
                        parts.append(col.in_(select(fk.column).where(out[parent.name])))
            for name, parent in _LOOSE.items():
                if name in t.columns and name not in linked and parent in out:
                    parts.append(t.c[name].in_(select(Base.metadata.tables[parent].c.id).where(out[parent])))
        if parts:
            out[t.name] = or_(false(), *parts)
    return out


def _delete_rows(db: Session, roots: Dict[str, object]) -> None:
    doomed = _belonging(roots)
    if "projects" in doomed:                                # the count of questions stays, the questions go
        q = Base.metadata.tables["llm_usage"]
        db.execute(update(q).where(q.c.project_id.in_(select(Project.id).where(doomed["projects"]))).values(question=None).execution_options(synchronize_session=False))
    for t in Base.metadata.sorted_tables:                   # what only points there lets go
        for col in t.columns:
            for fk in col.foreign_keys:
                if fk.ondelete == "SET NULL" and fk.column.table.name in doomed:
                    db.execute(update(t).where(col.in_(select(fk.column).where(doomed[fk.column.table.name]))).values({col.name: None}).execution_options(synchronize_session=False))
    if "projects" in doomed and "user_onboarding" in Base.metadata.tables:
        ob = Base.metadata.tables["user_onboarding"]
        db.execute(update(ob).where(ob.c.demo_project_id.in_(select(Project.id).where(doomed["projects"]))).values(demo_project_id=None))
    for t in reversed(Base.metadata.sorted_tables):
        if t.name in doomed:
            db.execute(delete(t).where(doomed[t.name]).execution_options(synchronize_session=False))


def _drop(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path)
    else:
        path.unlink(missing_ok=True)


def _drop_store(prefix: str) -> None:
    from app.storage import get_storage

    store = get_storage()
    if store.is_local:
        _drop(store.root / prefix)
        return
    for key in store.list(prefix + "/"):
        store.delete(key)


def drop_model_files(ids: Iterable[int], shas: Set[str], paths: Iterable[str] = ()) -> None:
    """The model, its 3D file, and everything worked out from it."""
    from app.config import settings

    ids = {int(i) for i in ids}
    for p in paths:
        path = Path(p) if p else None
        # only our own folders: a path in the database is never a licence to delete elsewhere
        if path is not None and any(folder.resolve() in path.resolve().parents for folder in (settings.uploads_dir, settings.frags_dir)):
            _drop(path)
    for i in ids:
        _drop(settings.uploads_dir / f"{i}.ifc")
        _drop(settings.frags_dir / f"{i}.frag")
    cache = settings.data_dir / "cache"
    if cache.is_dir():
        for f in cache.rglob("*"):
            if f.is_file() and (any(s in f.name for s in shas) or f.parent.name == "import_report" and f.stem.isdigit() and int(f.stem) in ids
                                or f.stem in {f"mat1_{i}" for i in ids} | {f"q1_{i}" for i in ids}):
                _drop(f)


def _drop_project_files(db: Session, projects: List[Project]) -> None:
    from app.config import settings

    d = settings.data_dir
    pids = [p.id for p in projects]
    models = db.query(ModelFile.id, ModelFile.sha256, ModelFile.ifc_path, ModelFile.frag_path).filter(ModelFile.project_id.in_(pids)).all()
    shas = {m.sha256 for m in models if m.sha256}
    if shas:            # the same file in somebody else's project: what was worked out from it is theirs too
        shas -= {s for (s,) in db.query(ModelFile.sha256).filter(ModelFile.sha256.in_(shas), ModelFile.project_id.notin_(pids))}
    drop_model_files([m.id for m in models], shas, [q for m in models for q in (m.ifc_path, m.frag_path)])
    for p in projects:
        firms = {p.org_id} if p.org_id is not None else {f.name for f in (d / "store" / "firms").glob("*")}
        for firm in firms:
            _drop_store(f"firms/{firm}/projects/{p.id}")
            _drop(d / "cache" / "firms" / str(firm) / "projects" / str(p.id))
        for path in (d / "tours" / str(p.id), d / "revisions" / str(p.id), d / "fix_pack" / f"{p.id}_history.json", d / "unit_mappings" / f"{p.id}.json",
                     d / "unit_register" / f"{p.id}_last_rebuild.json"):
            _drop(path)


def _hidden_users(db: Session, pids: List[int]) -> List[int]:
    """The accounts behind the share links of these projects."""
    return [u for (u,) in db.query(ShareLink.user_id).filter(ShareLink.project_id.in_(pids)).distinct()]


def _link_firms(db: Session, hidden: List[int], firm: int = None, username: str = "") -> List[Organisation]:
    """The accounts behind share links stand in a firm of their own, "Share links: <name of the firm>" (api/share.py). It goes when nobody else is in it."""
    org = db.get(Organisation, firm) if firm else None
    names = {f"Share links: {org.name[:150]}"} if org is not None else set()
    out = db.query(Organisation).filter(Organisation.name.startswith("Share links: "), or_(
        Organisation.id.in_(select(User.org_id).where(User.id.in_(hidden))), Organisation.name.in_(names),
        Organisation.name.contains(f"({username[4:12]})", autoescape=True) if username.startswith("rea:") else false())).all()
    return [o for o in out if db.query(User.id).filter(User.org_id == o.id, User.id.notin_(hidden)).first() is None]


def erase_project(db: Session, project: Project, files: bool) -> None:
    pid, hidden = project.id, _hidden_users(db, [project.id])
    if files:
        _drop_project_files(db, [project])
    db.expunge(project)
    _delete_rows(db, {"projects": Project.id == pid, "users": User.id.in_(hidden)})


def _forget_name(db: Session, username: str) -> None:
    """The account number stands beside what a person did in other firms' projects. The entries stay, the number goes."""
    from app.storage import get_storage

    for t in Base.metadata.sorted_tables:
        if t.name in BIG or t.name == "users":
            continue
        for col in t.columns:
            if isinstance(col.type, (String, Text)) and not col.primary_key:
                db.execute(update(t).where(col.contains(username, autoescape=True)).values({col.name: func.replace(col, username, GONE)}).execution_options(synchronize_session=False))
    store, mark = get_storage(), username.encode()
    for key in store.list("firms/") if not store.is_local or (store.root / "firms").is_dir() else []:
        if key.endswith(".json"):
            raw = store.read_bytes(key)
            if raw and mark in raw:
                store.write_bytes(key, raw.replace(mark, GONE.encode()))


def _forget_sender(db: Session, username: str) -> None:
    """Designs sent over from ArchiTwin Concept carry the name of the person who sent them."""
    import json

    from app.storage import get_storage

    store = get_storage()
    for v in db.query(ConceptVersion).filter(ConceptVersion.imported_by == username).all():
        v.created_by = ""
        raw = store.read_bytes(v.storage_key) if v.storage_key else None
        if raw:
            pkg = json.loads(raw.decode("utf-8"))
            if pkg.get("created_by"):
                pkg["created_by"] = ""
                store.write_bytes(v.storage_key, json.dumps(pkg).encode("utf-8"))


def own_firm(db: Session, user: User):
    """(firm, whether it goes with this person): it stays when somebody else has it as their own firm."""
    if not user.org_id:
        return None, False
    others = db.query(User.id).filter(User.org_id == user.org_id, User.id != user.id, ~User.username.startswith("share:")).first()
    return user.org_id, others is None


def erase_user(db: Session, user: User) -> int:
    """The person, and their own firm with its projects. Gives the number of projects deleted."""
    uid, username = user.id, user.username
    firm, goes = own_firm(db, user)
    projects = db.query(Project).filter(Project.org_id == firm).all() if goes else []
    hidden = _hidden_users(db, [p.id for p in projects])
    empty = [o.id for o in _link_firms(db, hidden, firm, username)] if goes else []
    _drop_project_files(db, projects)
    if goes:
        _drop_store(f"firms/{firm}")
    _forget_sender(db, username)
    db.flush()
    _forget_name(db, username)
    from app.models import ApiToken, AuditEntry, Invitation, PendingCreditCharge, UserSession

    db.query(ApiToken).filter(ApiToken.created_by == GONE).delete(synchronize_session=False)        # a key of theirs opens nothing any more
    db.query(PendingCreditCharge).filter(PendingCreditCharge.username == GONE).delete(synchronize_session=False)
    db.query(AuditEntry).filter(AuditEntry.user_id == uid).update({"user_id": None, "username": GONE}, synchronize_session=False)
    for table, col in ((ProjectGuest, "invited_by"), (Invitation, "created_by"), (Invitation, "accepted_user_id")):
        db.query(table).filter(getattr(table, col) == uid).update({col: None}, synchronize_session=False)
    n = len(projects)
    db.expunge_all()
    if goes:
        db.query(AuditEntry).filter(AuditEntry.org_id == firm).delete(synchronize_session=False)
        db.query(UserSession).filter(UserSession.active_org_id == firm).update({"active_org_id": None}, synchronize_session=False)      # colleagues go back to their own firm
        _delete_rows(db, {"organisations": Organisation.id.in_([firm, *empty]), "users": User.id.in_([uid, *hidden])})
    else:
        if firm:
            org = db.get(Organisation, firm)
            if org is not None:
                for o in db.query(Organisation).filter(Organisation.name == f"Share links: {org.name[:150]}").all():
                    o.name = f"Share links: Firm {firm}"
                org.name = f"Firm {firm}"                   # it was named after the person
                db.flush()
        _delete_rows(db, {"users": User.id == uid})
    db.commit()
    return n


def summary(db: Session, user: User) -> dict:
    """What the account page shows before somebody deletes their account."""
    from datetime import datetime

    firm, goes = own_firm(db, user)
    projects = db.query(Project).filter(Project.org_id == firm).all() if goes else []
    pids = [p.id for p in projects]
    members = db.query(Membership).filter(Membership.org_id == firm, Membership.user_id != user.id).count() if goes else 0
    hidden = set(_hidden_users(db, pids))
    shared = []
    for p in projects:
        guests = [g for (g,) in db.query(ProjectGuest.user_id).filter(ProjectGuest.project_id == p.id) if g not in hidden]
        if members or guests:
            shared.append({"name": p.name, "people": members + len(guests)})
    links = db.query(ShareLink).filter(ShareLink.project_id.in_(pids), ShareLink.revoked_at.is_(None), ShareLink.expires_at > datetime.utcnow()).count()
    elsewhere = db.query(Membership).filter(Membership.user_id == user.id, Membership.org_id != firm).count() + db.query(ProjectGuest).filter(ProjectGuest.user_id == user.id).count()
    return {"counts": {"projects": len(projects), "models": db.query(ModelFile).filter(ModelFile.project_id.in_(pids)).count(), "links": links, "elsewhere": elsewhere},
            "shared": shared, "download": "/api/account/copy.zip"}


# ------------------------------------------------------------------ a copy to keep
class _Pipe:
    """A file that is only written, for zipfile; what was written is taken out piece by piece, so nothing large is ever held."""

    def __init__(self):
        self.parts, self.n = [], 0

    def write(self, b) -> int:
        self.parts.append(bytes(b))
        self.n += len(b)
        return len(b)

    def tell(self) -> int:
        return self.n

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        out, self.parts = b"".join(self.parts), []
        return out


def copy_of(session_factory, user_id: int):
    """A ZIP of the person's own projects as a stream: the uploaded models and documents, and all records as JSON."""
    import json
    import re
    import zipfile

    from app.model_files import local_model_path
    from app.storage import get_storage

    clean = lambda s, other: re.sub(r"[^\w .\-]+", " ", str(s or "")).strip(" .")[:90] or other
    db, pipe, store = session_factory(), _Pipe(), get_storage()
    try:
        firm, goes = own_firm(db, db.get(User, user_id))
        with zipfile.ZipFile(pipe, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as z:
            for p in db.query(Project).filter(Project.org_id == firm).order_by(Project.id).all() if goes else []:
                folder, records = f"{clean(p.name, 'Project')} ({p.id})", {}
                rows = _belonging({"projects": Project.id == p.id})
                for t in Base.metadata.sorted_tables:
                    if t.name in rows and t.name not in BIG | {"sessions", "users", "api_tokens", "share_links", "invitations", "jobs", "pending_credit_charges"}:
                        records[t.name] = [dict(r._mapping) for r in db.execute(select(t).where(rows[t.name]))]
                z.writestr(f"{folder}/records.json", json.dumps(records, ensure_ascii=False, indent=1, default=str))
                yield pipe.take()
                for m in db.query(ModelFile).filter(ModelFile.project_id == p.id).order_by(ModelFile.id).all():
                    path = local_model_path(db, m, "ifc")
                    if path is None:
                        continue
                    with open(path, "rb") as src, z.open(f"{folder}/models/{m.id} {clean(m.filename, 'model.ifc')}", "w", force_zip64=True) as out:
                        while chunk := src.read(1 << 20):
                            out.write(chunk)
                            yield pipe.take()
                for d in db.query(HandoverDocument).filter(HandoverDocument.project_id == p.id).all():
                    raw = store.read_bytes(d.storage_key) if d.storage_key else None
                    if raw is not None:
                        z.writestr(f"{folder}/documents/{d.id} {clean(getattr(d, 'filename', '') or d.title, 'document')}", raw)
                        yield pipe.take()
            z.writestr("README.txt", "Your own projects from ArchiTwin Hub.\nmodels: the IFC files you uploaded. documents: the files you added. records.json: issues, costs, units and all other entries.\n"
                                     "Not in this file: what can be read from the IFC files again, and projects of other firms that you were invited to.\n")
        yield pipe.take()
    finally:
        db.close()
