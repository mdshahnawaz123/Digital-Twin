"""Clash results from Navisworks (or a tool that reads them) into Masterplan Twin's issue tracker.

Accepted:
- the Navisworks clash report in XML (Clash Detective → Report → Report format "XML"): <exchange> / <batchtest> /
  <clashtests> / <clashtest name=…> / <clashresults> / <clashresult name guid status distance> with <clashpoint>,
  <gridlocation> and two <clashobjects>, each with <objectattribute> / <smarttag> name–value pairs;
- JSON: a list of clashes (or {"test": …, "clashes" | "results": [...]}) with name, guid, status, distance, point,
  and items / objects carrying a GlobalId (ifc_guid, global_id, guid, IfcGUID) or a Revit element id.

Each clash becomes (or updates) one issue of topic type "Clash", keyed by the clash's GUID so a re-import updates
the same issue instead of adding a copy. The clashing elements are linked to the issue when Masterplan Twin finds
them in the latest models: by IFC GlobalId, else by a Revit element id held in the model's properties. Elements it
cannot find are named in the description, never guessed. The clash point is written in Navisworks' own coordinates
in the description; no camera viewpoint is made up from it (the coordinate systems are not the same).

Status: Navisworks "Resolved" closes the issue, "Active" / "Reviewed" / "Approved" put it in progress, "New" opens
it. An issue that someone has already closed in Masterplan Twin is not reopened by a re-import unless the clash
reappears as New or Active.
"""
from __future__ import annotations

import json
import re
import uuid
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

MAX_BYTES = 30 * 1024 * 1024
MAX_CLASHES = 5000
GUID_RE = re.compile(r"^[0-9A-Za-z_$\-]{16,64}$")  # IFC GlobalIds are 22 characters; tolerate other id schemes
IFC_GUID_NAMES = ("ifcguid", "ifc guid", "ifc_guid", "globalid", "global id", "global_id", "ifc globalid")
OTHER_GUID_NAMES = ("guid", "item guid")  # Navisworks / authoring ids: used only when no IFC GlobalId is given
ELEMENT_ID_NAMES = ("element id", "elementid", "element_id", "revit element id", "id")
STATUS_MAP = {"new": "open", "active": "in_progress", "reviewed": "in_progress", "approved": "in_progress", "resolved": "closed"}


class ClashImportError(ValueError):
    pass


@dataclass
class ClashObject:
    guid: Optional[str] = None
    element_id: Optional[str] = None
    name: str = ""
    layer: str = ""
    path: str = ""


@dataclass
class Clash:
    test: str
    name: str
    guid: Optional[str]
    status: str
    distance: Optional[float]
    point: Optional[Tuple[float, float, float]]
    grid: str = ""
    description: str = ""
    objects: List[ClashObject] = field(default_factory=list)


def _f(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _obj_from_pairs(pairs: List[Tuple[str, str]], layer: str = "", path: str = "") -> ClashObject:
    o = ClashObject(layer=layer, path=path)
    other = None
    for n, v in pairs:
        key, val = (n or "").strip().lower(), (v or "").strip()
        if not val:
            continue
        if key in IFC_GUID_NAMES and GUID_RE.match(val) and not o.guid:
            o.guid = val
        elif key in OTHER_GUID_NAMES and GUID_RE.match(val) and other is None:
            other = val
        elif key in ELEMENT_ID_NAMES and re.fullmatch(r"\d{1,12}", val) and not o.element_id:
            o.element_id = val
        elif key in ("item name", "name") and not o.name:
            o.name = val
    if o.guid is None and other is not None:
        o.guid = other
    return o


def parse_xml(data: bytes) -> List[Clash]:
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data[:65536]:
        raise ClashImportError("Clash reports must not contain a DOCTYPE or entity declarations")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise ClashImportError(f"Not readable XML: {e}") from e
    tests = root.findall(".//clashtest")
    if not tests:
        raise ClashImportError("No <clashtest> found: export the report from Clash Detective in XML format")
    out: List[Clash] = []
    for t in tests:
        tname = t.get("name") or "Clash test"
        for r in t.findall(".//clashresult"):
            pt = r.find("./clashpoint/pos3f")
            point = tuple(_f(pt.get(a)) or 0.0 for a in ("x", "y", "z")) if pt is not None else None
            objs = []
            for co in r.findall("./clashobjects/clashobject"):
                pairs = [(a.findtext("name"), a.findtext("value")) for a in co.findall("./objectattribute")]
                pairs += [(s.findtext("name"), s.findtext("value")) for s in co.findall("./smarttags/smarttag")]
                path = " / ".join((n.text or "").strip() for n in co.findall("./pathlink/node") if (n.text or "").strip())
                objs.append(_obj_from_pairs(pairs, co.findtext("layer") or "", path))
            out.append(Clash(test=tname, name=r.get("name") or "Clash", guid=r.get("guid"),
                             status=(r.findtext("resultstatus") or r.get("status") or "new").strip(),
                             distance=_f(r.get("distance")), point=point, grid=(r.findtext("gridlocation") or "").strip(),
                             description=(r.findtext("description") or "").strip(), objects=objs))
    return out


def parse_json(data: bytes) -> List[Clash]:
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ClashImportError(f"Not readable JSON: {e}") from e
    test = "Clash test"
    if isinstance(doc, dict):
        test = str(doc.get("test") or doc.get("test_name") or doc.get("name") or test)
        doc = doc.get("clashes") or doc.get("results") or doc.get("clash_results") or []
    if not isinstance(doc, list):
        raise ClashImportError("Expected a list of clashes")
    out: List[Clash] = []
    for c in doc:
        if not isinstance(c, dict):
            continue
        p = c.get("point") or c.get("clash_point") or c.get("center")
        point = None
        if isinstance(p, dict):
            point = tuple(_f(p.get(a)) or 0.0 for a in ("x", "y", "z"))
        elif isinstance(p, (list, tuple)) and len(p) >= 3:
            point = tuple(_f(v) or 0.0 for v in p[:3])
        objs = []
        for o in (c.get("items") or c.get("objects") or c.get("elements") or []):
            if isinstance(o, dict):
                objs.append(_obj_from_pairs([(k, str(v)) for k, v in o.items() if v is not None and not isinstance(v, (dict, list))],
                                            str(o.get("layer") or ""), str(o.get("path") or "")))
        out.append(Clash(test=str(c.get("test") or test), name=str(c.get("name") or c.get("display_name") or "Clash"),
                         guid=c.get("guid") or c.get("id"), status=str(c.get("status") or "new"),
                         distance=_f(c.get("distance")), point=point, grid=str(c.get("grid") or c.get("grid_location") or ""),
                         description=str(c.get("description") or ""), objects=objs))
    return out


def parse(data: bytes, filename: str) -> List[Clash]:
    if len(data) > MAX_BYTES:
        raise ClashImportError("The clash report is larger than 30 MB")
    name = filename.lower()
    head = data.lstrip()[:1]
    clashes = parse_json(data) if name.endswith(".json") or head in (b"[", b"{") else parse_xml(data)
    if not clashes:
        raise ClashImportError("The report has no clash results")
    if len(clashes) > MAX_CLASHES:
        raise ClashImportError(f"The report has {len(clashes)} clashes; import at most {MAX_CLASHES} at a time (filter the test)")
    return clashes


def _issue_guid(project_id: int, c: Clash) -> str:
    """A stable issue GUID: the clash's own GUID, else one derived from project, test and clash name."""
    raw = (c.guid or "").strip()
    try:
        return str(uuid.UUID(raw))
    except (ValueError, AttributeError):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"masterplan-twin:{project_id}:clash:{c.test}:{c.name}:{raw}"))


def import_clashes(db, project_id: int, clashes: List[Clash], author: str) -> Dict[str, Any]:
    from app.models import Element, Issue, IssueComment, ModelFile, PropertyRecord

    mids = [m.id for m in db.query(ModelFile.id).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))]
    guids = {o.guid for c in clashes for o in c.objects if o.guid}
    eids = {o.element_id for c in clashes for o in c.objects if o.element_id and not o.guid}
    by_guid: Dict[str, Tuple[int, str, str, Optional[str]]] = {}
    if guids and mids:
        gl = list(guids)
        for i in range(0, len(gl), 500):
            for mid, gid, t, n in (db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name)
                                   .filter(Element.model_id.in_(mids), Element.global_id.in_(gl[i:i + 500]))):
                by_guid[gid] = (mid, gid, t, n)
    by_eid: Dict[str, Tuple[int, str]] = {}
    if eids and mids:
        el = list(eids)
        names = ("ElementId", "Element ID", "Id", "ID", "Revit Element ID", "RevitElementId")
        for i in range(0, len(el), 500):
            for mid, gid, vt, vn in (db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.value_text,
                                              PropertyRecord.value_num)
                                     .filter(PropertyRecord.model_id.in_(mids), PropertyRecord.name.in_(names))):
                v = str(int(vn)) if vn is not None and float(vn).is_integer() else (vt or "").strip()
                if v in eids and v not in by_eid:
                    by_eid[v] = (mid, gid)
    created = updated = unchanged = 0
    linked_total = unmatched_total = 0
    now = datetime.utcnow()
    for c in clashes:
        guid = _issue_guid(project_id, c)
        links, missing = [], []
        for o in c.objects:
            hit = by_guid.get(o.guid) if o.guid else None
            if hit is None and o.element_id and o.element_id in by_eid:
                mid, gid = by_eid[o.element_id]
                hit = (mid, gid, None, o.name or None)
            if hit:
                links.append({"model_id": hit[0], "global_id": hit[1], "ifc_type": hit[2], "name": hit[3] or o.name or None})
            else:
                missing.append(o.name or o.path or o.guid or (f"element id {o.element_id}" if o.element_id else "unidentified object"))
        linked_total += len(links)
        unmatched_total += len(missing)
        st = STATUS_MAP.get(c.status.strip().lower(), "open")
        lines = [f"Navisworks clash test: {c.test}", f"Clash: {c.name}" + (f" ({c.description})" if c.description else "")]
        if c.distance is not None:
            lines.append(f"Distance: {c.distance:.3f} (Navisworks units; negative = overlap)")
        if c.point:
            lines.append("Clash point (Navisworks coordinates): " + ", ".join(f"{v:.3f}" for v in c.point))
        if c.grid:
            lines.append(f"Grid / level: {c.grid}")
        lines.append(f"Navisworks status: {c.status}")
        if missing:
            lines.append("Not found in the latest models: " + "; ".join(missing))
        desc = "\n".join(lines)
        title = f"{c.test}: {c.name}"[:255]
        prio = "high" if (c.distance is not None and c.distance < -0.05) else "normal"
        issue = db.query(Issue).filter(Issue.guid == guid).first()
        if issue is not None and issue.project_id != project_id:
            guid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"masterplan-twin:{project_id}:{guid}"))
            issue = db.query(Issue).filter(Issue.guid == guid).first()
        if issue is None:
            db.add(Issue(guid=guid, project_id=project_id, title=title, description=desc, status=st, priority=prio,
                         topic_type="Clash", stage=None, creation_author=author, creation_date=now,
                         linked_elements=json.dumps(links) if links else None))
            created += 1
            continue
        new_status = issue.status
        if st == "closed" or issue.status != "closed" or c.status.strip().lower() in ("new", "active"):
            new_status = st
        changed = (issue.description != desc or issue.status != new_status
                   or (issue.linked_elements or None) != (json.dumps(links) if links else None))
        if not changed:
            unchanged += 1
            continue
        if issue.status != new_status:
            db.add(IssueComment(guid=str(uuid.uuid4()), issue_id=issue.id, author=author, date=now,
                                comment=f"Clash re-imported: Navisworks status {c.status}; issue {issue.status} → {new_status}."))
        issue.description, issue.status = desc, new_status
        issue.linked_elements = json.dumps(links) if links else None
        issue.modified_author, issue.modified_date = author, now
        updated += 1
    db.commit()
    return {"clashes": len(clashes), "created": created, "updated": updated, "unchanged": unchanged,
            "elements_linked": linked_total, "objects_not_found": unmatched_total,
            "tests": sorted({c.test for c in clashes})}
