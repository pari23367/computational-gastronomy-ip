"""Structural/regression tests for src/recommend.py.

These check invariants that can be verified automatically (no candidate
contains the excluded ingredient as a literal match, sort order, error
handling, ...). They do NOT judge whether a recommendation is a "good" one
-- there's no ground truth for that yet. See src/recommend.py's main() for
a hand-reviewed scenario demo instead.

Run: pytest tests/test_recommend.py -v
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from recommend import (  # noqa: E402
    DATA_PATH, GOAL_CONFIG, excludes_ingredient, looks_non_latin_script,
    recommend, traffic_light,
)

NUTELLA_CODE = "3017620425035"  # French ingredients: sucre, huile de palme, noisettes, lait, soja
# Confirmed by hand (see README "Phase 2 refinements"): Arabic ingredients
# containing زيت النخيل ("palm oil"), which a literal English "palm oil"
# substring match does not catch.
NUTELLA_600G_CODE = "8000500367582"


@pytest.fixture(scope="module")
def df():
    if not DATA_PATH.exists():
        pytest.skip(f"{DATA_PATH} not present -- run src/fetch_category.py first")
    return pd.read_parquet(DATA_PATH)


# ---- excludes_ingredient / looks_non_latin_script: pure unit tests, no data ----

def test_excludes_ingredient_case_insensitive():
    assert excludes_ingredient("Sugar, Palm Oil, Hazelnuts", "palm oil") is False
    assert excludes_ingredient("sugar, palm oil, hazelnuts", "PALM OIL") is False


def test_excludes_ingredient_true_when_absent():
    assert excludes_ingredient("sugar, sunflower oil, hazelnuts", "palm oil") is True


def test_excludes_ingredient_missing_text_is_not_confirmed_excluded():
    assert excludes_ingredient(None, "palm oil") is False
    assert excludes_ingredient(float("nan"), "palm oil") is False
    assert excludes_ingredient("", "palm oil") is False


def test_looks_non_latin_script():
    assert looks_non_latin_script("sugar, palm oil, hazelnuts") is False
    assert looks_non_latin_script("سكر، زيت نباتي") is True
    assert looks_non_latin_script(None) is False


# ---- recommend(): integration tests against the real fetched dataset ----

def test_unknown_goal_raises(df):
    with pytest.raises(ValueError, match="Unknown goal"):
        recommend(df, NUTELLA_CODE, "palm oil", "weight_loss")


def test_unknown_product_code_raises(df):
    with pytest.raises(ValueError, match="not found"):
        recommend(df, "0000000000000", "palm oil", "diabetes")


@pytest.mark.parametrize("goal", list(GOAL_CONFIG))
def test_results_sorted_ascending_by_driver(df, goal):
    results = recommend(df, NUTELLA_CODE, "palm oil", goal, top_n=10)
    values = [r.candidate_value for r in results]
    assert values == sorted(values)


@pytest.mark.parametrize("goal", list(GOAL_CONFIG))
def test_no_candidate_is_the_original_product(df, goal):
    results = recommend(df, NUTELLA_CODE, "palm oil", goal, top_n=10)
    assert all(r.candidate_code != NUTELLA_CODE for r in results)


def test_every_recommendation_has_reasons(df):
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes")
    assert results, "expected at least one candidate for this known-good scenario"
    for r in results:
        assert r.reasons, f"{r.candidate_code} has no reasons"


def test_needs_verification_flags_exact_zero_on_suspect_fields():
    results = recommend(pd.read_parquet(DATA_PATH), NUTELLA_CODE, "palm oil", "diabetes", top_n=10)
    zero_sugar_results = [r for r in results if r.candidate_value == 0.0]
    assert zero_sugar_results, "expected at least one exact-zero sugar candidate in this known dataset"
    assert all(r.needs_verification for r in zero_sugar_results)


def test_still_high_flags_candidates_at_or_above_high_threshold(df):
    # cardiovascular's "high" bound is 5.0g saturated fat/100g -- construct
    # a direct check via traffic_light rather than relying on the dataset
    # happening to contain a "still high" example.
    assert traffic_light("cardiovascular", 5.0) == "high"
    assert traffic_light("cardiovascular", 1.0) == "low"
    assert traffic_light("cardiovascular", 3.0) == "medium"


def test_regression_arabic_palm_oil_false_negative_is_flagged(df):
    """Locks in the real bug found while building this: 'Nutella 600g' has
    Arabic ingredients_text containing palm oil (زيت النخيل), which the
    English-only substring match does not detect. It must not be silently
    presented as a confirmed exclusion -- exclusion_unverified must be True
    and the reasons text must not claim 'confirmed absent' for this
    candidate. If this test starts failing because the candidate no longer
    appears in results, re-derive top_n or the goal/avoid combo that
    reproduces it rather than deleting the test."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=10)
    matches = [r for r in results if r.candidate_code == NUTELLA_600G_CODE]
    assert matches, "expected Nutella 600g in the diabetes/avoid-palm-oil candidate pool"
    rec = matches[0]
    assert rec.exclusion_unverified is True
    assert not any("confirmed absent" in reason for reason in rec.reasons)
