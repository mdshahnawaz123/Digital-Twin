"""Embodied carbon from ICE v3 factors: concrete mix choice, reinforcement at the stated rate, steel by density,
materials read from the model, unverified materials counted not calculated, and the assumption reported."""
from app.carbon import CONCRETE_DENSITY, CONCRETE_MIXES, REBAR_FACTOR, REBAR_RATE, STEEL_DENSITY, STEEL_FACTOR, material_class

from tests.test_handover import _c, hp  # noqa: F401  (fixture)


def test_material_words():
    assert material_class("Concrete - Cast-in-Place C40/50") == "concrete"
    assert material_class("Structural Steel S355") == "steel"
    assert material_class("Concrete Block 200") is None  # T-037: no traced factor; never priced as in-situ concrete
    assert material_class("Clay Brick 102.5") == "clay_brick"
    assert material_class("Glass") == "float_glass"
    assert material_class("Double Glazed Unit 24mm") is None  # T-037: no traced factor; never priced as float glass
    assert material_class("Aluminium") == "aluminium_general"
    assert material_class("Extruded Aluminium Mullion") == "aluminium_extruded"
    assert material_class("Anodised Aluminium") is None  # no standalone ICE v3.0 anodising factor
    assert material_class("AAC Block") is None  # lightweight/AAC excluded
    assert material_class("Stainless steel") is None


def test_factors_are_the_published_ones():
    # IStructE (2020) Table 2, ICE v3 values
    assert CONCRETE_MIXES["C32/40, 25% GGBS"] == 0.120 and CONCRETE_MIXES["C40/50, 75% GGBS"] == 0.072
    assert (REBAR_FACTOR, STEEL_FACTOR, CONCRETE_DENSITY, REBAR_RATE, STEEL_DENSITY) == (1.99, 1.55, 2400.0, 90.0, 7850.0)


def test_carbon_endpoint(hp):
    pid = hp["project"]
    vw, _vh = _c(hp, "viewer")
    d = vw.get(f"/api/projects/{pid}/carbon").json()
    assert d["concrete_mix"] == "C32/40, 25% GGBS" and d["scope"] == "A1–A3"
    assert "glass" in d["factors_basis"] and "IStructE" in d["source"]
    cats = {r["category"]: r for r in d["by_category"]}
    if "Concrete (in situ)" in cats:
        c = cats["Concrete (in situ)"]
        assert c["factor_kg_per_unit"] == round(2400 * 0.120, 1)
        r = cats["Reinforcement (assumed rate)"]
        assert r["quantity"] == c["quantity"] and r["factor_kg_per_unit"] == round(90 * 1.99, 1)
    # materials of the sample were not prepared: structural classes assumed concrete, and that is said
    if d["elements_assumed_concrete"]:
        assert any("assumed to be concrete" in n for n in d["notes"])
    low = vw.get(f"/api/projects/{pid}/carbon", params={"concrete": "C32/40, 75% GGBS"}).json()
    assert low["total_kg_co2e"] <= d["total_kg_co2e"]
    assert vw.get(f"/api/projects/{pid}/carbon", params={"concrete": "C99"}).status_code == 400
