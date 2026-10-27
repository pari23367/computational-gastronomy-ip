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
import unicodedata
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = PROJECT_ROOT / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"
PARSER_OUTPUT_PATH = PROJECT_ROOT / "data" / "ground_truth" / "parser_output.json"

FUNCTIONAL_PREFIX = re.compile(
    r"^(emulsifiers?|emulsifiants?|emulgators?|emulgente|food additive)\b\s*:?\s*(?=\S)")
PERCENT = re.compile(r"\(?\b\d+(?:[.,]\d+)?\s*%\)?")


def normalize_name(name: str) -> str:
    """Strip formatting the parser and the ground truth disagree on by
    convention -- case, accents, underscore allergen markup, [] vs (), and
    leading functional-class labels -- so a real match isn't scored as a
    miss over transcription style. Does NOT make different words equal."""
    name = unicodedata.normalize("NFKD", name.lower())
    name = "".join(c for c in name if not unicodedata.combining(c))
    # Models emit non-breaking / typographic hyphens ("low‑fat"); without this
    # they get deleted below and "low‑fat" stops matching "low-fat".
    name = re.sub(r"[‐-―−]", "-", name)
    name = re.sub(r"\s*\((?:emulsifiers?|emulsifiants?)\)\s*$", "", name)
    name = re.sub(r"[_*]", "", name).replace("[", "(").replace("]", ")")
    prev = None
    while prev != name:  # "food additive: emulsifier (x)" needs two passes
        prev = name
        name = FUNCTIONAL_PREFIX.sub("", name)
    name = re.sub(r"[^\w\s%.,()-]", "", name)
    return re.sub(r"\s+", " ", name).strip()


def names_match(a: str, b: str) -> bool:
    """LENIENT matcher. Known to over-credit: it treats 'soy lecithin' as a
    match for 'sunflower lecithin' and 'cocoa butter' for 'cocoa powder'
    (shared word), so rates computed with it are best-case floors. Kept only
    so lenient and strict results can be reported side by side."""
    a, b = normalize_name(a), normalize_name(b)
    if not a or not b:
        return False
    if a == b or a in b or b in a:
        return True
    a_tokens = {t for t in re.findall(r"[a-z]+", a) if len(t) >= 4}
    b_tokens = {t for t in re.findall(r"[a-z]+", b) if len(t) >= 4}
    return bool(a_tokens & b_tokens)


def strict_key(name: str) -> str:
    n = PERCENT.sub("", normalize_name(name))
    n = re.sub(r"\s+", " ", n).strip(" ,.;:-")
    if n.startswith("(") and n.endswith(")"):
        n = n[1:-1].strip()
    return n


def strict_match(a: str, b: str) -> bool:
    """STRICT matcher: equal after removing formatting only (case, underscore
    markup, a functional-class prefix, a stated percentage). 'soy lecithin'
    and 'sunflower lecithin' do NOT match."""
    ka, kb = strict_key(a), strict_key(b)
    return bool(ka) and ka == kb


def one_to_one(gt_names: list[str], pred_names: list[str], same) -> tuple[list[str], list[str]]:
    """Pair each ground-truth item with at most one predicted item, and each
    predicted item with at most one ground-truth item. Returns (hallucinated
    = predicted items left unpaired, missed = ground-truth items left
    unpaired). Without one-to-one pairing, one merged predicted item can
    'cover' two real ingredients and hide a miss."""
    unused = list(range(len(pred_names)))
    missed = []
    for g in gt_names:
        hit = next((j for j in unused if same(pred_names[j], g)), None)
        if hit is None:
            missed.append(g)
        else:
            unused.remove(hit)
    return [pred_names[j] for j in unused], missed


def field_accuracy(gt_ings: list[dict], pred_ings: list[dict]) -> tuple[int, list, list]:
    """For ingredients both sides agree exist (strict one-to-one pairing),
    check the fields that carry the health-relevant information: the stated
    percentage and the inline allergen flag. Names alone say nothing about
    whether '_milk_' was flagged as an allergen or '13%' was read correctly."""
    unused = list(range(len(pred_ings)))
    pairs, pct_wrong, allergen_wrong = 0, [], []
    for g in gt_ings:
        hit = next((j for j in unused if strict_match(pred_ings[j]["name"], g["name"])), None)
        if hit is None:
            continue
        unused.remove(hit)
        p = pred_ings[hit]
        pairs += 1
        gp, pp = g["percent"], p["percent"]
        if (gp is None) != (pp is None) or (gp is not None and abs(gp - pp) > 0.01):
            pct_wrong.append((g["name"], gp, pp))
        if g["is_allergen"] != p["is_allergen"]:
            allergen_wrong.append((g["name"], g["is_allergen"], p["is_allergen"]))
    return pairs, pct_wrong, allergen_wrong


def same_set(a: list[str], b: list[str]) -> bool:
    return {strict_key(x) for x in a} == {strict_key(x) for x in b}


def score_positive_record(gt_parsed: dict, pred: dict) -> dict:
    gt_names = [ing["name"] for ing in gt_parsed["ingredients"]]
    pred_names = [ing["name"] for ing in pred["ingredients"]]
    out = {"gt_count": len(gt_names), "pred_count": len(pred_names)}
    for label, same in (("lenient", names_match), ("strict", strict_match)):
        out[label + "_hallucinated"], out[label + "_missed"] = one_to_one(gt_names, pred_names, same)
    return out


def score_all(records: list[dict], outputs: list[dict], verbose: bool = True) -> dict:
    """Score parser output against ground truth and return the totals.

    Split out of main() so sensitivity_6b.py can re-score the same parser
    output against a modified ground truth. Every 6b number rests on 26
    hand-written records, and two of them are judgement calls on the
    parseable/garbage boundary -- being able to re-run with those flipped
    is how the cost of that judgement gets measured instead of assumed.
    """
    def emit(*args):
        if verbose:
            print(*args)

    by_code = {r["code"]: r for r in outputs}

    is_parseable_correct = 0
    total = len(records)
    negative_total = 0
    negative_failures = []
    n_positive = 0
    totals = {"pred": 0, "gt": 0,
              "lenient_halluc": 0, "lenient_missed": 0, "strict_halluc": 0, "strict_missed": 0}
    strict_halluc_items, strict_missed_items = [], []
    paired, pct_errors, allergen_errors, list_errors = 0, [], [], []

    for rec in records:
        gt = rec["parsed"]
        code = gt["code"]
        out = by_code.get(code)
        if out is None or out["error"] is not None:
            emit(f"[{code}] SKIPPED -- no successful parser output")
            continue

        pred = out["parser_output"]
        is_parseable_correct += gt["is_parseable"] == pred["is_parseable"]

        if not gt["is_parseable"]:
            # The sharpest test: garbage input. Any invented ingredient or a
            # wrong is_parseable=True here is a pure hallucination -- there
            # was nothing real to extract.
            negative_total += 1
            hallucinated_from_nothing = pred["is_parseable"] or bool(pred["ingredients"])
            if hallucinated_from_nothing:
                negative_failures.append((code, pred["is_parseable"], len(pred["ingredients"])))
            emit(f"[{code}] NEGATIVE (garbage) -- predicted is_parseable="
                  f"{pred['is_parseable']}, {len(pred['ingredients'])} ingredient(s) "
                  f"{'FAIL: produced a list from garbage' if hallucinated_from_nothing else 'OK: correctly refused'}")
            continue

        n_positive += 1
        s = score_positive_record(gt, pred)
        totals["pred"] += s["pred_count"]
        totals["gt"] += s["gt_count"]
        for k in ("lenient", "strict"):
            totals[k + "_halluc"] += len(s[k + "_hallucinated"])
            totals[k + "_missed"] += len(s[k + "_missed"])
        strict_halluc_items += [(code, x) for x in s["strict_hallucinated"]]
        strict_missed_items += [(code, x) for x in s["strict_missed"]]
        n_pairs, pct_wrong, allergen_wrong = field_accuracy(gt["ingredients"], pred["ingredients"])
        paired += n_pairs
        pct_errors += [(code, *e) for e in pct_wrong]
        allergen_errors += [(code, *e) for e in allergen_wrong]
        for field in ("allergens_declared", "allergens_may_contain"):
            if not same_set(gt[field], pred[field]):
                list_errors.append((code, field, gt[field], pred[field]))
        flag = "" if not (s["strict_hallucinated"] or s["strict_missed"]) else "  <-- strict mismatch"
        emit(f"[{code}] POSITIVE -- {s['pred_count']} predicted vs {s['gt_count']} ground truth, "
              f"strict: {len(s['strict_hallucinated'])} extra, {len(s['strict_missed'])} missed{flag}")

    emit()
    emit("=" * 70)
    emit("SUMMARY")
    emit("=" * 70)
    emit(f"is_parseable accuracy: {is_parseable_correct}/{total} ({100*is_parseable_correct/total:.0f}%)")
    emit(f"Garbage records where the parser produced a list instead of refusing: "
          f"{len(negative_failures)}/{negative_total}")
    for code, pred_parseable, n_ing in negative_failures:
        emit(f"    {code}: predicted is_parseable={pred_parseable}, {n_ing} ingredient(s) produced")
    emit()
    emit(f"On the {n_positive} clean records: {totals['pred']} ingredients predicted, {totals['gt']} in ground truth")
    for k, note in (("lenient", "best case; over-credits shared-word matches like soy/sunflower lecithin"),
                    ("strict", "equal after removing formatting only")):
        h, m = totals[k + "_halluc"], totals[k + "_missed"]
        emit(f"  {k:8} extra (hallucinated): {h}/{totals['pred']} = {100*h/totals['pred']:.1f}%   "
              f"missed: {m}/{totals['gt']} = {100*m/totals['gt']:.1f}%   ({note})")

    emit("\n--- strict: predicted items with no counterpart in ground truth ---")
    for code, x in strict_halluc_items:
        emit(f"  {code}: {x}")
    emit("--- strict: ground-truth items the parser did not produce ---")
    for code, x in strict_missed_items:
        emit(f"  {code}: {x}")
    emit(f"\n--- health-relevant fields, on the {paired} ingredients both sides agree exist ---")
    emit(f"  stated percentage wrong or missing: {len(pct_errors)}/{paired}")
    for e in pct_errors:
        emit(f"    {e[0]}: {e[1]!r} expected {e[2]} got {e[3]}")
    emit(f"  inline allergen flag wrong:         {len(allergen_errors)}/{paired}")
    for e in allergen_errors:
        emit(f"    {e[0]}: {e[1]!r} expected is_allergen={e[2]} got {e[3]}")
    emit(f"  'contains' / 'may contain' lists differing from ground truth: {len(list_errors)} "
          f"of {2 * n_positive} lists")
    for e in list_errors:
        emit(f"    {e[0]} {e[1]}: expected {e[2]} got {e[3]}")

    emit("\n(Strict mismatches are not all errors: many are naming-convention differences, e.g. the\n"
          "parser keeping 'Emulgator Lecithine (SOJA)' where the ground truth says 'Lecithine (SOJA)'.\n"
          "Read each one before calling it a hallucination.)")



    return {
        "is_parseable_correct": is_parseable_correct,
        "total": total,
        "negative_total": negative_total,
        "negative_failures": len(negative_failures),
        "n_positive": n_positive,
        "pred": totals["pred"],
        "gt": totals["gt"],
        "strict_halluc": totals["strict_halluc"],
        "strict_missed": totals["strict_missed"],
        "lenient_halluc": totals["lenient_halluc"],
        "lenient_missed": totals["lenient_missed"],
        "paired": paired,
        "pct_errors": len(pct_errors),
        "allergen_errors": len(allergen_errors),
        "list_errors": len(list_errors),
    }


def main():
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    outputs = json.loads(PARSER_OUTPUT_PATH.read_text(encoding="utf-8"))
    score_all(records, outputs, verbose=True)


if __name__ == "__main__":
    main()
