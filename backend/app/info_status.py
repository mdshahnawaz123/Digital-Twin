"""ISO 19650 information status: suitability and authorisation codes on models and handover documents.

ISO 19650-1 names the four states of the common data environment (CDE): work in progress, shared, published and
archived. ISO 19650 itself does not define the codes; the codes below are the ones in the UK National Annex to
BS EN ISO 19650-2 (2021 edition, Table NA.1), which most clients' information requirements (EIR) quote, including
in the UAE. S5 was withdrawn in that edition and is not offered.

A code is set by an editor; an authorisation code (A, B, CR: the "published" state) only by an admin, because
publishing is the appointing party's acceptance. Every change is kept in `info_status_history` (who, when, from,
to, revision, note); nothing there is edited or deleted.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

SOURCE = "UK National Annex to BS EN ISO 19650-2 (2021), Table NA.1"

# code -> (CDE state, meaning). An 'A' or 'B' code carries a stage number (A1, B3 …); the table keys are the letters.
CODES = {
    "S0": ("wip", "Initial status: work in progress"),
    "S1": ("shared", "Suitable for coordination"),
    "S2": ("shared", "Suitable for information"),
    "S3": ("shared", "Suitable for review and comment"),
    "S4": ("shared", "Suitable for stage approval"),
    "S6": ("shared", "Suitable for PIM authorisation"),
    "S7": ("shared", "Suitable for AIM authorisation"),
    "A": ("published", "Authorised and accepted"),
    "B": ("published", "Partially authorised, with comments"),
    "CR": ("published", "As-constructed record"),
}
STATES = {"wip": "Work in progress", "shared": "Shared", "published": "Published", "archived": "Archived"}

_CODE_RE = re.compile(r"^(S[0-4]|S6|S7|CR|[AB][1-9][0-9]?)$")
# Revisions: P01 … (preliminary, before contract) and C01 … (contractual); an optional .1 … for WIP sub-versions
_REV_RE = re.compile(r"^[PC][0-9]{2}(\.[0-9]{1,2})?$")


class StatusError(ValueError):
    pass


def normalise_code(code: Optional[str]) -> Optional[str]:
    if code is None or str(code).strip() == "":
        return None
    c = str(code).strip().upper()
    if not _CODE_RE.match(c):
        raise StatusError(f"'{code}' is not a status code. Use S0–S4, S6, S7, A1…, B1… or CR ({SOURCE}).")
    return c


def normalise_revision(rev: Optional[str]) -> Optional[str]:
    if rev is None or str(rev).strip() == "":
        return None
    r = str(rev).strip().upper()
    if not _REV_RE.match(r):
        raise StatusError(f"'{rev}' is not a revision. Use P01, P02 … before contract or C01, C02 … after (P01.1 for a WIP sub-version).")
    return r


def _key(code: str) -> str:
    return code if code in CODES else code[0]


def state_of(code: Optional[str]) -> Optional[str]:
    return CODES[_key(code)][0] if code else None


def meaning_of(code: Optional[str]) -> Optional[str]:
    if not code:
        return None
    m = CODES[_key(code)][1]
    return f"{m} (stage {code[1:]})" if code[0] in "AB" and code not in CODES else m


def is_published(code: Optional[str]) -> bool:
    return state_of(code) == "published"


def describe(obj) -> dict:
    code = getattr(obj, "info_status", None)
    return {"info_status": code, "info_revision": getattr(obj, "info_revision", None), "cde_state": state_of(code),
            "info_status_meaning": meaning_of(code)}


def code_list() -> dict:
    return {"source": SOURCE, "states": STATES,
            "codes": [{"code": k if k not in ("A", "B") else f"{k}1…", "state": v[0], "meaning": v[1],
                       "admin_only": v[0] == "published"} for k, v in CODES.items()]}


def apply_status(db, *, project_id: int, kind: str, obj, code: Optional[str], revision: Optional[str], note: str,
                 username: str, role: Optional[str]):
    """Set the code / revision on a ModelFile or HandoverDocument and record the change. role None = sign-in off."""
    from app.models import InfoStatusHistory

    new_code = normalise_code(code)
    new_rev = normalise_revision(revision) if revision is not None else obj.info_revision
    old_code, old_rev = obj.info_status, obj.info_revision
    if (is_published(new_code) or is_published(old_code)) and new_code != old_code and role not in (None, "admin"):
        raise PermissionError("Only an admin can authorise (A, B, CR) or take back an authorised status.")
    if new_code == old_code and new_rev == old_rev:
        return None
    obj.info_status = new_code
    obj.info_revision = new_rev
    h = InfoStatusHistory(project_id=project_id, kind=kind, object_id=obj.id, from_code=old_code, to_code=new_code,
                          from_revision=old_rev, to_revision=new_rev, changed_by=username or "", note=(note or "")[:1000],
                          changed_at=datetime.utcnow())
    db.add(h)
    return h
