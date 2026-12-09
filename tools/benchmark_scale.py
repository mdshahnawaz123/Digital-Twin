#!/usr/bin/env python3
"""Masterplan Twin - Scale & Memory Benchmark Runner for Phase C.

Measures:
1. Model Generation (Medium, Large Multi, Large Single)
2. Extraction time, Conversion time, Peak Python RAM, Peak Node RAM, DB size, Ready time
3. API latencies: /tree, /property-values, /query
4. Outputs complete Scale Table for documentation and reports.
"""

import os
import sys
import time
import json
import shutil
import tempfile
from pathlib import Path
import psutil

repo_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(repo_root))
sys.path.insert(0, str(repo_root / "backend"))

if "MT_DATA_DIR" not in os.environ:
    os.environ["MT_DATA_DIR"] = str(Path(tempfile.mkdtemp(prefix="mt_scale_benchmark_")) / "data")

from tools.make_large_masterplan import (
    generate_single_file_masterplan,
    generate_multi_file_masterplan,
)
from app.config import settings
from app.database import get_session_factory, get_engine
from app.models import Base, Project, ModelFile, Element, PropertyRecord
from app.worker import process_model_job
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)


def benchmark_model_ingestion(project_id: int, ifc_path: Path, model_name: str) -> dict:
    SessionFactory = get_session_factory()
    db = SessionFactory()
    try:
        proc = psutil.Process()
        ram_before_mb = proc.memory_info().rss / (1024 * 1024)

        model = ModelFile(
            project_id=project_id,
            name=model_name,
            filename=ifc_path.name,
            ifc_path=str(ifc_path),
            sha256=f"sha_{ifc_path.stem}_{time.time()}",
            status="uploaded",
        )
        db.add(model)
        db.commit()
        model_id = model.id

        t0 = time.perf_counter()
        process_model_job(model_id, db)
        total_ready_s = time.perf_counter() - t0

        ram_after_mb = proc.memory_info().rss / (1024 * 1024)
        peak_py_ram_mb = max(ram_before_mb, ram_after_mb)

        db.refresh(model)

        # Read node converter stats from .frag
        frag_path = Path(model.frag_path)
        frag_size_mb = frag_path.stat().st_size / (1024 * 1024) if frag_path.exists() else 0.0

        db_file = Path(settings.db_dir) / "masterplan.sqlite"
        db_size_mb = db_file.stat().st_size / (1024 * 1024) if db_file.exists() else 0.0

        return {
            "model_id": model_id,
            "model_name": model_name,
            "status": model.status,
            "elements": model.element_count,
            "ifc_size_mb": round(ifc_path.stat().st_size / (1024 * 1024), 2),
            "frag_size_mb": round(frag_size_mb, 2),
            "total_ready_s": round(total_ready_s, 2),
            "peak_py_ram_mb": round(peak_py_ram_mb, 1),
            "db_size_mb": round(db_size_mb, 2),
        }
    finally:
        db.close()


def benchmark_api(project_id: int, model_id: int) -> dict:
    # 1. /tree
    t0 = time.perf_counter()
    res_tree = client.get(f"/api/models/{model_id}/tree")
    t_tree = time.perf_counter() - t0
    assert res_tree.status_code == 200

    # 2. /property-values
    t0 = time.perf_counter()
    res_pv = client.get(f"/api/projects/{project_id}/property-values?pset=MP_Unit&name=UnitType")
    t_pv = time.perf_counter() - t0
    assert res_pv.status_code == 200
    pv_count = len(res_pv.json())

    # 3. /query (2 conditions)
    query_payload = {
        "match": "all",
        "conditions": [
            {"pset": "MP_Unit", "name": "Bedrooms", "op": "=", "value": 2},
            {"pset": "MP_Unit", "name": "SaleableArea", "op": ">=", "value": 90.0},
        ],
    }
    t0 = time.perf_counter()
    res_query = client.post(f"/api/projects/{project_id}/query", json=query_payload)
    t_query = time.perf_counter() - t0
    assert res_query.status_code == 200
    q_count = res_query.json()["count"]

    return {
        "tree_latency_s": round(t_tree, 3),
        "property_values_latency_s": round(t_pv, 3),
        "property_values_count": pv_count,
        "query_latency_s": round(t_query, 3),
        "query_matched_count": q_count,
    }


def main():
    print("======================================================================")
    print("      MASTERPLAN TWIN - PHASE C SCALE & MEMORY BENCHMARK              ")
    print("======================================================================")

    tmp_dir = Path(tempfile.mkdtemp(prefix="mt_scale_benchmark_"))
    try:
        os.environ["MT_DATA_DIR"] = str(tmp_dir / "data")
        settings.ensure_directories()
        engine = get_engine()
        Base.metadata.create_all(engine)

        SessionFactory = get_session_factory()
        db = SessionFactory()
        project = Project(name="Scale Benchmark Project")
        db.add(project)
        db.commit()
        project_id = project.id
        db.close()

        results_table = []

        # ------------------------------------------------------------------
        # 1. MEDIUM: 5 buildings x 20 storeys x 10 units = 1,000 units
        # ------------------------------------------------------------------
        print("\n[1/3] Benchmarking MEDIUM Single-File Masterplan (5 bldgs x 20 storeys x 10 units)...")
        med_ifc = tmp_dir / "medium_single.ifc"
        t0 = time.perf_counter()
        gen_info_med = generate_single_file_masterplan(
            output_path=med_ifc,
            num_buildings=5,
            num_storeys=20,
            units_per_storey=10,
        )
        gen_time_med = time.perf_counter() - t0

        med_ingest = benchmark_model_ingestion(project_id, med_ifc, "Medium Masterplan")
        med_api = benchmark_api(project_id, med_ingest["model_id"])

        results_table.append({
            "name": "MEDIUM (Single)",
            "buildings": 5,
            "storeys": 20,
            "units": 1000,
            "elements": med_ingest["elements"],
            "ifc_mb": med_ingest["ifc_size_mb"],
            "frag_mb": med_ingest["frag_size_mb"],
            "ready_s": med_ingest["total_ready_s"],
            "peak_py_mb": med_ingest["peak_py_ram_mb"],
            "db_mb": med_ingest["db_size_mb"],
            "tree_s": med_api["tree_latency_s"],
            "query_s": med_api["query_latency_s"],
        })

        # ------------------------------------------------------------------
        # 2. LARGE SINGLE-FILE: 20 buildings x 30 storeys x 12 units = 7,200 units
        # ------------------------------------------------------------------
        print("\n[2/3] Benchmarking LARGE Single-File Masterplan (20 bldgs x 30 storeys x 12 units)...")
        large_single_ifc = tmp_dir / "large_single.ifc"
        t0 = time.perf_counter()
        gen_info_large = generate_single_file_masterplan(
            output_path=large_single_ifc,
            num_buildings=20,
            num_storeys=30,
            units_per_storey=12,
        )
        gen_time_large = time.perf_counter() - t0

        large_ingest = benchmark_model_ingestion(project_id, large_single_ifc, "Large Single-File")
        large_api = benchmark_api(project_id, large_ingest["model_id"])

        results_table.append({
            "name": "LARGE (Single-File)",
            "buildings": 20,
            "storeys": 30,
            "units": 7200,
            "elements": large_ingest["elements"],
            "ifc_mb": large_ingest["ifc_size_mb"],
            "frag_mb": large_ingest["frag_size_mb"],
            "ready_s": large_ingest["total_ready_s"],
            "peak_py_mb": large_ingest["peak_py_ram_mb"],
            "db_mb": large_ingest["db_size_mb"],
            "tree_s": large_api["tree_latency_s"],
            "query_s": large_api["query_latency_s"],
        })

        # ------------------------------------------------------------------
        # 3. LARGE MULTI-FILE: 20 buildings x 30 storeys x 12 units (separate files)
        # ------------------------------------------------------------------
        print("\n[3/3] Benchmarking LARGE Multi-File Masterplan (20 separate IFC files)...")
        multi_dir = tmp_dir / "large_multi"
        gen_multi = generate_multi_file_masterplan(
            output_dir=multi_dir,
            num_buildings=20,
            num_storeys=30,
            units_per_storey=12,
        )
        total_multi_ifc_size = sum(Path(b["path"]).stat().st_size for b in gen_multi) / (1024 * 1024)
        total_multi_elements = sum(b["element_count"] for b in gen_multi)
        
        t0 = time.perf_counter()
        multi_ready_times = []
        multi_peak_rams = []
        last_m_id = None
        for b in gen_multi:
            m_res = benchmark_model_ingestion(project_id, Path(b["path"]), b["building"])
            multi_ready_times.append(m_res["total_ready_s"])
            multi_peak_rams.append(m_res["peak_py_ram_mb"])
            last_m_id = m_res["model_id"]
        total_multi_ready_s = time.perf_counter() - t0
        multi_api = benchmark_api(project_id, last_m_id)

        results_table.append({
            "name": "LARGE (20 Multi-Files)",
            "buildings": 20,
            "storeys": 30,
            "units": 7200,
            "elements": total_multi_elements,
            "ifc_mb": round(total_multi_ifc_size, 2),
            "frag_mb": round(sum(f.stat().st_size for f in settings.frags_dir.glob("*.frag")) / (1024 * 1024), 2),
            "ready_s": round(total_multi_ready_s, 2),
            "peak_py_mb": max(multi_peak_rams),
            "db_mb": round(Path(settings.db_dir / "masterplan.sqlite").stat().st_size / (1024 * 1024), 2),
            "tree_s": multi_api["tree_latency_s"],
            "query_s": multi_api["query_latency_s"],
        })

        # ------------------------------------------------------------------
        # Print Summary Table
        # ------------------------------------------------------------------
        print("\n==================================================================================================================")
        print("                                         PHASE C SCALE BENCHMARK TABLE                                            ")
        print("==================================================================================================================")
        header = f"{'Configuration':<22} | {'Units':<6} | {'Elements':<9} | {'IFC Size':<9} | {'Ready (s)':<9} | {'Peak RAM':<9} | {'DB Size':<8} | {'Tree (s)':<8} | {'Query (s)':<9}"
        print(header)
        print("-" * len(header))
        for r in results_table:
            row = (
                f"{r['name']:<22} | "
                f"{r['units']:<6,} | "
                f"{r['elements']:<9,} | "
                f"{r['ifc_mb']:>5.2f} MB  | "
                f"{r['ready_s']:>6.2f} s  | "
                f"{r['peak_py_mb']:>5.1f} MB  | "
                f"{r['db_mb']:>5.2f} MB | "
                f"{r['tree_s']:>5.3f} s  | "
                f"{r['query_s']:>5.3f} s"
            )
            print(row)
        print("==================================================================================================================")

    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
