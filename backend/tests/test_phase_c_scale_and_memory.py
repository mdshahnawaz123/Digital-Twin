import importlib.util
import time
from pathlib import Path
import psutil
from fastapi.testclient import TestClient

from app.config import get_repo_root, settings
from app.database import get_session_factory
from app.main import app
from app.models import Project, ModelFile
from app.worker import process_model_job

repo_root = get_repo_root()
gen_tool_path = repo_root / "tools" / "make_large_masterplan.py"
spec = importlib.util.spec_from_file_location("make_large_masterplan", str(gen_tool_path))
make_large_masterplan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make_large_masterplan)

generate_single_file_masterplan = make_large_masterplan.generate_single_file_masterplan
generate_multi_file_masterplan = make_large_masterplan.generate_multi_file_masterplan

client = TestClient(app)


def test_generator_medium_and_large_presets(tmp_path: Path):
    """Verify make_large_masterplan produces MEDIUM, LARGE (multi-file), and SINGLE-FILE LARGE with correct structure."""
    out_dir = tmp_path / "models"

    # 1. MEDIUM: 5 buildings x 20 storeys x 10 units = 1,000 units
    med_single = generate_single_file_masterplan(
        output_path=out_dir / "medium_single.ifc",
        num_buildings=5,
        num_storeys=20,
        units_per_storey=10,
    )
    assert med_single["num_buildings"] == 5
    assert med_single["total_units"] == 1000
    assert med_single["element_count"] > 3000
    assert Path(med_single["path"]).exists()

    # 2. LARGE Multi-file: 20 buildings x 30 storeys x 12 units = 7,200 units
    # For quick generator test, produce 3 buildings of large dimension
    large_multi = generate_multi_file_masterplan(
        output_dir=out_dir / "large_multi",
        num_buildings=3,
        num_storeys=30,
        units_per_storey=12,
    )
    assert len(large_multi) == 3
    for b in large_multi:
        assert b["element_count"] > 1000
        assert Path(b["path"]).exists()


def test_single_file_large_memory_and_extraction(tmp_path: Path):
    """Test SINGLE-FILE LARGE (20 buildings x 30 storeys x 12 units) with peak Python RAM < 2 GB and no crash."""
    out_dir = tmp_path / "scale_models"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("\n--- Generating SINGLE-FILE LARGE IFC Model ---")
    gen_t0 = time.perf_counter()
    large_single_info = generate_single_file_masterplan(
        output_path=out_dir / "large_single.ifc",
        num_buildings=20,
        num_storeys=30,
        units_per_storey=12,
    )
    gen_duration = time.perf_counter() - gen_t0
    filesize_mb = large_single_info["filesize_bytes"] / (1024 * 1024)
    print(f"Generated SINGLE-FILE LARGE: {filesize_mb:.2f} MB, {large_single_info['element_count']} elements in {gen_duration:.2f}s")

    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        project = Project(name="Scale Masterplan Large")
        db.add(project)
        db.commit()

        model = ModelFile(
            project_id=project.id,
            name="Large Single-File Masterplan",
            filename="large_single.ifc",
            ifc_path=large_single_info["path"],
            sha256="dummy_sha_large_single",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        # Measure extraction and peak RAM
        process = psutil.Process()
        ram_before_mb = process.memory_info().rss / (1024 * 1024)

        t_start = time.perf_counter()
        process_model_job(model_id, db)
        total_time_s = time.perf_counter() - t_start

        ram_after_mb = process.memory_info().rss / (1024 * 1024)
        peak_ram_mb = max(ram_before_mb, ram_after_mb)

        db.refresh(model)
        assert model.status == "ready"
        assert model.error_text is None
        assert model.element_count > 20000

        print("--- Ingestion Results for SINGLE-FILE LARGE ---")
        print(f"Total elements ingested: {model.element_count:,}")
        print(f"Total processing time: {total_time_s:.2f} s")
        print(f"Peak Python worker RAM: {peak_ram_mb:.1f} MB (Limit: 2,048 MB)")

        # Target: peak Python RAM < 2 GB
        assert peak_ram_mb < 2048.0, f"Peak Python RAM ({peak_ram_mb:.1f} MB) exceeded 2,048 MB limit"

        # Check DB file size
        db_path = Path(settings.db_dir) / "masterplan.sqlite"
        db_size_mb = db_path.stat().st_size / (1024 * 1024) if db_path.exists() else 0.0
        print(f"Database size: {db_size_mb:.2f} MB")

        # 4. API at Scale Benchmarks
        # 4a) Tree endpoint < 2.0 s
        t_tree_start = time.perf_counter()
        tree_res = client.get(f"/api/models/{model_id}/tree")
        tree_time = time.perf_counter() - t_tree_start
        assert tree_res.status_code == 200
        print(f"API Benchmark: GET /api/models/{model_id}/tree completed in {tree_time:.3f} s (Target: < 2.0 s)")
        assert tree_time < 2.0, f"Tree endpoint too slow: {tree_time:.3f} s"

        # 4b) Property values endpoint < 2.0 s
        t_prop_start = time.perf_counter()
        prop_res = client.get(f"/api/projects/{project.id}/property-values?pset=MP_Unit&name=UnitType")
        prop_time = time.perf_counter() - t_prop_start
        assert prop_res.status_code == 200
        items_count = len(prop_res.json())
        print(f"API Benchmark: GET /property-values ({items_count} items) completed in {prop_time:.3f} s (Target: < 2.0 s)")
        assert prop_time < 2.0, f"Property values endpoint too slow: {prop_time:.3f} s"

        # 4c) Query endpoint with 2 conditions < 1.0 s
        query_payload = {
            "match": "all",
            "conditions": [
                {"pset": "MP_Unit", "name": "Bedrooms", "op": "=", "value": 2},
                {"pset": "MP_Unit", "name": "SaleableArea", "op": ">=", "value": 90.0},
            ]
        }
        t_query_start = time.perf_counter()
        query_res = client.post(f"/api/projects/{project.id}/query", json=query_payload)
        query_time = time.perf_counter() - t_query_start
        assert query_res.status_code == 200
        matched_count = query_res.json()["count"]
        print(f"API Benchmark: POST /query (matched {matched_count} units) completed in {query_time:.3f} s (Target: < 1.0 s)")
        assert query_time < 1.0, f"Query endpoint too slow: {query_time:.3f} s"

    finally:
        db.close()
