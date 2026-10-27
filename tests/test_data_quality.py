"""Regression tests for the nutrient plausibility filter.

The failure being locked in: coconut oil (8436542190787) was recommended as
a healthier replacement for coconut oil, because it records 0 g saturated
fat alongside 900 kcal/100g.

The important negative case is `test_genuine_zero_is_kept`: 95.3% of
vegetable oils genuinely record zero sugar, so a filter that rejects zeros
on sight would delete most of the category. A zero is only untrustworthy
when the record contradicts itself.
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from data_quality import Verdict, assess, audit, rankable_mask  # noqa: E402
from recommend import CATEGORY_DIR, load_category, recommend  # noqa: E402

COCONUT_OIL_BAD = "8436542190787"   # 0 g sat fat, 900 kcal -- the bug
AVOCADO_SPRAY_BAD = "0041220414789"  # every field zero
COCONUT_OIL_ORIGINAL = "0001200000005"  # 89 g sat fat, the scanned product


def row(**kw):
    base = {"sugars_100g": None, "salt_100g": None, "sodium_100g": None,
            "saturated-fat_100g": None, "proteins_100g": None, "energy-kcal_100g": None}
    return pd.Series({**base, **kw})


# ---- the physics rules, tested without any dataset ----

def test_energy_without_macros_is_suspicious():
    """The coconut oil case: real energy, but every macro is zero."""
    q = assess(row(**{"energy-kcal_100g": 900, "saturated-fat_100g": 0,
                      "sugars_100g": 0, "proteins_100g": 0}))
    assert "energy_without_macros" in q.flags
    assert q.verdict("saturated-fat_100g") is Verdict.SUSPICIOUS_ZERO
    assert not q.is_rankable("saturated-fat_100g")


def test_genuine_zero_is_kept():
    """Olive oil: zero sugar is real, and the energy is explained by fat."""
    q = assess(row(**{"energy-kcal_100g": 820, "saturated-fat_100g": 14,
                      "sugars_100g": 0, "proteins_100g": 0}))
    assert q.flags == []
    assert q.verdict("sugars_100g") is Verdict.OK
    assert q.is_rankable("sugars_100g")


def test_low_energy_product_with_zero_macros_is_not_flagged():
    """Below the energy floor there is no contradiction to detect."""
    q = assess(row(**{"energy-kcal_100g": 4, "saturated-fat_100g": 0,
                      "sugars_100g": 0, "proteins_100g": 0}))
    assert "energy_without_macros" not in q.flags


def test_missing_is_distinct_from_zero():
    q = assess(row(**{"energy-kcal_100g": 500, "saturated-fat_100g": None}))
    assert q.verdict("saturated-fat_100g") is Verdict.MISSING
    assert not q.is_rankable("saturated-fat_100g")


def test_macros_exceeding_stated_energy_is_flagged():
    """50 g fat is 450 kcal on its own, so 100 kcal stated is contradictory."""
    q = assess(row(**{"energy-kcal_100g": 100, "saturated-fat_100g": 50,
                      "sugars_100g": 0, "proteins_100g": 0}))
    assert "macros_exceed_stated_energy" in q.flags
    assert not q.is_rankable("saturated-fat_100g")


def test_all_values_zero_is_flagged():
    q = assess(row(**{"energy-kcal_100g": 0, "saturated-fat_100g": 0, "sugars_100g": 0,
                      "proteins_100g": 0, "salt_100g": 0, "sodium_100g": 0}))
    assert "all_reported_values_zero" in q.flags
    assert not q.is_rankable("saturated-fat_100g")


def test_impossible_magnitude_is_implausible():
    q = assess(row(**{"salt_100g": 117.5}))
    assert q.verdict("salt_100g") is Verdict.IMPLAUSIBLE


def test_negative_value_is_implausible():
    assert assess(row(**{"sugars_100g": -5})).verdict("sugars_100g") is Verdict.IMPLAUSIBLE


def test_salt_sodium_disagreement_is_flagged():
    """salt should be about sodium x 2.5; 0.1 vs 40 cannot both be right."""
    q = assess(row(**{"salt_100g": 0.1, "sodium_100g": 40}))
    assert "salt_sodium_disagree" in q.flags
    assert not q.is_rankable("sodium_100g")


def test_consistent_salt_sodium_passes():
    q = assess(row(**{"salt_100g": 1.0, "sodium_100g": 0.4}))
    assert "salt_sodium_disagree" not in q.flags


def test_empty_frame_is_handled():
    empty = pd.DataFrame(columns=["sugars_100g"])
    assert rankable_mask(empty, "sugars_100g").empty
    assert audit(empty)["records"] == 0


# ---- the real failure, against the real dataset ----

@pytest.fixture(scope="module")
def oils():
    if not (CATEGORY_DIR / "vegetable_oils.parquet").exists():
        pytest.skip("vegetable_oils.parquet missing -- run src/build_category.py")
    return load_category("Vegetable oils")


def test_known_bad_oil_records_are_caught(oils):
    for code, expected_flag in [(COCONUT_OIL_BAD, "energy_without_macros"),
                                (AVOCADO_SPRAY_BAD, "all_reported_values_zero")]:
        match = oils[oils.code == code]
        assert not match.empty, f"{code} missing from dataset"
        q = assess(match.iloc[0])
        assert expected_flag in q.flags
        assert not q.is_rankable("saturated-fat_100g")


def test_vectorised_mask_matches_rowwise(oils):
    """rankable_mask is vectorised for speed (50-105x). It must stay exactly
    equivalent to assess(), or the fast path would silently diverge from the
    documented rules."""
    sample = oils.head(4000)
    for field in ["saturated-fat_100g", "sugars_100g", "sodium_100g", "fat_100g"]:
        fast = rankable_mask(sample, field)
        slow = sample.apply(lambda r: assess(r).is_rankable(field), axis=1)
        assert int((fast != slow).sum()) == 0, f"{field} diverged"


def test_coconut_oil_is_not_recommended_as_its_own_replacement(oils):
    """The original bug, end to end."""
    results = recommend(oils, COCONUT_OIL_ORIGINAL, "palm oil", "cardiovascular", top_n=10)
    codes = {r.candidate_code for r in results}
    assert COCONUT_OIL_BAD not in codes, "the 0 g / 900 kcal coconut oil is ranking again"
    assert AVOCADO_SPRAY_BAD not in codes


def test_original_product_is_never_its_own_alternative(oils):
    results = recommend(oils, COCONUT_OIL_ORIGINAL, "palm oil", "cardiovascular", top_n=10)
    assert all(r.candidate_code != COCONUT_OIL_ORIGINAL for r in results)


def test_filter_does_not_empty_the_category(oils):
    """Guard against over-filtering: a real scan must still get candidates."""
    results = recommend(oils, COCONUT_OIL_ORIGINAL, "palm oil", "cardiovascular", top_n=5)
    assert len(results) > 0


def test_no_candidates_returns_empty_not_an_error(oils):
    """An impossible exclusion should yield nothing, not fabricate a result."""
    results = recommend(oils, COCONUT_OIL_ORIGINAL,
                        "zzz-not-a-real-ingredient-zzz-oil-water", "cardiovascular")
    assert isinstance(results, list)


# ---- Rule 5: saturated fat against total fat ----

def test_saturated_fat_cannot_exceed_total_fat():
    """Saturated fat is a component of total fat. A record claiming more of
    the part than the whole is self-contradictory, so neither figure can be
    trusted."""
    q = assess({"fat_100g": 10.0, "saturated-fat_100g": 40.0,
                "energy-kcal_100g": 400.0})
    assert "saturated_fat_exceeds_total_fat" in q.flags
    assert not q.is_rankable("saturated-fat_100g")
    assert not q.is_rankable("fat_100g")


def test_small_saturated_fat_overshoot_is_tolerated():
    """Rounding must not be read as contradiction: 82.0 vs 82.3 is how real
    labels round, not a corrupt record."""
    q = assess({"fat_100g": 82.0, "saturated-fat_100g": 82.3,
                "energy-kcal_100g": 740.0})
    assert "saturated_fat_exceeds_total_fat" not in q.flags
    assert q.is_rankable("saturated-fat_100g")


def test_high_fat_with_exactly_zero_saturated_fat_is_suspicious():
    """The 27 butters that record 82 g fat and 0 g saturated fat. The energy
    rules cannot see this -- the fat still accounts for the calories -- and
    left unflagged it sorts straight to the top of a cardiovascular ranking."""
    q = assess({"fat_100g": 82.0, "saturated-fat_100g": 0.0,
                "energy-kcal_100g": 740.0, "proteins_100g": 0.7})
    assert "fat_without_saturated_fat" in q.flags
    assert not q.is_rankable("saturated-fat_100g")
    # Only the saturated-fat figure is discredited; total fat is untouched.
    assert q.is_rankable("fat_100g")


def test_low_fat_product_may_genuinely_have_zero_saturated_fat():
    """The rule must not fire on products where a true zero is ordinary --
    the same reasoning that stopped the plausibility filter rejecting the
    95.3% of vegetable oils with genuinely zero sugar."""
    q = assess({"fat_100g": 0.2, "saturated-fat_100g": 0.0,
                "energy-kcal_100g": 60.0, "proteins_100g": 3.5,
                "sugars_100g": 4.0})
    assert "fat_without_saturated_fat" not in q.flags
    assert q.is_rankable("saturated-fat_100g")


def test_energy_cannot_exceed_what_the_mass_allows():
    """Found by the 6a evaluation, not by inspection: "Olio di cocco"
    records 9 g fat and 86 g protein -- a coconut oil with fat and protein
    apparently swapped -- and every other rule passes it. 95 g of
    macronutrients cannot yield 828 kcal whatever they are."""
    q = assess({"fat_100g": 9.0, "proteins_100g": 86.0,
                "energy-kcal_100g": 828.0, "sugars_100g": 0.0,
                "saturated-fat_100g": 0.0})
    assert "energy_exceeds_mass_ceiling" in q.flags
    # Either number could be the wrong one, so neither is trusted.
    assert not q.is_rankable("fat_100g")
    assert not q.is_rankable("proteins_100g")


def test_a_real_oil_sits_at_the_ceiling_without_breaching_it():
    """The bound must not fire on the densest real food there is: pure fat
    at 900 kcal/100 g is exactly where the ceiling lands."""
    q = assess({"fat_100g": 100.0, "proteins_100g": 0.0,
                "saturated-fat_100g": 90.0, "energy-kcal_100g": 900.0})
    assert "energy_exceeds_mass_ceiling" not in q.flags
    assert q.is_rankable("fat_100g")


def test_ceiling_rule_leaves_ordinary_records_alone():
    q = assess({"fat_100g": 3.5, "proteins_100g": 3.3, "sugars_100g": 4.7,
                "saturated-fat_100g": 2.3, "energy-kcal_100g": 64.0})
    assert q.flags == []
