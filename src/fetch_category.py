"""Pull one Open Food Facts category into a flat pandas table.

Step 1 of the IP only: fetch + flatten + save. No cleaning, no filtering,
no unit conversion. See inspect_data.py for the data-quality pass.

Usage:
    python src/fetch_category.py
"""
import json
import time
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://world.openfoodfacts.org/api/v2/search"
USER_AGENT = "IIITD-CompGastro-IP/0.1 (kotaryaparidhi19@gmail.com)"

# Verified against the live API before use (see README "Data notes"): "chocolate
# spreads", "chocolate-spreads", and "Chocolate spreads" all resolve to the same
# 3855-product category, and a nonsense tag correctly returns 0. This is the
# human-readable value that shows up verbatim in categories_tags_en on each record.
CATEGORY_TAG = "chocolate-spreads"

# Nested under "nutriments" in the raw API response; flattened to top-level columns.
NUTRIMENT_FIELDS = [
    "sugars_100g",
    "salt_100g",
    "sodium_100g",
    "saturated-fat_100g",
    "energy-kcal_100g",
    "proteins_100g",
]

FIELDS = [
    "code",
    "product_name",
    "brands",
    "categories_tags_en",
    "ingredients_text",
    "additives_tags",
    "labels_tags",
    "nutrition_grades",
    "nutriments",
]

PAGE_SIZE = 100
TARGET_PRODUCT_COUNT = 500
REQUEST_DELAY_SECONDS = 1.5
MAX_RETRIES = 5
RETRY_BACKOFF_SECONDS = 5

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
OUTPUT_PARQUET = PROJECT_ROOT / "data" / "chocolate_spreads.parquet"


def _get(params: dict) -> requests.Response:
    """GET with retry/backoff. OFF returns intermittent 503s even under light,
    single-client use (confirmed while building this script) — not just under
    abuse — so a bare request is not reliable enough on its own."""
    headers = {"User-Agent": USER_AGENT}
    response = None
    for attempt in range(1, MAX_RETRIES + 1):
        response = requests.get(BASE_URL, params=params, headers=headers, timeout=30)
        if response.status_code == 200:
            return response
        print(f"  [retry {attempt}/{MAX_RETRIES}] status={response.status_code}, "
              f"backing off {RETRY_BACKOFF_SECONDS}s")
        time.sleep(RETRY_BACKOFF_SECONDS)
    raise RuntimeError(f"Giving up after {MAX_RETRIES} attempts, last status={response.status_code}")


def verify_category(tag: str) -> int:
    """Confirm the tag is real and returns a sane product count before fetching
    everything. A typo'd tag still returns HTTP 200 with count=0 — it does not
    error — so this check is the only thing that would catch that."""
    response = _get({"categories_tags_en": tag, "fields": "code", "page_size": 1})
    count = response.json()["count"]
    print(f"Category '{tag}': {count} products reported by OFF")
    if count == 0:
        raise ValueError(f"Category tag '{tag}' matched 0 products — check the spelling/taxonomy.")
    if count < 50:
        print(f"  WARNING: only {count} products — unusually small, double-check the tag.")
    return count


def flatten_product(raw: dict) -> dict:
    """Pull the requested top-level fields plus the requested nutriments out of
    one raw product record. `nutriments` carries dozens of unrequested keys
    (estimated micronutrients, per-serving values, unit strings, ...) — we only
    keep the six we asked for."""
    nutriments = raw.get("nutriments") or {}
    flat = {field: raw.get(field) for field in FIELDS if field != "nutriments"}
    for nutriment_field in NUTRIMENT_FIELDS:
        flat[nutriment_field] = nutriments.get(nutriment_field)
    return flat


def fetch_category(tag: str, target_count: int) -> pd.DataFrame:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    records = []
    page = 1
    pages_fetched = 0
    while len(records) < target_count:
        print(f"Fetching page {page} (have {len(records)}/{target_count} products)...")
        response = _get({
            "categories_tags_en": tag,
            "fields": ",".join(FIELDS),
            "page": page,
            "page_size": PAGE_SIZE,
        })
        payload = response.json()

        raw_page_path = RAW_DIR / f"page_{page:03d}.json"
        raw_page_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        products = payload.get("products", [])
        if not products:
            print("  No more products returned — stopping pagination early.")
            break

        records.extend(flatten_product(p) for p in products)
        pages_fetched += 1

        # NB: do not stop early just because len(products) < PAGE_SIZE. OFF's
        # search API sometimes shorts a page by a couple of items (observed:
        # page 1 at page_size=100 returned 99) while later pages still have
        # data. The only reliable "exhausted" signal is an empty products list.
        page += 1
        time.sleep(REQUEST_DELAY_SECONDS)

    records = records[:target_count]
    df = pd.DataFrame.from_records(records)
    print(f"Fetched {len(df)} products across {pages_fetched} page(s).")
    return df


def main():
    print(f"Verifying category tag '{CATEGORY_TAG}'...")
    verify_category(CATEGORY_TAG)

    df = fetch_category(CATEGORY_TAG, TARGET_PRODUCT_COUNT)

    OUTPUT_PARQUET.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(OUTPUT_PARQUET, index=False)
    print(f"\nSaved {len(df)} rows -> {OUTPUT_PARQUET}")
    print(f"Raw pages saved -> {RAW_DIR}")


if __name__ == "__main__":
    main()
