"""Decide whether a candidate is the same *kind* of food as the scanned one.

The problem this solves. `categories_en` on an OFF product is a flat bag of
every category the product is associated with, not a statement of what it
is. "Regular Potato Chips" carries `Vegetable oils` because it is fried in
vegetable oil, so a strict exact-match build still pulls it into the oils
file. Measured in data/categories/vegetable_oils.parquet: potato chips,
veggie straws, almond butter, pistachio spread and roasted seaweed all sit
in there, and the old energy-ratio guard let them through -- scanning a
900 kcal oil accepted anything from 450 to 1800 kcal, which is most snacks.

**The check that survived is composition**: compare the candidate's
macronutrient make-up against the scanned product's. A cooking oil is ~100 g
fat per 100 g; roasted seaweed is 50 g fat and 20 g protein; a crisp is
~35 g fat. That separates them, and it needs no category metadata at all.

This module also contains a taxonomy-based identity check -- resolve the
product's own `main_category_en` and require it to sit under the searched
category. It was built first and it is **not on the recommendation path**,
because measuring it across all five categories rather than the one it was
designed against showed it rejected ~3,300 legitimate products while
catching nothing composition did not already catch. `same_kind_mask` carries
the full numbers, and `calibrate_identity.py` reproduces them. The functions
are kept because they are the evidence for that decision and because
resolving an OFF category to a taxonomy node is independently useful.

A note on why resolution works by tree and not by text, since it is the
non-obvious part: 146 products sit under the untranslated slug
`it:olio-extravergine-di-oliva`, and more under `de:öl`, `Олио` and
`ro:ulei-de-măsline`. A rule like "reject unless the category name contains
'oil'" flags 609 products, of which only ~100 are genuinely not oils -- it
would delete real candidates in exactly the way the Arabic palm-oil bug
missed them.
"""
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from data_quality import assess

TAXONOMY_PATH = Path(__file__).resolve().parent.parent / "data" / "taxonomy" / "categories.json"

# The macronutrients compared when deciding whether two products are the
# same kind of food. Total fat is the discriminating one -- an oil is ~100 g
# per 100 g, a crisp ~35 g -- and it is the reason build_category.py pulls
# fat_100g, which earlier versions of the pipeline never read.
#
# Sugar is deliberately NOT here, and leaving it in was a bug worth
# recording. Sugar is the axis producers vary *within* a kind of food: a
# sugar-free chocolate spread and a 50%-sugar one are the same kind of
# product. Including it made the gate reject 20.3% of chocolate spreads, and
# the ones it rejected were disproportionately the low-sugar alternatives
# the diabetes goal exists to surface -- the identity check was fighting the
# ranking. Fat and protein describe what a food *is*; sugar describes a
# choice made about it.
MACRO_FIELDS = ("fat_100g", "proteins_100g")

# Maximum mean absolute difference between two products' macro profiles
# before they stop counting as the same kind of food. Chosen by measurement
# (reproduce with `python src/calibrate_identity.py`): it is the widest
# bound that still catches all five known contaminants in the oils file, the
# closest of which -- Veggie Straws, at 0.117 -- is close enough to the
# bound that the margin is thin and worth re-checking if the data changes.
#
# Cost of the bound, measured against each category's median composition:
# vegetable oils 2.4%, yogurts 0.4%, breakfast cereals 5.2%, chocolate
# spreads 7.8%, butters 11.6% of comparable products excluded. Butters is
# highest because the category genuinely mixes dairy butter with nut butters
# and low-fat spreads.
#
# Like ENERGY_COMPARABILITY before it, this is an unvalidated heuristic, not
# a physical law, and it is applied as a filter on an already-filtered pool.
MAX_COMPOSITION_DISTANCE = 0.10

_LANG_PREFIX = re.compile(r"^([a-z]{2,3}):(.+)$")


@lru_cache(maxsize=1)
def load_taxonomy() -> dict[str, Any]:
    """The OFF category taxonomy. Empty dict if it has not been downloaded,
    so the recommender degrades to composition-only rather than failing."""
    if not TAXONOMY_PATH.exists():
        return {}
    with TAXONOMY_PATH.open(encoding="utf-8") as f:
        return json.load(f)


def taxonomy_status() -> dict[str, Any]:
    """Whether the identity half of the guard is actually running.

    Without `data/taxonomy/categories.json`, `resolve()` returns None for
    every input, `identity_mask` passes every row, and almond butter is a
    valid alternative to olive oil again -- with nothing raised and nothing
    logged. That is the worst kind of failure: the system keeps answering,
    just worse. Callers surface this so a missing download is visible rather
    than silently halving the guard.
    """
    taxonomy = load_taxonomy()
    return {
        "available": bool(taxonomy),
        "categories": len(taxonomy),
        "path": str(TAXONOMY_PATH),
        "hint": None if taxonomy else
                "Run: python src/download_taxonomy.py -- without it, "
                "candidates are only checked by composition, not by category.",
    }


def normalize(text: str) -> str:
    """Fold a category name or slug to a comparable form: lowercase, with
    every run of non-alphanumerics collapsed to one space. This is what makes
    'Extra-virgin olive oils', 'extra virgin olive oils' and the slug body of
    'it:olio-extravergine-di-oliva' comparable to taxonomy names."""
    return re.sub(r"[^0-9a-zÀ-￿]+", " ", str(text).lower()).strip()


def _despace(text: str) -> str:
    """Normalized form with word breaks removed as well.

    Needed because a slug and a taxonomy name often disagree about where one
    word ends: the 146 products under `it:olio-extravergine-di-oliva` should
    match the taxonomy's Italian name 'Olio extra vergine di oliva', and only
    do once spacing stops counting.
    """
    return normalize(text).replace(" ", "")


@lru_cache(maxsize=1)
def _name_index() -> tuple[dict[str, str], dict[str, str]]:
    """(exact index, space-insensitive index): name -> canonical taxonomy id.

    The two are kept apart so an exact match always wins; the despaced index
    is a fallback, and collapsing word breaks makes collisions likelier.
    English is indexed last so it wins any collision between languages, since
    a name two nodes share in a minor language resolves arbitrarily.
    """
    taxonomy = load_taxonomy()
    index: dict[str, str] = {}
    loose: dict[str, str] = {}

    def add(text: str, cat_id: str, *, override: bool) -> None:
        key, loose_key = normalize(text), _despace(text)
        if override:
            index[key] = cat_id
        else:
            index.setdefault(key, cat_id)
        loose.setdefault(loose_key, cat_id)

    for cat_id, entry in taxonomy.items():
        add(cat_id.split(":", 1)[-1], cat_id, override=False)
        for lang, value in entry.get("name", {}).items():
            if lang != "en" and isinstance(value, str):
                add(value, cat_id, override=False)
    for cat_id, entry in taxonomy.items():
        english = entry.get("name", {}).get("en")
        if isinstance(english, str):
            add(english, cat_id, override=True)
    return index, loose


def resolve(category: Optional[str]) -> Optional[str]:
    """Map a category string to its canonical taxonomy id, or None.

    Handles the three forms that actually appear in `main_category_en`:
    a canonical id (`en:vegetable-oils`), an English display name
    ('Virgin olive oils'), and an untranslated slug in another language
    (`it:olio-extravergine-di-oliva`, `de:öl`).
    """
    if category is None or (isinstance(category, float) and pd.isna(category)):
        return None
    raw = str(category).strip()
    if not raw:
        return None
    return _resolve_cached(raw)


@lru_cache(maxsize=16384)
def _resolve_cached(raw: str) -> Optional[str]:
    """The lookup itself, memoised on an already-normalised-to-str input.

    Worth caching because evaluate_6a.py resolves the same few thousand
    category names across 1,200 scanned products; the wrapper above keeps
    the cache key a plain string so NaN and None never reach it."""
    taxonomy = load_taxonomy()
    if raw in taxonomy:
        return raw

    index, loose = _name_index()
    # `xx:some-slug` that is not itself a taxonomy id: the prefix is only a
    # language hint, so the slug body is tried against every language's names.
    match = _LANG_PREFIX.match(raw)
    body = match.group(2) if match else raw

    for candidate in (raw, body):
        hit = index.get(normalize(candidate))
        if hit:
            return hit
    for candidate in (raw, body):
        hit = loose.get(_despace(candidate))
        if hit:
            return hit
    return None


@lru_cache(maxsize=4096)
def ancestors(cat_id: str) -> frozenset[str]:
    """Every category above `cat_id` in the tree, transitively.

    The taxonomy is a DAG, not a tree -- `en:olive-oils` has both
    `en:olive-tree-products` and `en:vegetable-oils` as parents -- so this
    walks all branches, and guards against cycles because a crowd-edited
    taxonomy is not guaranteed acyclic.
    """
    taxonomy = load_taxonomy()
    seen: set[str] = set()
    stack = list(taxonomy.get(cat_id, {}).get("parents", []) or [])
    while stack:
        parent = stack.pop()
        if parent in seen:
            continue
        seen.add(parent)
        stack.extend(taxonomy.get(parent, {}).get("parents", []) or [])
    return frozenset(seen)


def is_within(cat_id: Optional[str], ancestor_id: Optional[str]) -> bool:
    """True if `cat_id` is `ancestor_id` or sits below it in the taxonomy."""
    if not cat_id or not ancestor_id:
        return False
    return cat_id == ancestor_id or ancestor_id in ancestors(cat_id)


def identity_mask(pool: pd.DataFrame, category_label: str) -> pd.Series:
    """Rows whose own main category is not demonstrably a different kind of
    food from `category_label`.

    Deliberately permissive: a row is dropped only when its category resolves
    to a node that is *outside* the requested subtree. Unresolvable
    categories, a missing column and a missing taxonomy all keep the row, so
    this check can only ever remove a product we are confident about.
    """
    if "main_category_en" not in pool.columns or not len(pool):
        return pd.Series(True, index=pool.index)

    target = resolve(category_label)
    if target is None:
        return pd.Series(True, index=pool.index)

    def keep(value) -> bool:
        resolved = resolve(value)
        return resolved is None or is_within(resolved, target)

    # Categories repeat heavily (8,982 products share 'Virgin olive oils'),
    # so decide once per distinct value rather than once per row.
    column = pool["main_category_en"]
    decisions = {value: keep(value) for value in column.unique()}
    return column.map(decisions).astype(bool)


def macro_profile(row) -> dict[str, float]:
    """What fraction of the product, by mass, each macronutrient makes up.

    A cooking oil is ~1.0 fat and ~0 protein; a crisp is ~0.35 fat with the
    rest starch; roasted seaweed is 0.50 fat and 0.20 protein. Comparing
    these answers "is this the same kind of food", which is the question the
    category tag failed to answer.

    Mass fractions rather than shares of stated energy, deliberately. The
    energy-share version was tried first and dropped genuine products:
    'Organic virgin coconut oil' records 99.8 g fat but an energy figure
    inconsistent with it, so its fat share came out at 1.34 and the product
    looked like a different food. Grams per 100 g need no energy field at
    all, so a wrong or missing energy value cannot distort the comparison,
    and coverage improves because energy is not required.
    """
    profile = {}
    for field in MACRO_FIELDS:
        grams = row.get(field)
        if grams is not None and not pd.isna(grams):
            value = float(grams)
            # Per-100 g figures above 100 g are corrupt rather than
            # informative; data_quality.py owns that problem, so here they
            # are simply not used as evidence of what the product is.
            if 0 <= value <= 100:
                profile[field] = value / 100.0
    return profile


def reference_profile(original) -> dict[str, float]:
    """The scanned product's macro profile, with untrustworthy fields dropped.

    Every candidate is measured against this one record, so a corrupt value
    here is worse than a corrupt value anywhere else: it does not produce
    one bad recommendation, it silently rejects a whole legitimate category.
    A butter recording 0 g fat would make every real butter look like a
    different kind of food.

    `data_quality.assess` already decides which of a record's fields can be
    trusted, so the reference is built only from the fields it clears. If
    that leaves nothing, callers fall back to comparing nothing at all,
    which keeps every candidate -- the right outcome, since the alternative
    is filtering on a reference known to be wrong.
    """
    quality = assess(original)
    return {field: value for field, value in macro_profile(original).items()
            if quality.is_rankable(field)}


def composition_distance(a: dict[str, float], b: dict[str, float]) -> Optional[float]:
    """Mean absolute difference over the components both profiles have.

    None when they share no component, which means "cannot tell" rather than
    "no difference" -- the caller must not read that as a pass on evidence.
    """
    shared = set(a) & set(b)
    if not shared:
        return None
    return sum(abs(a[k] - b[k]) for k in shared) / len(shared)


def composition_mask(pool: pd.DataFrame, original,
                     max_distance: float = MAX_COMPOSITION_DISTANCE) -> pd.Series:
    """Rows whose macro profile is close enough to the original's.

    Rows that cannot be compared are kept, for the same reason unresolvable
    categories are kept above.
    """
    if not len(pool):
        return pd.Series(True, index=pool.index)
    # reference_profile, not macro_profile: a corrupt figure on the scanned
    # product would otherwise reject every genuine member of its category.
    reference = reference_profile(original)
    if not reference:
        return pd.Series(True, index=pool.index)

    # Vectorised for the same reason data_quality.rankable_mask is: the
    # row-wise version runs macro_profile() once per candidate, and
    # evaluate_6a.py calls this 1,200 times over pools of ~20,000. The
    # per-row version remains the specification, and
    # test_composition_mask_matches_rowwise pins the two together.
    total = pd.Series(0.0, index=pool.index)
    shared = pd.Series(0, index=pool.index)
    for field, reference_value in reference.items():
        if field not in pool.columns:
            continue
        values = pd.to_numeric(pool[field], errors="coerce") / 100.0
        usable = values.notna() & (values >= 0) & (values <= 1.0)
        total = total.add((values - reference_value).abs().where(usable, 0.0))
        shared = shared.add(usable.astype(int))

    comparable = shared > 0
    distance = total.div(shared.where(comparable))
    # Not comparable means "cannot tell", which keeps the row -- the same
    # stance the identity check takes on an unresolvable category.
    return (~comparable | (distance <= max_distance)).astype(bool)


def same_kind_mask(pool: pd.DataFrame, original, category_label: str,
                   max_distance: float = MAX_COMPOSITION_DISTANCE) -> pd.Series:
    """Is this candidate the same kind of food as the scanned product?

    **Composition only.** `identity_mask` was part of this and was removed
    after it was measured across all five categories rather than only the
    one it was built against.

    What the measurement showed, reproducible with
    `python src/calibrate_identity.py`:

    - On the five known contaminants in the oils file, composition rejects
      all five. Identity rejects two -- almond butter and pistachio spread
      -- and composition rejects those as well. Identity *keeps* the potato
      chips, the veggie straws and the seaweed, because the first two
      resolve to no taxonomy node at all and unresolvable categories are
      deliberately kept. Its marginal contribution was zero.
    - Against that, it rejected ~3,300 legitimate products: 1,973 yogurts
      (including 382 `Bifidus yogurts` and 66 `Skyrs`), 949 breakfast
      cereals (236 `Oat`, 85 `Extruded flakes`), 264 butters (98 `Ghee`).

    The cause is structural, not a tuning problem. OFF's taxonomy does not
    place `en:bifidus-yogurts` under `en:yogurts` -- it sits under
    `en:fermented-dairy-desserts` -- and `en:oat` sits under
    `en:cereal-grains`, not `en:breakfast-cereals`. A relaxed
    shared-ancestor rule was tried and does not separate the two groups
    either: `Extruded flakes` (legitimate) and `Almond butters`
    (contaminant) share exactly the same ancestor, `en:plant-based-foods`.
    The taxonomy encodes what a food *is descended from*, which is not the
    same question as whether it is a reasonable substitute.

    The taxonomy functions above are kept because they are what produced
    this finding and `calibrate_identity.py` reproduces it, but nothing in
    the recommendation path calls `identity_mask`.
    """
    return composition_mask(pool, original, max_distance)
