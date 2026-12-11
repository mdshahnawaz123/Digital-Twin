import json
from pathlib import Path
import pytest

pytestmark = pytest.mark.real_data  # reads the Step 5B real-data placement log

REPO_ROOT = Path(__file__).resolve().parents[2]
PLACEMENT_LOG = REPO_ROOT / "docs" / "reports" / "logs" / "step5b_placement.json"


def test_step5b_placement_sanity():
    """Requirement 1: Verify all 17 models loaded, sanity on sizes, centers within 3 km, no NaNs."""
    assert PLACEMENT_LOG.exists(), f"Missing {PLACEMENT_LOG}"
    with open(PLACEMENT_LOG, "r", encoding="utf-8") as f:
        data = json.load(f)

    summary = data["summary"]
    assert summary["total_models"] == 17
    assert summary["main_models"] == 9
    assert summary["all_no_nan"] is True
    assert summary["main_models_size_20m_to_1000m"] is True
    assert summary["all_centers_within_3km"] is True
    assert summary["max_distance_between_centers_m"] <= 3000.0

    # Every main model bbox size is between 20m and 1000m
    for m in data["models"]:
        assert m["has_nan"] is False
        bbox = m["world_bounding_box"]
        size = bbox["size"]
        if m["is_main_model"]:
            for dim in size:
                assert 20.0 <= dim <= 1000.0, f"Model {m['filename']} dimension {dim} not in [20, 1000]"


def test_step5b_shared_coordinates_pairs():
    """Requirement 2: Verify all 8 -0000002 files vs their -0000001 model with bbox-centre distances."""
    with open(PLACEMENT_LOG, "r", encoding="utf-8") as f:
        data = json.load(f)

    pair_results = data.get("pair_verifications", [])
    assert len(pair_results) == 8

    for p in pair_results:
        assert "center_distance_3d_m" in p
        assert "center_distance_xz_m" in p
        if p.get("same_shared_coordinates"):
            assert p["inside_or_touching"] is True, f"Pair {p['pair']} failed inside/touching check!"


def test_step5b_ref_direction_applied_once():
    """Requirement 2: Verify 6112 ~70° RefDirection is applied exactly once."""
    with open(PLACEMENT_LOG, "r", encoding="utf-8") as f:
        data = json.load(f)

    ref_check = data.get("ref_direction_6112_check", {})
    assert ref_check.get("model_id") == 7
    assert abs(ref_check.get("site_ref_direction_deg", 0) - 70.38) < 0.1
    assert ref_check.get("web_ifc_bakes_rotation") is True
    assert ref_check.get("threejs_place_rot_deg") == 0.0
    assert ref_check.get("rotation_applied_count") == 1
