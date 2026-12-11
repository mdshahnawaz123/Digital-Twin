"""Handover pack: COBie workbook and QR label sheets, built from the project's model data and handover documents.

COBie: the UK/US handover spreadsheet (COBie 2.4 sheet and column names) with the sheets this platform can fill from
IFC data: Instruction, Contact, Facility, Floor, Space, Type, Component, System, Document, Attribute. Values COBie
requires that the models do not hold are written as "n/a" so the owner's checker can find and complete them.
Prices and other fields hidden from the caller's role never appear (same rules as the property panel).
"""
import io
import re
from collections import defaultdict
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.auth import is_field_allowed_for_role
from app.info_status import is_published
from app.models import (ConceptDecision, Element, HandoverDocument, HandoverLink, ModelFile, Project, PropertyRecord,
                        SpatialStructure, Unit)

EXT_SYSTEM = "Masterplan Twin"
NA = "n/a"
_MONEY = re.compile(r"price|cost|value_aed|sale", re.I)
EXCEL_MAX_ROWS = 1_000_000  # Excel holds 1,048,576 rows per sheet; stop a little before and say so

DOC_TYPES = {
    "warranty": "Warranty",
    "om_manual": "O&M manual",
    "datasheet": "Product datasheet",
    "certificate": "Certificate",
    "drawing": "As-built drawing",
    "test_report": "Test / commissioning report",
    "other": "Other",
}

# Managed assets (COBie components): equipment, fixtures, doors, windows, furniture. Structure, finishes, pipes, ducts and
# cables are not components.
_ASSET_TYPES = {
    "IfcDoor", "IfcWindow", "IfcFurnishingElement", "IfcFurniture", "IfcSystemFurnitureElement", "IfcTransportElement",
    "IfcSanitaryTerminal", "IfcLightFixture", "IfcLamp", "IfcAirTerminal", "IfcAirTerminalBox", "IfcPump", "IfcFan",
    "IfcBoiler", "IfcChiller", "IfcCoil", "IfcCompressor", "IfcCondenser", "IfcCooledBeam", "IfcCoolingTower",
    "IfcHeatExchanger", "IfcHumidifier", "IfcSpaceHeater", "IfcUnitaryEquipment", "IfcTank", "IfcValve", "IfcDamper",
    "IfcElectricAppliance", "IfcElectricDistributionBoard", "IfcElectricGenerator", "IfcElectricMotor", "IfcTransformer",
    "IfcSwitchingDevice", "IfcOutlet", "IfcProtectiveDevice", "IfcFireSuppressionTerminal", "IfcAlarm", "IfcSensor",
    "IfcActuator", "IfcController", "IfcCommunicationsAppliance", "IfcAudioVisualAppliance", "IfcMedicalDevice",
    "IfcStackTerminal", "IfcWasteTerminal", "IfcEvaporativeCooler", "IfcEvaporator", "IfcBurner", "IfcEngine",
    "IfcFilter", "IfcFlowMeter", "IfcInterceptor", "IfcSolarDevice", "IfcUnitaryControlElement",
}
_ASSET_PREFIXES = ("IfcFlowTerminal", "IfcFlowController", "IfcFlowMovingDevice", "IfcFlowStorageDevice",
                   "IfcFlowTreatmentDevice", "IfcEnergyConversionDevice", "IfcDistributionControlElement")
_NEVER = {"IfcOpeningElement", "IfcSpace", "IfcSite", "IfcBuilding", "IfcBuildingStorey", "IfcProject", "IfcAnnotation",
          "IfcGrid", "IfcVirtualElement"}


def is_asset(ifc_type: str) -> bool:
    if ifc_type in _ASSET_TYPES:
        return True
    return ifc_type.startswith(_ASSET_PREFIXES) and "Segment" not in ifc_type and "Fitting" not in ifc_type


def latest_models(db: Session, project_id: int) -> List[ModelFile]:
    return (db.query(ModelFile).filter(ModelFile.project_id == project_id, ModelFile.is_latest.is_(True))
            .order_by(ModelFile.id).all())


def type_name(name: Optional[str], ifc_type: str) -> str:
    """Revit-style names are 'Family:Type:ElementId'; the type is everything before the last part."""
    n = (name or "").strip()
    if n.count(":") >= 2:
        return n.rsplit(":", 1)[0]
    return n or ifc_type


def _iso(d: Optional[datetime]) -> str:
    return (d or datetime.utcnow()).strftime("%Y-%m-%dT%H:%M:%S")


def _chunks(seq: List[str], n: int = 500) -> Iterable[List[str]]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _props(db: Session, model_id: int, guids: List[str], role: Optional[str]) -> Dict[str, List[Tuple[str, str, str, str]]]:
    """{guid: [(pset, name, value, unit)]} for the given elements, without fields hidden from the role."""
    out: Dict[str, List[Tuple[str, str, str, str]]] = defaultdict(list)
    for part in _chunks(guids):
        q = (db.query(PropertyRecord.global_id, PropertyRecord.pset, PropertyRecord.name, PropertyRecord.value_text,
                      PropertyRecord.value_num, PropertyRecord.unit)
             .filter(PropertyRecord.model_id == model_id, PropertyRecord.global_id.in_(part)))
        for gid, pset, name, vt, vn, unit in q:
            if not is_field_allowed_for_role(role, pset, name):
                continue
            if role == "viewer" and _MONEY.search(f"{pset}.{name}"):  # no price or cost for viewers, whatever the pset
                continue
            val = vt if vt not in (None, "") else ("" if vn is None else (int(vn) if float(vn).is_integer() else vn))
            out[gid].append((pset, name, str(val), unit or ""))
    return out


def _first(props: List[Tuple[str, str, str, str]], *names: str) -> str:
    for want in names:
        for pset, name, val, _u in props:
            if f"{pset}.{name}" == want or name == want:
                if val not in ("", None):
                    return val
    return ""


def _approvers(db: Session, project_id: int) -> Dict[int, str]:
    """Document id -> who set its current authorisation code (latest change in the ISO 19650 history)."""
    from app.models import InfoStatusHistory

    out: Dict[int, str] = {}
    for h in (db.query(InfoStatusHistory).filter(InfoStatusHistory.project_id == project_id,
                                                 InfoStatusHistory.kind == "document").order_by(InfoStatusHistory.id)):
        if is_published(h.to_code):
            out[h.object_id] = h.changed_by or NA
    return out


def build_cobie(db: Session, project_id: int, role: Optional[str], created_by: str, include: str = "assets",
                published_only: bool = False) -> Tuple[bytes, dict]:
    """The COBie workbook (bytes) and a small summary. include = 'assets' (managed assets only) | 'all' (every element).
    published_only: the Document sheet lists only documents with an ISO 19650 authorisation code (A, B, CR)."""
    from openpyxl import Workbook

    project = db.get(Project, project_id)
    models = latest_models(db, project_id)
    now = _iso(None)
    wb = Workbook(write_only=True)
    notes: List[str] = []
    counts: Dict[str, int] = {}

    def sheet(title: str, header: List[str], rows: Iterable[list]):
        ws = wb.create_sheet(title)
        ws.append(header)
        n = 0
        for r in rows:
            if n >= EXCEL_MAX_ROWS:
                notes.append(f"{title}: stopped at {EXCEL_MAX_ROWS:,} rows (Excel limit); export per model for the rest.")
                break
            ws.append(r)
            n += 1
        counts[title] = n

    # spatial structure
    storeys: Dict[Tuple[int, str], SpatialStructure] = {}
    spaces: List[SpatialStructure] = []
    site_name = ""
    for m in models:
        for s in db.query(SpatialStructure).filter(SpatialStructure.model_id == m.id):
            if s.kind == "storey":
                storeys[(m.id, s.global_id)] = s
            elif s.kind == "space":
                spaces.append(s)
            elif s.kind == "site" and not site_name:
                site_name = s.name or ""

    # elements
    comps: List[Tuple[ModelFile, Element]] = []
    for m in models:
        q = db.query(Element).filter(Element.model_id == m.id)
        for e in q.yield_per(5000):
            if e.ifc_type in _NEVER:
                continue
            if include == "all" or is_asset(e.ifc_type):
                comps.append((m, e))

    by_model: Dict[int, List[str]] = defaultdict(list)
    for m, e in comps:
        by_model[m.id].append(e.global_id)
    props: Dict[Tuple[int, str], List[Tuple[str, str, str, str]]] = {}
    for mid, guids in by_model.items():
        for gid, p in _props(db, mid, guids, role).items():
            props[(mid, gid)] = p
    space_props: Dict[Tuple[int, str], List[Tuple[str, str, str, str]]] = {}
    sp_by_model: Dict[int, List[str]] = defaultdict(list)
    for s in spaces:
        sp_by_model[s.model_id].append(s.global_id)
    for mid, guids in sp_by_model.items():
        for gid, p in _props(db, mid, guids, role).items():
            space_props[(mid, gid)] = p

    # unique component names (COBie keys rows by Name)
    comp_names: Dict[Tuple[int, str], str] = {}
    seen: Dict[str, int] = defaultdict(int)
    for m, e in comps:
        base = (e.name or e.ifc_type).strip()
        seen[base] += 1
    used: Dict[str, int] = defaultdict(int)
    for m, e in comps:
        base = (e.name or e.ifc_type).strip()
        if seen[base] > 1:
            used[base] += 1
            comp_names[(m.id, e.global_id)] = f"{base} [{e.global_id[-6:]}]"
        else:
            comp_names[(m.id, e.global_id)] = base

    types: Dict[Tuple[str, str], Dict[str, str]] = {}
    for m, e in comps:
        key = (type_name(e.name, e.ifc_type), e.ifc_type)
        if key not in types:
            p = props.get((m.id, e.global_id), [])
            types[key] = {
                "manufacturer": _first(p, "Pset_ManufacturerTypeInformation.Manufacturer", "Manufacturer"),
                "model": _first(p, "Pset_ManufacturerTypeInformation.ModelReference", "Model", "ModelReference"),
                "warranty_years": _first(p, "Pset_Warranty.WarrantyPeriod", "WarrantyPeriod"),
            }

    instruction = [
        ["COBie handover workbook", ""],
        ["Project", project.name if project else ""],
        ["Created", now],
        ["Created by", created_by],
        ["Produced by", EXT_SYSTEM],
        ["Components", "Managed assets only (equipment, fixtures, doors, windows, furniture)" if include == "assets" else "Every model element"],
        ["n/a", "Required by COBie but not in the models: complete before issue (e.g. contacts, warranty guarantors)."],
        ["Units", "Unit keys from the unit register appear on the Document sheet with SheetName 'Space'."],
    ]

    sheet("Contact", ["Email", "CreatedBy", "CreatedOn", "Category", "Company", "Phone", "ExtSystem", "ExtObject",
                      "ExtIdentifier", "Department", "OrganizationCode", "GivenName", "FamilyName", "Street",
                      "PostalBox", "Town", "StateRegion", "PostalCode", "Country"],
          [[created_by or NA, created_by or NA, now, NA, NA, NA, EXT_SYSTEM, "", "", "", "", "", "", "", "", "", "", "", ""]])
    sheet("Facility", ["Name", "CreatedBy", "CreatedOn", "Category", "ProjectName", "SiteName", "LinearUnits",
                       "AreaUnits", "VolumeUnits", "CurrencyUnit", "AreaMeasurement", "ExternalSystem",
                       "ExternalProjectObject", "ExternalProjectIdentifier", "ExternalSiteObject",
                       "ExternalSiteIdentifier", "ExternalFacilityObject", "ExternalFacilityIdentifier", "Description",
                       "ProjectDescription", "SiteDescription", "Phase"],
          [[project.name if project else NA, created_by, now, NA, project.name if project else NA, site_name or NA,
            "meters", "square meters", "cubic meters", NA, "IFC quantities", EXT_SYSTEM, "IfcProject", str(project_id),
            "IfcSite", "", "IfcBuilding", "", (project.description or "") if project else "", "", "", "As Built"]])
    sheet("Floor", ["Name", "CreatedBy", "CreatedOn", "Category", "ExtSystem", "ExtObject", "ExtIdentifier",
                    "Description", "Elevation", "Height"],
          ([s.name or NA, created_by, now, "Floor", EXT_SYSTEM, "IfcBuildingStorey", s.global_id, s.long_name or "",
            "" if s.elevation is None else round(s.elevation, 3), ""] for s in storeys.values()))

    def space_row(s: SpatialStructure):
        p = space_props.get((s.model_id, s.global_id), [])
        floor = storeys.get((s.model_id, s.parent_global_id or ""))
        return [s.name or NA, created_by, now, _first(p, "Pset_SpaceCommon.Category", "Category") or NA,
                floor.name if floor and floor.name else NA, s.long_name or "", EXT_SYSTEM, "IfcSpace", s.global_id,
                _first(p, "Pset_SpaceCommon.Reference", "Reference"), "",
                _first(p, "Qto_SpaceBaseQuantities.GrossFloorArea", "Pset_SpaceCommon.GrossFloorArea"),
                _first(p, "Qto_SpaceBaseQuantities.NetFloorArea", "Pset_SpaceCommon.NetFloorArea")]
    sheet("Space", ["Name", "CreatedBy", "CreatedOn", "Category", "FloorName", "Description", "ExtSystem", "ExtObject",
                    "ExtIdentifier", "RoomTag", "UsableHeight", "GrossArea", "NetArea"], (space_row(s) for s in spaces))
    sheet("Type", ["Name", "CreatedBy", "CreatedOn", "Category", "Description", "AssetType", "Manufacturer",
                   "ModelNumber", "WarrantyGuarantorParts", "WarrantyDurationParts", "WarrantyGuarantorLabor",
                   "WarrantyDurationLabor", "WarrantyDurationUnit", "ExtSystem", "ExtObject", "ExtIdentifier",
                   "ReplacementCost", "ExpectedLife", "DurationUnit"],
          ([tn, created_by, now, ifc, "", "Fixed", t["manufacturer"] or NA, t["model"] or NA, NA,
            t["warranty_years"] or NA, NA, t["warranty_years"] or NA, "year", EXT_SYSTEM, ifc + "Type", "", "", "", "year"]
           for (tn, ifc), t in sorted(types.items())))

    def comp_row(m: ModelFile, e: Element):
        p = props.get((m.id, e.global_id), [])
        return [comp_names[(m.id, e.global_id)], created_by, now, type_name(e.name, e.ifc_type), e.storey or NA, "",
                EXT_SYSTEM, e.ifc_type, e.global_id,
                _first(p, "Pset_ManufacturerOccurrence.SerialNumber", "SerialNumber"),
                _first(p, "Pset_Condition.AssessmentDate", "InstallationDate"), "",
                _first(p, "Pset_ManufacturerOccurrence.AssetTag", "Tag", "Mark"),
                _first(p, "Pset_ManufacturerOccurrence.BarCode", "BarCode"), m.name]
    sheet("Component", ["Name", "CreatedBy", "CreatedOn", "TypeName", "Space", "Description", "ExtSystem", "ExtObject",
                        "ExtIdentifier", "SerialNumber", "InstallationDate", "WarrantyStartDate", "TagNumber",
                        "BarCode", "AssetIdentifier"], (comp_row(m, e) for m, e in comps))
    sheet("System", ["Name", "CreatedBy", "CreatedOn", "Category", "ComponentNames", "ExtSystem", "ExtObject",
                     "ExtIdentifier", "Description"], [])

    docs = {d.id: d for d in db.query(HandoverDocument).filter(HandoverDocument.project_id == project_id)
            if not published_only or is_published(d.info_status)}
    approvers = _approvers(db, project_id)

    def approval(d):  # COBie ApprovalBy: who authorised it (ISO 19650 A / B / CR), else n/a
        return approvers.get(d.id, NA) if is_published(d.info_status) else NA

    def doc_desc(d):  # the ISO 19650 code and revision travel in the Description, when set
        if not d.info_status and not d.info_revision:
            return ""
        return " ".join(x for x in (f"Status {d.info_status}" if d.info_status else "",
                                    f"revision {d.info_revision}" if d.info_revision else "") if x)
    links = db.query(HandoverLink).filter(HandoverLink.project_id == project_id).order_by(HandoverLink.id).all()

    def doc_rows():
        linked = set()
        for ln in links:
            d = docs.get(ln.document_id)
            if d is None:
                continue
            linked.add(d.id)
            if ln.kind == "unit":
                sheet_name, row = "Space", ln.unit_key or ""
            else:
                sheet_name, row = "Component", comp_names.get((ln.model_id or 0, ln.global_id or ""), ln.label or ln.global_id or "")
            yield [d.title, d.uploaded_by or created_by, _iso(d.created_at), DOC_TYPES.get(d.doc_type, "Other"), approval(d),
                   "As Built", sheet_name, row, "documents", d.filename, EXT_SYSTEM, "HandoverDocument", str(d.id), doc_desc(d), ""]
        for d in docs.values():
            if d.id not in linked:
                yield [d.title, d.uploaded_by or created_by, _iso(d.created_at), DOC_TYPES.get(d.doc_type, "Other"), approval(d),
                       "As Built", "Facility", project.name if project else "", "documents", d.filename, EXT_SYSTEM,
                       "HandoverDocument", str(d.id), doc_desc(d), ""]
        # approved design decisions (Decision Room): COBie's ApprovalBy holds who approved; the record is the PDF
        decided = (db.query(ConceptDecision).filter(ConceptDecision.project_id == project_id, ConceptDecision.status == "decided")
                   .order_by(ConceptDecision.decided_at, ConceptDecision.id).all())
        for dc in decided:
            yield [dc.title, dc.decided_by or created_by, _iso(dc.decided_at), "Design decision", dc.decided_by or NA,
                   "Concept", "Facility", project.name if project else "", "decisions", "design_decisions.pdf", EXT_SYSTEM,
                   "ConceptDecision", str(dc.id), f"Approved {dc.chosen_label}. Why: {dc.reason}"[:2000], ""]
    sheet("Document", ["Name", "CreatedBy", "CreatedOn", "Category", "ApprovalBy", "Stage", "SheetName", "RowName",
                       "Directory", "File", "ExtSystem", "ExtObject", "ExtIdentifier", "Description", "Reference"],
          doc_rows())

    def attr_rows():
        for m, e in comps:
            for pset, name, val, unit in props.get((m.id, e.global_id), []):
                yield [name, created_by, now, pset, "Component", comp_names[(m.id, e.global_id)], val, unit,
                       EXT_SYSTEM, "IfcPropertySingleValue", "", "", ""]
        for s in spaces:
            for pset, name, val, unit in space_props.get((s.model_id, s.global_id), []):
                yield [name, created_by, now, pset, "Space", s.name or NA, val, unit, EXT_SYSTEM,
                       "IfcPropertySingleValue", "", "", ""]
    sheet("Attribute", ["Name", "CreatedBy", "CreatedOn", "Category", "SheetName", "RowName", "Value", "Unit",
                        "ExtSystem", "ExtObject", "ExtIdentifier", "Description", "AllowedValues"], attr_rows())

    ins = wb.create_sheet("Instruction", 0)
    for r in instruction + [[f"Note {i + 1}", n] for i, n in enumerate(notes)]:
        ins.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue(), {"counts": counts, "notes": notes}


# ------------------------------------------------------------------ QR labels

def handover_url(base: str, project_id: int, target: str) -> str:
    """target = 'unit:<key>' or 'el:<model_id>:<global_id>'."""
    return f"{base.rstrip('/')}/?project={int(project_id)}&handover={quote(target, safe=':')}"


def label_targets(db: Session, project_id: int, which: str) -> List[Tuple[str, str, str]]:
    """[(title, subtitle, target)] for 'units' (the unit register) or 'documented' (elements with documents)."""
    out: List[Tuple[str, str, str]] = []
    if which == "units":
        for u in db.query(Unit).filter(Unit.project_id == project_id).order_by(Unit.sort_key, Unit.unit_key):
            out.append((u.unit_key, " · ".join(x for x in (u.building, u.storey, u.unit_type) if x), f"unit:{u.unit_key}"))
    else:
        seen = set()
        q = (db.query(HandoverLink).filter(HandoverLink.project_id == project_id, HandoverLink.kind == "element")
             .order_by(HandoverLink.label, HandoverLink.id))
        for ln in q:
            key = (ln.model_id, ln.global_id)
            if key in seen or not ln.global_id:
                continue
            seen.add(key)
            e = db.query(Element).filter(Element.model_id == ln.model_id, Element.global_id == ln.global_id).first()
            sub = " · ".join(x for x in ((e.ifc_type if e else ""), (e.storey if e else "")) if x)
            out.append((ln.label or (e.name if e else ln.global_id), sub, f"el:{ln.model_id}:{ln.global_id}"))
    return out


def build_qr_pdf(project_name: str, base: str, project_id: int, targets: List[Tuple[str, str, str]]) -> bytes:
    """A4 sheet(s) of 3 × 7 labels: QR code, name, detail line, project."""
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"QR labels - {project_name}")
    c.setAuthor(EXT_SYSTEM)
    cols, rows = 3, 7
    pw, ph = A4
    margin_x, margin_y = 8 * mm, 12 * mm
    cw, ch = (pw - 2 * margin_x) / cols, (ph - 2 * margin_y) / rows
    qr_size = ch - 12 * mm

    def fit(text: str, size: float, width: float) -> str:
        t = text
        while t and c.stringWidth(t, "Helvetica", size) > width:
            t = t[:-2] + "…" if len(t) > 2 else ""
        return t

    def wrap(text: str, font: str, size: float, width: float, max_lines: int) -> List[str]:
        """Break on spaces, colons and dots; split long words; the last line ends with … when cut."""
        tokens = re.findall(r"[^ :.·/_-]+[ :.·/_-]*|[ :.·/_-]+", text or "")
        lines, cur = [], ""
        for tok in tokens:
            while c.stringWidth(tok, font, size) > width:  # a single long word
                cut = len(tok)
                while cut > 1 and c.stringWidth(cur + tok[:cut], font, size) > width:
                    cut -= 1
                lines.append(cur + tok[:cut])
                cur, tok = "", tok[cut:]
            if c.stringWidth(cur + tok, font, size) > width:
                lines.append(cur.rstrip())
                cur = tok.lstrip()
            else:
                cur += tok
        if cur:
            lines.append(cur.rstrip())
        if len(lines) > max_lines:
            lines = lines[:max_lines]
            last = lines[-1]
            while last and c.stringWidth(last + "…", font, size) > width:
                last = last[:-1]
            lines[-1] = last + "…"
        return lines

    if not targets:
        c.setFont("Helvetica", 12)
        c.drawString(margin_x, ph - margin_y - 12, "No labels: nothing to label yet for this choice.")
    for i, (title, sub, target) in enumerate(targets):
        if i and i % (cols * rows) == 0:
            c.showPage()
        k = i % (cols * rows)
        x = margin_x + (k % cols) * cw
        y = ph - margin_y - (k // cols + 1) * ch
        c.setDash(1, 2)
        c.setStrokeGray(0.8)
        c.rect(x + 1, y + 1, cw - 2, ch - 2)
        c.setDash()
        w = QrCodeWidget(handover_url(base, project_id, target), barLevel="M")
        b = w.getBounds()
        d = Drawing(qr_size, qr_size, transform=[qr_size / (b[2] - b[0]), 0, 0, qr_size / (b[3] - b[1]), 0, 0])
        d.add(w)
        renderPDF.draw(d, c, x + 3 * mm, y + 4 * mm)
        tx = x + qr_size + 5 * mm
        tw = cw - qr_size - 7 * mm
        c.setFillGray(0)
        c.setFont("Helvetica-Bold", 9)
        ty = y + ch - 8 * mm
        for line in wrap(title, "Helvetica-Bold", 9, tw, 3):
            c.drawString(tx, ty, line)
            ty -= 3.8 * mm
        c.setFont("Helvetica", 7)
        for line in wrap(sub, "Helvetica", 7, tw, 2):
            c.drawString(tx, ty - 0.5 * mm, line)
            ty -= 3.2 * mm
        c.setFillGray(0.4)
        c.setFont("Helvetica", 7)
        c.drawString(tx, y + 9 * mm, fit(project_name, 7, tw))
        c.drawString(tx, y + 5 * mm, fit("Scan to open the handover", 7, tw))
    c.save()
    return buf.getvalue()


def build_decisions_pdf(project_name: str, records: List[dict], money: bool) -> bytes:
    """Design decisions record: every approved Decision Room decision with who, when, why, the figures of each option as
    they were at the decision, and the package fingerprints. Money rows only for editors and admins."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=14 * mm, rightMargin=14 * mm, topMargin=12 * mm,
                            bottomMargin=12 * mm, title=f"Design decisions - {project_name}", author=EXT_SYSTEM)
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("small", fontSize=8, leading=10, textColor=colors.HexColor("#475569"))
    story = [Paragraph(f"Design decisions record: {escape(project_name)}", st["Title"]),
             Paragraph(f"Generated {datetime.utcnow().strftime('%Y-%m-%d %H:%M')} UTC by {EXT_SYSTEM}. Each decision shows the "
                       "figures of every option as they were when it was approved. Marked values are the highest or lowest in a "
                       "row, not a recommendation. Rules and rates are project assumptions, not authority approvals."
                       + ("" if money else " Finance rows are not included for this reader."), small),
             Spacer(1, 6 * mm)]
    if not records:
        story.append(Paragraph("No decision has been approved in this project yet.", st["BodyText"]))
    def fmt(v, d=0):
        return "—" if v is None else (f"{v:,.{d}f}" if isinstance(v, (int, float)) else escape(str(v)))

    def plain(t: str) -> str:  # the standard PDF fonts have no "−", "✓" or "²" glyphs
        return str(t).replace("\u2212", "-").replace("\u2713", "").replace("\u00b2", "2")
    digits = {"far": 2, "height": 1, "coverage": 1, "efficiency_pct": 1, "green_pct": 1, "canopy_pct": 1, "margin_pct": 1}
    for r in records:
        story.append(Paragraph(escape(plain(r["title"])), st["Heading2"]))
        story.append(Paragraph(f"<b>Approved:</b> {escape(r['chosen_label'])} &nbsp; <b>by</b> {escape(r['decided_by'] or '—')} "
                               f"&nbsp; <b>on</b> {_iso(r['decided_at'])[:16].replace('T', ' ')} &nbsp; "
                               f"<b>opened by</b> {escape(r['created_by'] or '—')} on {_iso(r['created_at'])[:16].replace('T', ' ')}",
                               st["BodyText"]))
        story.append(Paragraph(f"<b>Why:</b> {escape(plain(r['reason']))}", st["BodyText"]))
        opts = r["options"]
        chosen = next((i for i, o in enumerate(opts) if o["id"] == r["chosen_concept_id"]), -1)
        head = [""] + [plain(o["label"]) + (" (approved)" if i == chosen else "") for i, o in enumerate(opts)]
        data = [head]
        marks = []
        for ri, row in enumerate(r["rows"], start=1):
            data.append([plain(row["label"])] + [fmt(v, digits.get(row["key"], 0)) for v in row["values"]])
            for i in (row.get("mark") or {}).get("index", []):
                marks.append((i + 1, ri))
        data.append(["Package fingerprint"] + [str(o.get("outputs_hash") or "")[:16] + "…" for o in opts])
        t = Table(data, repeatRows=1, hAlign="LEFT", colWidths=[60 * mm] + [55 * mm] * len(opts))
        style = [("FONTSIZE", (0, 0), (-1, -1), 8), ("ALIGN", (1, 1), (-1, -1), "RIGHT"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")),
                 ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")), ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold")]
        style += [("BACKGROUND", (c, rr), (c, rr), colors.HexColor("#dbeafe")) for c, rr in marks]
        if chosen >= 0:
            style.append(("BOX", (chosen + 1, 0), (chosen + 1, len(data) - 1), 1.2, colors.HexColor("#16a34a")))
        t.setStyle(TableStyle(style))
        story += [Spacer(1, 2 * mm), t, Spacer(1, 6 * mm)]
    doc.build(story)
    return buf.getvalue()
