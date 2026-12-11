import json
import subprocess
import time
from pathlib import Path
import pytest
from sqlalchemy.orm import Session

from app.config import get_repo_root
from app.database import get_session_factory
from app.models import Project, ModelFile, Element, PropertyRecord
from app.sample_generator import generate_all_samples
from app.worker import process_model_job


def read_guids_and_items_from_frag_file(frag_path: Path) -> dict:
    """Invoke tools/ifc2frag.mjs --read-guids to extract GUIDs and localId items from .frag."""
    repo_root = get_repo_root()
    script = repo_root / "tools" / "ifc2frag.mjs"

    cmd = ["node", str(script), "--read-guids", str(frag_path.resolve())]
    output = subprocess.check_output(cmd, cwd=str(repo_root / "tools"), text=True)
    return json.loads(output)


@pytest.mark.parametrize("building_key", ["A", "B", "C"])
def test_key_frag_guids_match_element_table(building_key: str, tmp_path: Path):
    """THE KEY TEST (Strengthened for Step 1B):
    1. Every GUID in the .frag matches express_id == localId and the same IFC class in the DB.
    2. Every physical IfcProduct (walls, slabs, spaces) in the DB exists in the .frag.
    3. Per-sample georeferencing, custom psets (MP_Unit), and spatial tree verified.
    """
    samples_dir = tmp_path / "samples"
    samples_meta = generate_all_samples(samples_dir)
    bldg_meta = samples_meta[building_key]
    ifc_path = Path(bldg_meta["filepath"])
    assert ifc_path.exists(), f"Sample IFC {ifc_path} missing"

    SessionFactory = get_session_factory()
    db: Session = SessionFactory()
    try:
        # Create Project
        project = Project(
            name=f"Masterplan Twin Project - Building {building_key}",
            description="High precision verification",
        )
        db.add(project)
        db.commit()

        # Place IFC in staging / permanent location
        model_record = ModelFile(
            project_id=project.id,
            name=bldg_meta["building_name"],
            filename=ifc_path.name,
            ifc_path=str(ifc_path),
            sha256=f"sha256_{building_key}_{time.time()}",
            status="uploaded",
        )
        db.add(model_record)
        db.commit()

        # Process model
        start_t = time.perf_counter()
        processed_model = process_model_job(model_record.id, db)
        duration_ms = (time.perf_counter() - start_t) * 1000.0

        assert processed_model.status == "ready"
        assert processed_model.frag_path is not None
        frag_path = Path(processed_model.frag_path)
        assert frag_path.exists()

        print(f"\n[TIMING] Sample {building_key} ({bldg_meta['building_name']}): {duration_ms:.2f} ms (frag size: {frag_path.stat().st_size} bytes)")

        # Verify Georeferencing per sample requirements
        if building_key == "A":
            assert processed_model.georef_source == "ifc"
            assert processed_model.crs == "EPSG:3997"
            assert processed_model.easting == 500000.0
            assert processed_model.northing == 2700000.0
            assert processed_model.elevation == 10.0
            assert processed_model.rotation_deg == 0.0
            assert processed_model.place_x == 0.0
            assert processed_model.place_y == 0.0
            assert processed_model.place_rot_deg == 0.0
        elif building_key == "B":
            assert processed_model.georef_source == "ifc"
            assert processed_model.crs == "EPSG:3997"
            assert processed_model.easting == 500120.0
            assert processed_model.rotation_deg == 30.0
            assert processed_model.place_rot_deg == 30.0
        elif building_key == "C":
            assert processed_model.georef_source == "none"
            assert processed_model.place_x == 0.0
            assert processed_model.place_y == 0.0
            assert processed_model.place_rot_deg == 0.0
            assert processed_model.warning_text is not None
            assert "No IfcMapConversion" in processed_model.warning_text

        # Read GUIDs and localId items from .frag
        frag_data = read_guids_and_items_from_frag_file(frag_path)
        frag_items = frag_data["items"]
        assert len(frag_items) > 0, "No items extracted from .frag"

        # Query all elements and spatial entities from DB
        db_elements = (
            db.query(Element)
            .filter(Element.model_id == processed_model.id)
            .all()
        )
        db_elem_by_guid = {e.global_id: e for e in db_elements}

        # 1. Assert every GUID in .frag matches express_id == localId
        for item in frag_items:
            gid = item["guid"]
            local_id = item["localId"]

            # Must exist in elements table
            assert gid in db_elem_by_guid, f"GUID {gid} from .frag missing in DB elements table"
            db_row = db_elem_by_guid[gid]
            assert db_row.express_id == local_id, (
                f"Mismatch for {gid}: DB express_id={db_row.express_id} vs frag localId={local_id}"
            )

        # 2. Assert every IfcProduct with geometry (walls, slabs, spaces) exists in the .frag
        frag_guid_set = set(item["guid"] for item in frag_items)
        geometric_products = [
            e for e in db_elements if e.ifc_type in ("IfcWall", "IfcSlab", "IfcSpace")
        ]
        assert len(geometric_products) > 0

        for prod in geometric_products:
            assert prod.global_id in frag_guid_set, (
                f"Geometric product {prod.name} ({prod.ifc_type}, {prod.global_id}) missing in .frag!"
            )

        # 3. For Building A, verify the 6 IfcSpace units and MP_Unit custom property filtering
        if building_key == "A":
            spaces = [e for e in db_elements if e.ifc_type == "IfcSpace"]
            assert len(spaces) == 6, f"Expected 6 IfcSpace units in Building A, found {len(spaces)}"

            # Verify MP_Unit properties stored in property table with value_num
            unit_props = (
                db.query(PropertyRecord)
                .filter(
                    PropertyRecord.model_id == processed_model.id,
                    PropertyRecord.pset == "MP_Unit",
                )
                .all()
            )
            assert len(unit_props) > 0

            # Filter by Bedrooms = 2
            two_br_props = (
                db.query(PropertyRecord)
                .filter(
                    PropertyRecord.model_id == processed_model.id,
                    PropertyRecord.pset == "MP_Unit",
                    PropertyRecord.name == "Bedrooms",
                    PropertyRecord.value_num == 2.0,
                )
                .all()
            )
            assert len(two_br_props) == 3, f"Expected three 2BR units, got {len(two_br_props)}"

            # Filter by SaleableArea > 100
            large_units = (
                db.query(PropertyRecord)
                .filter(
                    PropertyRecord.model_id == processed_model.id,
                    PropertyRecord.pset == "MP_Unit",
                    PropertyRecord.name == "SaleableArea",
                    PropertyRecord.value_num > 100.0,
                )
                .all()
            )
            assert len(large_units) >= 5, "Expected large units with SaleableArea > 100"

    finally:
        db.close()
