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
    DATA_PATH, GOAL_CONFIG, NO_INGREDIENT_FILTER, Recommendation,
    excludes_ingredient, looks_non_latin_script, off_goal_risk_mask,
    off_goal_warnings, recommend, traffic_light, unverified_zero_mask,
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
    # The whole pool, because these are now demoted out of the top 10 rather
    # than merely labelled -- see test_unverified_zeros_are_ranked_last.
    df_all = pd.read_parquet(DATA_PATH)
    results = recommend(df_all, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df_all))
    zero_sugar_results = [r for r in results if r.candidate_value == 0.0]
    assert zero_sugar_results, "expected at least one exact-zero sugar candidate in this known dataset"
    assert all(r.needs_verification for r in zero_sugar_results)


def test_needs_verification_also_flags_values_below_label_precision():
    """Exactly 0.0 was too narrow a test. A hazelnut cocoa spread recording
    5e-05 g sugar and a dipping sauce at 3e-10 g sodium are the same failure
    wearing a different number, and they outranked everything."""
    rec = Recommendation(
        original_code="x", original_name="x", original_value=50.0,
        candidate_code="y", candidate_name="y", candidate_value=5e-05,
        goal="diabetes", driver_field="sugars_100g", improvement_pct=99.9,
        avoid_ingredient="")
    assert rec.needs_verification
    rec.candidate_value = 0.5
    assert not rec.needs_verification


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
    reproduces it rather than deleting the test.

    top_n covers the whole pool on purpose. This candidate used to sit in the
    top 10; off-goal demotion moved it to ~77th, because its 10 g saturated
    fat places it behind every candidate carrying no such risk. Its rank was
    never what this test is about -- the invariant is that *wherever* it
    appears, it is not presented as a confirmed exclusion -- so asserting
    over the full pool tests the real thing and stops the test breaking
    every time ranking changes."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df))
    matches = [r for r in results if r.candidate_code == NUTELLA_600G_CODE]
    assert matches, "expected Nutella 600g in the diabetes/avoid-palm-oil candidate pool"
    rec = matches[0]
    assert rec.exclusion_unverified is True
    assert not any("confirmed absent" in reason for reason in rec.reasons)


# ---- off-goal risk: warn and demote, never hide ----

def test_off_goal_mask_matches_per_row_version(df):
    """off_goal_risk_mask is vectorised because the per-row version calls
    assess() once per candidate, far too slow across 17,000 rows. The two
    decide ordering and labelling respectively, so a divergence would show a
    warning on a product that was never demoted, or demote one silently."""
    for goal in GOAL_CONFIG:
        fast = off_goal_risk_mask(df, goal)
        slow = df.apply(lambda r: bool(off_goal_warnings(r, goal)), axis=1)
        assert int((fast != slow).sum()) == 0, f"{goal} diverged"


def test_high_other_nutrient_is_reported_not_hidden(df):
    """Scanning for one goal must not silently hand back something bad on
    another. The user chose to be warned rather than have these filtered,
    so the product stays in the results and states the risk."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df))
    flagged = [r for r in results if r.has_off_goal_risk]
    assert flagged, "no candidate carried an off-goal risk -- check the fixture"
    for rec in flagged:
        assert any(reason.startswith("WARNING") for reason in rec.reasons)


def _tier(rec) -> int:
    """The demotion tier recommend() sorts on: 0 clean, 1 off-goal risk,
    2 untrustworthy driver value, 3 both."""
    return rec.needs_verification * 2 + rec.has_off_goal_risk


def test_off_goal_risks_are_ranked_last(df):
    """Good to bad, with the problems at the end. No candidate may outrank
    one in a better tier."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df))
    tiers = [_tier(r) for r in results]
    assert sorted(tiers) == tiers, "a demoted candidate outranks a cleaner one"


def test_unverified_zeros_rank_below_off_goal_risks(df):
    """The ordering is deliberate. A product that is definitely low in sugar
    but high in saturated fat answers "lower my sugar" better than one whose
    sugar figure may be a blank field stored as 0."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df))
    first_unverified = next((i for i, r in enumerate(results)
                             if r.needs_verification and not r.has_off_goal_risk), None)
    last_off_goal = max((i for i, r in enumerate(results)
                         if r.has_off_goal_risk and not r.needs_verification), default=None)
    if first_unverified is not None and last_off_goal is not None:
        assert last_off_goal < first_unverified


def test_demotion_preserves_health_order_within_each_group(df):
    """Demotion must not reorder on anything but the tier. Inside every
    tier the goal's driver must still ascend, or health has stopped being
    the ranking term."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=len(df))
    for tier in range(4):
        values = [r.candidate_value for r in results
                  if _tier(r) == tier and r.candidate_value is not None]
        assert values == sorted(values), f"tier {tier} is not health-ordered"


def test_no_ingredient_filter_never_reaches_the_user(df):
    """The sentinel for 'no ingredient named' used to be printed verbatim,
    producing "Does not contain '<NUL>none<NUL>'" on screen."""
    results = recommend(df, NUTELLA_CODE, NO_INGREDIENT_FILTER, "diabetes", top_n=5)
    assert results
    for rec in results:
        for reason in rec.reasons:
            assert chr(0) not in reason
            assert NO_INGREDIENT_FILTER not in reason
            assert "Does not contain" not in reason


def test_naming_an_ingredient_still_reports_the_exclusion(df):
    """The converse of the test above: suppressing the sentinel must not
    suppress the real exclusion line."""
    results = recommend(df, NUTELLA_CODE, "palm oil", "diabetes", top_n=5)
    assert results
    assert any("palm oil" in reason
               for rec in results for reason in rec.reasons)
