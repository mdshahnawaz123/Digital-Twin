import io
import json
import re
from typing import List, Dict, Any, Optional
from datetime import datetime
from sqlalchemy.orm import Session
from sqlalchemy import func, or_
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter

from app.models import (
    Project,
    ModelFile,
    Element,
    SpatialStructure,
    PropertyRecord,
    ModelCheckResult,
)
from app.unit_rules import parking_bays


DEFAULT_CHECKS_CONFIG = {
    "rules": [
        {"id": "missing_ifc_space", "name": "Models without IfcSpace", "enabled": True, "severity": "warning"},
        {"id": "space_without_name", "name": "Spaces without Name", "enabled": True, "severity": "error"},
        {"id": "duplicate_space_number", "name": "Duplicate Space Numbers within Building", "enabled": True, "severity": "error"},
        {"id": "unnamed_spatial_container", "name": "Unnamed or Default Sites/Buildings", "enabled": True, "severity": "warning"},
        {"id": "duplicate_storey_name", "name": "Duplicate Storey Names within Building", "enabled": True, "severity": "warning"},
        {"id": "element_without_storey", "name": "Elements not Contained in Storey", "enabled": True, "severity": "error"},
        {"id": "wall_missing_is_external", "name": "Walls without Pset_WallCommon.IsExternal", "enabled": True, "severity": "warning"},
        {"id": "missing_fire_rating", "name": "Doors/Walls without FireRating (Report Only)", "enabled": True, "severity": "info"},
        {"id": "duplicate_global_id", "name": "Duplicate GlobalIds (Internal or Cross-Model)", "enabled": True, "severity": "error"},
        {"id": "georef_distance_inconsistency", "name": "Paired Model Georeference Distance > 300m", "enabled": True, "severity": "warning", "max_distance_m": 300.0},
        {"id": "property_unit_inconsistency", "name": "Property Length Unit Inconsistency (mm vs m)", "enabled": True, "severity": "warning"},
    ]
}


def run_bim_quality_checks(
    project_id: int,
    db: Session,
    config: Optional[Dict[str, Any]] = None,
    sample_limit: int = 25,
) -> List[ModelCheckResult]:
    """
    Executes configurable BIM quality checks on a project's models and elements.
    Wipes previous check results for the project and saves fresh results.
    """
    rule_cfg = config or DEFAULT_CHECKS_CONFIG
    enabled_rules = {r["id"]: r for r in rule_cfg.get("rules", []) if r.get("enabled", True)}

    # Remove previous results for this project
    db.query(ModelCheckResult).filter(ModelCheckResult.project_id == project_id).delete()
    db.commit()

    models = db.query(ModelFile).filter(
        ModelFile.project_id == project_id,
        ModelFile.status == "ready",
        ModelFile.is_latest.is_(True),
    ).all()
    model_ids = [m.id for m in models]
    if not model_ids:
        return []

    results: List[ModelCheckResult] = []

    # -------------------------------------------------------------
    # Rule 1: Models without IfcSpace
    # -------------------------------------------------------------
    if "missing_ifc_space" in enabled_rules:
        r_info = enabled_rules["missing_ifc_space"]
        for m in models:
            space_count = db.query(func.count(SpatialStructure.id)).filter(
                SpatialStructure.model_id == m.id,
                SpatialStructure.kind == "space",
            ).scalar() or 0

            elem_space_count = db.query(func.count(Element.id)).filter(
                Element.model_id == m.id,
                Element.ifc_type == "IfcSpace",
            ).scalar() or 0

            if space_count == 0 and elem_space_count == 0:
                results.append(ModelCheckResult(
                    project_id=project_id,
                    model_id=m.id,
                    rule_id="missing_ifc_space",
                    rule_name=r_info["name"],
                    severity=r_info.get("severity", "warning"),
                    message=f"Model '{m.filename}' contains no IfcSpace elements.",
                ))

    # -------------------------------------------------------------
    # Rule 2: Spaces without Name & Duplicate Space Numbers
    # -------------------------------------------------------------
    if "space_without_name" in enabled_rules:
        r_info = enabled_rules["space_without_name"]
        unnamed_spaces = []
        for m in models:
            spaces = db.query(SpatialStructure).filter(
                SpatialStructure.model_id == m.id,
                SpatialStructure.kind == "space",
            ).all()
            for sp in spaces:
                name_val = (sp.name or "").strip()
                if not name_val or name_val.lower() in ("none", "unnamed", "default", "space"):
                    unnamed_spaces.append((m, sp))

        total_unnamed = len(unnamed_spaces)
        for m, sp in unnamed_spaces[:sample_limit]:
            msg_prefix = f"{total_unnamed:,} issues (showing {min(sample_limit, total_unnamed)}) — " if total_unnamed > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="space_without_name",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "error"),
                element_global_id=sp.global_id,
                element_class="IfcSpace",
                element_name=sp.name,
                message=f"{msg_prefix}Space '{sp.global_id}' has missing or generic name '{sp.name or ''}'.",
                details=json.dumps({"total_count": total_unnamed, "sample_limit": sample_limit}),
            ))

    if "duplicate_space_number" in enabled_rules:
        r_info = enabled_rules["duplicate_space_number"]
        all_dup_spaces = []
        for m in models:
            spaces = db.query(SpatialStructure).filter(
                SpatialStructure.model_id == m.id,
                SpatialStructure.kind == "space",
            ).all()
            ref_by_gid = {
                gid: val
                for (gid, val) in db.query(PropertyRecord.global_id, PropertyRecord.value_text).filter(
                    PropertyRecord.model_id == m.id,
                    PropertyRecord.pset.in_(("Pset_SpaceCommon", "Siteform_Unit", "Siteform_Balcony")),
                    PropertyRecord.name.in_(("Reference", "UnitId")),
                    PropertyRecord.value_text.isnot(None),
                ).all()
                if (val or "").strip()
            }
            space_numbers: Dict[str, List[SpatialStructure]] = {}
            bays = {g for _, g in parking_bays(db, [m.id])}
            for sp in spaces:
                name_val = (sp.name or "").strip()
                if not name_val or name_val.lower() in ("core", "corridor"):
                    continue
                ref_val = (ref_by_gid.get(sp.global_id) or "").strip()
                if sp.global_id in bays:
                    num_key = name_val      # "Bay B1-001" and "Bay B2-001" are two bays
                elif ref_val:
                    kind_tag = "balcony" if "balcony" in name_val.lower() else "unit"
                    num_key = f"{ref_val}:{kind_tag}"
                else:
                    num_match = re.search(r"\b(\d{2,5}[A-Za-z]?)\b", name_val)
                    num_key = num_match.group(1) if num_match else name_val
                space_numbers.setdefault(num_key, []).append(sp)

            for num_key, dup_list in space_numbers.items():
                if len(dup_list) > 1:
                    for sp in dup_list:
                        all_dup_spaces.append((m, sp, num_key, len(dup_list)))

        total_dup = len(all_dup_spaces)
        for m, sp, num_key, grp_len in all_dup_spaces[:sample_limit]:
            msg_prefix = f"{total_dup:,} issues (showing {min(sample_limit, total_dup)}) — " if total_dup > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="duplicate_space_number",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "error"),
                element_global_id=sp.global_id,
                element_class="IfcSpace",
                element_name=sp.name,
                message=f"{msg_prefix}Duplicate space number '{num_key}' shared by {grp_len} spaces in building '{m.filename}'.",
                details=json.dumps({"total_count": total_dup, "sample_limit": sample_limit}),
            ))

    # -------------------------------------------------------------
    # Rule 3: Unnamed/Default Sites and Buildings & Duplicate Storey Names
    # -------------------------------------------------------------
    if "unnamed_spatial_container" in enabled_rules:
        r_info = enabled_rules["unnamed_spatial_container"]
        generic_names = ("default", "unnamed", "none", "site", "building", "project")

        all_unnamed_containers = []
        for m in models:
            # Query elements table directly for IfcSite and IfcBuilding
            elem_containers = db.query(Element).filter(
                Element.model_id == m.id,
                Element.ifc_type.in_(["IfcSite", "IfcBuilding"]),
            ).all()

            seen_guids = set()
            for ec in elem_containers:
                c_name = (ec.name or "").strip().lower()
                if not c_name or c_name in generic_names:
                    all_unnamed_containers.append((m, ec.global_id, ec.ifc_type, ec.name))
                    seen_guids.add(ec.global_id)

            # Fallback for models that only have records in SpatialStructure (e.g. synthetic test fixtures)
            if not elem_containers:
                sp_containers = db.query(SpatialStructure).filter(
                    SpatialStructure.model_id == m.id,
                    SpatialStructure.kind.in_(["site", "building"]),
                ).all()
                for sc in sp_containers:
                    if sc.global_id not in seen_guids:
                        c_name = (sc.name or "").strip().lower()
                        if not c_name or c_name in generic_names:
                            all_unnamed_containers.append((m, sc.global_id, f"Ifc{sc.kind.capitalize()}", sc.name))
                            seen_guids.add(sc.global_id)

        total_unnamed_c = len(all_unnamed_containers)
        for m, gid, c_type, c_name in all_unnamed_containers[:sample_limit]:
            msg_prefix = f"{total_unnamed_c:,} issues (showing {min(sample_limit, total_unnamed_c)}) — " if total_unnamed_c > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="unnamed_spatial_container",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "warning"),
                element_global_id=gid,
                element_class=c_type,
                element_name=c_name,
                message=f"{msg_prefix}{c_type} has generic or missing name: '{c_name or ''}'.",
                details=json.dumps({"total_count": total_unnamed_c, "sample_limit": sample_limit}),
            ))

    if "duplicate_storey_name" in enabled_rules:
        r_info = enabled_rules["duplicate_storey_name"]
        all_dup_storeys = []
        for m in models:
            storeys = db.query(SpatialStructure).filter(
                SpatialStructure.model_id == m.id,
                SpatialStructure.kind == "storey",
            ).all()
            storey_counts: Dict[tuple, List[SpatialStructure]] = {}
            for st in storeys:
                s_name = (st.name or "").strip().lower()
                if s_name:
                    storey_counts.setdefault((st.parent_global_id or "", s_name), []).append(st)
            for _key, dup_storeys in storey_counts.items():
                if len(dup_storeys) > 1:
                    for st in dup_storeys:
                        all_dup_storeys.append((m, st, len(dup_storeys)))

        total_dup_s = len(all_dup_storeys)
        for m, st, grp_len in all_dup_storeys[:sample_limit]:
            msg_prefix = f"{total_dup_s:,} issues (showing {min(sample_limit, total_dup_s)}) — " if total_dup_s > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="duplicate_storey_name",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "warning"),
                element_global_id=st.global_id,
                element_class="IfcBuildingStorey",
                element_name=st.name,
                message=f"{msg_prefix}Duplicate storey name '{st.name}' found {grp_len} times in building '{m.filename}'.",
                details=json.dumps({"total_count": total_dup_s, "sample_limit": sample_limit}),
            ))

    # -------------------------------------------------------------
    # Rule 4: Elements not contained in any storey (containable subtypes only)
    # -------------------------------------------------------------
    if "element_without_storey" in enabled_rules:
        r_info = enabled_rules["element_without_storey"]
        all_unassigned = []
        for m in models:
            base_q = db.query(Element).filter(
                Element.model_id == m.id,
                (Element.storey_global_id.is_(None)) | (Element.storey_global_id == ""),
                ~Element.ifc_type.in_([
                    "IfcProject", "IfcProjectLibrary", "IfcSite", "IfcBuilding", "IfcBuildingStorey",
                    "IfcSpace", "IfcSpatialZone", "IfcExternalSpatialStructureElement",
                    "IfcPropertySet", "IfcElementQuantity", "IfcPreDefinedPropertySet",
                    "IfcGroup", "IfcSystem", "IfcZone",
                    "IfcOpeningElement", "IfcOpeningStandardCase",
                ]),
                ~Element.ifc_type.like("IfcRel%"),
                ~Element.ifc_type.like("%Type"),
                ~Element.ifc_type.like("%Style"),
                ~Element.ifc_type.like("%Properties"),
                ~Element.ifc_type.like("%Opening%"),
            )
            model_unassigned = base_q.with_entities(Element.global_id, Element.ifc_type, Element.name).all()
            for row in model_unassigned:
                all_unassigned.append((m, row[0], row[1], row[2]))

        total_unassigned_e = len(all_unassigned)
        for m, guid, ifc_type, elem_name in all_unassigned[:sample_limit]:
            msg_prefix = f"{total_unassigned_e:,} issues (showing {min(sample_limit, total_unassigned_e)}) — " if total_unassigned_e > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="element_without_storey",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "error"),
                element_global_id=guid,
                element_class=ifc_type,
                element_name=elem_name,
                message=f"{msg_prefix}Element '{elem_name or guid}' ({ifc_type}) not contained in any storey.",
                details=json.dumps({"total_count": total_unassigned_e, "sample_limit": sample_limit}),
            ))

    # -------------------------------------------------------------
    # Rule 5: Walls without Pset_WallCommon.IsExternal & Missing FireRating
    # -------------------------------------------------------------
    if "wall_missing_is_external" in enabled_rules or "missing_fire_rating" in enabled_rules:
        all_missing_walls = []
        all_missing_fire = []
        for m in models:
            wall_q = db.query(Element).filter(
                Element.model_id == m.id,
                Element.ifc_type.in_(["IfcWall", "IfcWallStandardCase"]),
            )
            door_q = db.query(Element).filter(
                Element.model_id == m.id,
                Element.ifc_type.in_(["IfcDoor", "IfcDoorStandardCase"]),
            )

            if "wall_missing_is_external" in enabled_rules:
                wall_guids_with_is_external = set(
                    row[0] for row in db.query(PropertyRecord.global_id).filter(
                        PropertyRecord.model_id == m.id,
                        PropertyRecord.pset == "Pset_WallCommon",
                        PropertyRecord.name == "IsExternal",
                    ).all()
                )
                for w in wall_q.with_entities(Element.global_id, Element.ifc_type, Element.name).all():
                    if w[0] not in wall_guids_with_is_external:
                        all_missing_walls.append((m, w[0], w[1], w[2]))

            if "missing_fire_rating" in enabled_rules:
                guids_with_fire_rating = set(
                    row[0] for row in db.query(PropertyRecord.global_id).filter(
                        PropertyRecord.model_id == m.id,
                        PropertyRecord.name == "FireRating",
                    ).all()
                )
                for item in (wall_q.union(door_q)).with_entities(Element.global_id, Element.ifc_type, Element.name).all():
                    if item[0] not in guids_with_fire_rating:
                        all_missing_fire.append((m, item[0], item[1], item[2]))

        if "wall_missing_is_external" in enabled_rules:
            total_mw = len(all_missing_walls)
            for m, guid, ifc_type, w_name in all_missing_walls[:sample_limit]:
                msg_prefix = f"{total_mw:,} issues (showing {min(sample_limit, total_mw)}) — " if total_mw > sample_limit else ""
                results.append(ModelCheckResult(
                    project_id=project_id,
                    model_id=m.id,
                    rule_id="wall_missing_is_external",
                    rule_name=enabled_rules["wall_missing_is_external"]["name"],
                    severity=enabled_rules["wall_missing_is_external"].get("severity", "warning"),
                    element_global_id=guid,
                    element_class=ifc_type,
                    element_name=w_name,
                    message=f"{msg_prefix}Wall '{w_name or guid}' is missing Pset_WallCommon.IsExternal.",
                    details=json.dumps({"total_count": total_mw, "sample_limit": sample_limit}),
                ))

        if "missing_fire_rating" in enabled_rules:
            total_mf = len(all_missing_fire)
            for m, guid, ifc_type, item_name in all_missing_fire[:sample_limit]:
                msg_prefix = f"{total_mf:,} issues (showing {min(sample_limit, total_mf)}) — " if total_mf > sample_limit else ""
                results.append(ModelCheckResult(
                    project_id=project_id,
                    model_id=m.id,
                    rule_id="missing_fire_rating",
                    rule_name=enabled_rules["missing_fire_rating"]["name"],
                    severity=enabled_rules["missing_fire_rating"].get("severity", "info"),
                    element_global_id=guid,
                    element_class=ifc_type,
                    element_name=item_name,
                    message=f"{msg_prefix}{ifc_type} '{item_name or guid}' is missing FireRating property (report only).",
                    details=json.dumps({"total_count": total_mf, "sample_limit": sample_limit}),
                ))

    # -------------------------------------------------------------
    # Rule 6: Duplicate GlobalIds (Internal or Cross-Model)
    # -------------------------------------------------------------
    if "duplicate_global_id" in enabled_rules:
        r_info = enabled_rules["duplicate_global_id"]
        dup_query = (
            db.query(
                Element.global_id,
                func.count(Element.id).label("total_cnt"),
                func.count(func.distinct(Element.model_id)).label("model_cnt"),
            )
            .filter(Element.model_id.in_(model_ids))
            .group_by(Element.global_id)
            .having(func.count(Element.id) > 1)
            .all()
        )

        total_dup_g = len(dup_query)
        for guid, total_cnt, model_cnt in dup_query[:sample_limit]:
            sample_elem = db.query(Element.ifc_type, Element.name, Element.model_id).filter(Element.global_id == guid).first()
            elem_class = sample_elem[0] if sample_elem else "Element"
            elem_name = sample_elem[1] if sample_elem else None
            m_id = sample_elem[2] if sample_elem else None

            msg_prefix = f"{total_dup_g:,} issues (showing {min(sample_limit, total_dup_g)}) — " if total_dup_g > sample_limit else ""
            if model_cnt > 1:
                results.append(ModelCheckResult(
                    project_id=project_id,
                    rule_id="duplicate_global_id",
                    rule_name=r_info["name"],
                    severity=r_info.get("severity", "error"),
                    element_global_id=guid,
                    element_class=elem_class,
                    element_name=elem_name,
                    message=f"{msg_prefix}GlobalId '{guid}' duplicated across {model_cnt} models ({total_cnt} occurrences).",
                    details=json.dumps({"total_count": total_dup_g, "sample_limit": sample_limit}),
                ))
            else:
                results.append(ModelCheckResult(
                    project_id=project_id,
                    model_id=m_id,
                    rule_id="duplicate_global_id",
                    rule_name=r_info["name"],
                    severity=r_info.get("severity", "error"),
                    element_global_id=guid,
                    element_class=elem_class,
                    element_name=elem_name,
                    message=f"{msg_prefix}GlobalId '{guid}' duplicated {total_cnt} times within model.",
                    details=json.dumps({"total_count": total_dup_g, "sample_limit": sample_limit}),
                ))

    # -------------------------------------------------------------
    # Rule 7: Georeferencing consistency (> 300m for paired -0001 / -0002 models)
    # -------------------------------------------------------------
    if "georef_distance_inconsistency" in enabled_rules:
        r_info = enabled_rules["georef_distance_inconsistency"]
        max_dist = r_info.get("max_distance_m", 300.0)

        # Pair ONLY -0001 (or -0000001) vs -0002 (or -0000002) of the SAME building number
        pairs_by_bldg: Dict[str, Dict[str, ModelFile]] = {}
        for m in models:
            m_match = re.search(r"3EH(\d{4}).*?-0*([12])(?:\.ifc)?$", m.filename, re.IGNORECASE)
            if not m_match:
                m_match = re.search(r"(\d{3,5}).*?-0*([12])(?:\.ifc)?$", m.filename, re.IGNORECASE)
            if m_match:
                b_num, suffix = m_match.group(1), m_match.group(2)
                pairs_by_bldg.setdefault(b_num, {})[suffix] = m

        georef_findings = []
        for b_num, pair in sorted(pairs_by_bldg.items()):
            m1 = pair.get("1")
            m2 = pair.get("2")
            if m1 and m2:
                dist = ((m1.place_x - m2.place_x) ** 2 + (m1.place_y - m2.place_y) ** 2 + (m1.place_z - m2.place_z) ** 2) ** 0.5
                if dist > max_dist:
                    georef_findings.append((b_num, m1, m2, dist))

        total_geo = len(georef_findings)
        for b_num, m1, m2, dist in georef_findings:
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m1.id,
                rule_id="georef_distance_inconsistency",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "warning"),
                message=f"Paired models '{m1.filename}' (-0001) and '{m2.filename}' (-0002) for building {b_num} separated by {dist:.1f} m (> {max_dist:.0f} m threshold).",
                details=json.dumps({
                    "total_count": total_geo,
                    "building_number": b_num,
                    "model1_id": m1.id,
                    "model2_id": m2.id,
                    "distance_m": round(dist, 1),
                }),
            ))

    # -------------------------------------------------------------
    # Rule 8: Property value units: length in mm vs m
    # -------------------------------------------------------------
    if "property_unit_inconsistency" in enabled_rules:
        r_info = enabled_rules["property_unit_inconsistency"]
        length_filters = [PropertyRecord.name.ilike(f"%{kw}%") for kw in ["length", "width", "height", "thickness", "depth"]]
        all_inconsistent = []
        for m in models:
            props = db.query(
                PropertyRecord.global_id, PropertyRecord.pset, PropertyRecord.name, PropertyRecord.value_num, PropertyRecord.unit
            ).filter(
                PropertyRecord.model_id == m.id,
                PropertyRecord.value_num.isnot(None),
                or_(*length_filters),
            ).all()

            for p in props:
                u_str = (p[4] or "").lower()
                val = p[3]
                if u_str == "mm" or (val is not None and val > 1000.0 and (u_str == "m" or not u_str)):
                    all_inconsistent.append((m, p[0], p[1], p[2], val, p[4]))

        total_inconsistent = len(all_inconsistent)
        for m, guid, pset, p_name, val, unit in all_inconsistent[:sample_limit]:
            msg_prefix = f"{total_inconsistent:,} issues (showing {min(sample_limit, total_inconsistent)}) — " if total_inconsistent > sample_limit else ""
            results.append(ModelCheckResult(
                project_id=project_id,
                model_id=m.id,
                rule_id="property_unit_inconsistency",
                rule_name=r_info["name"],
                severity=r_info.get("severity", "warning"),
                element_global_id=guid,
                element_name=p_name,
                message=f"{msg_prefix}Property '{pset}.{p_name}' = {val:.2f} ({unit or 'no unit'}) appears to have unexpected unit (suspected mm vs m).",
                details=json.dumps({"total_count": total_inconsistent, "sample_limit": sample_limit}),
            ))

    # Persist results in batch
    db.add_all(results)
    db.commit()
    return results


def get_checks_summary(project_id: int, db: Session) -> Dict[str, Any]:
    """Computes issue totals by severity and rule using true total counts."""
    results = db.query(ModelCheckResult).filter(ModelCheckResult.project_id == project_id).all()

    # Group results by rule_id
    by_rule_id: Dict[str, List[ModelCheckResult]] = {}
    for r in results:
        by_rule_id.setdefault(r.rule_id, []).append(r)

    errors = 0
    warnings = 0
    info = 0
    by_rule: Dict[str, int] = {}
    total_issues = 0

    for rule_id, rule_results in by_rule_id.items():
        if not rule_results:
            continue
        first_r = rule_results[0]
        rule_name = first_r.rule_name
        severity = first_r.severity

        # Determine true total count from details if present
        rule_count = len(rule_results)
        for r in rule_results:
            if r.details:
                try:
                    d = json.loads(r.details)
                    if "total_count" in d:
                        rule_count = d["total_count"]
                        break
                except Exception:
                    pass

        by_rule[rule_name] = rule_count
        total_issues += rule_count
        if severity == "error":
            errors += rule_count
        elif severity == "warning":
            warnings += rule_count
        elif severity == "info":
            info += rule_count

    return {
        "total_issues": total_issues,
        "errors": errors,
        "warnings": warnings,
        "info": info,
        "by_rule": by_rule,
    }


def export_checks_to_excel(project_id: int, db: Session) -> io.BytesIO:
    """Exports model check results to a formatted Excel workbook (.xlsx)."""
    proj = db.query(Project).filter(Project.id == project_id).first()
    proj_name = proj.name if proj else f"Project {project_id}"
    results = db.query(ModelCheckResult).filter(ModelCheckResult.project_id == project_id).order_by(
        ModelCheckResult.severity, ModelCheckResult.rule_id
    ).all()

    models = {m.id: m.filename for m in db.query(ModelFile).filter(ModelFile.project_id == project_id).all()}

    wb = openpyxl.Workbook()

    # Sheet 1: Summary
    ws_sum = wb.active
    ws_sum.title = "Checks Summary"
    ws_sum.views.sheetView[0].showGridLines = True

    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    title_font = Font(name="Segoe UI", size=14, bold=True, color="0F172A")
    regular_font = Font(name="Segoe UI", size=10)
    bold_font = Font(name="Segoe UI", size=10, bold=True)

    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    err_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
    warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    info_fill = PatternFill(start_color="E0F2FE", end_color="E0F2FE", fill_type="solid")

    ws_sum.cell(row=1, column=1, value=f"BIM Data Quality Checks — {proj_name}").font = title_font
    ws_sum.cell(row=2, column=1, value=f"Generated on: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S UTC')}").font = regular_font

    summary = get_checks_summary(project_id, db)
    ws_sum.cell(row=4, column=1, value="Severity").font = header_font
    ws_sum.cell(row=4, column=1).fill = header_fill
    ws_sum.cell(row=4, column=2, value="Count").font = header_font
    ws_sum.cell(row=4, column=2).fill = header_fill

    rows_data = [
        ("Total Issues", summary["total_issues"]),
        ("Errors", summary["errors"]),
        ("Warnings", summary["warnings"]),
        ("Info / Reports", summary["info"]),
    ]
    for r_idx, (sev, cnt) in enumerate(rows_data, start=5):
        ws_sum.cell(row=r_idx, column=1, value=sev).font = bold_font
        ws_sum.cell(row=r_idx, column=2, value=cnt).font = regular_font
        if sev == "Errors":
            ws_sum.cell(row=r_idx, column=1).fill = err_fill
        elif sev == "Warnings":
            ws_sum.cell(row=r_idx, column=1).fill = warn_fill
        elif sev == "Info / Reports":
            ws_sum.cell(row=r_idx, column=1).fill = info_fill

    # By Rule summary
    start_rule_row = 11
    ws_sum.cell(row=start_rule_row, column=1, value="Rule Name").font = header_font
    ws_sum.cell(row=start_rule_row, column=1).fill = header_fill
    ws_sum.cell(row=start_rule_row, column=2, value="Issue Count").font = header_font
    ws_sum.cell(row=start_rule_row, column=2).fill = header_fill

    for idx, (r_name, count) in enumerate(summary["by_rule"].items(), start=start_rule_row + 1):
        ws_sum.cell(row=idx, column=1, value=r_name).font = regular_font
        ws_sum.cell(row=idx, column=2, value=count).font = regular_font

    # Sheet 2: Detailed Issues
    ws_det = wb.create_sheet(title="Issues List")
    ws_det.views.sheetView[0].showGridLines = True

    columns = [
        "Issue ID", "Severity", "Rule ID", "Rule Name",
        "Model File", "Element Class", "Global ID", "Element Name", "Message"
    ]
    for col_idx, col_name in enumerate(columns, start=1):
        cell = ws_det.cell(row=1, column=col_idx, value=col_name)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="left", vertical="center")

    for row_idx, r in enumerate(results, start=2):
        ws_det.cell(row=row_idx, column=1, value=r.id).font = regular_font
        sev_cell = ws_det.cell(row=row_idx, column=2, value=r.severity.upper())
        sev_cell.font = bold_font
        if r.severity == "error":
            sev_cell.fill = err_fill
        elif r.severity == "warning":
            sev_cell.fill = warn_fill
        else:
            sev_cell.fill = info_fill

        ws_det.cell(row=row_idx, column=3, value=r.rule_id).font = regular_font
        ws_det.cell(row=row_idx, column=4, value=r.rule_name).font = regular_font
        ws_det.cell(row=row_idx, column=5, value=models.get(r.model_id, "Project-wide") if r.model_id else "Project-wide").font = regular_font
        ws_det.cell(row=row_idx, column=6, value=r.element_class or "").font = regular_font
        ws_det.cell(row=row_idx, column=7, value=r.element_global_id or "").font = regular_font
        ws_det.cell(row=row_idx, column=8, value=r.element_name or "").font = regular_font
        ws_det.cell(row=row_idx, column=9, value=r.message).font = regular_font

    # Auto-fit column widths
    for sheet in [ws_sum, ws_det]:
        for col in sheet.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val = str(cell.value or "")
                if len(val) > max_len:
                    max_len = len(val)
            sheet.column_dimensions[col_letter].width = min(max(max_len + 3, 12), 60)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
