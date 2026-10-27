"""How much of the 6b result rests on two judgement calls?

The 6b numbers are measured against 26 hand-written ground-truth records.
Those records were drafted by the assistant, the parser being measured is
also a model, and no independent reviewer has checked them -- so "the
parser is 92% accurate" is really "the parser agrees with one unverified
annotation 92% of the time". Verification would fix that. This does not
replace it; it bounds it.

The specific problem. Five records are labelled unparseable garbage. The
parser refused three of them and produced ingredient lists for two:

    8719200194915  Hazelnoten - Noisettes (Becel)
    20016388       Cocoa Creme (Mister Choc)

Those two are exactly the records where the label is arguable. Both are OCR
noise with real ingredients legible underneath -- Becel still reads
"sugar, ... hazelnut 13%, ... emulsifier (sunflower lecithin", and Mister
Choc reads "rapeseed, ... palm, ... 2% avellanas, emulgent: lecithin". The
three the parser refused are genuinely unreadable: OCR mush, a company
address, and a fragment of a nutrition table.

So the parser's only two errors on this axis fall precisely where a
reviewer would most likely disagree with the ground truth. That is evidence
the ground truth is wrong, not the parser -- and it is exactly the kind of
evidence that must not be acted on quietly, because adjusting ground truth
until it agrees with the system under test is how a result gets fabricated.

This script therefore reports the score both ways and adopts neither:

  as labelled     every record scored against the ground truth as written
  disputed held out   the two arguable records excluded entirely

Excluding is used rather than relabelling, because flipping them to
"parseable" would require inventing the ingredient list they should have
had -- more unverified annotation, by the same author, in the direction
that flatters the result.

Usage:
    python src/sensitivity_6b.py
"""
import json

from score_parser import (GROUND_TRUTH_PATH, PARSER_OUTPUT_PATH, score_all)

# Records whose is_parseable label a reviewer could reasonably dispute.
# Listed in docs/KNOWN_ISSUES.md #7 as items a human pass should settle.
DISPUTED = {
    "8719200194915": "Becel -- OCR noise, but sugar/hazelnut 13%/lecithin are legible",
    "20016388": "Mister Choc -- OCR noise, but rapeseed/palm/2% avellanas are legible",
}


def pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def main() -> None:
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    outputs = json.loads(PARSER_OUTPUT_PATH.read_text(encoding="utf-8"))

    held_out = [r for r in records if r["parsed"]["code"] not in DISPUTED]

    as_labelled = score_all(records, outputs, verbose=False)
    without = score_all(held_out, outputs, verbose=False)

    print("6b sensitivity: how much rests on two disputed labels\n")
    print("The disputed records:")
    for code, why in DISPUTED.items():
        print(f"  {code}  {why}")
    print()

    rows = [
        ("is_parseable correct",
         f"{as_labelled['is_parseable_correct']}/{as_labelled['total']}"
         f" ({pct(as_labelled['is_parseable_correct'], as_labelled['total'])})",
         f"{without['is_parseable_correct']}/{without['total']}"
         f" ({pct(without['is_parseable_correct'], without['total'])})"),
        ("garbage the parser failed to refuse",
         f"{as_labelled['negative_failures']}/{as_labelled['negative_total']}",
         f"{without['negative_failures']}/{without['negative_total']}"),
        ("extra ingredients (strict)",
         f"{as_labelled['strict_halluc']}/{as_labelled['pred']}"
         f" ({pct(as_labelled['strict_halluc'], as_labelled['pred'])})",
         f"{without['strict_halluc']}/{without['pred']}"
         f" ({pct(without['strict_halluc'], without['pred'])})"),
        ("missed ingredients (strict)",
         f"{as_labelled['strict_missed']}/{as_labelled['gt']}"
         f" ({pct(as_labelled['strict_missed'], as_labelled['gt'])})",
         f"{without['strict_missed']}/{without['gt']}"
         f" ({pct(without['strict_missed'], without['gt'])})"),
        ("percentages wrong",
         f"{as_labelled['pct_errors']}/{as_labelled['paired']}",
         f"{without['pct_errors']}/{without['paired']}"),
        ("allergen flags wrong",
         f"{as_labelled['allergen_errors']}/{as_labelled['paired']}",
         f"{without['allergen_errors']}/{without['paired']}"),
    ]

    width = max(len(r[0]) for r in rows)
    print(f"  {'measure':{width}}  {'as labelled':>22}  {'disputed held out':>22}")
    print(f"  {'-' * width}  {'-' * 22}  {'-' * 22}")
    for name, a, b in rows:
        print(f"  {name:{width}}  {a:>22}  {b:>22}")

    print("\nReading this:")
    print("  Both of the parser's is_parseable errors are disputed records, so")
    print("  holding them out removes every error on that measure. That is a")
    print("  reason to doubt the ground truth, NOT a result to report -- the")
    print("  ground truth and the parser share an author. The ingredient-level")
    print("  figures barely move, which is the useful part: those numbers do")
    print("  not depend on the two judgement calls.")
    print("\n  Quote the 'as labelled' column. This column exists to show what")
    print("  the unverified labels could be worth, not to replace them.")


if __name__ == "__main__":
    main()
