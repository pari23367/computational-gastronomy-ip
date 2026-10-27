"""Nutrient plausibility checks.

Why this exists: the recommender ranks ascending, so a nutrient recorded as
0 always wins. A real failure this caused -- coconut oil (code
8436542190787) was recommended as a healthier replacement for coconut oil,
because it is recorded as 0 g saturated fat while also recording 900
kcal/100g. Energy that high has to come from fat, so the zero is a
placeholder someone never filled in, not a measurement.

The central design point: **a zero on its own is not evidence of a problem.**
95.3% of vegetable oils genuinely record zero sugar, and marking those
invalid would delete most of the category. What makes a zero untrustworthy
is a contradiction with the product's *own* other fields. Every rule here is
therefore a cross-field check, not a threshold on a single value.

Nothing here edits source data. It returns verdicts the caller can act on,
so the original Open Food Facts values stay traceable.
"""
from __future__ import annotations

from enum import Enum
from typing import Optional

import pandas as pd

# Atwater factors: the kcal each gram of a macronutrient contributes.
ENERGY_PER_GRAM = {"saturated-fat_100g": 9.0, "sugars_100g": 4.0, "proteins_100g": 4.0}

# Per-100g ceilings. Above these a value is physically impossible rather than
# merely unusual: you cannot have >100 g of anything in 100 g, and ~900
# kcal/100g is pure fat, the most energy-dense food there is.
PLAUSIBLE_MAX = {
    "sugars_100g": 100.0, "salt_100g": 100.0, "sodium_100g": 100.0,
    "saturated-fat_100g": 100.0, "fat_100g": 100.0, "proteins_100g": 100.0,
    "energy-kcal_100g": 900.0,
}

# Below this, stated energy is too small to prove any macronutrient must be
# present -- so all-zero macros are not yet a contradiction.
ENERGY_IMPLIES_MACROS_KCAL = 50.0

# Macro-derived energy may legitimately exceed stated energy a little
# (rounding, differing factors). Only a clear overshoot is a contradiction.
ENERGY_OVERSHOOT_TOLERANCE = 1.3
ENERGY_OVERSHOOT_FLOOR_KCAL = 20.0

# Saturated fat is a component of total fat, so it cannot exceed it. The
# allowance absorbs the rounding that makes a 0.1 g overshoot meaningless.
SATURATED_FAT_TOLERANCE_G = 0.5

# A product cannot provide more energy than its own mass allows. Fat gives
# 9 kcal/g and nothing else gives more than 4, so with total fat known the
# ceiling per 100 g is fat*9 + (100-fat)*4, i.e. fat*5 + 400. This is the
# generalised form of the flat 900 kcal cap in PLAUSIBLE_MAX, which is just
# this bound at fat=100.
ENERGY_CEILING_BASE_KCAL = 400.0
ENERGY_CEILING_PER_G_FAT = 5.0

# Above this much total fat, an exact 0 g saturated fat is not credible --
# every natural fat carries some. Below it, a true 0 is plausible, so the
# rule stays silent rather than guessing. 20 g/100 g sits well above any
# ordinary low-fat product and well below butter (82 g) or oil (100 g).
FAT_IMPLIES_SATURATED_FAT_G = 20.0

MACRO_FIELDS = tuple(ENERGY_PER_GRAM)


class Verdict(str, Enum):
    """Per-field trust level. SUSPICIOUS_ZERO is deliberately distinct from
    both OK and MISSING: the value is present and is zero, but the record
    contradicts itself, so it must not be treated as a measured zero."""

    OK = "ok"
    MISSING = "missing"
    SUSPICIOUS_ZERO = "suspicious_zero"
    IMPLAUSIBLE = "implausible"


class RecordQuality:
    def __init__(self, fields: dict[str, Verdict], flags: list[str]):
        self.fields = fields
        self.flags = flags

    def verdict(self, field: str) -> Verdict:
        return self.fields.get(field, Verdict.MISSING)

    def is_rankable(self, field: str) -> bool:
        """True only if this field can be trusted to rank the product. A
        suspicious or impossible value must never let a product win."""
        return self.verdict(field) is Verdict.OK

    def __repr__(self) -> str:
        bad = {f: v.value for f, v in self.fields.items() if v is not Verdict.OK}
        return f"RecordQuality(flags={self.flags}, not_ok={bad})"


def _num(row, field: str) -> Optional[float]:
    if field not in row:
        return None
    v = row[field]
    if v is None or (isinstance(v, float) and pd.isna(v)) or pd.isna(v):
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def assess(row) -> RecordQuality:
    """Judge one product's nutrient fields. `row` is a pandas Series or dict."""
    values = {f: _num(row, f) for f in (*PLAUSIBLE_MAX,)}
    fields: dict[str, Verdict] = {}
    flags: list[str] = []

    for field, value in values.items():
        if value is None:
            fields[field] = Verdict.MISSING
        elif value < 0 or value > PLAUSIBLE_MAX[field]:
            fields[field] = Verdict.IMPLAUSIBLE
        else:
            fields[field] = Verdict.OK

    energy = values.get("energy-kcal_100g")
    present_macros = {f: v for f, v in values.items() if f in MACRO_FIELDS and v is not None}

    # Rule 1 -- energy has to come from somewhere. If the product claims real
    # energy while every macronutrient it reports is exactly zero, those
    # zeros are placeholders. This is what the coconut oil tripped: 900 kcal
    # with 0 g saturated fat, 0 g sugar, 0 g protein.
    if (energy is not None and energy > ENERGY_IMPLIES_MACROS_KCAL
            and present_macros and all(v == 0 for v in present_macros.values())):
        flags.append("energy_without_macros")
        for f in present_macros:
            fields[f] = Verdict.SUSPICIOUS_ZERO

    # Rule 2 -- the reverse contradiction: the macros alone already account
    # for more energy than the product claims to have. Saturated fat is only
    # part of total fat and sugars only part of carbohydrate, so the macro
    # total is a *lower bound* on energy; exceeding stated energy is a real
    # inconsistency, not a rounding artifact.
    if energy is not None and present_macros:
        implied = sum(ENERGY_PER_GRAM[f] * v for f, v in present_macros.items())
        if implied > energy * ENERGY_OVERSHOOT_TOLERANCE + ENERGY_OVERSHOOT_FLOOR_KCAL:
            flags.append("macros_exceed_stated_energy")
            for f in present_macros:
                if fields[f] is Verdict.OK:
                    fields[f] = Verdict.SUSPICIOUS_ZERO if values[f] == 0 else Verdict.IMPLAUSIBLE

    # Rule 3 -- nothing was ever entered. Every reported value is zero,
    # energy included. Genuinely zero-energy products exist (water, black
    # coffee), so this is flagged for review rather than called impossible,
    # but it must not win a ranking either.
    reported = {f: v for f, v in values.items() if v is not None}
    if reported and all(v == 0 for v in reported.values()):
        flags.append("all_reported_values_zero")
        for f in reported:
            fields[f] = Verdict.SUSPICIOUS_ZERO

    # Rule 4 -- salt and sodium are the same measurement (salt = sodium x 2.5).
    # Disagreement means at least one is wrong, so neither can be trusted.
    salt, sodium = values.get("salt_100g"), values.get("sodium_100g")
    if salt is not None and sodium is not None:
        expected = sodium * 2.5
        if abs(expected - salt) > max(1.0, 0.5 * max(salt, expected)):
            flags.append("salt_sodium_disagree")
            for f in ("salt_100g", "sodium_100g"):
                if fields[f] is Verdict.OK:
                    fields[f] = Verdict.IMPLAUSIBLE

    # Rule 5 -- saturated fat is part of total fat, so it can neither exceed
    # total fat nor be exactly zero in a substantially fatty product. This
    # rule only became checkable once build_category.py started pulling
    # fat_100g; before that the pipeline had no total-fat figure to compare
    # against. It catches what the energy rules cannot: 27 butters record
    # 82 g fat alongside 0 g saturated fat, which is impossible for butter
    # but contradicts no energy total, since the fat still accounts for the
    # calories. Those records would otherwise sort straight to the top of a
    # cardiovascular ranking and, being "low" saturated fat, would not even
    # raise an off-goal warning.
    fat, saturated = values.get("fat_100g"), values.get("saturated-fat_100g")
    if fat is not None and saturated is not None:
        if saturated > fat + SATURATED_FAT_TOLERANCE_G:
            flags.append("saturated_fat_exceeds_total_fat")
            for f in ("fat_100g", "saturated-fat_100g"):
                if fields[f] is Verdict.OK:
                    fields[f] = Verdict.IMPLAUSIBLE
        elif fat >= FAT_IMPLIES_SATURATED_FAT_G and saturated == 0:
            flags.append("fat_without_saturated_fat")
            if fields["saturated-fat_100g"] is Verdict.OK:
                fields["saturated-fat_100g"] = Verdict.SUSPICIOUS_ZERO

    # Rule 6 -- stated energy exceeds what this product's own mass could
    # supply. Found by the 6a evaluation: "Olio di cocco" records 9 g fat
    # and 86 g protein, which is a coconut oil with its fat and protein
    # apparently swapped. Every rule above passes it -- the macros do not
    # overshoot the energy, nothing is zero, salt agrees with sodium -- but
    # 95 g of macronutrients cannot yield 828 kcal whatever they are.
    #
    # All macros are discredited together, not just the one that looks
    # wrong. The record says fat 9 and protein 86; either could be the
    # error, and guessing which would be the same mistake as trusting it.
    # Leaving fat flagged but protein intact was tried and is worse: the
    # composition reference then becomes "86% protein" and rejects every
    # genuine oil, so the product still gets no alternatives.
    if fat is not None and energy is not None and 0 <= fat <= 100:
        ceiling = ENERGY_CEILING_PER_G_FAT * fat + ENERGY_CEILING_BASE_KCAL
        if energy > ceiling * ENERGY_OVERSHOOT_TOLERANCE + ENERGY_OVERSHOOT_FLOOR_KCAL:
            flags.append("energy_exceeds_mass_ceiling")
            for f in ("fat_100g", "energy-kcal_100g", *MACRO_FIELDS):
                if fields[f] is Verdict.OK:
                    fields[f] = Verdict.IMPLAUSIBLE

    return RecordQuality(fields, flags)


def rankable_mask(df: pd.DataFrame, field: str) -> pd.Series:
    """Boolean mask of rows whose `field` can be trusted for ranking.

    Vectorised, because the row-wise version made every recommendation
    request apply `assess` across tens of thousands of rows. It must agree
    exactly with `assess` -- `tests/test_data_quality.py::
    test_vectorised_mask_matches_rowwise` checks that on real data."""
    if df.empty:
        return pd.Series([], dtype=bool, index=df.index)

    num = {f: pd.to_numeric(df[f], errors="coerce") if f in df.columns
              else pd.Series(float("nan"), index=df.index)
           for f in PLAUSIBLE_MAX}

    if field not in num:
        return pd.Series(False, index=df.index)

    value = num[field]
    ok = value.notna() & (value >= 0) & (value <= PLAUSIBLE_MAX[field])

    macros = {f: num[f] for f in MACRO_FIELDS}
    energy = num["energy-kcal_100g"]
    present = pd.DataFrame({f: v.notna() for f, v in macros.items()})
    any_macro = present.any(axis=1)
    # "all present macros are zero" -- vacuous truth when none are present,
    # so require at least one, matching assess().
    all_zero = pd.DataFrame(
        {f: v.isna() | (v == 0) for f, v in macros.items()}).all(axis=1) & any_macro

    if field in MACRO_FIELDS:
        rule1 = energy.notna() & (energy > ENERGY_IMPLIES_MACROS_KCAL) & all_zero
        ok &= ~rule1

    implied = sum(macros[f].fillna(0) * ENERGY_PER_GRAM[f] for f in MACRO_FIELDS)
    rule2 = (energy.notna() & any_macro &
             (implied > energy * ENERGY_OVERSHOOT_TOLERANCE + ENERGY_OVERSHOOT_FLOOR_KCAL))
    if field in MACRO_FIELDS:
        ok &= ~rule2

    reported = pd.DataFrame({f: v.notna() for f, v in num.items()}).any(axis=1)
    all_reported_zero = pd.DataFrame(
        {f: v.isna() | (v == 0) for f, v in num.items()}).all(axis=1) & reported
    ok &= ~all_reported_zero

    if field in ("salt_100g", "sodium_100g"):
        salt, sodium = num["salt_100g"], num["sodium_100g"]
        expected = sodium * 2.5
        both = salt.notna() & sodium.notna()
        tol = pd.concat([salt.abs(), expected.abs()], axis=1).max(axis=1) * 0.5
        tol = tol.clip(lower=1.0)
        ok &= ~(both & ((expected - salt).abs() > tol))

    # Rule 5, mirroring assess(). Saturated fat exceeding total fat
    # discredits both figures; a substantially fatty product reporting
    # exactly 0 g saturated fat discredits only the saturated-fat figure.
    # Rule 6, mirroring assess().
    if field in ("fat_100g", "energy-kcal_100g", *MACRO_FIELDS):
        fat_v = num["fat_100g"]
        ceiling = ENERGY_CEILING_PER_G_FAT * fat_v + ENERGY_CEILING_BASE_KCAL
        ok &= ~(fat_v.notna() & energy.notna() & (fat_v >= 0) & (fat_v <= 100) &
                (energy > ceiling * ENERGY_OVERSHOOT_TOLERANCE + ENERGY_OVERSHOOT_FLOOR_KCAL))

    if field in ("fat_100g", "saturated-fat_100g"):
        fat, saturated = num["fat_100g"], num["saturated-fat_100g"]
        both_fats = fat.notna() & saturated.notna()
        ok &= ~(both_fats & (saturated > fat + SATURATED_FAT_TOLERANCE_G))
        if field == "saturated-fat_100g":
            ok &= ~(both_fats & (saturated <= fat + SATURATED_FAT_TOLERANCE_G)
                    & (fat >= FAT_IMPLIES_SATURATED_FAT_G) & (saturated == 0))

    return ok.fillna(False)


def audit(df: pd.DataFrame) -> dict:
    """Summary counts for a dataset, for the data-quality report."""
    if df.empty:
        return {"records": 0, "flagged": 0, "flag_counts": {}, "field_counts": {}}
    results = [assess(r) for _, r in df.iterrows()]
    flag_counts: dict[str, int] = {}
    field_counts: dict[str, dict[str, int]] = {}
    for q in results:
        for f in q.flags:
            flag_counts[f] = flag_counts.get(f, 0) + 1
        for field, verdict in q.fields.items():
            field_counts.setdefault(field, {}).setdefault(verdict.value, 0)
            field_counts[field][verdict.value] += 1
    return {
        "records": len(results),
        "flagged": sum(1 for q in results if q.flags),
        "flag_counts": flag_counts,
        "field_counts": field_counts,
    }
