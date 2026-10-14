"""Phase 3: flavour similarity as a tie-breaker.

vision.md is specific about the ordering, and it is load-bearing (§3):

    rank primarily by: health improvement for the selected goal
    break ties by:      flavour similarity to the original product

If flavour were the primary term this would just be the BTP again at product
level. So this module may only ever reorder candidates that are *already*
health-equivalent. It can never promote a worse product.

WHY THIS IS NEEDED, measured: ties are not rare, they dominate. Among
vegetable oils ranked for the diabetes goal, 16,332 of 17,092 eligible
candidates tie at 0 g sugar. Without a tie-break, which of those 16,332 the
user is shown is arbitrary.

WHAT THIS IS NOT. vision.md names FlavorDB for flavour similarity, and §8
places "FlavorDB-richer tiebreaking" in Phase 4. This module uses **ingredient
overlap** from Open Food Facts' normalized tags instead -- a proxy, not
flavour-compound similarity. Two spreads sharing hazelnut, cocoa and milk are
treated as more alike than two sharing nothing. That is a reasonable stand-in
and it needs no new data source, but it is an approximation and is reported
as one. It has NOT been validated against human taste judgements.
"""
from __future__ import annotations

from typing import Iterable, Optional

# Two driver values within this many g/100g are treated as health-equivalent,
# so the tie-break may choose between them. Chosen to be small relative to
# the goals' `low` thresholds (0.12 sodium, 1.5 saturated fat, 5.0 sugar);
# not derived from a source.
HEALTH_EQUIVALENCE_EPSILON = 0.05

# Tags that say nothing about taste. Almost every processed product carries
# some of these, so leaving them in inflates similarity between unrelated
# products.
UNINFORMATIVE_TAGS = frozenset({
    "en:e322", "en:e322i", "en:emulsifier", "en:emulsifiers", "en:lecithins",
    "en:antioxidant", "en:acidity-regulator", "en:preservative", "en:colour",
    "en:stabiliser", "en:thickener", "en:flavouring", "en:natural-flavouring",
    "en:salt", "en:water",
})


def _clean(tags: Optional[Iterable]) -> set[str]:
    if tags is None:
        return set()
    out = set()
    for t in tags:
        t = str(t).strip().lower()
        if t and t not in UNINFORMATIVE_TAGS:
            out.add(t)
    return out


def similarity(tags_a: Optional[Iterable], tags_b: Optional[Iterable]) -> Optional[float]:
    """Jaccard overlap of two ingredient-tag sets, 0.0-1.0.

    Returns None when either side has no usable tags -- absence of evidence,
    not zero similarity. Callers must not treat None as "dissimilar"."""
    a, b = _clean(tags_a), _clean(tags_b)
    if not a or not b:
        return None
    union = a | b
    return len(a & b) / len(union) if union else None


def tie_groups(values: list[float], epsilon: float = HEALTH_EQUIVALENCE_EPSILON) -> list[int]:
    """Group index per value for an ASCENDING-sorted list. Consecutive values
    within `epsilon` share a group and are therefore health-equivalent."""
    groups, current = [], 0
    for i, v in enumerate(values):
        if i and abs(v - values[i - 1]) > epsilon:
            current += 1
        groups.append(current)
    return groups


def break_ties(candidates: list[dict], original_tags: Optional[Iterable],
               epsilon: float = HEALTH_EQUIVALENCE_EPSILON) -> list[dict]:
    """Reorder `candidates` (already ascending by driver value) so that, among
    health-equivalent ones, those most similar to the original come first.

    Each candidate is a dict with "value" and "tags". Order across different
    health groups is never changed. Candidates with no usable tags keep their
    original relative position within their group rather than being pushed to
    the back, since missing tags are not evidence of poor taste match.
    """
    if not candidates:
        return []
    groups = tie_groups([c["value"] for c in candidates], epsilon)
    for i, c in enumerate(candidates):
        c["_group"] = groups[i]
        c["_order"] = i
        sim = similarity(original_tags, c.get("tags"))
        c["taste_similarity"] = sim
        # Unknown similarity sorts as if neutral so it neither wins nor loses
        # a tie-break it has no evidence for.
        c["_sim_key"] = -1.0 if sim is None else -sim
    ordered = sorted(candidates, key=lambda c: (c["_group"], c["_sim_key"], c["_order"]))
    for c in ordered:
        del c["_group"], c["_order"], c["_sim_key"]
    return ordered
