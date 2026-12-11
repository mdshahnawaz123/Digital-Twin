from typing import Dict, Any, List
from sqlalchemy.orm import Session
from sqlalchemy import func, distinct
from app.models import Element, PropertyRecord, LiveValue, ModelFile
from app.config import settings


def build_project_catalogue(db: Session, project_id: int) -> Dict[str, Any]:
    """
    Builds a grounded metadata catalogue for the project.
    Respects settings.llm_send_values:
    - If False: contains only pset/name/type and IFC classes (no text values, no min/max),
      and live-data values are never sent.
    """
    send_values = settings.llm_send_values

    # 1. Distinct IFC classes present in project
    ifc_classes_rows = (
        db.query(Element.ifc_type)
        .join(ModelFile, Element.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id)
        .distinct()
        .all()
    )
    ifc_classes = sorted([r[0] for r in ifc_classes_rows if r[0]])

    # 2. Properties from IFC models (PropertyRecord)
    prop_meta_rows = (
        db.query(
            PropertyRecord.pset,
            PropertyRecord.name,
            func.count(distinct(PropertyRecord.global_id)),
            func.count(PropertyRecord.value_num),
            func.count(PropertyRecord.value_text),
        )
        .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
        .filter(ModelFile.project_id == project_id)
        .group_by(PropertyRecord.pset, PropertyRecord.name)
        .all()
    )

    properties: List[Dict[str, Any]] = []

    for pset, name, elem_count, num_cnt, text_cnt in prop_meta_rows:
        prop_type = "numeric" if (num_cnt or 0) >= (text_cnt or 0) and (num_cnt or 0) > 0 else "text"
        if send_values:
            prop_info: Dict[str, Any] = {
                "pset": pset,
                "name": name,
                "type": prop_type,
                "element_count": elem_count,
            }
            if prop_type == "numeric":
                min_max = (
                    db.query(func.min(PropertyRecord.value_num), func.max(PropertyRecord.value_num))
                    .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
                    .filter(
                        ModelFile.project_id == project_id,
                        PropertyRecord.pset == pset,
                        PropertyRecord.name == name,
                    )
                    .first()
                )
                if min_max and min_max[0] is not None:
                    prop_info["min"] = min_max[0]
                    prop_info["max"] = min_max[1]
            else:
                distinct_rows = (
                    db.query(PropertyRecord.value_text, func.count(PropertyRecord.id))
                    .join(ModelFile, PropertyRecord.model_id == ModelFile.id)
                    .filter(
                        ModelFile.project_id == project_id,
                        PropertyRecord.pset == pset,
                        PropertyRecord.name == name,
                        PropertyRecord.value_text.isnot(None),
                    )
                    .group_by(PropertyRecord.value_text)
                    .order_by(func.count(PropertyRecord.id).desc())
                    .limit(21)
                    .all()
                )
                is_complete = len(distinct_rows) <= 20
                prop_info["distinct_values"] = [{"value": v[0], "count": v[1]} for v in distinct_rows[:20]]
                prop_info["distinct_values_complete"] = is_complete
        else:
            prop_info = {
                "pset": pset,
                "name": name,
                "type": prop_type,
            }

        properties.append(prop_info)

    # 3. Live properties (LiveValue)
    # When send_values is False, catalogue contains only pset/name/type and live-data values are never sent
    live_meta_rows = (
        db.query(
            LiveValue.field,
            func.count(distinct(LiveValue.global_id)),
            func.count(LiveValue.value_num),
            func.count(LiveValue.value_text),
        )
        .filter(LiveValue.project_id == project_id)
        .group_by(LiveValue.field)
        .all()
    )
    for field, elem_count, num_cnt, text_cnt in live_meta_rows:
        prop_type = "numeric" if (num_cnt or 0) >= (text_cnt or 0) and (num_cnt or 0) > 0 else "text"
        if send_values:
            prop_info = {
                "pset": "Live",
                "name": field,
                "type": prop_type,
                "element_count": elem_count,
            }
            if prop_type == "numeric":
                min_max = (
                    db.query(func.min(LiveValue.value_num), func.max(LiveValue.value_num))
                    .filter(LiveValue.project_id == project_id, LiveValue.field == field)
                    .first()
                )
                if min_max and min_max[0] is not None:
                    prop_info["min"] = min_max[0]
                    prop_info["max"] = min_max[1]
            else:
                distinct_rows = (
                    db.query(LiveValue.value_text, func.count(LiveValue.id))
                    .filter(
                        LiveValue.project_id == project_id,
                        LiveValue.field == field,
                        LiveValue.value_text.isnot(None),
                    )
                    .group_by(LiveValue.value_text)
                    .order_by(func.count(LiveValue.id).desc())
                    .limit(21)
                    .all()
                )
                is_complete = len(distinct_rows) <= 20
                prop_info["distinct_values"] = [{"value": v[0], "count": v[1]} for v in distinct_rows[:20]]
                prop_info["distinct_values_complete"] = is_complete
        else:
            prop_info = {
                "pset": "Live",
                "name": field,
                "type": prop_type,
            }
        properties.append(prop_info)

    return {
        "project_id": project_id,
        "ifc_classes": ifc_classes,
        "properties": properties,
    }
