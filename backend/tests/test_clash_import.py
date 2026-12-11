"""Navisworks clash report (XML) and clash JSON into Clash issues: elements linked by GlobalId, unknown objects named
not guessed, re-import updates the same issue, Resolved closes it, roles."""
import json

from tests.test_handover import _c, hp  # noqa: F401  (fixture)
from app.clash_import import ClashImportError, parse

XML = """<?xml version="1.0" encoding="UTF-8"?>
<exchange xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" units="m" filename="Federated.nwd">
 <batchtest name="Coordination" internalname="Coordination" units="m">
  <clashtests>
   <clashtest name="MEP vs Doors" test_type="hard" status="ok" tolerance="0.010">
    <clashresults>
     <clashresult name="Clash1" guid="5a1c2f44-1111-4b2b-9c3d-000000000001" href="c1.jpg" status="new" distance="-0.120">
      <description>Hard</description><resultstatus>New</resultstatus>
      <clashpoint><pos3f x="12.5" y="40.25" z="3.1"/></clashpoint>
      <gridlocation>B-4 : Level 1</gridlocation>
      <clashobjects>
       <clashobject><layer>Level 1</layer><pathlink><node>MEP.nwc</node><node>Pump</node></pathlink>
        <smarttags><smarttag><name>Item Name</name><value>Grundfos CR 10</value></smarttag>
                   <smarttag><name>IfcGUID</name><value>PUMP0000000000000000001</value></smarttag></smarttags></clashobject>
       <clashobject><layer>Level 1</layer>
        <objectattribute><name>IFC GUID</name><value>DOOR0000000000000000001</value></objectattribute>
        <smarttags><smarttag><name>Item Name</name><value>Door Single</value></smarttag></smarttags></clashobject>
      </clashobjects>
     </clashresult>
     <clashresult name="Clash2" guid="5a1c2f44-1111-4b2b-9c3d-000000000002" status="active" distance="-0.010">
      <resultstatus>Active</resultstatus>
      <clashobjects>
       <clashobject><objectattribute><name>Element ID</name><value>998877</value></objectattribute>
        <smarttags><smarttag><name>Item Name</name><value>Duct 400x300</value></smarttag></smarttags></clashobject>
       <clashobject><smarttags><smarttag><name>IfcGUID</name><value>PUMP0000000000000000002</value></smarttag></smarttags></clashobject>
      </clashobjects>
     </clashresult>
    </clashresults>
   </clashtest>
  </clashtests>
 </batchtest>
</exchange>"""


def test_parse():
    cs = parse(XML.encode(), "report.xml")
    assert [c.name for c in cs] == ["Clash1", "Clash2"] and cs[0].point == (12.5, 40.25, 3.1)
    assert cs[0].objects[0].guid == "PUMP0000000000000000001" and cs[0].objects[1].guid == "DOOR0000000000000000001"
    assert cs[1].objects[0].element_id == "998877" and cs[1].objects[0].guid is None
    for bad in (b"<x/>", b"not xml", b'<!DOCTYPE x [<!ENTITY a "b">]><exchange/>'):
        try:
            parse(bad, "r.xml")
            raise AssertionError(bad)
        except ClashImportError:
            pass


def test_import_and_reimport(hp):
    pid = hp["project"]
    ed, eh = _c(hp, "editor")
    vw, vh = _c(hp, "viewer")
    def up(c, h, data, name="report.xml"):
        return c.post(f"/api/projects/{pid}/issues/import-clashes", headers=h, files={"file": (name, data, "application/xml")})
    assert up(vw, vh, XML.encode()).status_code == 403
    assert up(ed, eh, XML.encode(), "report.txt").status_code == 400
    r = up(ed, eh, XML.encode())
    assert r.status_code == 200, r.text
    s = r.json()
    assert (s["created"], s["updated"], s["elements_linked"], s["objects_not_found"]) == (2, 0, 3, 1)
    issues = {i["title"]: i for i in vw.get(f"/api/projects/{pid}/issues").json() if i["topic_type"] == "Clash"}
    c1, c2 = issues["MEP vs Doors: Clash1"], issues["MEP vs Doors: Clash2"]
    assert c1["guid"] == "5a1c2f44-1111-4b2b-9c3d-000000000001" and c1["status"] == "open" and c1["priority"] == "high"
    assert {e["global_id"] for e in c1["linked_elements"]} == {"PUMP0000000000000000001", "DOOR0000000000000000001"}
    assert "Clash point (Navisworks coordinates): 12.500, 40.250, 3.100" in c1["description"] and c1["viewpoint_data"] is None
    assert c2["status"] == "in_progress" and "Not found in the latest models: Duct 400x300" in c2["description"]

    # the same report again changes nothing; Clash1 resolved closes the issue (one issue per clash, never a copy)
    assert up(ed, eh, XML.encode()).json()["unchanged"] == 2
    resolved = XML.replace("<resultstatus>New</resultstatus>", "<resultstatus>Resolved</resultstatus>")
    s2 = up(ed, eh, resolved.encode()).json()
    assert (s2["created"], s2["updated"]) == (0, 1)
    after = [i for i in vw.get(f"/api/projects/{pid}/issues").json() if i["topic_type"] == "Clash"]
    assert len(after) == 2
    c1b = next(i for i in after if i["title"].endswith("Clash1"))
    assert c1b["status"] == "closed" and any("Resolved" in c["comment"] for c in c1b["comments"])

    # JSON from a clash tool
    js = {"test": "ST vs AR", "clashes": [{"name": "C-9", "status": "New", "distance": -0.2,
                                           "point": [1, 2, 3], "items": [{"ifc_guid": "WALL0000000000000000009", "name": "Wall"}]}]}
    s3 = up(ed, eh, json.dumps(js).encode(), "clashes.json").json()
    assert s3["created"] == 1 and s3["elements_linked"] == 1
    assert up(ed, eh, json.dumps(js).encode(), "clashes.json").json()["unchanged"] == 1
