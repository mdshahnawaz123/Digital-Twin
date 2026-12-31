"""What an IFC file of ArchiTwin Concept holds besides homes: parking bays (IfcSpace) and a roof level (31 December 2026).
Before, the Hub counted each bay as a home and the roof as a storey."""
from app.data_health import calculate_data_health
from app.database import get_session_factory
from app.drift import live_level_buildings
from app.models import Element, ModelFile, Project, PropertyRecord, SpatialStructure, Unit
from app.unit_register import build_unit_register
from app.bim_checks import run_bim_quality_checks


def _model(db, spaces):
    p = Project(name="Counting")
    db.add(p)
    db.commit()
    m = ModelFile(project_id=p.id, name="T", filename="t.ifc", ifc_path="x.ifc", sha256="1" * 64, status="ready", is_latest=True)
    db.add(m)
    db.commit()
    for i, (name, props) in enumerate(spaces):
        gid = f"G{i:021d}"
        db.add(Element(model_id=m.id, global_id=gid, express_id=i + 1, ifc_type="IfcSpace", name=name, storey="Level 0", building="Tower"))
        db.add(SpatialStructure(model_id=m.id, global_id=gid, kind="space", name=name))
        for (pset, prop), v in props.items():
            db.add(PropertyRecord(model_id=m.id, global_id=gid, pset=pset, name=prop, value_text=str(v), value_num=v if isinstance(v, float) else None))
    db.commit()
    return p.id, m.id


def test_parking_bays_are_not_homes():
    db = get_session_factory()()
    try:
        home = {("Siteform_Unit", "UnitId"): "B1-L00-U001", ("Pset_SpaceCommon", "Reference"): "B1-L00-U001", ("Pset_SpaceCommon", "NetFloorArea"): 72.0}
        bay = {("REA_Parking", "Level"): "Basement 1", ("REA_Parking", "BayWidth"): 2.5}
        pid, _ = _model(db, [("1 Bed U1", home), ("Bay B1-001", bay), ("Bay B2-001", bay), ("Surface bay 1", bay)])
        assert build_unit_register(db, pid)["explicit_count"] == 1
        assert [u.unit_key for u in db.query(Unit).filter(Unit.project_id == pid)] == ["B1-L00-U001"]
        h = calculate_data_health(db, pid)[0]
        assert h["rooms_count"] == 1 and h["rooms_with_unit_number_pct"] == 100.0 and h["revit_areas_count"] == 0
        assert "duplicate_space_number" not in {r.rule_id for r in run_bim_quality_checks(pid, db)}      # bay 001 of two basements
    finally:
        db.close()


def test_a_roof_level_is_no_storey_but_a_floor_under_it_named_roof_is():
    db = get_session_factory()()
    try:
        pid, mid = _model(db, [])
        for b, levels in {"A": [("Level 0", 0.0), ("Level 1", 3.2), ("Roof", 6.4)], "C": [("Level 0", 0.0), ("Roof terrace", 3.2), ("Level 2", 6.4)]}.items():
            db.add(SpatialStructure(model_id=mid, global_id=b * 22, kind="building", name=b))
            for i, (n, z) in enumerate(levels):
                db.add(SpatialStructure(model_id=mid, global_id=f"{b}{i:021d}", kind="storey", name=n, elevation=z, parent_global_id=b * 22))
        db.commit()
        assert live_level_buildings(db, pid) == {"A": {"storeys": 2, "top_level": 3.2}, "C": {"storeys": 3, "top_level": 6.4}}
    finally:
        db.close()
