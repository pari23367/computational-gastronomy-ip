"""Report what the plausibility filter finds across every built category.

Usage:
    python src/audit_categories.py
"""
import sys
from pathlib import Path

import pandas as pd

from data_quality import audit, rankable_mask
from recommend import CATEGORY_DIR, GOAL_CONFIG

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main():
    files = sorted(CATEGORY_DIR.glob("*.parquet"))
    if not files:
        sys.exit(f"No category files in {CATEGORY_DIR}. Run src/build_category.py first.")

    grand = {"records": 0, "flagged": 0}
    for path in files:
        df = pd.read_parquet(path)
        result = audit(df)
        grand["records"] += result["records"]
        grand["flagged"] += result["flagged"]
        pct = 100 * result["flagged"] / max(result["records"], 1)
        print(f"\n{path.stem}  ({result['records']:,} products)")
        print(f"  flagged by at least one rule: {result['flagged']:,} ({pct:.1f}%)")
        for flag, n in sorted(result["flag_counts"].items(), key=lambda kv: -kv[1]):
            print(f"    {flag:32} {n:>6,}")

        print("  candidates lost per goal (products that could rank before, but not now):")
        for goal, cfg in GOAL_CONFIG.items():
            field = cfg["driver_field"]
            had = df[field].notna()
            if not had.any():
                print(f"    {goal:16} no values present")
                continue
            keeps = rankable_mask(df[had], field)
            lost = int((~keeps).sum())
            print(f"    {goal:16} {int(had.sum()):>6,} with a value -> "
                  f"{int(keeps.sum()):>6,} rankable  ({lost:,} removed)")

    pct = 100 * grand["flagged"] / max(grand["records"], 1)
    print(f"\nTOTAL: {grand['flagged']:,} of {grand['records']:,} products flagged ({pct:.1f}%)")
    print("No source values were modified -- these are derived verdicts only.")


if __name__ == "__main__":
    main()
