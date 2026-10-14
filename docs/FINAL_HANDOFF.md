# Handoff — 15 October 2026

## Running it

```bash
cd D:\IP
venv\Scripts\activate
pip install -r requirements.txt

python -m uvicorn api:app --reload --app-dir src --port 8000
```

Open **http://127.0.0.1:8000**. No API key needed.

**Demo path that works well:**

1. Click the `0001200000005` sample (coconut oil) — this is the record that
   caused the bug, so it's the best thing to show.
2. Pick an ingredient chip, e.g. *palm oil*.
3. Choose **Cardiovascular**.
4. Click *Find alternatives* → real olive oils, with reasons and source links.

Also worth showing: `8000500367582` (Arabic label — the ingredient check
reports *Detected* via tags, which the old English-only matcher got wrong),
and `3017620425035` (French Nutella — demonstrates the honest 422 error for
the ~5% of products missing from local files).

If `data/categories/` is empty, rebuild it:

```bash
python src/download_dump.py     # ~1.3 GB, one time, resumable
python src/build_category.py "Chocolate spreads" "Vegetable oils" \
    "Breakfast cereals" "Butters" "Yogurts"
```

## What works

- Live barcode lookup from Open Food Facts (~1–2 s)
- Product display: image, ingredients, tags, allergens, nutrients, data-quality warnings
- Ingredient avoidance via language-independent tags with family matching, reporting *how* it decided
- Deterministic ranking by one clinically-sourced nutrient per goal
- Plausibility filter blocking corrupted values from winning
- Five categories, 97,511 products
- Honest failure modes: unknown barcode, product missing locally, no eligible alternatives

## Tests

```
pytest tests/ -q     ->  32 passed
```

Backend endpoints verified over live HTTP (health, goals, categories, product
200/400/404, ingredient-check, recommend, static files). The browser UI was
**not** tested with automation — verify manually using the demo path above.

## Not done

- **6a guideline evaluation** — unblocked but not run. No conformance result exists.
- **Human ground-truth review** — `data/ground_truth/review_sheet.csv` is ready.
- Phase 3 (taste tiebreaker), camera scanning, photo/OCR, deployment.
- Arabic ground-truth coverage; weaker-model comparison.

## Configuration

- `.env.example` lists `GROQ_API_KEY`, needed only by the research parser
  scripts. `.env` is gitignored.
- `data/` is gitignored except `data/ground_truth/`. The 1.28 GB dump and the
  built category files are local only, and regenerable from the scripts.

## Git

Commits are pushed through `2cd2790`. Everything from this session —
`src/data_quality.py`, `src/api.py`, `src/audit_categories.py`, `web/`,
`tests/test_data_quality.py`, `docs/`, and the `src/recommend.py` changes — is
**committed in this session's final commit**. The two `.pptx` decks remain
untracked by prior choice.

## Next

1. Run the 6a evaluation — it's the biggest missing research result.
2. Get the ground-truth sheet reviewed by a person.
3. Decide the photo/OCR scope, since 72% of OFF products have no ingredient
   text and that's the real coverage ceiling.
