"""Export the ground truth as a spreadsheet a human can review.

The ground truth was drafted by an AI, so the hallucination-rate numbers are
only as trustworthy as those "correct answers". This puts each raw label next
to its expected answer, plus blank columns for the reviewer to fill in.

Usage:
    python src/export_review_sheet.py
"""
import csv
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = PROJECT_ROOT / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"
OUTPUT_PATH = PROJECT_ROOT / "data" / "ground_truth" / "review_sheet.csv"

HEADER = [
    "#", "Product code", "Language", "Raw label text (as printed)",
    "Expected: usable ingredient list?", "Expected ingredients (name | % | allergen mark)",
    "Expected 'contains' allergens", "Expected 'may contain' allergens",
    "Drafter's notes (judgment calls)",
    "REVIEWER: all correct? (Y/N)", "REVIEWER: what's wrong / your correction",
]


def format_ingredient(ing: dict) -> str:
    pct = f"{ing['percent']:g}%" if ing["percent"] is not None else "-"
    mark = "ALLERGEN" if ing["is_allergen"] else "-"
    return f"{ing['name']} | {pct} | {mark}"


def main():
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    # utf-8-sig so Excel opens the French/German/Spanish/Arabic text correctly.
    with OUTPUT_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(HEADER)
        for i, rec in enumerate(records, start=1):
            p = rec["parsed"]
            writer.writerow([
                i, p["code"], p["language"], rec["raw_text"],
                "YES" if p["is_parseable"] else "NO (garbage -- parser should refuse)",
                "\n".join(format_ingredient(x) for x in p["ingredients"]) or "(none)",
                ", ".join(p["allergens_declared"]) or "-",
                ", ".join(p["allergens_may_contain"]) or "-",
                p["notes"] or "", "", "",
            ])
    print(f"Wrote {len(records)} rows -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
