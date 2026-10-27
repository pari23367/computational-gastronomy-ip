"""Evaluation 6a: do recommended products meet the guideline more often than
the original product and than a naive baseline?

vision.md 6a states the question as: "for a given condition, do the products
the system recommends as 'better' satisfy the relevant guideline more often
than the original product and than a naive baseline?"

THREE ARMS, same scanned product each time:
  original  -- the product the user scanned
  system    -- our top-ranked alternative (lowest driver nutrient)
  naive     -- a randomly chosen eligible alternative from the same category

"Satisfies the guideline" means the driver nutrient falls in the `low` band
for that goal. Those bands come from DASH / WHO / AHA daily targets converted
to a per-100g figure -- a conversion this project made, not an official
product classification (see docs/DECISIONS.md #9).

AN HONEST LIMIT, STATED UP FRONT: the system ranks by the same nutrient the
guideline thresholds, so beating a random pick is close to arithmetically
guaranteed and is NOT the interesting result. The informative numbers are:
  - the absolute rate at which recommendations actually clear the guideline
    (ranking lowest-first does not help if even the best candidate is high)
  - how often no guideline-satisfying alternative exists at all
Both are reported.

Usage:
    python src/evaluate_6a.py [--sample 150] [--seed 7]
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from datetime import date
from pathlib import Path

import pandas as pd

from category_identity import same_kind_mask
from data_quality import rankable_mask
from recommend import (CATEGORY_DIR, GOAL_CONFIG, NO_INGREDIENT_FILTER,
                       load_category, recommend, traffic_light)

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

OUT_DIR = Path(__file__).resolve().parent.parent / "data" / "evaluation"
# 6a measures the health ranking, so no ingredient exclusion is applied.
# Shared with the recommender so the two cannot drift apart.
NO_EXCLUSION = NO_INGREDIENT_FILTER


def satisfies(goal: str, value) -> bool:
    """Guideline conformance = the driver nutrient is in the goal's low band."""
    return value is not None and pd.notna(value) and traffic_light(goal, value) == "low"


def evaluate(category: str, goal: str, sample_size: int, rng: random.Random) -> dict:
    df = load_category(category)
    cfg = GOAL_CONFIG[goal]
    driver = cfg["driver_field"]

    # Eligible "scanned products": the driver must be present AND trustworthy,
    # otherwise there is nothing meaningful to improve on.
    has_value = df[driver].notna()
    eligible = df[has_value]
    excluded_untrustworthy = 0
    if len(eligible):
        trustworthy = rankable_mask(eligible, driver)
        excluded_untrustworthy = int((~trustworthy).sum())
        eligible = eligible[trustworthy]

    exclusions = {
        "no_driver_value": int((~has_value).sum()),
        "driver_untrustworthy": excluded_untrustworthy,
    }

    if eligible.empty:
        return {"category": category, "goal": goal, "n": 0,
                "exclusions": exclusions, "note": "no eligible products"}

    codes = sorted(eligible["code"].astype(str).tolist())
    chosen = codes if len(codes) <= sample_size else rng.sample(codes, sample_size)

    rows, no_alternative, unservable = [], 0, []
    for code in chosen:
        try:
            results = recommend(df, code, NO_EXCLUSION, goal, top_n=1,
                                category_label=category)
        except ValueError:
            continue
        orig_value = eligible.loc[eligible["code"].astype(str) == code, driver].iloc[0]
        if not results:
            # Counted, not dropped: "the system could offer nothing" is a real
            # outcome and hiding it would flatter the result.
            no_alternative += 1
            # Record which products, not just how many. A count says the
            # system failed; the codes say whether it failed on junk or on
            # something it should have handled.
            unservable.append(str(code))
            rows.append({"code": code, "original": float(orig_value),
                         "system": None, "naive": None})
            continue

        # The naive arm draws from the same eligible pool the system ranked,
        # so the only difference between arms is the choice rule.
        pool = _eligible_pool(df, code, goal, driver, category)
        naive_value = None
        if pool:
            naive_value = float(rng.choice(pool))

        rows.append({"code": code, "original": float(orig_value),
                     "system": float(results[0].candidate_value),
                     "naive": naive_value})

    def rate(arm: str) -> dict:
        vals = [r[arm] for r in rows if r[arm] is not None]
        ok = sum(1 for v in vals if satisfies(goal, v))
        return {"n": len(vals), "satisfying": ok,
                "pct": round(100 * ok / len(vals), 1) if vals else None,
                "median": round(float(pd.Series(vals).median()), 4) if vals else None}

    return {
        "category": category, "goal": goal, "driver_field": driver,
        "low_threshold": cfg["low"], "daily_budget_source": cfg["daily_budget_source"],
        "n": len(rows), "no_alternative_found": no_alternative,
        "no_alternative_codes": unservable,
        "exclusions": exclusions,
        "arms": {arm: rate(arm) for arm in ("original", "system", "naive")},
    }


def _eligible_pool(df: pd.DataFrame, code: str, goal: str, driver: str,
                   category: str) -> list[float]:
    """Candidates the system itself would consider, for the naive arm: same
    category, trustworthy driver, and passing the same-kind guard.

    This has to track recommend()'s pool exactly. If the naive arm drew from
    a wider pool than the system ranks, the comparison would no longer
    isolate what the ranking contributes -- it would also be measuring the
    difference between the two pools."""
    pool = df[df["code"].astype(str) != code]
    pool = pool[pool[driver].notna()]
    if pool.empty:
        return []
    orig_row = df[df["code"].astype(str) == code].iloc[0]
    pool = pool[same_kind_mask(pool, orig_row, category)]
    if pool.empty:
        return []
    pool = pool[rankable_mask(pool, driver)]
    return pool[driver].astype(float).tolist()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=120,
                    help="scanned products per category x goal")
    ap.add_argument("--seed", type=int, default=7, help="for reproducibility")
    ap.add_argument("--categories", nargs="*", metavar="NAME",
                    help="categories to evaluate; default is every built "
                         "category. Pass an explicit list to reproduce an "
                         "earlier run after new categories were added.")
    args = ap.parse_args()

    # Which categories a 6a result covers used to depend on whatever
    # happened to be in data/categories/ at the time, so building a new
    # category silently changed what "the 6a result" meant. The scope is now
    # chosen explicitly where it matters and recorded in the output either
    # way, so a published figure always says what it was measured over.
    available = sorted(p.stem.replace("_", " ").capitalize()
                       for p in CATEGORY_DIR.glob("*.parquet"))
    if not available:
        sys.exit("No category files. Run src/build_category.py first.")
    if args.categories:
        categories = [c.capitalize() if c.islower() else c for c in args.categories]
        missing = [c for c in categories if c not in available]
        if missing:
            sys.exit(f"Not built: {missing}. Available: {available}")
    else:
        categories = available

    rng = random.Random(args.seed)
    results = []
    for category in categories:
        for goal in GOAL_CONFIG:
            print(f"  evaluating {category} / {goal} ...", flush=True)
            results.append(evaluate(category, goal, args.sample, rng))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    payload = {"run_date": date.today().isoformat(), "seed": args.seed,
               "sample_per_cell": args.sample,
               "categories_evaluated": categories,
               "categories_available": available,
               "results": results}
    out = OUT_DIR / "evaluation_6a.json"
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print("\n" + "=" * 86)
    print("EVALUATION 6a -- guideline conformance (% of products in the goal's 'low' band)")
    print("=" * 86)
    print(f"{'category / goal':38} {'n':>4} {'original':>10} {'system':>10} {'naive':>10} {'none':>6}")
    for r in results:
        if not r.get("arms"):
            print(f"{r['category'][:20] + ' / ' + r['goal']:38} {'--':>4}  no eligible products")
            continue
        a = r["arms"]
        fmt = lambda x: f"{x['pct']}%" if x["pct"] is not None else "n/a"
        print(f"{(r['category'][:20] + ' / ' + r['goal']):38} {r['n']:>4} "
              f"{fmt(a['original']):>10} {fmt(a['system']):>10} {fmt(a['naive']):>10} "
              f"{r['no_alternative_found']:>6}")

    scored = [r for r in results if r.get("arms") and r["arms"]["system"]["pct"] is not None]
    if scored:
        def avg(arm):
            tot = sum(r["arms"][arm]["satisfying"] for r in scored)
            n = sum(r["arms"][arm]["n"] for r in scored)
            return round(100 * tot / n, 1) if n else None
        print("-" * 86)
        print(f"{'POOLED':38} {sum(r['n'] for r in scored):>4} "
              f"{str(avg('original')) + '%':>10} {str(avg('system')) + '%':>10} "
              f"{str(avg('naive')) + '%':>10} "
              f"{sum(r['no_alternative_found'] for r in scored):>6}")
    print(f"\nSaved -> {out}")
    print("\nNOTE: the system ranks by the same nutrient the guideline thresholds,")
    print("so beating 'naive' is near-arithmetic and is not the finding. Read the")
    print("absolute 'system' rate and the 'none' column instead.")


if __name__ == "__main__":
    main()
