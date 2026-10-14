# Project status

Last updated: 2026-10-15 (Week 3)

## Goal

Scan a packaged food, name an ingredient to avoid, state a health goal, and get
real alternative products from Open Food Facts. Health verdicts are **computed
deterministically** from structured nutrient fields, never asserted by a
language model. See [vision.md](../vision.md).

## Architecture

```
Browser (web/)                 plain HTML/CSS/JS, no build step
      |
FastAPI backend (src/api.py)
      |-- live lookup ------->  Open Food Facts API  (~1-2s for the scanned product)
      |-- candidates --------->  data/categories/*.parquet  (prebuilt locally)
      |-- plausibility ------->  src/data_quality.py
      |-- ranking ------------>  src/recommend.py   (deterministic, no LLM)

src/parse_ingredients.py        LLM parser -- research benchmark only,
                                NOT on the recommendation path
```

Candidates come from local files because fetching a category live is not
viable: OFF caps pages at 99 products at ~7.5s/page, so one category takes
5–47 minutes. See [DECISIONS.md](DECISIONS.md).

## What works

- **Live product lookup** by barcode, with image, ingredients, tags, allergens
  and nutrients. Missing values display as "not available", never as 0.
- **Ingredient avoidance** using OFF's language-independent tags with
  ingredient-family matching, falling back to text. Reports *how* it decided,
  and says "cannot determine" when evidence is absent.
- **Deterministic ranking** by one clinically-sourced nutrient per goal
  (hypertension→sodium, diabetes→sugar, cardiovascular→saturated fat).
- **Plausibility filter** preventing corrupted nutrient values from winning.
- **Five categories**: chocolate spreads, vegetable oils, breakfast cereals,
  butters, yogurts — 97,511 products, 12.6 MB.
- **Data-quality warnings** surfaced in the UI rather than hidden.
- **Flavour tie-breaking** among health-equivalent alternatives (Phase 3).
- **Parser fallback** used only when a product has ingredient text but no
  tags; the app is fully usable with no `GROQ_API_KEY`.

## Test results (actually run, 2026-10-15)

```
pytest tests/ -q   ->  69 passed
```

Recommender (16), data quality (17), taste tie-break (16), API with mocked
Open Food Facts responses (20). The API tests need no internet. Backend
endpoints were additionally exercised over live HTTP.

## Known issues

See [KNOWN_ISSUES.md](KNOWN_ISSUES.md). The significant ones:

- ~5% of a category is missing from local files (OFF stores some products
  under untranslated category slugs its own taxonomy doesn't contain).
- 6a is partly circular: the system ranks by the nutrient the guideline
  thresholds, so its ~100% rate is close to arithmetically guaranteed.
- Ground truth is AI-drafted and not independently human-verified.
- Only 5 categories are built; scanning anything else has no candidates.

## Outstanding work

| Item | Status |
|---|---|
| 6a guideline evaluation | **Done** — see docs/RESEARCH_REPORT.md §4 |
| Phase 3 (taste tiebreaker) | **Done** — implemented, tested, documented §7 |
| Parser fallback integration | **Done** — tags first, parser only when tags absent |
| Human review of ground truth | Not started (needs a person, not code) |
| Camera barcode scanning | Not implemented (manual entry works) |
| Vercel deployment | Not attempted |
| Arabic ground-truth coverage | None |

## Running it locally

```bash
# 1. dependencies (one time)
venv\Scripts\activate
pip install -r requirements.txt

# 2. category data must exist. If data/categories/ is empty:
python src/download_dump.py          # ~1.3 GB, one time
python src/build_category.py "Chocolate spreads" "Vegetable oils" \
    "Breakfast cereals" "Butters" "Yogurts"

# 3. start the server
python -m uvicorn api:app --reload --app-dir src --port 8000

# 4. open http://127.0.0.1:8000
```

Try barcode `0001200000005` (coconut oil) with goal *cardiovascular*, or
`3608580118886` (Bonne Maman) with *diabetes*.

The app needs no API key. `GROQ_API_KEY` is only used by the research parser
scripts, which are not part of the web app.

## Tests

```bash
pytest tests/ -q
python src/audit_categories.py      # data-quality report across all categories
```
