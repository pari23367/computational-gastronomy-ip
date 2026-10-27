"""Download Open Food Facts' category taxonomy.

Why this is needed: `categories_en` on a product is a flat bag of every
category the product is associated with, not a statement of what it is.
Potato chips carry "Vegetable oils" because they are fried in it. To tell a
real oil from a crisp we need the *tree* -- is this product's own category a
descendant of the one we are searching? -- and the tree is not in the CSV
dump.

The taxonomy is also what makes the check work outside English. 146 products
sit under the untranslated slug `it:olio-extravergine-di-oliva`; matching the
English word "oil" would throw all of them away. The taxonomy carries each
node's name in 23 languages, so the slug can be resolved back to its
canonical node instead.

~4.7 MB, reproducible, lives under data/taxonomy/ which .gitignore excludes.

Usage:
    python src/download_taxonomy.py
"""
import json
import sys
from pathlib import Path

import requests

from fetch_category import USER_AGENT

TAXONOMY_URL = "https://static.openfoodfacts.org/data/taxonomies/categories.json"
TAXONOMY_DIR = Path(__file__).resolve().parent.parent / "data" / "taxonomy"
TAXONOMY_PATH = TAXONOMY_DIR / "categories.json"


def main():
    TAXONOMY_DIR.mkdir(parents=True, exist_ok=True)
    print(f"Fetching {TAXONOMY_URL}")

    r = requests.get(TAXONOMY_URL, headers={"User-Agent": USER_AGENT}, timeout=120)
    r.raise_for_status()
    data = r.json()

    # A truncated or error response would still be valid JSON, so check that
    # it actually looks like the taxonomy before overwriting a good copy.
    if not isinstance(data, dict) or "en:vegetable-oils" not in data:
        print("Response does not look like the category taxonomy.", file=sys.stderr)
        sys.exit(1)

    TAXONOMY_PATH.write_text(
        json.dumps(data, ensure_ascii=False), encoding="utf-8")
    mb = TAXONOMY_PATH.stat().st_size / 1e6
    print(f"Done: {len(data):,} categories ({mb:.1f} MB) -> {TAXONOMY_PATH}")


if __name__ == "__main__":
    main()
