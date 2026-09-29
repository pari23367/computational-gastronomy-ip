"""Validate the hand-built ground truth set against schema.ParsedIngredientList
and print a summary. Run this after any edit to the ground truth file, and
again once an actual LLM parser exists, to compare its output against this
reference.

Usage:
    python src/validate_ground_truth.py
"""
import json
from pathlib import Path

from schema import ParsedIngredientList

GROUND_TRUTH_PATH = Path(__file__).resolve().parent.parent / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"


def main():
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    print(f"Loaded {len(records)} records from {GROUND_TRUTH_PATH}")

    errors = []
    parseable_count = 0
    ingredient_counts = []
    allergen_declared_count = 0
    allergen_may_contain_count = 0

    for record in records:
        code = record["parsed"].get("code", "?")
        try:
            parsed = ParsedIngredientList(**record["parsed"])
        except Exception as e:
            errors.append((code, str(e)))
            continue
        if parsed.is_parseable:
            parseable_count += 1
            ingredient_counts.append(len(parsed.ingredients))
        if parsed.allergens_declared:
            allergen_declared_count += 1
        if parsed.allergens_may_contain:
            allergen_may_contain_count += 1

    print()
    if errors:
        print(f"SCHEMA VALIDATION FAILED for {len(errors)} record(s):")
        for code, msg in errors:
            print(f"  {code}: {msg}")
    else:
        print("All records validate against schema.ParsedIngredientList.")

    print()
    print(f"Parseable:              {parseable_count} / {len(records)}")
    print(f"Unparseable (negative): {len(records) - parseable_count} / {len(records)}")
    if ingredient_counts:
        print(f"Ingredients per parseable record: min={min(ingredient_counts)} "
              f"max={max(ingredient_counts)} avg={sum(ingredient_counts)/len(ingredient_counts):.1f}")
    print(f"Records with a declared 'contains' allergen statement:    {allergen_declared_count}")
    print(f"Records with a 'may contain traces' allergen statement:   {allergen_may_contain_count}")


if __name__ == "__main__":
    main()
