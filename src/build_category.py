"""Filter the Open Food Facts bulk dump into one small parquet per category.

Reads the ~1.3 GB gzipped CSV in chunks (never fully in memory), keeps only
the columns the recommender uses, and writes one parquet per requested
category. A 27k-product category lands at roughly 5 MB, small enough to
commit and deploy.

Schema note: the dump's columns are named differently from the API's. The
API gives nutriments nested (sugars_100g inside `nutriments`) and categories
as `categories_tags_en`; the dump has flat `sugars_100g` and `categories_en`
columns. Output is renamed to match what recommend.py already expects, so
nothing downstream has to change.

Usage:
    python src/build_category.py "Vegetable oils" "Breakfast cereals"
    python src/build_category.py --list-top 40        # most common categories
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DUMP_PATH = PROJECT_ROOT / "data" / "dump" / "en.openfoodfacts.org.products.csv.gz"
OUT_DIR = PROJECT_ROOT / "data" / "categories"
CHUNK_ROWS = 100_000

# Dump column -> the name recommend.py / fetch_category.py already use.
RENAME = {
    "categories_en": "categories_tags_en",
    "ingredients_tags": "ingredients_tags",
    "allergens_en": "allergens_en",
}
# main_category_en is OFF's single best guess at what the product *is*, as
# opposed to categories_en, which is a flat bag of everything the product is
# associated with -- potato chips carry "Vegetable oils" there because they
# are fried in it. fat_100g is the sharpest signal for whether a candidate is
# actually a fat: a cooking oil is ~100 g/100 g, a crisp is ~35 g. Both feed
# the identity gate in category_identity.py.
#
# serving_quantity (grams) exists so the app can show what a real portion
# contains. Every threshold in this project is per 100 g, which the research
# report has to apologise for: 100 g of oil and 100 g of yogurt are not
# comparable acts of eating. Ranking still uses per-100 g -- the guideline
# conversions are defined there -- but a displayed per-serving figure is
# what a person can actually act on.
USE_COLS = [
    "code", "product_name", "brands", "categories_en", "main_category_en",
    "ingredients_text", "ingredients_tags", "ingredients_analysis_tags",
    "allergens_en", "countries_en", "serving_size", "serving_quantity",
    "sugars_100g", "salt_100g", "sodium_100g", "saturated-fat_100g",
    "fat_100g", "energy-kcal_100g", "proteins_100g",
]
LIST_COLS = ["categories_tags_en", "ingredients_tags", "ingredients_analysis_tags"]


def read_chunks(usecols):
    if not DUMP_PATH.exists():
        sys.exit(f"Dump not found at {DUMP_PATH}\nRun: python src/download_dump.py")
    return pd.read_csv(
        DUMP_PATH, sep="\t", compression="gzip", usecols=usecols,
        chunksize=CHUNK_ROWS, dtype=str, on_bad_lines="skip",
        low_memory=False, encoding="utf-8", encoding_errors="replace",
    )


def list_top(n: int) -> None:
    counts, rows = Counter(), 0
    for chunk in read_chunks(["categories_en"]):
        rows += len(chunk)
        for val in chunk["categories_en"].dropna():
            counts.update(c.strip() for c in val.split(",") if c.strip())
        print(f"  scanned {rows:,} rows...", end="\r", flush=True)
    print(f"\nScanned {rows:,} products. Top {n} categories:\n")
    for name, count in counts.most_common(n):
        print(f"  {count:>8,}  {name}")


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def build(categories: list[str]) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    # Match on the lowercased category name, since the dump's casing varies.
    wanted = {c.lower(): [] for c in categories}
    rows = 0

    for chunk in read_chunks(USE_COLS):
        rows += len(chunk)
        chunk = chunk.rename(columns=RENAME)
        cats = chunk["categories_tags_en"].fillna("")
        # Exact membership in the comma-separated list, not a substring match:
        # "Oils" must not pull in "Palm oils" or "Oils and fats".
        split = cats.str.lower().str.split(r"\s*,\s*")
        for key in wanted:
            hit = split.apply(lambda parts, k=key: k in parts)
            if hit.any():
                wanted[key].append(chunk[hit])
        print(f"  scanned {rows:,} rows...", end="\r", flush=True)

    print(f"\nScanned {rows:,} products.\n")
    for original in categories:
        parts = wanted[original.lower()]
        if not parts:
            print(f"  {original!r}: 0 products -- check the name with --list-top")
            continue
        df = pd.concat(parts, ignore_index=True)
        for col in LIST_COLS:
            if col in df:
                df[col] = df[col].fillna("").apply(
                    lambda v: [x.strip() for x in v.split(",") if x.strip()])
        for col in ["sugars_100g", "salt_100g", "sodium_100g",
                    "saturated-fat_100g", "fat_100g", "energy-kcal_100g",
                    "proteins_100g", "serving_quantity"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        path = OUT_DIR / f"{slug(original)}.parquet"
        df.to_parquet(path, index=False)
        mb = path.stat().st_size / 1e6
        print(f"  {original!r}: {len(df):,} products -> {path.name} ({mb:.1f} MB)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("categories", nargs="*", help='e.g. "Vegetable oils"')
    ap.add_argument("--list-top", type=int, metavar="N",
                    help="list the N most common category names and exit")
    args = ap.parse_args()

    if args.list_top:
        list_top(args.list_top)
    elif args.categories:
        build(args.categories)
    else:
        ap.error("give at least one category name, or --list-top N")


if __name__ == "__main__":
    main()
