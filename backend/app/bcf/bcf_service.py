import io
import json
import os
import re
import uuid
import zipfile
import base64
from datetime import datetime
from typing import List, Dict, Any, Optional
import xml.etree.ElementTree as ET
from xml.dom import minidom
import xmlschema
from sqlalchemy.orm import Session

from app.models import Project, Issue, IssueComment, ModelFile

SCHEMA_DIR = os.path.join(os.path.dirname(__file__), "schemas")

_version_schema: Optional[xmlschema.XMLSchema] = None
_markup_schema: Optional[xmlschema.XMLSchema] = None
_visinfo_schema: Optional[xmlschema.XMLSchema] = None


def get_version_schema() -> xmlschema.XMLSchema:
    global _version_schema
    if _version_schema is None:
        _version_schema = xmlschema.XMLSchema(os.path.join(SCHEMA_DIR, "version.xsd"))
    return _version_schema


def get_markup_schema() -> xmlschema.XMLSchema:
    global _markup_schema
    if _markup_schema is None:
        _markup_schema = xmlschema.XMLSchema(os.path.join(SCHEMA_DIR, "markup.xsd"))
    return _markup_schema


def get_visinfo_schema() -> xmlschema.XMLSchema:
    global _visinfo_schema
    if _visinfo_schema is None:
        _visinfo_schema = xmlschema.XMLSchema(os.path.join(SCHEMA_DIR, "visinfo.xsd"))
    return _visinfo_schema


def _format_iso(dt: Optional[datetime]) -> str:
    if not dt:
        return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: Optional[str]) -> datetime:
    if not s:
        return datetime.utcnow()
    # Handle timezone formats
    clean = re.sub(r"([+-]\d{2}):(\d{2})$", r"\1\2", s.replace("Z", "+0000"))
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(clean, fmt).replace(tzinfo=None)
        except ValueError:
            continue
    return datetime.utcnow()


def _ensure_valid_uuid(val: Optional[str]) -> str:
    if not val:
        return str(uuid.uuid4())
    pattern = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    if re.match(pattern, val):
        return val
    try:
        return str(uuid.UUID(val))
    except Exception:
        return str(uuid.uuid4())


# 1x1 transparent PNG fallback
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)


def export_bcf_zip(project_id: int, db: Session) -> io.BytesIO:
    """
    Exports all issues and viewpoints for a project to a BCF 2.1 archive (.bcfzip).
    Validates all generated XML documents against local BCF 2.1 XSD schemas before packaging.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise ValueError(f"Project {project_id} not found")

    issues = db.query(Issue).filter(Issue.project_id == project_id).order_by(Issue.id.asc()).all()

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        # 1. bcf.version
        version_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<Version VersionId="2.1">\n    <DetailedVersion>2.1</DetailedVersion>\n</Version>'
        get_version_schema().validate(version_xml)
        zf.writestr("bcf.version", version_xml)

        # 2. Topics / Issues
        for idx, issue in enumerate(issues, start=1):
            topic_guid = _ensure_valid_uuid(issue.guid)
            vp_guid = str(uuid.uuid4())

            # Decode or prepare viewpoint data
            vp_data: Dict[str, Any] = {}
            if issue.viewpoint_data:
                try:
                    vp_data = json.loads(issue.viewpoint_data)
                except Exception:
                    pass

            cam_pos = vp_data.get("camera_position", {"x": 50.0, "y": 30.0, "z": 50.0})
            cam_target = vp_data.get("camera_target", {"x": 0.0, "y": 0.0, "z": 0.0})

            # Calculate direction vector
            dx = cam_target.get("x", 0.0) - cam_pos.get("x", 50.0)
            dy = cam_target.get("y", 0.0) - cam_pos.get("y", 30.0)
            dz = cam_target.get("z", 0.0) - cam_pos.get("z", 50.0)
            length = (dx * dx + dy * dy + dz * dz) ** 0.5 or 1.0
            dir_x, dir_y, dir_z = dx / length, dy / length, dz / length

            sec_plane = vp_data.get("section_plane")

            # Parse linked elements
            linked_elems: List[Dict[str, Any]] = []
            if issue.linked_elements:
                try:
                    linked_elems = json.loads(issue.linked_elements)
                except Exception:
                    pass

            # --- A. Build markup.bcf ---
            markup_el = ET.Element("Markup")
            header_el = ET.SubElement(markup_el, "Header")
            file_el = ET.SubElement(header_el, "File")
            fn_el = ET.SubElement(file_el, "Filename")
            fn_el.text = f"Project_{project_id}.ifc"
            fdate_el = ET.SubElement(file_el, "Date")
            fdate_el.text = _format_iso(issue.creation_date)

            topic_attrs = {
                "Guid": topic_guid,
                "TopicType": issue.topic_type or "Issue",
                "TopicStatus": issue.status or "open",
            }
            topic_el = ET.SubElement(markup_el, "Topic", topic_attrs)

            title_el = ET.SubElement(topic_el, "Title")
            title_el.text = issue.title or "Untitled Issue"

            if issue.priority:
                prio_el = ET.SubElement(topic_el, "Priority")
                prio_el.text = issue.priority

            idx_el = ET.SubElement(topic_el, "Index")
            idx_el.text = str(idx)

            cdate_el = ET.SubElement(topic_el, "CreationDate")
            cdate_el.text = _format_iso(issue.creation_date)

            cauth_el = ET.SubElement(topic_el, "CreationAuthor")
            cauth_el.text = issue.creation_author or "admin"

            if issue.modified_date:
                mdate_el = ET.SubElement(topic_el, "ModifiedDate")
                mdate_el.text = _format_iso(issue.modified_date)
            if issue.modified_author:
                mauth_el = ET.SubElement(topic_el, "ModifiedAuthor")
                mauth_el.text = issue.modified_author

            if issue.due_date:
                ddate_el = ET.SubElement(topic_el, "DueDate")
                ddate_el.text = _format_iso(issue.due_date)

            if issue.assigned_to:
                assign_el = ET.SubElement(topic_el, "AssignedTo")
                assign_el.text = issue.assigned_to

            if issue.stage:
                stage_el = ET.SubElement(topic_el, "Stage")
                stage_el.text = issue.stage

            if issue.description:
                desc_el = ET.SubElement(topic_el, "Description")
                desc_el.text = issue.description

            # Comments
            for c in issue.comments:
                c_guid = _ensure_valid_uuid(c.guid)
                c_el = ET.SubElement(markup_el, "Comment", {"Guid": c_guid})
                dt_el = ET.SubElement(c_el, "Date")
                dt_el.text = _format_iso(c.date)
                auth_el = ET.SubElement(c_el, "Author")
                auth_el.text = c.author or "admin"
                text_el = ET.SubElement(c_el, "Comment")
                text_el.text = c.comment or ""

            # Viewpoints pointer
            vp_ptr = ET.SubElement(markup_el, "Viewpoints", {"Guid": vp_guid})
            v_ref = ET.SubElement(vp_ptr, "Viewpoint")
            v_ref.text = "viewpoint.bcfv"
            s_ref = ET.SubElement(vp_ptr, "Snapshot")
            s_ref.text = "snapshot.png"

            markup_raw = ET.tostring(markup_el, encoding="utf-8")
            # Strict XSD Validation for markup.bcf
            get_markup_schema().validate(markup_raw.decode("utf-8"))
            zf.writestr(f"{topic_guid}/markup.bcf", markup_raw)

            # --- B. Build viewpoint.bcfv ---
            vis_el = ET.Element("VisualizationInfo", {"Guid": vp_guid})

            # Components / Selection
            if linked_elems:
                comps_el = ET.SubElement(vis_el, "Components")
                sel_el = ET.SubElement(comps_el, "Selection")
                for item in linked_elems:
                    guid = item.get("global_id")
                    if guid:
                        attrs = {}
                        if len(guid) == 22 and re.match(r"^[0-9A-Za-z_$]{22}$", guid):
                            attrs["IfcGuid"] = guid
                        c_item = ET.SubElement(sel_el, "Component", attrs)
                        orig_sys = ET.SubElement(c_item, "OriginatingSystem")
                        orig_sys.text = "MasterplanTwin"
                        if "IfcGuid" not in attrs:
                            at_el = ET.SubElement(c_item, "AuthoringToolId")
                            at_el.text = str(guid)
                ET.SubElement(comps_el, "Visibility", {"DefaultVisibility": "true"})

            # Perspective Camera
            cam_el = ET.SubElement(vis_el, "PerspectiveCamera")
            cvp_el = ET.SubElement(cam_el, "CameraViewPoint")
            for axis, val in [("X", cam_pos.get("x", 50.0)), ("Y", cam_pos.get("y", 30.0)), ("Z", cam_pos.get("z", 50.0))]:
                ax_el = ET.SubElement(cvp_el, axis)
                ax_el.text = f"{float(val):.4f}"

            cdir_el = ET.SubElement(cam_el, "CameraDirection")
            for axis, val in [("X", dir_x), ("Y", dir_y), ("Z", dir_z)]:
                ax_el = ET.SubElement(cdir_el, axis)
                ax_el.text = f"{float(val):.4f}"

            cup_el = ET.SubElement(cam_el, "CameraUpVector")
            for axis, val in [("X", 0.0), ("Y", 1.0), ("Z", 0.0)]:
                ax_el = ET.SubElement(cup_el, axis)
                ax_el.text = f"{float(val):.4f}"

            fov_el = ET.SubElement(cam_el, "FieldOfView")
            fov_el.text = "50.0"

            # Clipping planes
            if sec_plane and sec_plane.get("enabled"):
                norm = sec_plane.get("normal", {"x": 0, "y": -1, "z": 0})
                pt = sec_plane.get("point", {"x": 0, "y": 0, "z": 0})
                cps_el = ET.SubElement(vis_el, "ClippingPlanes")
                cp_el = ET.SubElement(cps_el, "ClippingPlane")
                loc_el = ET.SubElement(cp_el, "Location")
                for axis in ("X", "Y", "Z"):
                    a_el = ET.SubElement(loc_el, axis)
                    a_el.text = f"{float(pt.get(axis.lower(), 0.0)):.4f}"
                dir_cp_el = ET.SubElement(cp_el, "Direction")
                for axis in ("X", "Y", "Z"):
                    a_el = ET.SubElement(dir_cp_el, axis)
                    a_el.text = f"{float(norm.get(axis.lower(), 0.0)):.4f}"

            vis_raw = ET.tostring(vis_el, encoding="utf-8")
            # Strict XSD Validation for viewpoint.bcfv
            get_visinfo_schema().validate(vis_raw.decode("utf-8"))
            zf.writestr(f"{topic_guid}/viewpoint.bcfv", vis_raw)

            # --- C. Snapshot PNG ---
            png_bytes = TINY_PNG_BYTES
            if issue.snapshot_png_base64:
                try:
                    clean_b64 = issue.snapshot_png_base64
                    if "," in clean_b64:
                        clean_b64 = clean_b64.split(",", 1)[1]
                    png_bytes = base64.b64decode(clean_b64)
                except Exception:
                    png_bytes = TINY_PNG_BYTES
            zf.writestr(f"{topic_guid}/snapshot.png", png_bytes)

    buf.seek(0)
    return buf


def import_bcf_zip(
    project_id: int,
    zip_bytes: bytes,
    db: Session,
    default_author: str = "bcf_import",
) -> List[Issue]:
    """
    Imports topics, comments, viewpoints, and snapshots from a BCF 2.1 archive (.bcfzip).
    Validates XML files against local BCF 2.1 schemas during import.
    """
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise ValueError(f"Project {project_id} not found")

    imported_issues: List[Issue] = []

    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        namelist = zf.namelist()

        # 1. Validate version if present
        if "bcf.version" in namelist:
            ver_data = zf.read("bcf.version").decode("utf-8")
            get_version_schema().validate(ver_data)

        # 2. Find all topic directories containing markup.bcf
        topic_folders = set()
        for name in namelist:
            parts = name.split("/")
            if len(parts) >= 2 and parts[1] == "markup.bcf":
                topic_folders.add(parts[0])

        for folder in sorted(topic_folders):
            markup_path = f"{folder}/markup.bcf"
            markup_raw = zf.read(markup_path).decode("utf-8")

            # Validate against markup.xsd
            get_markup_schema().validate(markup_raw)
            root = ET.fromstring(markup_raw)

            topic_el = root.find("Topic")
            if topic_el is None:
                continue

            topic_guid = _ensure_valid_uuid(topic_el.attrib.get("Guid", folder))
            topic_type = topic_el.attrib.get("TopicType", "Issue")
            topic_status = topic_el.attrib.get("TopicStatus", "open")

            title = topic_el.findtext("Title") or "Untitled Topic"
            description = topic_el.findtext("Description")
            priority = topic_el.findtext("Priority") or "normal"
            creation_author = topic_el.findtext("CreationAuthor") or default_author
            creation_date = _parse_iso(topic_el.findtext("CreationDate"))
            modified_author = topic_el.findtext("ModifiedAuthor")
            modified_date = _parse_iso(topic_el.findtext("ModifiedDate")) if topic_el.findtext("ModifiedDate") else None
            assigned_to = topic_el.findtext("AssignedTo")
            due_date = _parse_iso(topic_el.findtext("DueDate")) if topic_el.findtext("DueDate") else None
            stage = topic_el.findtext("Stage")

            # Snapshot PNG
            snapshot_b64: Optional[str] = None
            snapshot_path = f"{folder}/snapshot.png"
            if snapshot_path in namelist:
                png_bytes = zf.read(snapshot_path)
                snapshot_b64 = f"data:image/png;base64,{base64.b64encode(png_bytes).decode('ascii')}"

            # Viewpoint .bcfv
            viewpoint_data: Optional[Dict[str, Any]] = None
            linked_elements: List[Dict[str, Any]] = []

            vis_path = f"{folder}/viewpoint.bcfv"
            if vis_path in namelist:
                vis_raw = zf.read(vis_path).decode("utf-8")
                # Validate against visinfo.xsd
                get_visinfo_schema().validate(vis_raw)
                vis_root = ET.fromstring(vis_raw)

                # Camera
                cam_el = vis_root.find("PerspectiveCamera") or vis_root.find("OrthogonalCamera")
                if cam_el is not None:
                    pos_el = cam_el.find("CameraViewPoint")
                    dir_el = cam_el.find("CameraDirection")
                    if pos_el is not None:
                        cam_x = float(pos_el.findtext("X") or 0.0)
                        cam_y = float(pos_el.findtext("Y") or 0.0)
                        cam_z = float(pos_el.findtext("Z") or 0.0)

                        dir_x = float(dir_el.findtext("X") or 0.0) if dir_el is not None else 0.0
                        dir_y = float(dir_el.findtext("Y") or 0.0) if dir_el is not None else 0.0
                        dir_z = float(dir_el.findtext("Z") or -1.0) if dir_el is not None else -1.0

                        # Calculate target 15m ahead
                        tar_x = cam_x + dir_x * 15.0
                        tar_y = cam_y + dir_y * 15.0
                        tar_z = cam_z + dir_z * 15.0

                        viewpoint_data = {
                            "camera_position": {"x": round(cam_x, 2), "y": round(cam_y, 2), "z": round(cam_z, 2)},
                            "camera_target": {"x": round(tar_x, 2), "y": round(tar_y, 2), "z": round(tar_z, 2)},
                        }

                # Clipping Planes
                cp_el = vis_root.find(".//ClippingPlane")
                if cp_el is not None and viewpoint_data is not None:
                    loc = cp_el.find("Location")
                    d_el = cp_el.find("Direction")
                    if loc is not None and d_el is not None:
                        viewpoint_data["section_plane"] = {
                            "point": {
                                "x": float(loc.findtext("X") or 0.0),
                                "y": float(loc.findtext("Y") or 0.0),
                                "z": float(loc.findtext("Z") or 0.0),
                            },
                            "normal": {
                                "x": float(d_el.findtext("X") or 0.0),
                                "y": float(d_el.findtext("Y") or -1.0),
                                "z": float(d_el.findtext("Z") or 0.0),
                            },
                            "enabled": True,
                        }

                # Components
                for comp in vis_root.findall(".//Component"):
                    ifc_guid = comp.attrib.get("IfcGuid")
                    if not ifc_guid:
                        at_id = comp.findtext("AuthoringToolId")
                        if at_id:
                            ifc_guid = at_id
                    if ifc_guid:
                        linked_elements.append({"global_id": ifc_guid})

            # Check if issue already exists by GUID
            existing = db.query(Issue).filter(Issue.guid == topic_guid).first()
            if existing:
                existing.title = title
                existing.description = description
                existing.status = topic_status
                existing.priority = priority
                existing.topic_type = topic_type
                existing.stage = stage
                existing.assigned_to = assigned_to
                existing.due_date = due_date
                existing.modified_author = modified_author or default_author
                existing.modified_date = modified_date or datetime.utcnow()
                if viewpoint_data:
                    existing.viewpoint_data = json.dumps(viewpoint_data)
                if linked_elements:
                    existing.linked_elements = json.dumps(linked_elements)
                if snapshot_b64:
                    existing.snapshot_png_base64 = snapshot_b64
                issue = existing
            else:
                issue = Issue(
                    guid=topic_guid,
                    project_id=project_id,
                    title=title,
                    description=description,
                    status=topic_status,
                    priority=priority,
                    topic_type=topic_type,
                    stage=stage,
                    creation_author=creation_author,
                    creation_date=creation_date,
                    modified_author=modified_author,
                    modified_date=modified_date,
                    assigned_to=assigned_to,
                    due_date=due_date,
                    viewpoint_data=json.dumps(viewpoint_data) if viewpoint_data else None,
                    linked_elements=json.dumps(linked_elements) if linked_elements else None,
                    snapshot_png_base64=snapshot_b64,
                )
                db.add(issue)
                db.flush()

            # Process Comments
            for c_el in root.findall("Comment"):
                c_guid = _ensure_valid_uuid(c_el.attrib.get("Guid"))
                c_date = _parse_iso(c_el.findtext("Date"))
                c_author = c_el.findtext("Author") or default_author
                c_text = c_el.findtext("Comment") or ""

                existing_comment = db.query(IssueComment).filter(IssueComment.guid == c_guid).first()
                if not existing_comment:
                    comment = IssueComment(
                        guid=c_guid,
                        issue_id=issue.id,
                        author=c_author,
                        comment=c_text,
                        date=c_date,
                    )
                    db.add(comment)

            imported_issues.append(issue)

    db.commit()
    return imported_issues
