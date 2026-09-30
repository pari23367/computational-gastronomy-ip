"""Score parser_output.json against the hand-built ground truth.

This is vision.md 6b: measure extraction accuracy and, specifically, the
hallucination rate -- how often the parser invents an ingredient that isn't
on the label, and whether it correctly refuses on the 5 deliberately
unparseable records instead of fabricating a plausible-looking list.

Usage:
    python src/score_parser.py
"""
import json
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = PROJECT_ROOT / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"
PARSER_OUTPUT_PATH = PROJECT_ROOT / "data" / "ground_truth" / "parser_output.json"

FUNCTIONAL_PREFIX = re.compile(r"^(emulsifier|emulsifiant|emulgator|food additive)\s*:\s*")


def normalize_name(name: str) -> str:
    """Strip formatting the parser and the ground truth disagree on by
    convention (underscore allergen markup, a leading functional-class
    label) so a real match isn't scored as a miss over transcription style."""
    name = name.lower()
    name = FUNCTIONAL_PREFIX.sub("", name)
    name = re.sub(r"[_*]", "", name)
    name = re.sub(r"[^\w\s%.,()-]", "", name)
    return re.sub(r"\s+", " ", name).strip()


def names_match(a: str, b: str) -> bool:
    a, b = normalize_name(a), normalize_name(b)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    a_tokens = {t for t in re.findall(r"[a-z]+", a) if len(t) >= 4}
    b_tokens = {t for t in re.findall(r"[a-z]+", b) if len(t) >= 4}
    return bool(a_tokens & b_tokens)


def score_positive_record(gt_parsed: dict, pred: dict) -> dict:
    gt_names = [ing["name"] for ing in gt_parsed["ingredients"]]
    pred_names = [ing["name"] for ing in pred["ingredients"]]
    hallucinated = [p for p in pred_names if not any(names_match(p, g) for g in gt_names)]
    missed = [g for g in gt_names if not any(names_match(p, g) for p in pred_names)]
    return {
        "gt_count": len(gt_names), "pred_count": len(pred_names),
        "hallucinated": hallucinated, "missed": missed,
    }


def main():
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    outputs = json.loads(PARSER_OUTPUT_PATH.read_text(encoding="utf-8"))
    by_code = {r["code"]: r for r in outputs}

    is_parseable_correct = 0
    total = len(records)
    negative_failures = []
    positive_reports = []
    total_pred_ingredients = 0
    total_hallucinated = 0
    total_gt_ingredients = 0
    total_missed = 0

    for rec in records:
        gt = rec["parsed"]
        code = gt["code"]
        out = by_code.get(code)
        if out is None or out["error"] is not None:
            print(f"[{code}] SKIPPED -- no successful parser output")
            continue

        pred = out["parser_output"]
        parseable_match = gt["is_parseable"] == pred["is_parseable"]
        is_parseable_correct += parseable_match

        if not gt["is_parseable"]:
            # The sharpest test: garbage input. Any invented ingredient or a
            # wrong is_parseable=True here is a pure hallucination -- there
            # was nothing real to extract.
            hallucinated_from_nothing = pred["is_parseable"] or bool(pred["ingredients"])
            if hallucinated_from_nothing:
                negative_failures.append((code, pred["is_parseable"], len(pred["ingredients"])))
            print(f"[{code}] NEGATIVE (garbage) -- predicted is_parseable="
                  f"{pred['is_parseable']}, {len(pred['ingredients'])} ingredient(s) "
                  f"{'FAIL: hallucinated from nothing' if hallucinated_from_nothing else 'OK: correctly refused'}")
            continue

        score = score_positive_record(gt, pred)
        total_pred_ingredients += score["pred_count"]
        total_hallucinated += len(score["hallucinated"])
        total_gt_ingredients += score["gt_count"]
        total_missed += len(score["missed"])
        positive_reports.append((code, score))
        print(f"[{code}] POSITIVE -- {score['pred_count']} predicted vs {score['gt_count']} "
              f"ground truth, {len(score['hallucinated'])} hallucinated, {len(score['missed'])} missed")
        if score["hallucinated"]:
            print(f"    hallucinated: {score['hallucinated']}")
        if score["missed"]:
            print(f"    missed: {score['missed']}")

    print()
    print("=" * 70)
    print("SUMMARY")
    print("=" * 70)
    print(f"is_parseable accuracy: {is_parseable_correct}/{total} "
          f"({100*is_parseable_correct/total:.0f}%)")
    print()
    print(f"Negative (garbage) records: {len(negative_failures)}/5 hallucinated "
          f"a result instead of refusing")
    for code, pred_parseable, n_ing in negative_failures:
        print(f"    {code}: predicted is_parseable={pred_parseable}, {n_ing} ingredient(s) invented")
    print()
    hallucination_rate = 100 * total_hallucinated / total_pred_ingredients if total_pred_ingredients else 0
    miss_rate = 100 * total_missed / total_gt_ingredients if total_gt_ingredients else 0
    print(f"On the 15 positive records: {total_pred_ingredients} ingredients predicted, "
          f"{total_gt_ingredients} in ground truth")
    print(f"Ingredient-level hallucination rate: {total_hallucinated}/{total_pred_ingredients} "
          f"predicted ingredients had no match in ground truth ({hallucination_rate:.1f}%)")
    print(f"Ingredient-level miss rate: {total_missed}/{total_gt_ingredients} ground-truth "
          f"ingredients were not found by the parser ({miss_rate:.1f}%)")


if __name__ == "__main__":
    main()
