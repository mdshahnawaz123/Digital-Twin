"""S1c: rooms without an area property get their floor area from the IFC geometry (a large project: 45% of rooms)."""
from pathlib import Path

import app.unit_rules as rules
from app.models import ModelFile
from app.sample_generator import generate_all_samples


def test_space_floor_area_from_geometry_matches_the_polygon(tmp_path):
    samples = generate_all_samples(tmp_path / "samples")
    a = samples["A"]
    spaces = [e for e in a["elements"] if e.get("ifc_type") == "IfcSpace"]
    m = ModelFile(id=99901, project_id=1, name="A", filename="a.ifc", ifc_path=str(Path(a["filepath"]).resolve()),
                  sha256="s1c-area-test")
    geo = rules.space_geometry(m, [s["global_id"] for s in spaces])
    assert len(geo) == len(spaces)
    # sample A: two rooms per storey, polygons 6.75 m x 9.5 m = 64.125 m² each
    for s in spaces:
        _x, _y, area, _w, _d, _n = geo[s["global_id"]]
        assert abs(area - 64.125) / 64.125 < 0.01, (s["name"], area)
    # cached: a second call does not need the IFC any more
    m.ifc_path = "does-not-exist.ifc"
    assert rules.space_geometry(m, [spaces[0]["global_id"]])[spaces[0]["global_id"]][2] == geo[spaces[0]["global_id"]][2]


def test_unit_areas_are_filled_from_geometry_when_the_property_is_missing(monkeypatch):
    from tests.test_s1_unit_rules import ROOMS, _seed
    from app.database import get_session_factory
    from app.models import PropertyRecord, Unit
    from app.unit_register import build_unit_register

    monkeypatch.setattr(rules, "space_centroids", lambda model, gids: {g: ROOMS[g][6] for g in gids if g in ROOMS})
    monkeypatch.setattr(rules, "space_geometry", lambda model, gids: {g: (0.0, 0.0, 33.0, 5.0, 6.6, 24) for g in gids})
    pid = _seed()
    db = get_session_factory()()
    try:
        # remove the area property of one room of T9-03-001 (as on most a large project's tower rooms)
        db.query(PropertyRecord).filter(PropertyRecord.global_id == "F3_BED1", PropertyRecord.name == "Area").delete()
        db.commit()
        build_unit_register(db, pid)
        u = db.query(Unit).filter(Unit.project_id == pid, Unit.unit_key == "T9-03-001").one()
        assert u.internal_area == 30.0 + 33.0 and u.balcony_area == 6.0
        assert u.source_note.endswith("· area from geometry")
    finally:
        db.close()


def test_placeholder_boxes_give_area_unknown_not_a_made_up_area(monkeypatch):
    """a large project's tower: unbounded Revit rooms have no Area and are exported as identical 2.54 x 2.91 m boxes."""
    from tests.test_s1_unit_rules import ROOMS, _seed
    from app.database import get_session_factory
    from app.models import PropertyRecord, Unit
    from app.unit_register import build_unit_register

    monkeypatch.setattr(rules, "space_centroids", lambda model, gids: {g: ROOMS[g][6] for g in gids if g in ROOMS})
    monkeypatch.setattr(rules, "space_geometry", lambda model, gids: {g: (0.0, 0.0, 7.39, 2.54, 2.91, 8) for g in gids})
    pid = _seed()
    db = get_session_factory()()
    try:
        # no room of the explicit units has an area property (5 rooms -> the shared box is a placeholder)
        db.query(PropertyRecord).filter(PropertyRecord.name == "Area",
                                        PropertyRecord.global_id.in_(["F3_LIV1", "F3_BED1", "F3_LIV2", "F4_LIV1", "F4_BED1"])).delete()
        db.commit()
        build_unit_register(db, pid)
        u = db.query(Unit).filter(Unit.project_id == pid, Unit.unit_key == "T9-03-001").one()
        assert u.internal_area == 0.0 and u.total_area == 0.0 and u.balcony_area == 6.0  # balcony keeps its real area
        assert "area unknown: 2 of 3 rooms have no area in the model" in u.source_note
    finally:
        db.close()
