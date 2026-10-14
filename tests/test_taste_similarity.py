"""Tests for the Phase 3 flavour tie-breaker.

The constraint that matters most is vision.md §3: flavour is a tie-breaker
ONLY. If it could reorder products across different health levels, this
would become the BTP's flavour-similarity problem rather than a
health-driven one. `test_tiebreak_never_reorders_across_health_groups` is
the test that holds that line.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from recommend import CATEGORY_DIR, load_category, recommend  # noqa: E402
from taste_similarity import (HEALTH_EQUIVALENCE_EPSILON, break_ties,  # noqa: E402
                              similarity, tie_groups)


# ---- similarity ----

def test_identical_tag_sets_are_fully_similar():
    tags = ["en:sugar", "en:hazelnut", "en:cocoa"]
    assert similarity(tags, tags) == 1.0


def test_disjoint_tag_sets_are_zero():
    assert similarity(["en:sugar", "en:hazelnut"], ["en:olive-oil", "en:basil"]) == 0.0


def test_partial_overlap_is_between():
    s = similarity(["en:sugar", "en:hazelnut", "en:cocoa"],
                   ["en:sugar", "en:hazelnut", "en:milk"])
    assert 0 < s < 1


def test_missing_tags_return_none_not_zero():
    """Unknown must be distinguishable from dissimilar."""
    assert similarity(None, ["en:sugar"]) is None
    assert similarity([], ["en:sugar"]) is None
    assert similarity(["en:sugar"], None) is None


def test_uninformative_tags_are_ignored():
    """Shared emulsifiers say nothing about taste, so two otherwise unrelated
    products must not look similar because both contain lecithin."""
    assert similarity(["en:e322", "en:salt", "en:olive-oil"],
                      ["en:e322", "en:salt", "en:strawberry"]) == 0.0


def test_only_uninformative_tags_is_unknown():
    assert similarity(["en:e322", "en:water"], ["en:e322", "en:salt"]) is None


# ---- tie grouping ----

def test_close_values_share_a_group():
    assert tie_groups([0.0, 0.0, 0.01]) == [0, 0, 0]


def test_distant_values_split_groups():
    groups = tie_groups([0.0, 0.0, 5.0, 5.0])
    assert groups[0] == groups[1] and groups[2] == groups[3]
    assert groups[1] != groups[2]


def test_epsilon_boundary():
    assert tie_groups([0.0, HEALTH_EQUIVALENCE_EPSILON * 2]) == [0, 1]


# ---- the ordering guarantee ----

def test_tiebreak_reorders_within_a_tie():
    original = ["en:hazelnut", "en:cocoa", "en:milk"]
    cands = [
        {"code": "far", "value": 0.0, "tags": ["en:sesame", "en:date"]},
        {"code": "near", "value": 0.0, "tags": ["en:hazelnut", "en:cocoa", "en:milk"]},
    ]
    assert [c["code"] for c in break_ties(cands, original)] == ["near", "far"]


def test_tiebreak_never_reorders_across_health_groups():
    """The load-bearing guarantee: a tastier but less healthy product must
    never overtake a healthier one."""
    original = ["en:hazelnut", "en:cocoa"]
    cands = [
        {"code": "healthy_different", "value": 0.0, "tags": ["en:sesame"]},
        {"code": "tasty_worse", "value": 40.0, "tags": ["en:hazelnut", "en:cocoa"]},
    ]
    assert [c["code"] for c in break_ties(cands, original)][0] == "healthy_different"


def test_unknown_similarity_keeps_relative_position():
    """No tags is not evidence of a poor match, so it must not be demoted
    below a candidate that is genuinely dissimilar."""
    original = ["en:hazelnut", "en:cocoa"]
    cands = [
        {"code": "untagged", "value": 0.0, "tags": None},
        {"code": "dissimilar", "value": 0.0, "tags": ["en:sesame", "en:date"]},
    ]
    assert [c["code"] for c in break_ties(cands, original)][0] == "untagged"


def test_empty_input():
    assert break_ties([], ["en:sugar"]) == []


def test_similarity_scores_are_attached():
    cands = [{"code": "a", "value": 0.0, "tags": ["en:hazelnut"]}]
    assert break_ties(cands, ["en:hazelnut"])[0]["taste_similarity"] == 1.0


# ---- against the real dataset ----

@pytest.fixture(scope="module")
def spreads():
    if not (CATEGORY_DIR / "chocolate_spreads.parquet").exists():
        pytest.skip("chocolate_spreads.parquet missing -- run src/build_category.py")
    return load_category("Chocolate spreads")


def test_tiebreak_improves_similarity_on_real_data(spreads):
    """For a hazelnut spread, the tie-break should surface a hazelnut-based
    alternative rather than an arbitrary equally-sweet one."""
    code = "3608580118886"  # Bonne Maman hazelnut chocolate spread
    with_tb = recommend(spreads, code, "\x00none\x00", "diabetes", top_n=1,
                        use_taste_tiebreak=True)
    without = recommend(spreads, code, "\x00none\x00", "diabetes", top_n=1,
                        use_taste_tiebreak=False)
    assert with_tb and without
    assert with_tb[0].taste_similarity is not None
    assert with_tb[0].taste_similarity >= (without[0].taste_similarity or 0)


def test_tiebreak_does_not_worsen_health_on_real_data(spreads):
    """Turning the tie-break on must not raise the driver nutrient beyond the
    equivalence epsilon."""
    code = "3608580118886"
    with_tb = recommend(spreads, code, "\x00none\x00", "diabetes", top_n=1, use_taste_tiebreak=True)
    without = recommend(spreads, code, "\x00none\x00", "diabetes", top_n=1, use_taste_tiebreak=False)
    assert with_tb[0].candidate_value <= without[0].candidate_value + HEALTH_EQUIVALENCE_EPSILON
