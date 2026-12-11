"""T-024: Cited ICE v3.0 embodied carbon factors (float glass, aluminium, clay brick; T-037: DGU and block counted only)
and embodied carbon per design version (model version comparison + revision report).
"""
from __future__ import annotations

import io
import json

import openpyxl
import pytest

from app import carbon as cb
from app import materials as mats_mod
from app import revision_report as rev
from app.comparison import compare_models, export_comparison_excel
from app.database import get_session_factory
from app.models import Element, ModelFile, Project, PropertyRecord


def _seed_model_with_elements(db, project_id: int, filename: str, version: int, specs, parent_id=None):
    """Create a synthetic ModelFile + Elements + PropertyRecords + materials cache JSON (no P2001 data)."""
    m = ModelFile(
        project_id=project_id,
        name=filename,
        filename=filename,
        ifc_path=f"/synthetic/{filename}",
        sha256=f"t024_{project_id}_{version}_{filename}",
        status="ready",
        version=version,
        is_latest=True,
        parent_model_id=parent_id,
    )
    db.add(m)
    db.flush()

    mat_cache = {}
    for idx, sp in enumerate(specs, start=1):
        gid = sp["guid"]
        el = Element(
            model_id=m.id,
            express_id=idx,
            global_id=gid,
            ifc_type=sp["ifc_type"],
            name=sp["name"],
            storey=sp.get("storey", "Level 1"),
        )
        db.add(el)
        for pset, pname, val in sp.get("props", []):
            db.add(
                PropertyRecord(
                    model_id=m.id,
                    global_id=gid,
                    pset=pset,
                    name=pname,
                    value_num=float(val),
                )
            )
        if "material" in sp:
            mat_cache[gid] = sp["material"]
    db.commit()

    cf = mats_mod._cache_file(m)
    cf.write_text(json.dumps(mat_cache), encoding="utf-8")
    return m


def test_t024_new_factors_and_conversions_exact():
    """Verify every new ICE v3.0 factor, density, conversion, and unverified/unmeasured honesty rules."""
    db = get_session_factory()()
    try:
        proj = Project(name="T024 Carbon Sample")
        db.add(proj)
        db.commit()

        specs = [
            # 1. Float glass plate with NetVolume = 0.20 m³ -> 0.20 * 2500 * 1.44 = 720.0 kgCO2e
            {
                "guid": "G-FLOAT-1",
                "ifc_type": "IfcPlate",
                "name": "Curtain Panel Float",
                "props": [("Qto_PlateBaseQuantities", "NetArea", 20.0), ("Qto_PlateBaseQuantities", "NetVolume", 0.20)],
                "material": {"kind": "single", "parts": [["Float Glass", None, None]]},
            },
            # 2. Double-glazed window via layer set: T-037 no traced ICE v3.0 factor -> counted, not calculated
            {
                "guid": "G-DGU-1",
                "ifc_type": "IfcWindow",
                "name": "Window DGU 6+6",
                "props": [("Qto_WindowBaseQuantities", "Area", 10.0)],
                "material": {"kind": "layers", "parts": [["Double Glazed Unit", 0.012, None]]},
            },
            # 3. Double glazing with area ONLY -> also counted, not calculated (and never priced as float glass)
            {
                "guid": "G-DGU-NOVOL",
                "ifc_type": "IfcWindow",
                "name": "Window Area Only",
                "props": [("Qto_WindowBaseQuantities", "Area", 8.0)],
                "material": {"kind": "single", "parts": [["Double Glazing", None, None]]},
            },
            # 4. Aluminium general with volume 0.05 m³ -> 0.05 * 2700 * 13.10 = 1768.5 kgCO2e
            {
                "guid": "G-ALU-GEN",
                "ifc_type": "IfcMember",
                "name": "Aluminium Cladding Panel",
                "props": [("Qto_MemberBaseQuantities", "NetVolume", 0.05)],
                "material": {"kind": "single", "parts": [["Aluminium", None, None]]},
            },
            # 5. Aluminium extruded profile with volume 0.10 m³ -> 0.10 * 2700 * 13.18 = 3558.6 kgCO2e
            {
                "guid": "G-ALU-EXT",
                "ifc_type": "IfcMember",
                "name": "Curtain Mullion",
                "props": [("Qto_MemberBaseQuantities", "NetVolume", 0.10)],
                "material": {"kind": "single", "parts": [["Extruded Aluminium Mullion", None, None]]},
            },
            # 6. Aluminium with length ONLY (no volume) -> MUST stay unmeasured (never guessed from glass area)
            {
                "guid": "G-ALU-NOVOL",
                "ifc_type": "IfcMember",
                "name": "Transom Length Only",
                "props": [("Qto_MemberBaseQuantities", "Length", 12.0)],
                "material": {"kind": "single", "parts": [["Extruded Aluminium Profile", None, None]]},
            },
            # 7. Clay brick wall: volume 2.0 m³ -> 2.0 * 1800 * 0.213 = 766.8 kgCO2e
            {
                "guid": "G-BRICK-1",
                "ifc_type": "IfcWall",
                "name": "Clay Brick Wall",
                "props": [("Qto_WallBaseQuantities", "NetVolume", 2.0)],
                "material": {"kind": "single", "parts": [["Clay Brick", None, None]]},
            },
            # 8. Concrete block wall: T-037 no traced factor -> counted, not calculated (never as in-situ concrete)
            {
                "guid": "G-BLOCK-1",
                "ifc_type": "IfcWall",
                "name": "Concrete Block 200",
                "props": [("Qto_WallBaseQuantities", "NetVolume", 3.0)],
                "material": {"kind": "single", "parts": [["Concrete Block 200mm", None, None]]},
            },
            # 9. Unverified materials (Stainless steel, Anodised aluminium, Gypsum) -> counted, NOT calculated
            {
                "guid": "G-SS-1",
                "ifc_type": "IfcMember",
                "name": "Stainless Balustrade",
                "props": [("Qto_MemberBaseQuantities", "NetVolume", 0.5)],
                "material": {"kind": "single", "parts": [["Stainless Steel 316", None, None]]},
            },
            {
                "guid": "G-ANOD-1",
                "ifc_type": "IfcMember",
                "name": "Anodised Trim",
                "props": [("Qto_MemberBaseQuantities", "NetVolume", 0.2)],
                "material": {"kind": "single", "parts": [["Anodised Aluminium", None, None]]},
            },
            {
                "guid": "G-GYP-1",
                "ifc_type": "IfcWall",
                "name": "Gypsum Partition",
                "props": [("Qto_WallBaseQuantities", "NetVolume", 1.5)],
                "material": {"kind": "single", "parts": [["Gypsum Plasterboard", None, None]]},
            },
        ]
        _seed_model_with_elements(db, proj.id, "t024_sample_v1.ifc", 1, specs)

        res = cb.compute(db, proj.id)
        assert res["scope"] == "A1–A3"
        assert res["indicative"] is True
        assert "not certified" in res["honesty_notice"].lower()
        assert "Qto_WindowBaseQuantities" in res["quantity_sets_used"]
        assert "Qto_PlateBaseQuantities" in res["quantity_sets_used"]

        by_cat = {r["category"]: r for r in res["by_category"]}
        assert by_cat["Float glass"]["kg_co2e"] == pytest.approx(720.0, abs=0.2)
        assert "Double-glazed units (DGU)" not in by_cat
        assert by_cat["Float glass"]["count"] == 1          # DGUs are not priced as float glass
        assert by_cat["Aluminium (general)"]["kg_co2e"] == pytest.approx(1768.5, abs=0.2)
        assert by_cat["Aluminium (extruded profile)"]["kg_co2e"] == pytest.approx(3558.6, abs=0.2)
        assert by_cat["Aluminium (extruded profile)"]["unmeasured"] == 1
        assert by_cat["Clay brick"]["kg_co2e"] == pytest.approx(766.8, abs=0.2)
        assert "Concrete block (medium density)" not in by_cat
        assert "Concrete (in situ)" not in by_cat           # block is not priced as in-situ concrete

        expected_total = round(720.0 + 1768.5 + 3558.6 + 766.8, 1)
        assert res["total_kg_co2e"] == pytest.approx(expected_total, abs=0.2)

        # Unverified materials counted, not calculated
        assert res["elements_not_covered"] == 6
        not_calc_names = {m["material"] for m in res["not_calculated_materials"]}
        assert {"Stainless Steel 316", "Anodised Aluminium", "Gypsum Plasterboard",
                "Double Glazed Unit", "Double Glazing", "Concrete Block 200mm"} <= not_calc_names
        assert "double-glazed units, concrete block" in res["factors_basis"]
        keys = {f["key"] for f in cb.factor_table()}
        assert "double_glazing" not in keys and "concrete_block" not in keys
        assert any("quantity not in model" in n.lower() for n in res["notes"])
    finally:
        db.close()


def test_t024_carbon_per_design_version_and_revision_report():
    """Verify model version comparison + Excel export + revision report show exact additive carbon deltas."""
    db = get_session_factory()()
    try:
        proj = Project(name="T024 Version Carbon Sample")
        db.add(proj)
        db.commit()

        # v1: 10 m³ concrete slab + 2 m³ clay brick wall
        v1_specs = [
            {
                "guid": "SLAB-1",
                "ifc_type": "IfcSlab",
                "name": "Floor Slab L1",
                "props": [("Qto_SlabBaseQuantities", "NetArea", 50.0), ("Qto_SlabBaseQuantities", "NetVolume", 10.0)],
                "material": {"kind": "single", "parts": [["Concrete C32/40", None, None]]},
            },
            {
                "guid": "WALL-1",
                "ifc_type": "IfcWall",
                "name": "Brick Facade",
                "props": [("Qto_WallBaseQuantities", "NetVolume", 2.0)],
                "material": {"kind": "single", "parts": [["Clay Brick", None, None]]},
            },
        ]
        m1 = _seed_model_with_elements(db, proj.id, "tower_v1.ifc", 1, v1_specs)
        snap_before = rev.take_snapshot(db, proj.id, "v1 baseline", kind="baseline")

        # v2: slab stays 10 m³, brick replaced by 4 m³ concrete block + 0.10 m³ extruded aluminium
        m1.is_latest = False
        db.commit()
        v2_specs = [
            v1_specs[0],
            {
                "guid": "WALL-2",
                "ifc_type": "IfcWall",
                "name": "Blockwork Wall",
                "props": [("Qto_WallBaseQuantities", "NetVolume", 4.0)],
                "material": {"kind": "single", "parts": [["Concrete Block 200", None, None]]},
            },
            {
                "guid": "MULL-1",
                "ifc_type": "IfcMember",
                "name": "Mullion",
                "props": [("Qto_MemberBaseQuantities", "NetVolume", 0.10)],
                "material": {"kind": "single", "parts": [["Extruded Aluminium Mullion", None, None]]},
            },
        ]
        m2 = _seed_model_with_elements(db, proj.id, "tower_v2.ifc", 2, v2_specs, parent_id=m1.id)

        # 1. Model version comparison
        comp = compare_models(m1.id, m2.id, db)
        assert comp.carbon is not None
        c = comp.carbon
        assert c["scope"] == "A1–A3"
        sum_deltas = round(sum(r["delta_kg_co2e"] for r in c["by_category"]), 1)
        assert sum_deltas == pytest.approx(c["delta_kg_co2e"], abs=0.2)
        assert round(c["target"]["total_kg_co2e"] - c["base"]["total_kg_co2e"], 1) == pytest.approx(c["delta_kg_co2e"], abs=0.2)

        by_cat = {r["category"]: r for r in c["by_category"]}
        assert by_cat["Clay brick"]["delta_kg_co2e"] == pytest.approx(-766.8, abs=0.2)
        assert "Concrete block (medium density)" not in by_cat   # T-037: block counted, not calculated
        assert by_cat["Aluminium (extruded profile)"]["delta_kg_co2e"] == pytest.approx(+3558.6, abs=0.2)
        assert by_cat["Concrete (in situ)"]["delta_kg_co2e"] == pytest.approx(0.0, abs=0.1)

        # 2. Comparison Excel export contains Embodied Carbon (A1-A3) sheet with methodology
        wb = openpyxl.load_workbook(export_comparison_excel(m1.id, m2.id, db))
        assert "Embodied Carbon (A1-A3)" in wb.sheetnames
        ws = wb["Embodied Carbon (A1-A3)"]
        sheet_text = "\n".join(str(cell.value or "") for row in ws.iter_rows() for cell in row)
        assert "ICE database v3.0" in sheet_text
        assert "Aluminium (extruded profile)" in sheet_text

        # 3. Revision change report includes carbon delta & Excel sheet
        rep = rev.report(db, proj.id, before_id=snap_before["id"])
        assert rep["carbon"] is not None
        rc = rep["carbon"]
        assert rc["delta_kg_co2e"] == pytest.approx(c["delta_kg_co2e"], abs=0.2)
        assert round(sum(r["delta_kg_co2e"] for r in rc["by_category"]), 1) == pytest.approx(rc["delta_kg_co2e"], abs=0.2)

        rev_wb = openpyxl.load_workbook(io.BytesIO(rev.excel("T024 Version Carbon Sample", rep)))
        assert rev_wb.sheetnames == ["Summary", "Units", "Models", "Fix pack"]
        rev_sum_text = "\n".join(str(cell.value or "") for row in rev_wb["Summary"].iter_rows() for cell in row)
        assert "Embodied Carbon Comparison" in rev_sum_text
        assert "Aluminium (extruded profile)" in rev_sum_text
    finally:
        db.close()
