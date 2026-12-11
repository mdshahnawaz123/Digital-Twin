"""Extraction accuracy (2026-11-13): type properties are inherited by the occurrences (the element's own value wins),
enumerated values are read, and classification references (Uniclass etc.) become a "Classification" property set.
Seen on real IFCs: type parameters and classification codes were in the file but not in the store."""
from pathlib import Path

import ifcopenshell
import ifcopenshell.api
import ifcopenshell.guid

from app.database import get_session_factory
from app.models import Element, ModelFile, Project, PropertyRecord
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


def _props(db, mid, gid):
    return {(p.pset, p.name): (p.value_text, p.value_num)
            for p in db.query(PropertyRecord).filter(PropertyRecord.model_id == mid, PropertyRecord.global_id == gid)}


def test_type_properties_enumerations_and_classification(tmp_path):
    src = Path(generate_all_samples(tmp_path / "s")["A"]["filepath"])
    f = ifcopenshell.open(str(src))
    walls = f.by_type("IfcWall")[:3]
    wtype = ifcopenshell.api.run("root.create_entity", f, ifc_class="IfcWallType", name="Basic Wall: 200mm Block")
    ifcopenshell.api.run("type.assign_type", f, related_objects=walls[:2], relating_type=wtype)
    ps = ifcopenshell.api.run("pset.add_pset", f, product=wtype, name="Identity Data")
    ifcopenshell.api.run("pset.edit_pset", f, pset=ps, properties={"Type Mark": "W1", "Fire Rating": "TYPE 60", "Cost": 125.5})
    own = ifcopenshell.api.run("pset.add_pset", f, product=walls[1], name="Identity Data")
    ifcopenshell.api.run("pset.edit_pset", f, pset=own, properties={"Fire Rating": "OWN 120"})
    # an enumerated value on the third wall
    enum = f.create_entity("IfcPropertyEnumeratedValue", Name="Status", EnumerationValues=[f.create_entity("IfcLabel", "NEW"), f.create_entity("IfcLabel", "EXISTING")])
    eps = f.create_entity("IfcPropertySet", GlobalId=ifcopenshell.guid.new(), Name="Pset_Test", HasProperties=[enum])
    f.create_entity("IfcRelDefinesByProperties", GlobalId=ifcopenshell.guid.new(), RelatedObjects=[walls[2]], RelatingPropertyDefinition=eps)
    # classification: on the type (inherited by its two walls) and directly on the third wall
    cls = ifcopenshell.api.run("classification.add_classification", f, classification="Uniclass 2015")
    ifcopenshell.api.run("classification.add_reference", f, products=[wtype], identification="Ss_25_10_30", name="Framed wall systems", classification=cls)
    ifcopenshell.api.run("classification.add_reference", f, products=[walls[2]], identification="EF_25_10", name="Walls", classification=cls)
    out = tmp_path / "typed.ifc"
    f.write(str(out))
    gids = [w.GlobalId for w in walls]

    db = get_session_factory()()
    p = Project(name="Typed")
    db.add(p)
    db.commit()
    m = ModelFile(project_id=p.id, name="typed", filename="typed.ifc", ifc_path=str(out), sha256="typed", status="uploaded")
    db.add(m)
    db.commit()
    process_model_job(m.id, db)
    assert db.query(Element).filter(Element.model_id == m.id, Element.global_id.in_(gids)).count() == 3

    a, b, c = (_props(db, m.id, g) for g in gids)
    # wall 1: everything from the type
    assert a[("Identity Data", "Type Mark")] == ("W1", None) and a[("Identity Data", "Fire Rating")][0] == "TYPE 60"
    assert a[("Identity Data", "Cost")] == ("125.5", 125.5)
    # wall 2: its own Fire Rating wins, the rest is inherited; exactly one value per property
    assert b[("Identity Data", "Fire Rating")][0] == "OWN 120" and b[("Identity Data", "Type Mark")][0] == "W1"
    n = db.query(PropertyRecord).filter(PropertyRecord.model_id == m.id, PropertyRecord.global_id == gids[1],
                                        PropertyRecord.pset == "Identity Data", PropertyRecord.name == "Fire Rating").count()
    assert n == 1
    # wall 3: no type, an enumerated value, its own classification
    assert ("Identity Data", "Type Mark") not in c and c[("Pset_Test", "Status")][0] == "NEW, EXISTING"
    assert c[("Classification", "Uniclass 2015 code")][0] == "EF_25_10" and c[("Classification", "Uniclass 2015 title")][0] == "Walls"
    # classification on the type reaches its occurrences
    assert a[("Classification", "Uniclass 2015 code")][0] == "Ss_25_10_30" == b[("Classification", "Uniclass 2015 code")][0]
    db.close()


def test_reread_picks_up_new_data_and_replaces_rows(tmp_path):
    """POST /api/models/{id}/reprocess reads the IFC again: rows are replaced, not doubled."""
    from fastapi.testclient import TestClient

    from app.main import app
    from app.models import Job

    src = Path(generate_all_samples(tmp_path / "s")["A"]["filepath"])
    db = get_session_factory()()
    p = Project(name="Again")
    db.add(p)
    db.commit()
    m = ModelFile(project_id=p.id, name="a", filename="a.ifc", ifc_path=str(src), sha256="again", status="uploaded")
    db.add(m)
    db.commit()
    process_model_job(m.id, db)
    before = db.query(PropertyRecord).filter(PropertyRecord.model_id == m.id).count()
    mid = m.id
    db.close()
    c = TestClient(app)
    assert c.post(f"/api/models/{mid}/reprocess").json() == {"queued": True}
    assert c.post(f"/api/models/{mid}/reprocess").json() == {"queued": False}   # already queued
    db = get_session_factory()()
    assert db.get(ModelFile, mid).status == "uploaded"
    job = db.query(Job).filter(Job.model_id == mid, Job.kind == "process_ifc", Job.status == "queued").one()
    process_model_job(mid, db)
    job.status = "completed"
    db.commit()
    assert db.get(ModelFile, mid).status == "ready"
    assert db.query(PropertyRecord).filter(PropertyRecord.model_id == mid).count() == before
    db.close()
    assert c.post("/api/models/999999/reprocess").status_code == 404
