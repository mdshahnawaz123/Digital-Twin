"""IDS: buildingSMART Information Delivery Specification (IDS 1.0), checked against a project's model data.

An IDS file says, in a machine-readable way, what information the client requires: "every IfcDoor must have
Pset_DoorCommon.FireRating", "every IfcSpace must carry a Uniclass code". Masterplan Twin reads the file and checks
it against what it extracted from the latest models: entity (IFC class), Name and GlobalId, property sets and
quantities (an element's own value, else its type's, as IDS expects), classifications, materials (once the
materials of the model have been prepared) and containment in a storey or building.

What Masterplan Twin does not keep per element is never guessed: an entity facet that asks for a PredefinedType, an
attribute other than Name / GlobalId, a partOf other than containment in a storey or building, or a material
before the materials are prepared, is reported as "not checked" with the reason, and the specification is marked
"not checked", never "pass". This is Masterplan Twin's own reader of the IDS 1.0 schema, not the buildingSMART
reference tool (IfcTester); check a contractual submission with an IDS-certified tool as well.

Matching follows IDS 1.0: entity names match the exact class (no subclasses), case-insensitive; values are a simple
value or an xs:restriction (enumeration, pattern with XML Schema regex, numeric bounds, lengths); a requirement
facet's cardinality is required / optional / prohibited; a specification's applicability minOccurs / maxOccurs
make it required (at least one element), optional or prohibited (no element may match).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

IDS_NS = "http://standards.buildingsmart.org/IDS"
XS_NS = "http://www.w3.org/2001/XMLSchema"
MAX_FAILURES = 200  # failing elements listed per specification
MAX_BYTES = 5 * 1024 * 1024

Key = Tuple[int, str]  # (model_id, GlobalId)


class IdsError(ValueError):
    pass


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _child(el: ET.Element, name: str) -> Optional[ET.Element]:
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _children(el: ET.Element, name: str) -> List[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


# ---------------------------------------------------------------------------------------------------------- values
@dataclass
class Value:
    """An IDS value: one simple value, or an xs:restriction."""
    simple: Optional[str] = None
    enum: List[str] = field(default_factory=list)
    patterns: List[str] = field(default_factory=list)
    bounds: Dict[str, float] = field(default_factory=dict)  # minInclusive, maxExclusive …
    lengths: Dict[str, int] = field(default_factory=dict)   # length, minLength, maxLength

    def text(self) -> str:
        if self.simple is not None:
            return self.simple
        bits = []
        if self.enum:
            bits.append(" or ".join(self.enum))
        bits += [f"matching {p}" for p in self.patterns]
        sym = {"minInclusive": "≥", "maxInclusive": "≤", "minExclusive": ">", "maxExclusive": "<"}
        bits += [f"{sym[k]} {v:g}" for k, v in self.bounds.items()]
        bits += [f"{k} {v}" for k, v in self.lengths.items()]
        return ", ".join(bits) or "any value"

    @property
    def is_exact(self) -> bool:
        return self.simple is not None

    def matches(self, raw: Any, case_insensitive: bool = False) -> bool:
        if raw is None:
            return False
        s = _as_text(raw)
        if self.simple is not None:
            return _equal(self.simple, raw, case_insensitive)
        if self.enum and not any(_equal(e, raw, case_insensitive) for e in self.enum):
            return False
        for p in self.patterns:
            if not _pattern(p).match(s):
                return False
        if self.bounds:
            n = _as_number(raw)
            if n is None:
                return False
            b = self.bounds
            if ("minInclusive" in b and n < b["minInclusive"]) or ("maxInclusive" in b and n > b["maxInclusive"]):
                return False
            if ("minExclusive" in b and n <= b["minExclusive"]) or ("maxExclusive" in b and n >= b["maxExclusive"]):
                return False
        ln = len(s)
        lg = self.lengths
        if ("length" in lg and ln != lg["length"]) or ("minLength" in lg and ln < lg["minLength"]) or ("maxLength" in lg and ln > lg["maxLength"]):
            return False
        return True


_PATTERNS: Dict[str, re.Pattern] = {}


def _pattern(p: str) -> re.Pattern:
    if p not in _PATTERNS:
        try:
            from elementpath.regex import translate_pattern  # XML Schema regex -> Python (installed with xmlschema)
            _PATTERNS[p] = re.compile(translate_pattern(p, back_references=False, lazy_quantifiers=False, anchors=False))
        except Exception as e:  # noqa: BLE001
            raise IdsError(f"The pattern '{p}' is not a valid XML Schema regular expression") from e
    return _PATTERNS[p]


def _as_text(raw: Any) -> str:
    if isinstance(raw, bool):
        return "TRUE" if raw else "FALSE"
    if isinstance(raw, float) and raw.is_integer():
        return str(int(raw))
    return str(raw)


def _as_number(raw: Any) -> Optional[float]:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    try:
        return float(str(raw).strip())
    except ValueError:
        return None


def _equal(want: str, raw: Any, case_insensitive: bool) -> bool:
    s = _as_text(raw).strip()
    w = want.strip()
    if w.upper() in ("TRUE", "FALSE") and s.upper() in ("TRUE", "FALSE", ".T.", ".F."):
        return w.upper()[0] == s.upper().strip(".")[0]
    a, b = _as_number(w), _as_number(raw)
    if a is not None and b is not None:
        return abs(a - b) <= 1e-6 * max(1.0, abs(a))  # IDS: reals compare with a relative tolerance
    return s.upper() == w.upper() if case_insensitive else s == w


def _value(el: Optional[ET.Element]) -> Optional[Value]:
    if el is None:
        return None
    sv = _child(el, "simpleValue")
    if sv is not None:
        return Value(simple=(sv.text or "").strip())
    r = _child(el, "restriction")
    if r is None:
        return Value(simple=(el.text or "").strip()) if (el.text or "").strip() else None
    v = Value()
    for c in r:
        n, val = _local(c.tag), c.get("value", "")
        if n == "enumeration":
            v.enum.append(val)
        elif n == "pattern":
            _pattern(val)
            v.patterns.append(val)
        elif n in ("minInclusive", "maxInclusive", "minExclusive", "maxExclusive"):
            try:
                v.bounds[n] = float(val)
            except ValueError:
                raise IdsError(f"{n} '{val}' is not a number")
        elif n in ("length", "minLength", "maxLength"):
            try:
                v.lengths[n] = int(val)
            except ValueError:
                raise IdsError(f"{n} '{val}' is not a whole number")
    return v


# ---------------------------------------------------------------------------------------------------------- facets
@dataclass
class Facet:
    kind: str                      # entity | attribute | property | classification | material | partOf
    cardinality: str = "required"  # required | optional | prohibited (requirements only)
    name: Optional[Value] = None          # entity name / attribute name
    predefined: Optional[Value] = None    # entity predefinedType
    pset: Optional[Value] = None
    base: Optional[Value] = None          # property baseName
    value: Optional[Value] = None
    system: Optional[Value] = None        # classification system
    relation: Optional[str] = None        # partOf
    part_entity: Optional[Value] = None   # partOf entity name
    instructions: str = ""

    def describe(self) -> str:
        if self.kind == "entity":
            t = f"class {self.name.text() if self.name else '?'}"
            return t + (f", predefined type {self.predefined.text()}" if self.predefined else "")
        if self.kind == "attribute":
            return f"attribute {self.name.text() if self.name else '?'}" + (f" = {self.value.text()}" if self.value else "")
        if self.kind == "property":
            t = f"property {self.pset.text() if self.pset else '?'}.{self.base.text() if self.base else '?'}"
            return t + (f" = {self.value.text()}" if self.value else "")
        if self.kind == "classification":
            return "classification" + (f" {self.system.text()}" if self.system else "") + (f" {self.value.text()}" if self.value else "")
        if self.kind == "material":
            return "material" + (f" {self.value.text()}" if self.value else "")
        return f"part of {self.part_entity.text() if self.part_entity else '?'}" + (f" ({self.relation})" if self.relation else "")


def _facet(el: ET.Element, in_requirements: bool) -> Facet:
    k = _local(el.tag)
    card = (el.get("cardinality") or "required").lower() if in_requirements else "required"
    if card not in ("required", "optional", "prohibited"):
        raise IdsError(f"Unknown cardinality '{card}'")
    f = Facet(kind=k, cardinality=card, instructions=el.get("instructions", ""))
    if k == "entity":
        f.name, f.predefined = _value(_child(el, "name")), _value(_child(el, "predefinedType"))
        if f.name is None:
            raise IdsError("An entity facet needs a name")
    elif k == "attribute":
        f.name, f.value = _value(_child(el, "name")), _value(_child(el, "value"))
        if f.name is None:
            raise IdsError("An attribute facet needs a name")
    elif k == "property":
        f.pset, f.base, f.value = _value(_child(el, "propertySet")), _value(_child(el, "baseName")), _value(_child(el, "value"))
        if f.pset is None or f.base is None:
            raise IdsError("A property facet needs a propertySet and a baseName")
    elif k == "classification":
        f.value, f.system = _value(_child(el, "value")), _value(_child(el, "system"))
    elif k == "material":
        f.value = _value(_child(el, "value"))
    elif k == "partOf":
        f.relation = (el.get("relation") or "").upper() or None
        ent = _child(el, "entity")
        f.part_entity = _value(_child(ent, "name")) if ent is not None else None
    else:
        raise IdsError(f"Unknown facet '{k}'")
    return f


@dataclass
class Specification:
    name: str
    identifier: str
    description: str
    instructions: str
    ifc_versions: List[str]
    applicability: List[Facet]
    requirements: List[Facet]
    min_occurs: int = 0
    max_occurs: Optional[int] = None  # None = unbounded

    @property
    def usage(self) -> str:
        if self.max_occurs == 0:
            return "prohibited"
        return "required" if self.min_occurs >= 1 else "optional"


@dataclass
class IdsDoc:
    title: str
    author: str
    version: str
    description: str
    specifications: List[Specification]


def parse_ids(data: bytes) -> IdsDoc:
    """Parse an IDS 1.0 file. Raises IdsError with a readable reason."""
    if len(data) > MAX_BYTES:
        raise IdsError("The IDS file is larger than 5 MB")
    if b"<!DOCTYPE" in data[:4096] or b"<!ENTITY" in data[:65536]:
        raise IdsError("IDS files must not contain a DOCTYPE or entity declarations")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as e:
        raise IdsError(f"Not readable XML: {e}") from e
    if _local(root.tag) != "ids":
        raise IdsError("This is not an IDS file (the root element is not <ids>)")
    if root.tag.startswith("{") and root.tag[1:].split("}")[0] != IDS_NS:
        raise IdsError(f"Unknown IDS namespace; expected {IDS_NS}")
    info = _child(root, "info")
    def g(n: str) -> str:
        el = _child(info, n) if info is not None else None
        return (el.text or "").strip() if el is not None else ""
    specs_el = _child(root, "specifications")
    if specs_el is None or not _children(specs_el, "specification"):
        raise IdsError("The IDS file has no specifications")
    specs: List[Specification] = []
    for i, s in enumerate(_children(specs_el, "specification"), 1):
        app_el, req_el = _child(s, "applicability"), _child(s, "requirements")
        if app_el is None:
            raise IdsError(f"Specification {i} has no applicability")
        app = [_facet(f, False) for f in app_el]
        if not app:
            raise IdsError(f"Specification {i} has an empty applicability")
        req = [_facet(f, True) for f in (req_el if req_el is not None else [])]
        mn = app_el.get("minOccurs", "0")
        mx = app_el.get("maxOccurs", "unbounded")
        try:
            min_occurs = int(mn)
            max_occurs = None if mx == "unbounded" else int(mx)
        except ValueError:
            raise IdsError(f"Specification {i}: minOccurs / maxOccurs are not numbers")
        specs.append(Specification(name=s.get("name") or f"Specification {i}", identifier=s.get("identifier", ""),
                                   description=s.get("description", ""), instructions=s.get("instructions", ""),
                                   ifc_versions=(s.get("ifcVersion") or "").split(), applicability=app,
                                   requirements=req, min_occurs=min_occurs, max_occurs=max_occurs))
    return IdsDoc(title=g("title") or "IDS", author=g("author"), version=g("version"), description=g("description"),
                  specifications=specs)


# ---------------------------------------------------------------------------------------------------------- data
class ProjectData:
    """Lazy access to the latest models' extracted data, loading only what the IDS asks about."""

    def __init__(self, db, project_id: int):
        from app.models import ModelFile

        self.db = db
        self.models = (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True),
                                                  ModelFile.status == "ready").order_by(ModelFile.id).all())
        self.mids = [m.id for m in self.models]
        self._elements: Optional[Dict[Key, Tuple[str, Optional[str], Optional[str]]]] = None
        self._containers: Optional[Dict[Key, Set[str]]] = None
        self._props: Dict[Tuple[str, str], Dict[Key, Any]] = {}
        self._pset_names: Optional[List[Tuple[str, str]]] = None
        self._classif: Optional[Dict[Key, List[Tuple[str, str]]]] = None
        self._materials: Optional[Dict[Key, List[str]]] = None
        self.materials_missing: List[str] = []

    def elements(self) -> Dict[Key, Tuple[str, Optional[str], Optional[str]]]:
        """(model, GlobalId) -> (IFC class, Name, storey GlobalId)."""
        if self._elements is None:
            from app.models import Element

            self._elements = {}
            if self.mids:
                for mid, gid, t, name, sg in (self.db.query(Element.model_id, Element.global_id, Element.ifc_type, Element.name,
                                                            Element.storey_global_id).filter(Element.model_id.in_(self.mids))):
                    self._elements[(mid, gid)] = (t, name, sg)
        return self._elements

    def containers(self) -> Dict[Key, Set[str]]:
        """(model, GlobalId) -> IFC classes it is contained in (storey, and the building above it)."""
        if self._containers is None:
            from app.models import SpatialStructure

            spatial: Dict[Tuple[int, str], Tuple[str, Optional[str]]] = {}
            kind_cls = {"site": "IFCSITE", "building": "IFCBUILDING", "storey": "IFCBUILDINGSTOREY", "space": "IFCSPACE"}
            if self.mids:
                for mid, gid, kind, parent in (self.db.query(SpatialStructure.model_id, SpatialStructure.global_id,
                                                             SpatialStructure.kind, SpatialStructure.parent_global_id)
                                               .filter(SpatialStructure.model_id.in_(self.mids))):
                    spatial[(mid, gid)] = (kind_cls.get(kind, kind.upper()), parent)
            self._containers = {}
            for (mid, gid), (_t, _n, sg) in self.elements().items():
                out: Set[str] = set()
                cur, hops = sg, 0
                while cur and hops < 6:
                    node = spatial.get((mid, cur))
                    if not node:
                        break
                    out.add(node[0])
                    cur, hops = node[1], hops + 1
                if out:
                    self._containers[(mid, gid)] = out
        return self._containers

    def pset_names(self) -> List[Tuple[str, str]]:
        if self._pset_names is None:
            from app.models import PropertyRecord

            self._pset_names = [] if not self.mids else [
                (p, n) for p, n in self.db.query(PropertyRecord.pset, PropertyRecord.name)
                .filter(PropertyRecord.model_id.in_(self.mids)).distinct()]
        return self._pset_names

    def prop(self, pset: str, name: str) -> Dict[Key, Any]:
        k = (pset, name)
        if k not in self._props:
            from app.models import PropertyRecord

            vals: Dict[Key, Any] = {}
            if self.mids:
                for mid, gid, vt, vn in (self.db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.value_text,
                                                       PropertyRecord.value_num)
                                         .filter(PropertyRecord.model_id.in_(self.mids), PropertyRecord.pset == pset,
                                                 PropertyRecord.name == name)):
                    v = vn if vn is not None else vt
                    if v is not None and str(v).strip() != "":
                        vals[(mid, gid)] = v
            self._props[k] = vals
        return self._props[k]

    def classifications(self) -> Dict[Key, List[Tuple[str, str]]]:
        """(model, GlobalId) -> [(system, code)] from the 'Classification' set ('<system> code')."""
        if self._classif is None:
            from app.models import PropertyRecord

            self._classif = {}
            if self.mids:
                for mid, gid, name, vt in (self.db.query(PropertyRecord.model_id, PropertyRecord.global_id, PropertyRecord.name,
                                                         PropertyRecord.value_text)
                                           .filter(PropertyRecord.model_id.in_(self.mids), PropertyRecord.pset == "Classification")):
                    if name.endswith(" code") and vt:
                        self._classif.setdefault((mid, gid), []).append((name[:-5], vt))
        return self._classif

    def materials(self) -> Dict[Key, List[str]]:
        if self._materials is None:
            from app.materials import _load

            raw, self.materials_missing = _load(self.models)
            self._materials = {k: [p[0] for p in v.get("parts", []) if p and p[0]] for k, v in raw.items()}
        return self._materials


# ---------------------------------------------------------------------------------------------------------- checking
def _facet_unsupported(f: Facet, data: ProjectData) -> Optional[str]:
    if f.kind == "entity" and f.predefined is not None:
        return "Masterplan Twin does not keep the PredefinedType of elements"
    if f.kind == "attribute":
        if not f.name.is_exact or f.name.simple not in ("Name", "GlobalId"):
            return "Masterplan Twin keeps only the Name and GlobalId attributes"
    if f.kind == "partOf":
        ent = (f.part_entity.simple or "").upper() if f.part_entity and f.part_entity.is_exact else ""
        if f.relation not in (None, "IFCRELCONTAINEDINSPATIALSTRUCTURE") or ent not in ("IFCBUILDINGSTOREY", "IFCBUILDING", "IFCSITE"):
            return "Masterplan Twin checks only containment in a storey, building or site"
    if f.kind == "material":
        data.materials()
        if data.materials_missing:
            return "Materials not prepared yet for: " + ", ".join(data.materials_missing) + " (Materials panel → Prepare)"
    return None


def _matching_props(f: Facet, data: ProjectData) -> Dict[Key, List[Any]]:
    """Elements that have a property matching the facet's set / name (not value): key -> values found."""
    names = [(p, n) for p, n in data.pset_names() if f.pset.matches(p) and f.base.matches(n)] \
        if not (f.pset.is_exact and f.base.is_exact) else [(f.pset.simple, f.base.simple)]
    out: Dict[Key, List[Any]] = {}
    for p, n in names:
        for k, v in data.prop(p, n).items():
            out.setdefault(k, []).append(v)
    return out


def _holds(f: Facet, key: Key, data: ProjectData, cache: Dict[int, Any]) -> Tuple[bool, str, bool]:
    """Does element `key` satisfy facet f (ignoring cardinality)? -> (ok, what was found, information present)."""
    el = data.elements().get(key)
    if el is None:
        return False, "not in the models", False
    t, name, _sg = el
    if f.kind == "entity":
        return f.name.matches(t, case_insensitive=True), t, True
    if f.kind == "attribute":
        val = name if f.name.simple == "Name" else key[1]
        if val is None or str(val).strip() == "":
            return False, f"{f.name.simple} is empty", False
        return (f.value is None or f.value.matches(val)), f"{f.name.simple} = {val}", True
    if f.kind == "property":
        found = cache.setdefault(id(f), _matching_props(f, data)).get(key)
        if not found:
            return False, "property missing", False
        if f.value is None:
            return True, f"= {_as_text(found[0])}", True
        return any(f.value.matches(v) for v in found), "= " + ", ".join(_as_text(v) for v in found[:3]), True
    if f.kind == "classification":
        refs = data.classifications().get(key, [])
        ok = [r for r in refs if (f.system is None or f.system.matches(r[0])) and (f.value is None or f.value.matches(r[1]))]
        return bool(ok), (", ".join(f"{s} {c}" for s, c in refs[:3]) or "no classification"), bool(refs)
    if f.kind == "material":
        mats = data.materials().get(key, [])
        return (bool(mats) and (f.value is None or any(f.value.matches(m) for m in mats))), (", ".join(mats[:3]) or "no material"), bool(mats)
    if f.kind == "partOf":
        cont = data.containers().get(key, set())
        return (f.part_entity.simple or "").upper() in cont, (", ".join(sorted(cont)) or "not contained"), bool(cont)
    return False, "unknown facet", False


def _applicable(spec: Specification, data: ProjectData, cache: Dict[int, Any]) -> List[Key]:
    elements = data.elements()
    keys: Optional[Iterable[Key]] = None
    # narrow first with the cheapest facet: an exact entity name, else a property
    for f in spec.applicability:
        if f.kind == "entity":
            types = {t for t, _n, _s in elements.values() if f.name.matches(t, case_insensitive=True)}
            keys = [k for k, v in elements.items() if v[0] in types]
            break
    if keys is None:
        for f in spec.applicability:
            if f.kind == "property":
                keys = list(cache.setdefault(id(f), _matching_props(f, data)).keys())
                break
    if keys is None:
        keys = list(elements.keys())
    return [k for k in keys if all(_holds(f, k, data, cache)[0] for f in spec.applicability)]


def check(doc: IdsDoc, db, project_id: int) -> Dict[str, Any]:
    data = ProjectData(db, project_id)
    out_specs = []
    totals = {"pass": 0, "fail": 0, "not_checked": 0}
    for spec in doc.specifications:
        cache: Dict[int, Any] = {}
        unsupported = [(f, r) for f in spec.applicability + spec.requirements if (r := _facet_unsupported(f, data))]
        row: Dict[str, Any] = {
            "name": spec.name, "identifier": spec.identifier, "description": spec.description,
            "instructions": spec.instructions, "ifc_versions": spec.ifc_versions, "usage": spec.usage,
            "applicability": [f.describe() for f in spec.applicability],
            "requirements": [{"facet": f.describe(), "cardinality": f.cardinality, "instructions": f.instructions}
                             for f in spec.requirements],
        }
        if unsupported:
            row.update(status="not_checked", applicable=None, passed=None, failed=None, failures=[],
                       not_checked=[{"facet": f.describe(), "reason": r} for f, r in unsupported])
            totals["not_checked"] += 1
            out_specs.append(row)
            continue
        app = _applicable(spec, data, cache)
        failures = []
        for k in app:
            reasons = []
            for f in spec.requirements:
                ok, found, present = _holds(f, k, data, cache)
                if f.cardinality == "required" and not ok:
                    reasons.append(f"{f.describe()}: {found}")
                elif f.cardinality == "prohibited" and ok:
                    reasons.append(f"{f.describe()} is prohibited: {found}")
                elif f.cardinality == "optional" and present and not ok:
                    reasons.append(f"{f.describe()}: {found}")  # optional: may be absent, but if present must match
            if reasons:
                failures.append((k, reasons))
        spec_ok = not failures
        notes = []
        if spec.usage == "required" and not app:
            spec_ok = False
            notes.append("Required, but no element in the models matches the applicability")
        if spec.usage == "prohibited" and app:
            spec_ok = False
            notes.append(f"Prohibited, but {len(app)} element(s) match the applicability")
            failures = failures or [(k, ["matches a prohibited specification"]) for k in app]
        els = data.elements()
        row.update(status="pass" if spec_ok else "fail", applicable=len(app), passed=len(app) - len(failures),
                   failed=len(failures), notes=notes, not_checked=[],
                   failures=[{"model_id": k[0], "global_id": k[1], "ifc_type": els.get(k, ("", None, None))[0],
                              "name": els.get(k, ("", None, None))[1], "reasons": r} for k, r in failures[:MAX_FAILURES]],
                   failures_truncated=len(failures) > MAX_FAILURES)
        totals["pass" if spec_ok else "fail"] += 1
        out_specs.append(row)
    return {"title": doc.title, "author": doc.author, "version": doc.version, "description": doc.description,
            "models": [{"id": m.id, "filename": m.filename} for m in data.models],
            "totals": totals, "specifications": out_specs,
            "method": ("Checked by Masterplan Twin's own IDS 1.0 reader against the data extracted from the latest ready "
                       "models. Facets it cannot check are listed as not checked, never passed. Not the buildingSMART "
                       "reference tool: check a contractual submission with an IDS-certified tool as well.")}


REFERENCE_MAX_MB = 400  # an on-request check opens the IFC file in memory; larger files are left out and said so


def reference_engine() -> Optional[str]:
    """'IfcTester <version>' when the IfcOpenShell IDS checker is installed, else None."""
    try:
        import importlib.metadata as md

        import ifctester  # noqa: F401
        return f"IfcTester {md.version('ifctester')}"
    except Exception:  # noqa: BLE001
        return None


def check_reference(xml_text: str, db, project_id: int) -> Dict[str, Any]:
    """The same IDS checked with IfcTester (IfcOpenShell's IDS 1.0 checker) on the IFC files themselves, so every
    facet is checked, including the ones Masterplan Twin's own reader leaves as "not checked". The IDS must also be
    valid against the buildingSMART IDS schema."""
    engine = reference_engine()
    if engine is None:
        raise IdsError("IfcTester is not installed on this server (pip install -r requirements.txt)")
    import ifcopenshell
    from ifctester import ids as T

    from app.model_files import local_model_path

    try:
        doc = T.from_string(xml_text, validate=True)
    except Exception as e:  # noqa: BLE001 - schema errors come in several types
        raise IdsError(f"The IDS file is not valid against the buildingSMART IDS 1.0 schema: {str(e)[:400]}") from e
    data = ProjectData(db, project_id)
    per: Dict[int, Dict[str, Any]] = {i: {"applicable": 0, "failures": {}} for i in range(len(doc.specifications))}
    checked, skipped = [], []
    for m in data.models:
        path = local_model_path(db, m, "ifc")
        if path is None or not path.is_file():
            skipped.append(f"{m.filename}: IFC file not found")
            continue
        if path.stat().st_size > REFERENCE_MAX_MB * 1024 * 1024:
            skipped.append(f"{m.filename}: larger than {REFERENCE_MAX_MB} MB, not opened for an on-request check")
            continue
        try:
            f = ifcopenshell.open(str(path))
        except Exception as e:  # noqa: BLE001
            skipped.append(f"{m.filename}: could not be read ({type(e).__name__})")
            continue
        checked.append(m)
        for i, spec in enumerate(doc.specifications):
            spec.reset_status()
            spec.validate(f)
            row = per[i]
            row["applicable"] += len(spec.applicable_entities)
            if spec.maxOccurs == 0:
                for el in spec.applicable_entities:
                    row["failures"].setdefault((m.id, getattr(el, "GlobalId", "") or f"#{el.id()}"),
                                               (el.is_a(), getattr(el, "Name", None), []))[2].append("matches a prohibited specification")
                continue
            for facet in spec.requirements:
                for fl in facet.failures:  # FacetFailure is a TypedDict: {"element", "reason"}
                    el = fl["element"] if isinstance(fl, dict) else fl.element
                    reason = fl.get("reason") if isinstance(fl, dict) else fl.reason
                    key = (m.id, getattr(el, "GlobalId", "") or f"#{el.id()}")
                    row["failures"].setdefault(key, (el.is_a(), getattr(el, "Name", None), []))[2].append(f"{facet.to_string('requirement')}: {reason}")
    out_specs, totals = [], {"pass": 0, "fail": 0, "not_checked": 0}
    for i, spec in enumerate(doc.specifications):
        row = per[i]
        usage = "prohibited" if spec.maxOccurs == 0 else ("required" if spec.minOccurs else "optional")
        notes, fails = [], row["failures"]
        ok = not fails
        if not checked:
            status = "not_checked"
        else:
            if usage == "required" and row["applicable"] == 0:
                ok = False
                notes.append("Required, but no element in the models matches the applicability")
            status = "pass" if ok else "fail"
        totals[status] += 1
        items = list(fails.items())
        out_specs.append({
            "name": spec.name, "identifier": getattr(spec, "identifier", "") or "", "description": spec.description or "",
            "instructions": getattr(spec, "instructions", "") or "", "ifc_versions": list(spec.ifcVersion or []), "usage": usage,
            "applicability": [f.to_string("applicability") for f in spec.applicability],
            "requirements": [{"facet": f.to_string("requirement"), "cardinality": getattr(f, "cardinality", "required") or "required",
                              "instructions": getattr(f, "instructions", "") or ""} for f in spec.requirements],
            "status": status, "applicable": row["applicable"] if checked else None,
            "passed": (row["applicable"] - len(fails)) if checked else None, "failed": len(fails) if checked else None,
            "notes": notes, "not_checked": [] if checked else [{"facet": "all", "reason": "no IFC file could be opened"}],
            "failures": [{"model_id": k[0], "global_id": k[1], "ifc_type": v[0], "name": v[1], "reasons": v[2]} for k, v in items[:MAX_FAILURES]],
            "failures_truncated": len(items) > MAX_FAILURES})
    return {"title": (doc.info or {}).get("title") or "IDS", "author": (doc.info or {}).get("author", ""),
            "version": (doc.info or {}).get("version", ""), "description": (doc.info or {}).get("description", ""),
            "models": [{"id": m.id, "filename": m.filename} for m in checked], "skipped": skipped, "engine": engine,
            "totals": totals, "specifications": out_specs,
            "method": (f"Checked with {engine} (IfcOpenShell's IDS 1.0 checker) on the IFC files of the latest ready models; "
                       "the IDS file was validated against the buildingSMART IDS schema first.")}


def report_xlsx(rep: Dict[str, Any]) -> bytes:
    import io

    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = "Specifications"
    ws.append(["IDS", rep["title"]])
    ws.append(["Models", ", ".join(m["filename"] for m in rep["models"]) or "none ready"])
    ws.append(["Method", rep["method"]])
    ws.append([])
    head = ["Specification", "Status", "Usage", "Applies to", "Requires", "Applicable", "Passed", "Failed", "Not checked because"]
    ws.append(head)
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    fills = {"pass": "C6EFCE", "fail": "FFC7CE", "not_checked": "FFEB9C"}
    for s in rep["specifications"]:
        ws.append([s["name"], s["status"].replace("_", " "), s["usage"], "; ".join(s["applicability"]),
                   "; ".join(f'{r["facet"]} ({r["cardinality"]})' for r in s["requirements"]),
                   s["applicable"], s["passed"], s["failed"], "; ".join(n["reason"] for n in s.get("not_checked", []))])
        ws.cell(ws.max_row, 2).fill = PatternFill("solid", fgColor=fills[s["status"]])
    fx = wb.create_sheet("Failures")
    fx.append(["Specification", "Model id", "GlobalId", "IFC class", "Name", "Reasons"])
    for c in fx[1]:
        c.font = Font(bold=True)
    for s in rep["specifications"]:
        for f in s.get("failures", []):
            fx.append([s["name"], f["model_id"], f["global_id"], f["ifc_type"], f["name"], " | ".join(f["reasons"])])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
