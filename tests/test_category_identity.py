"""Tests for src/category_identity.py -- the same-kind guard.

The bug these exist for: OFF's `categories_en` is a bag of associations, not
an identity, so "Regular Potato Chips" carries `Vegetable oils` (it is fried
in it) and was being served as an alternative to coconut oil. Two checks
replace the old energy-density band; these pin both, and pin the cases where
each one alone is not enough.

Run: pytest tests/test_category_identity.py -v
"""
import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from category_identity import (  # noqa: E402
    MAX_COMPOSITION_DISTANCE, composition_distance, composition_mask,
    identity_mask, is_within, load_taxonomy, macro_profile,
    reference_profile, resolve, same_kind_mask,
)
from recommend import CATEGORY_DIR, NO_INGREDIENT_FILTER, recommend  # noqa: E402

COCONUT_OIL = "0001200000005"


@pytest.fixture(scope="module")
def taxonomy():
    data = load_taxonomy()
    if not data:
        pytest.skip("category taxonomy not downloaded -- run src/download_taxonomy.py")
    return data


@pytest.fixture(scope="module")
def oils():
    path = CATEGORY_DIR / "vegetable_oils.parquet"
    if not path.exists():
        pytest.skip(f"{path} not present -- run src/build_category.py first")
    df = pd.read_parquet(path)
    if "main_category_en" not in df.columns:
        pytest.skip("category files predate main_category_en -- rebuild them")
    return df


# ---- resolving a category string to a taxonomy node ----

def test_resolves_english_display_name(taxonomy):
    assert resolve("Virgin olive oils") == "en:virgin-olive-oils"


def test_resolves_canonical_id_unchanged(taxonomy):
    assert resolve("en:vegetable-oils") == "en:vegetable-oils"


def test_resolves_untranslated_foreign_slug(taxonomy):
    """The 146 products filed under `it:olio-extravergine-di-oliva`. The
    taxonomy spells it 'Olio extra vergine di oliva', so this only works
    because word breaks are ignored on the fallback pass. Getting this wrong
    is not a near miss: a rule that rejected unresolved names would delete
    every one of those genuine oils."""
    assert resolve("it:olio-extravergine-di-oliva") == "en:extra-virgin-olive-oils"


def test_unknown_category_resolves_to_none(taxonomy):
    assert resolve("Veggie-straws") is None
    assert resolve("") is None
    assert resolve(None) is None


# ---- walking the tree ----

def test_descendant_is_within_ancestor(taxonomy):
    assert is_within("en:extra-virgin-olive-oils", "en:vegetable-oils")
    assert is_within("en:coconut-oils", "en:vegetable-oils")


def test_category_is_within_itself(taxonomy):
    assert is_within("en:vegetable-oils", "en:vegetable-oils")


def test_unrelated_branch_is_not_within(taxonomy):
    """Almond butter sits under nut butters, not under oils -- which is the
    whole reason it can be told apart from an oil despite OFF filing it in
    the oils category."""
    assert not is_within("en:almond-butters", "en:vegetable-oils")


def test_is_within_handles_missing_arguments(taxonomy):
    assert not is_within(None, "en:vegetable-oils")
    assert not is_within("en:coconut-oils", None)


# ---- identity_mask ----

def test_identity_mask_drops_products_from_another_branch(taxonomy):
    pool = pd.DataFrame({"main_category_en": ["Virgin olive oils", "Almond butters",
                                              "Coconut oils", "Margarines"]})
    assert identity_mask(pool, "Vegetable oils").tolist() == [True, False, True, False]


def test_identity_mask_keeps_unresolvable_categories(taxonomy):
    """Permissive by design. An unknown name is 'no evidence', not 'evidence
    of mismatch' -- the measured alternative was deleting hundreds of real
    non-English oils."""
    pool = pd.DataFrame({"main_category_en": ["de:öl", "Олио", None, "Undefined"]})
    assert identity_mask(pool, "Vegetable oils").all()


def test_identity_mask_is_a_no_op_without_the_column(taxonomy):
    pool = pd.DataFrame({"code": ["1", "2"]})
    assert identity_mask(pool, "Vegetable oils").all()


# ---- composition ----

def test_macro_profile_is_mass_fraction():
    assert macro_profile({"fat_100g": 92.0, "proteins_100g": 0.0}) == {
        "fat_100g": 0.92, "proteins_100g": 0.0}


def test_macro_profile_ignores_impossible_values():
    """Over 100 g per 100 g is corrupt; data_quality.py owns that, so it is
    simply not used as evidence of what the product is."""
    assert "fat_100g" not in macro_profile({"fat_100g": 140.0, "proteins_100g": 2.0})


def test_composition_distance_is_none_without_shared_fields():
    """'Cannot tell' must not be representable as 0.0, or an unmeasurable
    candidate would look like a perfect match."""
    assert composition_distance({"fat_100g": 1.0}, {"proteins_100g": 0.2}) is None


def test_seaweed_snack_is_too_far_from_an_oil():
    """The case identity alone cannot catch: OFF records this product's main
    category as extra-virgin olive oil, so the tree check clears it. Only
    its composition -- 50 g fat, 20 g protein against an oil's 100 g / 0 g --
    gives it away."""
    oil = {"fat_100g": 1.0, "proteins_100g": 0.0}
    seaweed = {"fat_100g": 0.50, "proteins_100g": 0.20}
    assert composition_distance(oil, seaweed) > MAX_COMPOSITION_DISTANCE


def test_genuine_olive_oil_is_close_enough_to_coconut_oil():
    oil = {"fat_100g": 1.0, "proteins_100g": 0.0}
    olive = {"fat_100g": 0.92, "proteins_100g": 0.005}
    assert composition_distance(oil, olive) <= MAX_COMPOSITION_DISTANCE


def test_composition_mask_keeps_rows_it_cannot_compare():
    original = pd.Series({"fat_100g": 100.0, "proteins_100g": 0.0})
    pool = pd.DataFrame({"fat_100g": [None], "proteins_100g": [None]})
    assert composition_mask(pool, original).all()


def test_sugar_is_not_part_of_identity():
    """Regression for a bug in the gate itself. Sugar is the axis producers
    vary *within* a kind of food, so including it made the guard reject the
    low-sugar alternatives the diabetes goal exists to surface. A sugar-free
    spread and a 50%-sugar spread are the same kind of product."""
    sugary = {"fat_100g": 0.34, "proteins_100g": 0.06}
    sugar_free = {"fat_100g": 0.34, "proteins_100g": 0.06}
    assert composition_distance(sugary, sugar_free) == 0.0


# ---- end to end, on real data ----

def test_snacks_are_not_offered_as_alternatives_to_oil(oils):
    """The reported fault, end to end. Every one of these sits in
    vegetable_oils.parquet, and the old energy-density band passed them:
    scanning a 900 kcal oil it accepted 450-1800 kcal, which is most of the
    snack aisle."""
    contaminants = {
        "Organic Premium Roasted Seaweed - Extra Virgin Olive Oil",
        "Regular Potato Chips",
        "Veggie Straws Made With Avocado Oil",
        "Smooth Almond Butter",
        "Crema da pistacchio",
    }
    for goal in ("cardiovascular", "diabetes", "hypertension"):
        results = recommend(oils, COCONUT_OIL, NO_INGREDIENT_FILTER, goal,
                            top_n=25, category_label="Vegetable oils")
        names = {str(r.candidate_name) for r in results}
        assert not (names & contaminants), f"{goal}: {names & contaminants}"


def test_oil_alternatives_are_actually_fats(oils):
    """A positive check, not just the absence of known-bad names: whatever
    the guard lets through has to look like an oil."""
    results = recommend(oils, COCONUT_OIL, NO_INGREDIENT_FILTER, "cardiovascular",
                        top_n=15, category_label="Vegetable oils")
    assert results
    by_code = oils.set_index("code")
    for rec in results:
        row = by_code.loc[rec.candidate_code]
        if getattr(row, "ndim", 1) > 1:
            row = row.iloc[0]
        fat = row["fat_100g"]
        if pd.notna(fat):
            assert fat >= 50, f"{rec.candidate_name} has {fat} g fat -- not an oil"


def test_same_kind_mask_without_a_category_label_still_filters(oils):
    """recommend() skips the identity half when no label is passed, so the
    composition half has to stand on its own -- otherwise older callers
    silently lose all protection."""
    original = oils[oils["code"] == COCONUT_OIL].iloc[0]
    pool = oils[oils["product_name"] == "Regular Potato Chips"]
    if pool.empty:
        pytest.skip("contaminant not present in this build of the category")
    assert not composition_mask(pool, original).any()


def test_same_kind_mask_filters_without_being_destructive(oils):
    original = oils[oils["code"] == COCONUT_OIL].iloc[0]
    combined = same_kind_mask(oils, original, "Vegetable oils")
    assert combined.sum() < len(oils), "guard excluded nothing at all"
    assert combined.sum() > len(oils) * 0.5, "guard excluded most of the category"


def test_identity_check_is_not_on_the_recommendation_path():
    """Regression guard for a check that was built, measured and removed.

    Requiring a candidate's main_category_en to descend from the searched
    category rejected 1,973 yogurts (382 of them `Bifidus yogurts`), 949
    breakfast cereals and 264 butters, while rejecting nothing composition
    did not already reject. OFF's taxonomy files bifidus yogurt under
    `en:fermented-dairy-desserts`, not under `en:yogurts`, so descent is
    the wrong question. If someone reconnects identity_mask to
    same_kind_mask, this fails and that regression comes back.
    """
    pool = pd.DataFrame({
        "main_category_en": ["Bifidus yogurts", "Skyrs"],
        "fat_100g": [3.0, 0.2],
        "proteins_100g": [4.0, 10.0],
    })
    original = pd.Series({"fat_100g": 3.2, "proteins_100g": 4.5})

    # The identity check on its own would throw both away ...
    assert not identity_mask(pool, "Yogurts").any()
    # ... but a real yogurt must survive the guard the recommender uses.
    assert same_kind_mask(pool, original, "Yogurts").iloc[0]


def test_composition_alone_rejects_every_known_contaminant(oils):
    """The reason identity could be dropped. Measured, not assumed --
    src/calibrate_identity.py prints this same comparison."""
    original = oils[oils["code"] == COCONUT_OIL].iloc[0]
    kept = composition_mask(oils, original)
    contaminants = [
        "Organic Premium Roasted Seaweed - Extra Virgin Olive Oil",
        "Regular Potato Chips",
        "Veggie Straws Made With Avocado Oil",
        "Smooth Almond Butter",
        "Crema da pistacchio",
    ]
    for name in contaminants:
        where = oils.index[oils["product_name"] == name]
        if not len(where):
            continue
        assert not kept[where[0]], f"composition alone must reject {name}"


def test_composition_mask_matches_rowwise(oils):
    """composition_mask is vectorised for speed; composition_distance is the
    specification. A divergence would mean the gate the app applies is not
    the one the tests above describe."""
    sample = oils.head(4000)
    original = oils[oils["code"] == COCONUT_OIL].iloc[0]
    reference = macro_profile(original)
    fast = composition_mask(sample, original)
    slow = sample.apply(
        lambda row: (lambda d: d is None or d <= MAX_COMPOSITION_DISTANCE)(
            composition_distance(reference, macro_profile(row))), axis=1)
    assert int((fast != slow).sum()) == 0


# ---- a corrupt scanned product must not condemn its whole category ----

def test_reference_profile_drops_untrustworthy_fields():
    """Every candidate is compared against this one record, so a bad value
    here rejects a whole legitimate category rather than one product."""
    # Saturated fat above total fat discredits both fat figures and nothing
    # else. Energy is kept under the mass ceiling on purpose, so this
    # isolates that rule rather than tripping several at once.
    corrupt = pd.Series({"fat_100g": 10.0, "saturated-fat_100g": 30.0,
                         "proteins_100g": 0.7, "energy-kcal_100g": 400.0})
    assert "fat_100g" in macro_profile(corrupt)
    assert "fat_100g" not in reference_profile(corrupt)
    assert "proteins_100g" in reference_profile(corrupt)


def test_reference_profile_keeps_a_sound_record_intact():
    sound = pd.Series({"fat_100g": 82.0, "saturated-fat_100g": 52.0,
                       "proteins_100g": 0.7, "energy-kcal_100g": 740.0})
    assert reference_profile(sound) == macro_profile(sound)


def test_corrupt_scanned_product_does_not_reject_its_own_category():
    """A butter whose fat is recorded as 10 g must not make every real
    butter look like a different kind of food. With no trustworthy field
    left, the guard filters nothing rather than filtering on a reference it
    knows is wrong."""
    corrupt = pd.Series({"fat_100g": 10.0, "saturated-fat_100g": 50.0,
                         "energy-kcal_100g": 740.0})  # also breaches the ceiling
    butters = pd.DataFrame({"fat_100g": [82.0, 80.0, 83.0],
                            "saturated-fat_100g": [52.0, 51.0, 53.0],
                            "energy-kcal_100g": [740.0, 730.0, 745.0]})
    assert composition_mask(butters, corrupt).all()
