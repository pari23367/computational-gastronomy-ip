"""Data-quality pass over the fetched chocolate spreads table.

Read-only: prints diagnostics about missingness, nutriment sanity, and raw
ingredient-text messiness. Does not clean, filter, or transform anything —
that's deliberately deferred until after this look at the real data.

Usage:
    python src/inspect_data.py
"""
from pathlib import Path

import pandas as pd

DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "chocolate_spreads.parquet"

NUTRIMENT_COLUMNS = [
    "sugars_100g",
    "salt_100g",
    "sodium_100g",
    "saturated-fat_100g",
    "energy-kcal_100g",
    "proteins_100g",
]

# Plausible per-100g ceilings for a packaged food. A "per 100g" value outside
# [0, ceiling] is physically impossible, which points at a data-entry or unit
# error upstream in OFF rather than an unusual-but-real product.
PLAUSIBLE_MAX_100G = {
    "sugars_100g": 100,
    "salt_100g": 100,
    "sodium_100g": 100,
    "saturated-fat_100g": 100,
    "energy-kcal_100g": 900,  # ~900 kcal/100g is pure fat; nothing edible exceeds this
    "proteins_100g": 100,
}


def print_header(title: str) -> None:
    print()
    print("=" * 70)
    print(title)
    print("=" * 70)


def report_row_count(df: pd.DataFrame) -> None:
    print_header("TOTAL ROW COUNT")
    print(f"  {len(df)} rows")
    dupes = df["code"].duplicated().sum()
    print(f"  {dupes} duplicate product code(s)")


def report_missingness(df: pd.DataFrame) -> None:
    print_header("MISSING VALUES BY COLUMN")
    total = len(df)
    missing = df.isna().sum().sort_values(ascending=False)
    for col, n_missing in missing.items():
        pct = 100 * n_missing / total if total else 0
        print(f"  {col:30s} {n_missing:5d} missing  ({pct:5.1f}%)")


def report_nutriment_stats(df: pd.DataFrame) -> None:
    print_header("NUTRIMENT COLUMN STATS (per 100g)")
    for col in NUTRIMENT_COLUMNS:
        series = df[col].dropna()
        if series.empty:
            print(f"  {col}: no non-null values")
            continue
        ceiling = PLAUSIBLE_MAX_100G[col]
        negative = series[series < 0]
        absurd = series[series > ceiling]
        print(f"  {col}:")
        print(f"    min={series.min():.3f}  median={series.median():.3f}  "
              f"max={series.max():.3f}  n={len(series)}")
        if len(negative):
            print(f"    FLAG: {len(negative)} negative value(s), e.g. {negative.head(3).tolist()}")
        if len(absurd):
            print(f"    FLAG: {len(absurd)} value(s) above plausible ceiling "
                  f"{ceiling}, e.g. {absurd.head(3).tolist()}")

    print("\n  Cross-field consistency checks:")

    # salt (g) is defined as sodium (g) * 2.5. A big divergence usually means one
    # of the two was entered in the wrong unit (e.g. mg written where g was
    # expected) rather than genuine product variation.
    both = df.dropna(subset=["salt_100g", "sodium_100g"])
    if len(both):
        implied_salt = both["sodium_100g"] * 2.5
        mismatch = both[(implied_salt - both["salt_100g"]).abs() > 1.0]
        print(f"    salt_100g vs sodium_100g*2.5: {len(mismatch)}/{len(both)} rows "
              f"differ by >1g -> likely unit mismatches")
    else:
        print("    salt_100g vs sodium_100g*2.5: no rows with both fields present")

    # A kJ value accidentally stored in the kcal field is a known OFF failure
    # mode; kJ is ~4.18x kcal, so it shows up as an implausibly high "kcal".
    energy = df["energy-kcal_100g"].dropna()
    if len(energy):
        likely_kj = energy[energy > 900]
        print(f"    energy-kcal_100g > 900: {len(likely_kj)} row(s) -> plausibly "
              f"kJ mistakenly stored as kcal")


def sample_ingredients_text(df: pd.DataFrame, n: int = 10) -> None:
    print_header(f"{n} SAMPLE RAW ingredients_text VALUES")
    non_null = df["ingredients_text"].dropna()
    non_null = non_null[non_null.str.strip() != ""]
    sample_n = min(n, len(non_null))
    sample = non_null.sample(sample_n, random_state=42) if sample_n else non_null
    for i, text in enumerate(sample, start=1):
        print(f"\n--- sample {i} ---")
        print(text)


def report_usable_rows(df: pd.DataFrame) -> None:
    print_header("DOWNSTREAM USABILITY")
    has_ingredients = df["ingredients_text"].notna() & (df["ingredients_text"].str.strip() != "")
    has_salt = df["salt_100g"].notna()
    has_sodium = df["sodium_100g"].notna()
    has_either = has_salt | has_sodium
    has_both_salt_sodium = has_salt & has_sodium
    usable = has_ingredients & has_either

    print(f"  Non-empty ingredients_text:                     {has_ingredients.sum()} / {len(df)}")
    print(f"  Non-null salt_100g:                             {has_salt.sum()} / {len(df)}")
    print(f"  Non-null sodium_100g:                           {has_sodium.sum()} / {len(df)}")
    print(f"  Non-null salt_100g AND sodium_100g:             {has_both_salt_sodium.sum()} / {len(df)}")
    print(f"  Non-null salt_100g OR sodium_100g:              {has_either.sum()} / {len(df)}")
    pct = 100 * usable.sum() / len(df) if len(df) else 0
    print(f"  Ingredients text AND (salt OR sodium) present:  {usable.sum()} / {len(df)}  ({pct:.1f}%)")


def main():
    df = pd.read_parquet(DATA_PATH)
    print(f"Loaded {DATA_PATH}")

    report_row_count(df)
    report_missingness(df)
    report_nutriment_stats(df)
    sample_ingredients_text(df)
    report_usable_rows(df)


if __name__ == "__main__":
    main()
