"""IDS (buildingSMART Information Delivery Specification): parsing, checking against extracted model data,
honest 'not checked' for facets Masterplan Twin does not keep, API, roles and the Excel report."""
import io

import pytest
from openpyxl import load_workbook

from tests.test_handover import _c, hp  # noqa: F401  (fixture)
from app.database import get_session_factory
from app.ids import IdsError, check, parse_ids
from app.models import PropertyRecord

HEAD = '<?xml version="1.0" encoding="UTF-8"?><ids xmlns="http://standards.buildingsmart.org/IDS" xmlns:xs="http://www.w3.org/2001/XMLSchema">'
INFO = '<info><title>Client EIR</title><author>bim@example.com</author></info>'


def ids(*specs: str) -> bytes:
    return (HEAD + INFO + "<specifications>" + "".join(specs) + "</specifications></ids>").encode()


def spec(name, applicability, requirements="", min_occurs="0", max_occurs="unbounded"):
    return (f'<specification name="{name}" ifcVersion="IFC4"><applicability minOccurs="{min_occurs}" maxOccurs="{max_occurs}">'
            f'{applicability}</applicability><requirements>{requirements}</requirements></specification>')


def ent(name):
    return f"<entity><name><simpleValue>{name}</simpleValue></name></entity>"


def prop(pset, base, value="", card="required"):
    v = f"<value>{value}</value>" if value else ""
    return f'<property cardinality="{card}"><propertySet><simpleValue>{pset}</simpleValue></propertySet><baseName><simpleValue>{base}</simpleValue></baseName>{v}</property>'


def _report(hp, xml: bytes):
    db = get_session_factory()()
    try:
        return check(parse_ids(xml), db, hp["project"])
    finally:
        db.close()


def by_name(rep):
    return {s["name"]: s for s in rep["specifications"]}


def test_parse_rejects_bad_files():
    for bad, why in ((b"not xml", "Not readable"), (b"<foo/>", "not an IDS"),
                     (HEAD.encode() + INFO.encode() + b"</ids>", "no specifications"),
                     (b'<!DOCTYPE x [<!ENTITY a "b">]><ids/>', "DOCTYPE")):
        with pytest.raises(IdsError) as e:
            parse_ids(bad)
        assert why in str(e.value)
    with pytest.raises(IdsError):
        parse_ids(ids(spec("bad pattern", ent("IFCDOOR"), '<attribute><name><simpleValue>Name</simpleValue></name><value><xs:restriction base="xs:string"><xs:pattern value="[unclosed"/></xs:restriction></value></attribute>')))


def test_checks_against_model_data(hp):
    db = get_session_factory()()
    try:  # one pump gets a flow rate, the door gets a fire rating
        db.add_all([PropertyRecord(model_id=hp["model"], global_id="PUMP0000000000000000001", pset="Pset_PumpTypeCommon", name="FlowRate", value_num=2.5),
                    PropertyRecord(model_id=hp["model"], global_id="DOOR0000000000000000001", pset="Pset_DoorCommon", name="FireRating", value_text="60"),
                    PropertyRecord(model_id=hp["model"], global_id="DOOR0000000000000000001", pset="Classification", name="Uniclass 2015 code", value_text="Pr_30_59_24_29")])
        db.commit()
    finally:
        db.close()
    xml = ids(
        spec("Pumps have a manufacturer", ent("IFCPUMP"), prop("Pset_ManufacturerTypeInformation", "Manufacturer", "<simpleValue>Grundfos</simpleValue>")),
        spec("Pumps have a flow rate", ent("IFCPUMP"), prop("Pset_PumpTypeCommon", "FlowRate")),
        spec("Door fire rating 30-120", ent("IFCDOOR"), prop("Pset_DoorCommon", "FireRating",
             '<xs:restriction base="xs:double"><xs:minInclusive value="30"/><xs:maxInclusive value="120"/></xs:restriction>')),
        spec("Doors classified in Uniclass", ent("IFCDOOR"), '<classification><value><xs:restriction base="xs:string"><xs:pattern value="Pr_30_59_.*"/></xs:restriction></value><system><simpleValue>Uniclass 2015</simpleValue></system></classification>'),
        spec("Walls named", ent("IFCWALL"), '<attribute><name><simpleValue>Name</simpleValue></name></attribute>'),
        spec("No proxies allowed", ent("IFCBUILDINGELEMENTPROXY"), "", min_occurs="0", max_occurs="0"),
        spec("Required: chillers exist", ent("IFCCHILLER"), "", min_occurs="1"),
        spec("Pumps must not carry Cost", ent("IFCPUMP"), prop("Other", "Cost", card="prohibited")),
        spec("Pump predefined type", '<entity><name><simpleValue>IFCPUMP</simpleValue></name><predefinedType><simpleValue>CIRCULATOR</simpleValue></predefinedType></entity>'),
        spec("Pumps contained in a storey", ent("IFCPUMP"), '<partOf relation="IFCRELAGGREGATES"><entity><name><simpleValue>IFCELEMENTASSEMBLY</simpleValue></name></entity></partOf>'),
    )
    rep = _report(hp, xml)
    s = by_name(rep)
    assert s["Pumps have a manufacturer"]["status"] == "pass" and s["Pumps have a manufacturer"]["applicable"] == 2
    fr = s["Pumps have a flow rate"]
    assert fr["status"] == "fail" and fr["failed"] == 1 and fr["failures"][0]["global_id"] == "PUMP0000000000000000002"
    assert "property missing" in fr["failures"][0]["reasons"][0]
    assert s["Door fire rating 30-120"]["status"] == "pass"
    assert s["Doors classified in Uniclass"]["status"] == "pass"
    assert s["Walls named"]["status"] == "pass" and s["Walls named"]["applicable"] >= 1
    # IDS 1.0: exact class, so IFCWALL does not include IfcWallStandardCase
    assert all(f["ifc_type"].upper() == "IFCWALL" for f in s["Walls named"]["failures"])
    assert s["Required: chillers exist"]["status"] == "fail" and "no element" in s["Required: chillers exist"]["notes"][0]
    assert s["Pumps must not carry Cost"]["status"] == "fail" and s["Pumps must not carry Cost"]["failed"] == 2
    # not kept in Masterplan Twin: never a pass
    for n in ("Pump predefined type", "Pumps contained in a storey"):
        assert s[n]["status"] == "not_checked" and s[n]["not_checked"] and s[n]["passed"] is None
    assert rep["totals"]["not_checked"] == 2 and rep["totals"]["pass"] + rep["totals"]["fail"] == 8
    assert "not the buildingSMART reference tool" in rep["method"].lower() or "Not the buildingSMART" in rep["method"]


def test_ids_api_roles_and_excel(hp):
    pid = hp["project"]
    ed, eh = _c(hp, "editor")
    vw, vh = _c(hp, "viewer")
    xml = ids(spec("Pumps have a manufacturer", ent("IFCPUMP"), prop("Pset_ManufacturerTypeInformation", "Manufacturer")))
    assert vw.post(f"/api/projects/{pid}/ids", headers=vh, files={"file": ("eir.ids", xml, "application/xml")}).status_code == 403
    assert ed.post(f"/api/projects/{pid}/ids", headers=eh, files={"file": ("eir.txt", xml, "text/plain")}).status_code == 400
    assert ed.post(f"/api/projects/{pid}/ids", headers=eh, files={"file": ("bad.ids", b"<x/>", "application/xml")}).status_code == 400
    r = ed.post(f"/api/projects/{pid}/ids", headers=eh, files={"file": ("eir.ids", xml, "application/xml")})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["title"] == "Client EIR" and d["specification_count"] == 1
    assert [x["id"] for x in vw.get(f"/api/projects/{pid}/ids").json()] == [d["id"]]
    rep = vw.get(f"/api/projects/{pid}/ids/{d['id']}/report").json()
    assert rep["totals"] == {"pass": 1, "fail": 0, "not_checked": 0}
    x = vw.get(f"/api/projects/{pid}/ids/{d['id']}/report.xlsx")
    assert x.status_code == 200
    wb = load_workbook(io.BytesIO(x.content), read_only=True)
    assert wb.sheetnames == ["Specifications", "Failures"]
    assert vw.get(f"/api/projects/{pid + 999}/ids/{d['id']}/report").status_code in (403, 404)
    assert vw.delete(f"/api/projects/{pid}/ids/{d['id']}", headers=vh).status_code == 403
    assert ed.delete(f"/api/projects/{pid}/ids/{d['id']}", headers=eh).status_code == 200
    assert vw.get(f"/api/projects/{pid}/ids").json() == []


def test_reference_check_with_ifctester(hp):
    """IfcTester reads the IFC file itself: facets Masterplan Twin's reader cannot check are checked, not skipped."""
    pytest.importorskip("ifctester")
    pid = hp["project"]
    ed, eh = _c(hp, "editor")
    vw, _vh = _c(hp, "viewer")
    xml = ids(
        spec("Walls named", ent("IFCWALL"), '<attribute><name><simpleValue>Name</simpleValue></name></attribute>'),
        spec("Walls have a made-up property", ent("IFCWALL"), prop("Pset_WallCommon", "NoSuchProperty")),
        spec("Wall predefined type", '<entity><name><simpleValue>IFCWALL</simpleValue></name><predefinedType><simpleValue>NOTDEFINED</simpleValue></predefinedType></entity>'),
    )
    d = ed.post(f"/api/projects/{pid}/ids", headers=eh, files={"file": ("eir.ids", xml, "application/xml")}).json()
    assert vw.get(f"/api/projects/{pid}").status_code == 200
    lst = vw.get(f"/api/projects/{pid}/ids").json()
    assert lst[0]["reference_engine"].startswith("IfcTester")
    own = vw.get(f"/api/projects/{pid}/ids/{d['id']}/report").json()
    ref = vw.get(f"/api/projects/{pid}/ids/{d['id']}/report?engine=reference").json()
    assert ref["engine"].startswith("IfcTester") and ref["models"] and not ref["skipped"]
    o, r = by_name(own), by_name(ref)
    assert o["Walls named"]["status"] == r["Walls named"]["status"] == "pass"
    # the same walls, except the one the fixture added to the database only (WALL…009 is not in the IFC file)
    assert r["Walls named"]["applicable"] == o["Walls named"]["applicable"] - 1
    assert r["Walls have a made-up property"]["status"] == "fail" and r["Walls have a made-up property"]["failed"] >= 1
    assert o["Wall predefined type"]["status"] == "not_checked"            # Masterplan Twin keeps no PredefinedType
    assert r["Wall predefined type"]["status"] in ("pass", "fail")         # IfcTester checks it on the file
    assert vw.get(f"/api/projects/{pid}/ids/{d['id']}/report.xlsx?engine=reference").status_code == 200
    assert vw.get(f"/api/projects/{pid}/ids/{d['id']}/report?engine=other").status_code == 422
