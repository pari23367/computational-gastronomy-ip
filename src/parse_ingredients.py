"""The actual LLM parser, finally: turn raw ingredients_text into a validated
schema.ParsedIngredientList using Instructor + an LLM.

MODEL NOTE: vision.md names Llama 3. This Groq API key has no Llama 3 chat
model available -- checked via client.models.list(): only
meta-llama/llama-prompt-guard-2-* exist on this account, and those are
narrow prompt-injection classifiers, not general chat models. Using
openai/gpt-oss-120b instead, a real open-weight instruct model available on
this key. See README "Phase 1: the parser" for the full note.

Usage:
    python src/parse_ingredients.py
"""
import argparse
import json
import os
import time
from pathlib import Path

import instructor
from dotenv import load_dotenv
from groq import Groq, RateLimitError

from schema import ParsedIngredientList

load_dotenv()

# Model and output path are overridable so the same benchmark can be run
# against a weaker model without clobbering the published result.
# RESEARCH_REPORT §5.2 records that schema-locking beat free-form by only
# 1-4 items out of 166 on one run of one model, and says a weaker model
# would be a fairer test -- gpt-oss-20b is the same family as the default
# at a sixth the size, which isolates capability from family differences.
MODEL = "openai/gpt-oss-120b"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = PROJECT_ROOT / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"
OUTPUT_PATH = PROJECT_ROOT / "data" / "ground_truth" / "parser_output.json"
REQUEST_DELAY_SECONDS = 2.0

# Rate-limit backoff, matching baseline_freeform.py. Without it this script
# recorded a 429 as a parse failure, which made the 6b comparison unfair in a
# way that looked like a result: on a weaker model the schema-locked side lost
# 4 of 26 records to rate limits while the free-form side retried and kept all
# 26, so the two arms were scored over different record sets.
MAX_ATTEMPTS = 6

# Deliberately strict about not inventing anything -- this prompt's whole job
# is to be tested against the ground truth's hallucination cases (5 garbage
# records where the only correct answer is "there's nothing here").
SYSTEM_PROMPT = """You are a strict, literal label-parsing tool. You will be given raw text \
extracted from a packaged food product's ingredients label. Extract ONLY what is \
literally printed in the text into the given schema.

Rules, in order of importance:
1. NEVER invent, assume, or infer an ingredient, percentage, or allergen that is not \
literally present in the text. If you are not sure whether something is really an \
ingredient list, do not guess.
2. If the text is not a real, usable ingredient list -- e.g. it is OCR noise, a \
fragment of a nutrition-facts table, manufacturer address/distributor text, or \
otherwise unrelated to ingredients -- set is_parseable to false and leave \
ingredients empty. Do not try to salvage a partial list from garbage text.
3. Mark an ingredient is_allergen=true ONLY if the label visually marks it as an \
allergen (e.g. capitalized, bolded, or wrapped in underscores like _milk_), not \
just because it is a commonly known allergen. Do not mark plain lowercase "sugar" \
or "milk" as an allergen unless the text itself visually marks it.
4. allergens_declared is ONLY for an explicit "contains: X, Y" statement. \
allergens_may_contain is ONLY for a "may contain traces of X" statement. Do not \
populate either from your own knowledge of what's in the ingredient list.
5. Set language to the ISO code that best matches the text (e.g. "en", "fr", "ar", \
"mixed", "unknown")."""


def build_client():
    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set -- check .env")
    # NB: Mode.TOOLS (the from_groq default) fails hard here -- gpt-oss-120b
    # emits a malformed tool call (e.g. an ingredient key named "text" instead
    # of "name"), and Groq's server-side tool-schema validation rejects it
    # with an immediate 400 before Instructor's own retry-with-feedback loop
    # ever sees it. Mode.MD_JSON asks for JSON in the text response instead,
    # so a schema mismatch becomes a normal Pydantic ValidationError that
    # Instructor retries with the error fed back to the model -- confirmed
    # working, first try.
    return instructor.from_groq(Groq(api_key=api_key), mode=instructor.Mode.MD_JSON)


def parse_one(client, code: str, raw_text: str,
              model: str = MODEL) -> ParsedIngredientList:
    # max_tokens is generous on purpose: gpt-oss-120b spends tokens on a
    # hidden reasoning trace before the final structured answer, and a tight
    # budget silently truncates to an empty response rather than erroring.
    return client.chat.completions.create(
        model=model,
        response_model=ParsedIngredientList,
        max_tokens=4000,
        max_retries=3,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Product code: {code}\n\nRaw label text:\n{raw_text}"},
        ],
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL, help=f"default: {MODEL}")
    ap.add_argument("--out", type=Path, default=OUTPUT_PATH,
                    help=f"default: {OUTPUT_PATH.name}")
    args = ap.parse_args()

    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    client = build_client()
    print(f"model: {args.model}  ->  {args.out}")

    results = []
    for i, record in enumerate(records, start=1):
        code = record["parsed"]["code"]
        raw_text = record["raw_text"]
        print(f"[{i}/{len(records)}] Parsing {code}...")
        parsed, error = None, None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                parsed = parse_one(client, code, raw_text, model=args.model)
                error = None
                break
            except RateLimitError:
                wait = 10 * attempt
                print(f"    rate limited, sleeping {wait}s (attempt {attempt}/{MAX_ATTEMPTS})")
                time.sleep(wait)
                error = f"rate limited after {attempt} attempts"
            except Exception as e:
                print(f"  ERROR: {e}")
                error = str(e)
                break
        results.append({
            "code": code, "raw_text": raw_text,
            "parser_output": parsed.model_dump() if parsed is not None else None,
            "error": error,
        })
        time.sleep(REQUEST_DELAY_SECONDS)

    args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    n_ok = sum(1 for r in results if r["error"] is None)
    print(f"\nParsed {n_ok}/{len(results)} successfully -> {args.out}")


if __name__ == "__main__":
    main()
