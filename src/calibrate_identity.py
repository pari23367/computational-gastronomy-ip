"""Reproduce the numbers behind MAX_COMPOSITION_DISTANCE.

The identity gate in category_identity.py drops candidates whose macro
profile is too far from the scanned product's. "Too far" is a chosen number,
so this script prints the evidence for the choice rather than leaving it as
an assertion in a comment:

  1. where the five known contaminants in the oils file actually fall, and
  2. what the bound costs in each category -- how much of a category it
     would exclude, measured against that category's median composition.

Usage:
    python src/calibrate_identity.py
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from category_identity import (MACRO_FIELDS, MAX_COMPOSITION_DISTANCE,
                               composition_distance, composition_mask,
                               identity_mask, macro_profile)

CATEGORY_DIR = Path(__file__).resolve().parent.parent / "data" / "categories"

# Products confirmed by hand to be in vegetable_oils.parquet while not being
# cooking oils. OFF files them there because they are fried in or made with
# oil; see KNOWN_ISSUES.md #4.
CONTAMINANTS = [
    "Organic Premium Roasted Seaweed - Extra Virgin Olive Oil",
    "Regular Potato Chips",
    "Veggie Straws Made With Avocado Oil",
    "Smooth Almond Butter",
    "Crema da pistacchio",
]
REFERENCE_OIL = "0001200000005"  # the coconut oil from the demo script


def distances_from(df: pd.DataFrame, reference: dict[str, float]) -> pd.Series:
    return df.apply(lambda row: composition_distance(reference, macro_profile(row)),
                    axis=1).dropna()


def main() -> None:
    oils_path = CATEGORY_DIR / "vegetable_oils.parquet"
    if not oils_path.exists():
        sys.exit(f"{oils_path} not found. Run src/build_category.py first.")

    oils = pd.read_parquet(oils_path)
    if "fat_100g" not in oils.columns:
        sys.exit("fat_100g missing -- rebuild the categories with the current "
                 "build_category.py before calibrating.")

    print(f"Identity profile: {', '.join(MACRO_FIELDS)}")
    print(f"Current bound:    {MAX_COMPOSITION_DISTANCE}\n")

    scanned = oils[oils["code"] == REFERENCE_OIL]
    if scanned.empty:
        sys.exit(f"Reference product {REFERENCE_OIL} not in the oils file.")
    reference = macro_profile(scanned.iloc[0])
    print(f"1. Known contaminants, measured against {REFERENCE_OIL}")
    print(f"   (reference profile: "
          f"{ {k: round(v, 3) for k, v in reference.items()} })\n")

    oils = oils.assign(_d=oils.apply(
        lambda row: composition_distance(reference, macro_profile(row)), axis=1))
    worst = 0.0
    for name in CONTAMINANTS:
        match = oils[oils["product_name"] == name]
        if match.empty or pd.isna(match["_d"].iloc[0]):
            print(f"   {name[:50]:50}  (not comparable)")
            continue
        distance = float(match["_d"].iloc[0])
        worst = max(worst, distance) if distance <= MAX_COMPOSITION_DISTANCE else worst
        caught = "caught" if distance > MAX_COMPOSITION_DISTANCE else "MISSED"
        print(f"   {name[:50]:50}  {distance:.4f}  {caught}")

    closest = oils.loc[oils["_d"].notna() & (oils["product_name"].isin(CONTAMINANTS)), "_d"].min()
    if pd.notna(closest):
        print(f"\n   Closest contaminant: {closest:.4f}. The bound must stay "
              f"below this\n   or that product returns to the results.")

    print("\n2. What the bound costs, per category")
    print("   (reference = that category's median composition)\n")
    for path in sorted(CATEGORY_DIR.glob("*.parquet")):
        df = pd.read_parquet(path)
        if not all(f in df.columns for f in MACRO_FIELDS):
            continue
        median = {f: float(df[f].median()) / 100 for f in MACRO_FIELDS
                  if df[f].notna().any()}
        if not median:
            continue
        distances = distances_from(df, median)
        if distances.empty:
            continue
        excluded = (distances > MAX_COMPOSITION_DISTANCE)
        label = path.stem.replace("_", " ").capitalize()
        print(f"   {label:20} comparable {len(distances):>6,}  "
              f"excluded {excluded.sum():>5,} ({excluded.mean():5.1%})  "
              f"p95 {np.percentile(distances, 95):.3f}")

    print("\nNote: these are the cost of the bound in isolation. In the "
          "recommender it\napplies to a pool the goal and ingredient filters "
          "have already narrowed.")

    print("\n3. Why the taxonomy identity check is NOT on the path\n")
    by_identity = identity_mask(oils, "Vegetable oils")
    by_composition = composition_mask(oils, scanned.iloc[0])
    print("   Marginal value on the known contaminants:\n")
    print(f"   {'contaminant':50} {'identity':>10} {'composition':>12}")
    for name in CONTAMINANTS:
        match = oils.index[oils["product_name"] == name]
        if not len(match):
            continue
        i = match[0]
        print(f"   {name[:50]:50} "
              f"{('REJECT' if not by_identity[i] else 'keeps'):>10} "
              f"{('REJECT' if not by_composition[i] else 'keeps'):>12}")
    print("\n   Identity rejects a subset of what composition rejects, so its")
    print("   marginal contribution is zero. What it costs, per category:\n")
    for path in sorted(CATEGORY_DIR.glob("*.parquet")):
        df = pd.read_parquet(path)
        if "main_category_en" not in df.columns:
            continue
        label = path.stem.replace("_", " ").capitalize()
        rejected = ~identity_mask(df, label)
        if not rejected.any():
            print(f"   {label:20} rejects none")
            continue
        top = df.loc[rejected, "main_category_en"].value_counts().head(3)
        examples = ", ".join(f"{n} x{c}" for n, c in top.items())
        print(f"   {label:20} rejects {int(rejected.sum()):>5,}  ({examples})")
    print("\n   Bifidus yogurts, Skyrs, Oat and Ghee are legitimate members of")
    print("   the category they are rejected from. OFF files them on sibling")
    print("   branches -- en:bifidus-yogurts sits under")
    print("   en:fermented-dairy-desserts, not en:yogurts -- so descent from")
    print("   the searched category is the wrong question to ask.")



if __name__ == "__main__":
    main()
