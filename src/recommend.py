"""Deterministic health-verdict + recommendation logic (vision.md Section 4/5).

No LLM anywhere in this file. It operates directly on fields Open Food Facts
already gives us in structured form for products already in our fetched
dataset (nutriments, ingredients_text, categories_tags_en). The LLM parser
(src/schema.py) is only needed for input NOT already structured in OFF -- a
fresh scan of a product with no existing record. Building and testing this
layer first, against real data we already have, means a bug here can't be
confused with LLM noise.

Ranking is deliberately single-driver-per-goal, not a blended/weighted score
across multiple nutrients. See README "Phase 2 refinements" for why: vision.md
6a's whole evaluation methodology (condition-specific clinical guidelines,
e.g. DASH for sodium) only makes sense against a single named driver per
goal. A hand-weighted formula across several nutrients would be exactly the
kind of arbitrary, unvalidatable formula Section 6a explicitly rejects
Nutri-Score for being.
"""
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from category_identity import same_kind_mask
from data_quality import assess, rankable_mask
from taste_similarity import break_ties, similarity

# Some product names in this dataset use non-Latin1 scripts (Cyrillic, Greek).
# Windows' console defaults to cp1252, which can't encode those at all and
# raises rather than mangling -- force UTF-8 so printing real product names
# doesn't crash the script.
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "chocolate_spreads.parquet"
CATEGORY_DIR = Path(__file__).resolve().parent.parent / "data" / "categories"


def load_category(name: str) -> pd.DataFrame:
    """Load one category built by build_category.py (e.g. "Vegetable oils").

    Known gap: these files are built from the bulk dump by exact category
    name, and OFF stores some products under untranslated category slugs its
    own taxonomy doesn't recognise -- the canonical French Nutella sits under
    "en:pates-a-tartiner-au-chocolat". Measured at ~5% of a category (3,763
    built vs 3,972 the search API reports for chocolate spreads). Those
    products are missing as candidates here."""
    path = CATEGORY_DIR / (re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") + ".parquet")
    if not path.exists():
        available = sorted(p.stem for p in CATEGORY_DIR.glob("*.parquet")) if CATEGORY_DIR.exists() else []
        raise FileNotFoundError(
            f"No built category at {path}.\n"
            f"Available: {available or '(none -- run src/build_category.py)'}")
    return pd.read_parquet(path)

# One config per supported health goal: which per-100g field drives ranking,
# a human label for that field, and the absolute high/medium/low bounds for
# it. Lower is better for every goal currently supported (sodium/sugar/sat-fat
# are all "less is healthier" drivers -- a goal with the opposite direction
# would need an explicit sort direction, not just a driver field).
#
# PROVENANCE OF THE LOW/HIGH NUMBERS (see README "Phase 2 refinements" for
# the full writeup). These were originally generic UK FSA "traffic light"
# values -- condition-agnostic, and vision.md 6a explicitly wants
# condition-specific clinical guidance instead (DASH for sodium, etc.).
# Re-derived them from named clinical/public-health daily targets instead.
# Important honesty note: none of DASH/WHO/AHA publish an official per-100g-
# of-product cutoff -- they're whole-day dietary targets. The per-100g
# numbers below are this project's own conversion ("how much of a day's
# clinical budget would one 100g serving use"), not a number you can cite
# directly from the source. That conversion is the actual finding: the UK
# FSA numbers already landed close to what this derivation gives, so the
# real fix was correct attribution and a goal-specific explanation, not
# different numbers.
#   - hypertension: DASH lower/stricter sodium target = 1,500 mg/day
#     (NIH/NHLBI, https://www.nhlbi.nih.gov/education/dash/following-dash).
#     high=0.6g/100g means one 100g serving alone uses 40% of that day's budget.
#   - diabetes: WHO's stricter free-sugar target, <5% of energy, is ~25 g/day
#     on a 2,000 kcal reference diet (WHO, https://www.who.int/publications/i/item/WHO-NMH-NHD-15.3).
#     high=22.5g/100g means one 100g serving uses 90% of that day's budget.
#   - cardiovascular: AHA's saturated-fat target, <6% of calories, is ~13 g/day
#     on a 2,000 kcal reference diet (AHA, https://www.heart.org/en/healthy-living/healthy-eating/eat-smart/fats/saturated-fats).
#     high=5g/100g means one 100g serving uses 38% of that day's budget.
# low/high for cardiovascular and hypertension are also each within range of
# FDA's own per-serving "Low Sodium" (<=140mg/RACC) and "Low Saturated Fat"
# (<=1g/RACC and <=15% calories) claim definitions (21 CFR 101.61/101.62),
# though those are per-serving, not per-100g, so they're a sanity check here,
# not the source of the numbers.
GOAL_CONFIG = {
    "hypertension": {
        "driver_field": "sodium_100g",
        "driver_label": "sodium",
        "low": 0.12, "high": 0.6,
        "daily_budget_g": 1.5,
        "daily_budget_source": "DASH lower sodium target, NIH/NHLBI",
    },
    "diabetes": {
        "driver_field": "sugars_100g",
        "driver_label": "sugar",
        "low": 5.0, "high": 22.5,
        "daily_budget_g": 25.0,
        "daily_budget_source": "WHO stricter free-sugar target (<5% of energy)",
    },
    "cardiovascular": {
        "driver_field": "saturated-fat_100g",
        "driver_label": "saturated fat",
        "low": 1.5, "high": 5.0,
        "daily_budget_g": 13.0,
        "daily_budget_source": "AHA saturated-fat target (<6% of calories)",
    },
}

# An exact 0.0 for a nutrient that's almost never truly zero is a known OFF
# failure mode: a contributor leaves the field blank and it gets stored as 0
# rather than null. Confirmed on this dataset for all three driver fields --
# see README "Phase 2 findings":
#   - sugars_100g: a real Nutella listing has sugars_100g=0.0 while its own
#     ingredients_text lists sugar as the first ingredient
#   - saturated-fat_100g: 2 of 3 zero rows list palm oil / vegetable fats as
#     ingredients (palm oil is ~50% saturated fat)
# Since ranking sorts ascending, a bogus zero always wins the #1 spot. But
# some products are genuinely trace-free (e.g. maltitol/stevia-sweetened, 0
# added sugar), so this can't just be filtered out -- it has to be surfaced.
SUSPECT_ZERO_FIELDS = {"sugars_100g", "sodium_100g", "salt_100g", "saturated-fat_100g"}

# Below this many grams per 100 g, a driver value is treated the same as an
# exact zero: not a measurement.
#
# Exactly 0.0 was the original test, and it was too narrow. Real examples
# that slipped through it: a hazelnut cocoa spread recording 5e-05 g sugar,
# a dipping sauce at 3e-10 g sodium, a cheese at 6e-08 g. A nutrition label
# states values to about 0.01 g, and even a per-serving conversion cannot
# turn that into a tenth of a nanogram -- those are unit errors or blank
# fields, and they sort to the top exactly like a placeholder zero.
#
# 0.001 g/100 g = 1 mg/100 g, below anything a label reports. It covers
# 2,897 of 1,316,188 driver values across the 15 categories (0.22%), on top
# of the 11.9% that are exactly zero.
NEGLIGIBLE_DRIVER_G = 0.001

# Stands for "the user named no ingredient to avoid". Ranking still runs; the
# exclusion filter simply passes everything. The NUL bytes guarantee it can
# never collide with real ingredient text.
#
# It is a value, not a flag, because the exclusion filter takes a string --
# but that made it previously leak into user-facing output as
# "Does not contain '<NUL>none<NUL>'". _build_reasons() now checks for it, so
# every caller must use THIS constant rather than inventing its own sentinel.
NO_INGREDIENT_FILTER = "\x00no-ingredient-exclusion\x00"

# Removed: ENERGY_COMPARABILITY = (0.5, 2.0), an energy-density band that
# used to stand in for "same kind of food". It was built against raspberries
# (31 kcal) filed under Vegetable oils, and it worked on that. It did not
# work on the rest of the problem: scanning a 900 kcal oil, the band
# accepted 450-1800 kcal, so 560 kcal potato chips and 600 kcal roasted
# seaweed were served as alternatives to coconut oil. It also could not see
# the 32% of the oils category with no energy value at all. Replaced by the
# two checks in category_identity.py.


def traffic_light(goal: str, value: Optional[float]) -> str:
    """Absolute high/medium/low label. See the provenance note on GOAL_CONFIG
    for where these cutoffs actually come from."""
    if value is None:
        return "unknown"
    cfg = GOAL_CONFIG[goal]
    if value <= cfg["low"]:
        return "low"
    if value >= cfg["high"]:
        return "high"
    return "medium"


@dataclass
class Recommendation:
    original_code: str
    original_name: str
    original_value: Optional[float]
    candidate_code: str
    candidate_name: str
    candidate_value: Optional[float]
    goal: str
    driver_field: str
    improvement_pct: Optional[float]
    avoid_ingredient: str
    exclusion_unverified: bool = False
    reasons: list[str] = field(default_factory=list)
    # Phase 3: ingredient-overlap proxy for flavour similarity, 0.0-1.0.
    # None means neither product had usable ingredient tags -- unknown, not
    # dissimilar. Used only to order health-equivalent candidates.
    taste_similarity: Optional[float] = None
    # Nutrients outside the stated goal on which this candidate lands in the
    # 'high' band. Each entry is {goal, field, label, value}. See
    # off_goal_warnings() for why these are surfaced rather than filtered.
    off_goal_risks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def has_off_goal_risk(self) -> bool:
        """True when this candidate is good for the goal the user asked about
        but lands in the 'high' band for a different one. Such candidates are
        shown last and carry a warning rather than being hidden -- see
        off_goal_warnings()."""
        return bool(self.off_goal_risks)

    @property
    def needs_verification(self) -> bool:
        """True when the candidate's driver value is an unverified exact
        zero -- could be a real trace-free product, could be missing data
        stored as 0. Don't trust this recommendation without checking
        ingredients_text by hand."""
        return (self.driver_field in SUSPECT_ZERO_FIELDS
                and self.candidate_value is not None
                and not pd.isna(self.candidate_value)
                and self.candidate_value < NEGLIGIBLE_DRIVER_G)

    @property
    def still_high(self) -> bool:
        """True when even this 'best available' candidate is still in the
        absolute 'high' band for the goal's driver -- i.e. it's a relative
        improvement over the original but not, on its own, a genuinely
        healthy choice for the stated goal."""
        return traffic_light(self.goal, self.candidate_value) == "high"


def excludes_ingredient(ingredients_text: Optional[str], avoid: str) -> bool:
    """True only if `avoid` is confirmed absent from the product's ingredient
    text. A product with missing ingredients_text can't be verified either
    way, so it's treated as NOT confirmed-excluded (conservative: dropped
    from candidates rather than silently assumed safe).

    NB: missing values here can arrive as a float NaN (not None) from the
    pyarrow-backed string column, and `not nan` is False in Python (NaN is
    truthy) -- so this must use pd.isna(), not a bare truthiness check.

    KNOWN LIMITATION -- confirmed as a real bug, not theoretical: this is a
    literal English-language substring match. "Nutella 600g" (code
    8000500367582) has Arabic ingredients_text containing زيت النخيل ("palm
    oil"); avoid_ingredient="palm oil" does NOT match it as a substring, so
    this function wrongly reports palm oil as absent. Since this dataset is
    heavily multilingual (see Step 1 data notes), this false negative is not
    an edge case. See `looks_non_latin_script` -- callers must not present
    this as a confirmed exclusion when that flag is True.
    """
    if pd.isna(ingredients_text) or not ingredients_text:
        return False
    return avoid.lower() not in ingredients_text.lower()


# Ingredient families for tag-based exclusion. Measured on the 4.5M-product
# dump: of products whose text mentions palm, only 61.7% carry the exact tag
# `en:palm-oil`, while 98.9% carry some palm tag -- en:palm-oil-and-fat
# (99,919), en:palm-kernel-oil (22,361), en:palm-fat (15,850) and more. So
# matching one exact tag silently clears ~38% of products that do contain it.
# `exclude` is matched as a substring of the tag; `allow` protects unrelated
# ingredients that merely share the word (en:retinyl-palmitate is vitamin A,
# and appears 19,418 times).
INGREDIENT_FAMILIES = {
    "palm oil": {"exclude": ["palm"], "allow": ["palmitate", "palmitic"]},
    "soy": {"exclude": ["soy", "soja"], "allow": []},
    "milk": {"exclude": ["milk", "lait", "lactose", "whey"], "allow": ["milk-thistle"]},
    "hazelnut": {"exclude": ["hazelnut", "noisette"], "allow": []},
    "sugar": {"exclude": ["sugar", "sucre"], "allow": ["sugar-free"]},
}


def excludes_ingredient_by_tags(tags, avoid: str) -> Optional[bool]:
    """Exclusion using OFF's `ingredients_tags`, which are language-independent
    -- this is what catches palm oil written as زيت النخيل, which the text
    matcher above cannot.

    Returns True (confirmed absent), False (found), or None when the product
    has no tags at all and the caller must fall back to text. Tag coverage is
    only ~66% in the built chocolate-spreads file, so None is common."""
    if tags is None or len(tags) == 0:
        return None
    fam = INGREDIENT_FAMILIES.get(avoid.lower())
    needles = fam["exclude"] if fam else [avoid.lower().replace(" ", "-")]
    allow = fam["allow"] if fam else []
    for tag in tags:
        t = str(tag).lower()
        if any(a in t for a in allow):
            continue
        if any(n in t for n in needles):
            return False
    return True


def looks_non_latin_script(text: Optional[str]) -> bool:
    """Cheap heuristic, not a real language detector: True if `text` contains
    characters outside the Latin/Latin-Extended range (Arabic, Cyrillic,
    Greek, CJK, ...). Used only to decide whether an English-term ingredient
    match is trustworthy enough to state as a confirmed exclusion."""
    if pd.isna(text) or not text:
        return False
    return any(ord(ch) > 0x24F for ch in text)


def same_category_mask(df: pd.DataFrame, original_cats) -> pd.Series:
    """Any overlap in categories_tags_en counts as 'same category'. A no-op
    on this single-category dataset (everything already is chocolate-spreads)
    but real once more categories are pulled."""
    original_set = set(original_cats) if original_cats is not None else set()
    return df["categories_tags_en"].apply(
        lambda cats: bool(original_set & set(cats)) if cats is not None else False
    )


def off_goal_warnings(row, goal: str) -> list[dict[str, Any]]:
    """Nutrients outside the stated goal on which this product is 'high'.

    Why this exists. Ranking is driven by one nutrient per goal, which is
    what makes a verdict a deterministic function of the goal (vision.md
    §5). But it means a product can be offered as "better" while being bad
    in a way the user was not asking about: scanning coconut oil for
    hypertension returned another coconut oil with 85.7 g saturated fat,
    correctly, because hypertension ranks on sodium and never looks at fat.

    The verdict is not wrong -- it is answering the question it was asked --
    so this does not change the verdict. It records what the goal's own
    driver cannot see, so the caller can show it and rank it last. Nothing
    is hidden: the product is still offered, with its risk stated.
    """
    quality = assess(row)
    risks = []
    for other_goal, cfg in GOAL_CONFIG.items():
        if other_goal == goal:
            continue
        field_name = cfg["driver_field"]
        value = row.get(field_name)
        if value is None or pd.isna(value):
            # Never recorded. Reported as missing elsewhere in the response;
            # silence here rather than inventing a risk from an empty field.
            continue
        if not quality.is_rankable(field_name):
            # Recorded, but the record contradicts itself -- 27 butters claim
            # 82 g fat and 0 g saturated fat. Reading that 0 as "low" is how
            # a corrupt record turns into a clean bill of health, so it is
            # reported as unverifiable instead of either safe or high.
            risks.append({"goal": other_goal, "field": field_name,
                          "label": cfg["driver_label"], "value": float(value),
                          "kind": "unverifiable"})
        elif traffic_light(other_goal, float(value)) == "high":
            risks.append({"goal": other_goal, "field": field_name,
                          "label": cfg["driver_label"], "value": float(value),
                          "kind": "high"})
    return risks


def unverified_zero_mask(pool: pd.DataFrame, driver: str) -> pd.Series:
    """Rows whose driver value is an exact 0 that nothing corroborates.

    An exact 0.0 on a nutrient that is almost never truly zero is a known
    OFF failure mode: a contributor leaves the field blank and it is stored
    as 0. Since ranking sorts ascending, those rows win.

    The caveat for this has existed since the recommender was written, but
    it only ever *labelled* the product -- it still came first. Expanding
    from 5 categories to 15 showed what that costs: **38 of 45 top
    recommendations were an unverified exact zero**, including mustard,
    bread and cheese all claiming 0 g sodium. The caveat was being attached
    to the one product the user was most likely to act on.

    So these are now demoted, not just labelled. They are not dropped,
    because genuinely trace-free products exist -- a sugar-free soda really
    does have 0 g sugar -- and filtering would remove real answers along
    with the placeholders.
    """
    if not len(pool) or driver not in pool.columns:
        return pd.Series(False, index=pool.index)
    if driver not in SUSPECT_ZERO_FIELDS:
        return pd.Series(False, index=pool.index)
    values = pd.to_numeric(pool[driver], errors="coerce")
    return (values < NEGLIGIBLE_DRIVER_G).fillna(False)


def off_goal_risk_mask(pool: pd.DataFrame, goal: str) -> pd.Series:
    """Vectorised `off_goal_warnings(...) != []`, for ordering the pool.

    Exists only for speed: the per-row version calls assess() once per
    product, which is far too slow across 17,000 candidates. The two must
    agree, and test_off_goal_mask_matches_per_row_version pins that.
    """
    if not len(pool):
        return pd.Series(dtype=bool, index=pool.index)

    risky = pd.Series(False, index=pool.index)
    for other_goal, cfg in GOAL_CONFIG.items():
        if other_goal == goal:
            continue
        field_name = cfg["driver_field"]
        if field_name not in pool.columns:
            continue
        values = pd.to_numeric(pool[field_name], errors="coerce")
        present = values.notna()
        trustworthy = rankable_mask(pool, field_name)
        risky |= present & (~trustworthy | (values >= cfg["high"]))
    return risky


def _build_reasons(candidate_name: str, avoid_ingredient: str, driver_label: str,
                    orig_val: Optional[float], cand_val: Optional[float], pct: Optional[float],
                    needs_verification: bool, still_high: bool, exclusion_unverified: bool,
                    daily_budget_g: float, daily_budget_source: str) -> list[str]:
    """vision.md Section 4 ("Output"): every recommendation needs a reason,
    not just a ranked list. These are built from the same comparison the
    ranking already made -- nothing generated, nothing beyond what's printed
    elsewhere in the report. The daily-budget line is what makes this
    goal-specific rather than a generic "amount is high/low" label -- see
    GOAL_CONFIG's provenance note for where daily_budget_g comes from."""
    if avoid_ingredient == NO_INGREDIENT_FILTER:
        # No ingredient was named, so there is nothing to report about one.
        # Saying anything here would mean showing the sentinel to a user.
        reasons = []
    elif exclusion_unverified:
        reasons = [f"CAVEAT: '{avoid_ingredient}' not found as an English-language substring in "
                   f"ingredients_text, but this text looks non-Latin-script -- the exclusion check is "
                   f"English-only and may miss the ingredient under its name in another language"]
    else:
        reasons = [f"Does not contain '{avoid_ingredient}' (confirmed absent from ingredients_text)"]
    if pct is not None:
        reasons.append(f"{driver_label.capitalize()} is {pct:.0f}% lower than the original "
                        f"({cand_val:g}g vs {orig_val:g}g per 100g)")
    else:
        reasons.append(f"{driver_label.capitalize()}: {cand_val:g}g per 100g (original value unavailable "
                        f"for comparison)")
    if cand_val is not None:
        budget_pct = 100 * cand_val / daily_budget_g
        reasons.append(f"A 100g serving uses {budget_pct:.0f}% of the {daily_budget_source} "
                        f"({daily_budget_g:g}g/day)")
    if needs_verification:
        reasons.append(f"CAVEAT: {driver_label} is an unverified exact 0 -- could be a real trace-free "
                        f"product or missing data stored as 0; check ingredients_text before trusting this")
    if still_high:
        reasons.append(f"CAVEAT: still rated 'high' for {driver_label} in absolute terms, despite being "
                        f"an improvement over the original")
    return reasons


def recommend(df: pd.DataFrame, original_code: str, avoid_ingredient: str, goal: str,
              top_n: int = 3, use_taste_tiebreak: bool = True,
              category_label: Optional[str] = None) -> list[Recommendation]:
    """Rank alternatives to `original_code` for `goal`.

    `category_label` is the human category name the candidates were loaded
    from ("Vegetable oils"). It is what the identity gate resolves against
    in the taxonomy; without it that gate is skipped and only the
    composition check applies, so callers should pass it.

    Returns the ranked list only. Callers that need to tell the user what
    was demoted out of view -- which the API does -- use
    recommend_detailed() instead.
    """
    results, _ = recommend_detailed(df, original_code, avoid_ingredient, goal,
                                    top_n=top_n, use_taste_tiebreak=use_taste_tiebreak,
                                    category_label=category_label)
    return results


def recommend_detailed(df: pd.DataFrame, original_code: str, avoid_ingredient: str,
                       goal: str, top_n: int = 3, use_taste_tiebreak: bool = True,
                       category_label: Optional[str] = None,
                       ) -> tuple[list[Recommendation], dict[str, Any]]:
    """recommend(), plus a summary of what off-goal demotion pushed out of
    sight. See _demotion_summary for why that summary has to exist."""
    if goal not in GOAL_CONFIG:
        raise ValueError(f"Unknown goal '{goal}'. Supported: {list(GOAL_CONFIG)}")
    cfg = GOAL_CONFIG[goal]
    driver = cfg["driver_field"]

    original_rows = df[df["code"] == original_code]
    if original_rows.empty:
        raise ValueError(f"Product code {original_code} not found in dataset")
    original = original_rows.iloc[0]

    pool = df[df["code"] != original_code].copy()
    pool = pool[same_category_mask(pool, original["categories_tags_en"])]

    # Prefer OFF's language-independent tags; fall back to the text matcher
    # only when a product has no tags. `verified_by` records which was used,
    # so the output can say how the exclusion was actually established rather
    # than implying they're equally reliable.
    has_tags = "ingredients_tags" in pool.columns
    def decide(row):
        if has_tags:
            by_tags = excludes_ingredient_by_tags(row.get("ingredients_tags"), avoid_ingredient)
            if by_tags is not None:
                return by_tags, "tags"
        return excludes_ingredient(row.get("ingredients_text"), avoid_ingredient), "text"

    decided = pool.apply(decide, axis=1) if len(pool) else pd.Series(dtype=object)
    if len(pool):
        pool["verified_by"] = [d[1] for d in decided]
        pool = pool[[d[0] for d in decided]]
    pool = pool[pool[driver].notna()]

    # Same-kind guard. A HEURISTIC, deliberately separate from the
    # physics-based checks in data_quality.py, and not validated.
    #
    # Reason it exists: `categories_en` is a bag of associations, not an
    # identity. OFF files raspberries, sardines in olive oil, potato chips,
    # veggie straws, almond butter and roasted seaweed under "Vegetable
    # oils", because each contains or is made with oil. Their nutrient data
    # is perfectly valid -- raspberries really do have 0 g saturated fat --
    # so no plausibility rule can reject them.
    #
    # This replaces an energy-density ratio that only caught the low-energy
    # cases. Scanning a 900 kcal oil, it accepted 450-1800 kcal, which is
    # most of the snack aisle: 560 kcal potato chips and 600 kcal seaweed
    # both passed it and were served as alternatives to coconut oil. See
    # category_identity.py for the two checks that replace it, and why
    # neither alone was enough.
    if len(pool) and category_label:
        pool = pool[same_kind_mask(pool, original, category_label)]

    # A product may only be ranked on a nutrient we can actually trust.
    # Without this, a placeholder 0 sorts to the top and wins -- the coconut
    # oil failure (see data_quality.py). Products are dropped as candidates
    # for THIS goal only; they stay in the dataset and remain rankable on
    # nutrients that are fine.
    if len(pool):
        pool = pool[rankable_mask(pool, driver)]
    pool = pool.sort_values(driver)

    # Phase 3 tie-break. Health ordering is already fixed above; this only
    # reorders candidates that are health-EQUIVALENT (driver values within
    # HEALTH_EQUIVALENCE_EPSILON), preferring those whose ingredients most
    # resemble the original. It can never promote a less healthy product.
    # This matters: 16,332 of 17,092 eligible vegetable oils tie at 0 g sugar,
    # so without it the choice among them is arbitrary.
    taste_scores: dict[str, Optional[float]] = {}
    if len(pool) and use_taste_tiebreak and "ingredients_tags" in pool.columns:
        head = pool.head(max(top_n * 20, 50))
        entries = [{"code": r["code"], "value": float(r[driver]),
                    "tags": r.get("ingredients_tags")} for _, r in head.iterrows()]
        ordered = break_ties(entries, original.get("ingredients_tags"))
        taste_scores = {e["code"]: e["taste_similarity"] for e in ordered}
        rank = {e["code"]: i for i, e in enumerate(ordered)}
        head = head.assign(_taste_rank=head["code"].map(rank)).sort_values("_taste_rank")
        pool = pd.concat([head.drop(columns="_taste_rank"), pool.iloc[len(head):]])

    # Demote, do not drop. A candidate that is excellent for the stated goal
    # but 'high' on a nutrient the goal never looks at still answers the
    # question that was asked, so it stays in the results -- but it goes
    # after every candidate carrying no such risk, and it is labelled.
    #
    # This runs last, after the taste tie-break, on purpose: the tie-break
    # reorders health-equivalent candidates freely, so applying the demotion
    # before it would let a flagged product be promoted back above a clean
    # one on flavour. As a stable partition of an already-ordered pool it
    # changes nothing within either group.
    demoted = pool.iloc[0:0]
    if len(pool):
        risky = off_goal_risk_mask(pool, goal)
        unverified = unverified_zero_mask(pool, driver)
        # Two demotion reasons, ordered by how much each undermines the
        # recommendation itself:
        #   0  nothing wrong
        #   1  risky on a nutrient outside the goal -- the ranked value is
        #      still trustworthy, so it genuinely answers what was asked
        #   2  the ranked value is an unverified zero -- we cannot say it
        #      answers the question at all
        #   3  both
        # An untrustworthy driver is placed below a known off-goal risk on
        # purpose: a product that is definitely low in sugar but high in
        # saturated fat is a better answer to "lower my sugar" than one
        # whose sugar figure may be a blank field stored as 0.
        tier = unverified.astype(int) * 2 + risky.astype(int)
        pool = pool.assign(_tier=tier).sort_values("_tier", kind="stable")
        demoted = pool[pool["_tier"] > 0].drop(columns="_tier")
        pool = pool.drop(columns="_tier")

    orig_val = original[driver]

    def build(row) -> Recommendation:
        cand_val = row[driver]
        pct = 100 * (orig_val - cand_val) / orig_val if orig_val not in (None, 0) else None
        exclusion_unverified = looks_non_latin_script(row["ingredients_text"])
        rec = Recommendation(
            original_code=original["code"], original_name=original["product_name"],
            original_value=orig_val, candidate_code=row["code"], candidate_name=row["product_name"],
            candidate_value=cand_val, goal=goal, driver_field=driver, improvement_pct=pct,
            avoid_ingredient=avoid_ingredient, exclusion_unverified=exclusion_unverified,
        )
        rec.reasons = _build_reasons(rec.candidate_name, avoid_ingredient, cfg["driver_label"],
                                      orig_val, cand_val, pct, rec.needs_verification, rec.still_high,
                                      exclusion_unverified, cfg["daily_budget_g"], cfg["daily_budget_source"])
        rec.taste_similarity = taste_scores.get(
            row["code"], similarity(original.get("ingredients_tags"), row.get("ingredients_tags")))
        if rec.taste_similarity is not None:
            rec.reasons.append(
                f"Shares {rec.taste_similarity:.0%} of its ingredients with the original "
                f"(used only to choose between equally healthy options)")
        rec.off_goal_risks = off_goal_warnings(row, goal)
        for risk in rec.off_goal_risks:
            if risk["kind"] == "high":
                rec.reasons.append(
                    f"WARNING: good for {goal}, but high in {risk['label']} "
                    f"({risk['value']:g}g per 100g) -- that matters for "
                    f"{risk['goal']}, which is not the goal you selected. "
                    f"Shown below alternatives without this problem.")
            else:
                rec.reasons.append(
                    f"WARNING: this product's {risk['label']} "
                    f"({risk['value']:g}g per 100g) contradicts its other "
                    f"values, so it cannot be checked for {risk['goal']}. "
                    f"Not evidence that it is safe on that nutrient. Shown "
                    f"below alternatives without this problem.")
        return rec

    results = [build(row) for _, row in pool.head(top_n).iterrows()]
    return results, _demotion_summary(demoted, results, goal, build)


def _demotion_summary(demoted: pd.DataFrame, shown: list[Recommendation], goal: str,
                      build) -> dict[str, Any]:
    """What the demotion took out of view, so the caller can say so.

    Without this the off-goal warning is unreachable in practice. Demoted
    candidates sort behind every clean one, and measured across all five
    categories and all three goals, none reaches the top 20 -- the API's
    ceiling. The feature worked and no user could ever see it. A count, a
    breakdown and a few examples make it visible without putting a riskier
    product back in front of a safer one.
    """
    if not len(demoted):
        return {"total": 0, "reasons": {}, "examples": []}

    reasons: dict[str, int] = {}
    driver = GOAL_CONFIG[goal]["driver_field"]
    label = GOAL_CONFIG[goal]["driver_label"]
    zeros = int(unverified_zero_mask(demoted, driver).sum())
    if zeros:
        reasons[f"{label} recorded as an unverified 0"] = zeros
    for _, row in demoted.iterrows():
        for risk in off_goal_warnings(row, goal):
            key = (f"high in {risk['label']}" if risk["kind"] == "high"
                   else f"{risk['label']} cannot be verified")
            reasons[key] = reasons.get(key, 0) + 1

    # Examples are only worth carrying when none of the demoted candidates
    # made the visible list anyway.
    already_visible = any(r.has_off_goal_risk or r.needs_verification
                          for r in shown)
    examples = ([] if already_visible
                else [build(row) for _, row in demoted.head(3).iterrows()])
    return {"total": int(len(demoted)),
            "reasons": dict(sorted(reasons.items(), key=lambda kv: -kv[1])),
            "examples": examples}


def print_recommendation_report(df: pd.DataFrame, original_code: str, avoid_ingredient: str,
                                goal: str, category_label: Optional[str] = None) -> None:
    original = df[df["code"] == original_code].iloc[0]
    cfg = GOAL_CONFIG[goal]
    driver = cfg["driver_field"]
    print(f"Original: {original['product_name']} ({original_code})")
    orig_driver_val = original[driver]
    print(f"  {driver} = {orig_driver_val}  [{traffic_light(goal, orig_driver_val)}]")
    if pd.notna(orig_driver_val):
        budget_pct = 100 * orig_driver_val / cfg["daily_budget_g"]
        print(f"  -> a 100g serving of the ORIGINAL already uses {budget_pct:.0f}% of the "
              f"{cfg['daily_budget_source']} ({cfg['daily_budget_g']:g}g/day)")
    print(f"Goal: {goal}  |  Avoid: '{avoid_ingredient}'")
    print()

    results = recommend(df, original_code, avoid_ingredient, goal,
                        category_label=category_label)
    if not results:
        print(f"  No candidates found in the same category that both exclude "
              f"'{avoid_ingredient}' and have a non-null {driver}.")
        return

    for i, r in enumerate(results, start=1):
        pct_str = f"{r.improvement_pct:+.1f}%" if r.improvement_pct is not None else "n/a"
        print(f"  #{i}: {r.candidate_name} ({r.candidate_code})")
        print(f"      {driver} = {r.candidate_value}  [{traffic_light(goal, r.candidate_value)}]  "
              f"({pct_str} vs original)")
        for reason in r.reasons:
            print(f"      - {reason}")


NUTELLA_CODE = "3017620425035"  # French ingredients_text: sucre, huile de palme, noisettes, lait, soja

# Scenario demo -- for manual review, not pass/fail. See tests/test_recommend.py
# for automated invariant checks. Deliberately includes an edge case expected
# to return nothing (scenario 5) and an error case (scenario 6), not just the
# happy path.
SCENARIOS = [
    dict(original_code=NUTELLA_CODE, avoid_ingredient="palm oil", goal="diabetes"),
    dict(original_code=NUTELLA_CODE, avoid_ingredient="palm oil", goal="hypertension"),
    dict(original_code=NUTELLA_CODE, avoid_ingredient="palm oil", goal="cardiovascular"),
    dict(original_code=NUTELLA_CODE, avoid_ingredient="lait", goal="cardiovascular"),  # French for "milk"
    dict(original_code=NUTELLA_CODE, avoid_ingredient="soja", goal="diabetes"),  # French for "soy"
    # Edge case: excluding sugar itself from a *sugar spread* category should
    # return few or no candidates -- confirms the filter isn't vacuous.
    dict(original_code=NUTELLA_CODE, avoid_ingredient="sucre", goal="diabetes"),
]


def main():
    df = pd.read_parquet(DATA_PATH)

    for i, scenario in enumerate(SCENARIOS, start=1):
        print(f"=== Scenario {i} ===")
        print_recommendation_report(df, **scenario)
        print()

    print("=== Scenario 7: error handling ===")
    for bad_kwargs in [
        dict(original_code=NUTELLA_CODE, avoid_ingredient="palm oil", goal="weight_loss"),
        dict(original_code="0000000000000", avoid_ingredient="palm oil", goal="diabetes"),
    ]:
        try:
            recommend(df, **bad_kwargs)
            print(f"  UNEXPECTED: no error raised for {bad_kwargs}")
        except ValueError as e:
            print(f"  OK, raised as expected: {e}")


if __name__ == "__main__":
    main()
