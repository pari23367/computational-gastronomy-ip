"""Compare the schema-locked parser against the free-form baselines.

Scores all three the same way, against the same ground truth, with one-to-one
matching and two matchers (lenient and strict -- see score_parser.py). Free-form
output has no schema, so ingredient items are pulled out of the plain text line
by line; that step is imperfect, so every strict mismatch is printed for a human
to judge rather than trusted blindly.

Usage:
    python src/compare_baseline.py
"""
import argparse
import json
import re
import sys
from pathlib import Path

from score_parser import names_match, one_to_one, strict_match

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GT_DIR = PROJECT_ROOT / "data" / "ground_truth"
GROUND_TRUTH_PATH = GT_DIR / "chocolate_spreads_ground_truth.json"
PARSER_OUTPUT_PATH = GT_DIR / "parser_output.json"
BASELINE_PATH = GT_DIR / "baseline_output.json"

BULLET = re.compile(r"^\s*(?:[-*•–]+|\d+[.)])\s*")
REFUSAL = re.compile(
    r"no ingredient list|no ingredients?\b|not (?:a |an )?(?:real |valid |usable )?ingredient"
    r"|does(?:n't| not) (?:contain|include|appear)|cannot|can't|unable|no (?:usable|recognizable)",
    re.I,
)


def extract_items(text: str) -> list[str]:
    items = []
    for line in text.splitlines():
        line = BULLET.sub("", line).replace("**", "").strip()
        if not line or line.endswith(":") or line.startswith("|") or set(line) <= set("-=_ "):
            continue
        if re.match(r"(?i)^(note|here\b)", line):
            continue
        items.append(line)
    return items


def freeform_result(text: str, variant: str) -> tuple[bool, list[str]]:
    """(refused, items) for a free-form response."""
    items = extract_items(text)
    if variant == "strict" and text.strip().upper().startswith("NO INGREDIENT LIST"):
        return True, []
    if REFUSAL.search(text) and len(items) <= 3:
        return True, []
    return False, items


def score(rows: list[dict]) -> dict:
    """rows: [{'code', 'gt_parseable', 'gt_names', 'refused', 'items'}]. Clean
    records are scored one-to-one with both the lenient and strict matchers."""
    out = {"neg_total": 0, "neg_refused": 0, "pos_total": 0, "pos_wrongly_refused": 0,
           "pred": 0, "gt": 0}
    for k in ("lenient", "strict"):
        out[k] = {"halluc": 0, "missed": 0, "halluc_items": [], "missed_items": []}
    for r in rows:
        if not r["gt_parseable"]:
            out["neg_total"] += 1
            out["neg_refused"] += r["refused"]
            continue
        out["pos_total"] += 1
        out["gt"] += len(r["gt_names"])
        if r["refused"]:
            out["pos_wrongly_refused"] += 1
            for k in ("lenient", "strict"):
                out[k]["missed"] += len(r["gt_names"])
            continue
        out["pred"] += len(r["items"])
        for k, same in (("lenient", names_match), ("strict", strict_match)):
            halluc, missed = one_to_one(r["gt_names"], r["items"], same)
            out[k]["halluc"] += len(halluc)
            out[k]["missed"] += len(missed)
            out[k]["halluc_items"] += [(r["code"], h) for h in halluc]
            out[k]["missed_items"] += [(r["code"], m) for m in missed]
    return out


def pct(n, d):
    return f"{100 * n / d:.1f}%" if d else "n/a"


def main():
    # Both inputs are overridable so the same comparison can be run against a
    # weaker model's outputs. RESEARCH_REPORT §5.2 records that schema-locking
    # beat free-form by only 1-4 items out of 166 on one run of one model, and
    # says a weaker model would be a fairer test.
    ap = argparse.ArgumentParser()
    ap.add_argument("--parser", type=Path, default=PARSER_OUTPUT_PATH)
    ap.add_argument("--baseline", type=Path, default=BASELINE_PATH)
    args = ap.parse_args()

    gt = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    parser = {r["code"]: r for r in json.loads(args.parser.read_text(encoding="utf-8"))}
    baseline = {r["code"]: r for r in json.loads(args.baseline.read_text(encoding="utf-8"))}
    print(f"schema-locked: {args.parser.name}   free-form: {args.baseline.name}")

    variants = {"schema-locked": [], "free-form strict": [], "free-form naive": []}
    skipped = []
    for rec in gt:
        p = rec["parsed"]
        code = p["code"]
        base = {"code": code, "gt_parseable": p["is_parseable"],
                "gt_names": [i["name"] for i in p["ingredients"]]}
        po, bo = parser.get(code), baseline.get(code)
        if not po or po["error"] or not bo or bo["error"]:
            skipped.append(code)
            continue
        out = po["parser_output"]
        variants["schema-locked"].append(
            {**base, "refused": not out["is_parseable"], "items": [i["name"] for i in out["ingredients"]]})
        for label, key in (("free-form strict", "strict"), ("free-form naive", "naive")):
            refused, items = freeform_result(bo[key], key)
            variants[label].append({**base, "refused": refused, "items": items})

    scored = {label: score(rows) for label, rows in variants.items()}
    if skipped:
        print(f"Skipped (missing/errored output): {skipped}\n")

    labels = list(scored)
    print(f"{'':40}" + "".join(f"{l:>20}" for l in labels))

    def row(name, fn):
        print(f"{name:40}" + "".join(f"{fn(scored[l]):>20}" for l in labels))

    row("Garbage records correctly refused", lambda s: f"{s['neg_refused']}/{s['neg_total']}")
    row("Clean records wrongly refused", lambda s: f"{s['pos_wrongly_refused']}/{s['pos_total']}")
    for k in ("lenient", "strict"):
        row(f"Extra items, {k}",
            lambda s, k=k: f"{s[k]['halluc']}/{s['pred']} = {pct(s[k]['halluc'], s['pred'])}")
        row(f"Missed items, {k}",
            lambda s, k=k: f"{s[k]['missed']}/{s['gt']} = {pct(s[k]['missed'], s['gt'])}")

    for label in labels:
        print(f"\n--- '{label}': STRICT mismatches (read each by eye; not all are errors) ---")
        for code, item in scored[label]["strict"]["halluc_items"]:
            print(f"  extra   {code}: {item[:100]}")
        for code, item in scored[label]["strict"]["missed_items"]:
            print(f"  missed  {code}: {item[:100]}")

    print("\n--- free-form responses on the 5 garbage records ---")
    for rec in gt:
        if rec["parsed"]["is_parseable"] or rec["parsed"]["code"] not in baseline:
            continue
        code = rec["parsed"]["code"]
        print(f"\n[{code}]")
        for key in ("strict", "naive"):
            text = baseline[code].get(key) or ""
            print(f"  {key}: {text.strip()[:300]!r}")


if __name__ == "__main__":
    main()
