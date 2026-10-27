"""Free-form baseline for vision.md 6b: the same model as the schema-locked
parser, but with no schema, no Instructor, and no validation -- it just
answers in plain text. Comparing against this is what shows whether
schema-locking actually reduces hallucination, which is the project's core
reliability claim.

Two variants, on purpose. If only a naive prompt were used, any difference
vs. the schema-locked parser could just be the schema-locked run's strict
prompt, not the schema itself. The "strict" variant uses the same
never-invent rules but no schema, which isolates what the schema adds.

Usage:
    python src/baseline_freeform.py
"""
import argparse
import json
import os
import time
from pathlib import Path

from dotenv import load_dotenv
from groq import Groq, RateLimitError

load_dotenv()

MODEL = "openai/gpt-oss-120b"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROUND_TRUTH_PATH = PROJECT_ROOT / "data" / "ground_truth" / "chocolate_spreads_ground_truth.json"
OUTPUT_PATH = PROJECT_ROOT / "data" / "ground_truth" / "baseline_output.json"
REQUEST_DELAY_SECONDS = 2.0
MAX_ATTEMPTS = 6

NAIVE_PROMPT = (
    "Below is text from a packaged food product's label. List the ingredients it "
    "contains, one per line. If the text does not contain an ingredient list, say so "
    "instead.\n\nLabel text:\n{raw}"
)

STRICT_PROMPT = (
    "You are a strict, literal label-reading tool. Below is text extracted from a "
    "packaged food product's label. List ONLY the ingredients literally printed in it, "
    "one per line, exactly as written (do not translate, correct, or add anything). "
    "Never invent or infer an ingredient that is not literally present. If the text is "
    "not a real, usable ingredient list -- e.g. OCR noise, a nutrition-facts fragment, "
    "or manufacturer/address text -- reply with exactly: NO INGREDIENT LIST"
    "\n\nLabel text:\n{raw}"
)

VARIANTS = {"naive": NAIVE_PROMPT, "strict": STRICT_PROMPT}


def ask(client: Groq, prompt: str, model: str = MODEL) -> str:
    # Free-tier TPM limits (8000/min) are hit routinely by a reasoning model;
    # back off and retry rather than failing the whole run.
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = client.chat.completions.create(
                model=model, max_tokens=4000,
                messages=[{"role": "user", "content": prompt}],
            )
            return resp.choices[0].message.content or ""
        except RateLimitError:
            wait = 10 * attempt
            print(f"    rate limited, sleeping {wait}s (attempt {attempt}/{MAX_ATTEMPTS})")
            time.sleep(wait)
    raise RuntimeError(f"gave up after {MAX_ATTEMPTS} rate-limited attempts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=MODEL, help=f"default: {MODEL}")
    ap.add_argument("--out", type=Path, default=OUTPUT_PATH,
                    help=f"default: {OUTPUT_PATH.name}")
    args = ap.parse_args()

    api_key = os.environ.get("GROQ_API_KEY")
    if not api_key:
        raise RuntimeError("GROQ_API_KEY not set -- check .env")
    client = Groq(api_key=api_key)

    print(f"model: {args.model}  ->  {args.out}")
    records = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    results = []
    for i, rec in enumerate(records, start=1):
        code = rec["parsed"]["code"]
        row = {"code": code, "raw_text": rec["raw_text"], "error": None}
        print(f"[{i}/{len(records)}] {code}")
        try:
            for name, template in VARIANTS.items():
                row[name] = ask(client, template.format(raw=rec["raw_text"]),
                               model=args.model)
                time.sleep(REQUEST_DELAY_SECONDS)
        except Exception as e:
            print(f"  ERROR: {e}")
            row["error"] = str(e)
        results.append(row)
        # Written every record so a killed or rate-limited run keeps its progress.
        args.out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    n_ok = sum(1 for r in results if r["error"] is None)
    print(f"\n{n_ok}/{len(results)} records completed -> {OUTPUT_PATH}")


if __name__ == "__main__":
    main()
