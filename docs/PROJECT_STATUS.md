# Project status

Last updated: 2026-10-27 (Week 5)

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
      |-- same kind of food -->  src/category_identity.py
      |-- ranking ------------>  src/recommend.py   (deterministic, no LLM)

src/parse_ingredients.py        LLM parser -- research benchmark only,
                                NOT on the recommendation path
```

`category_identity.py` exists because OFF's `categories_en` lists every
category a product is *associated with*, not what it is — potato chips are
tagged `Vegetable oils` because they are fried in it. It compares
macronutrient composition against the scanned product, which separates a
crisp from an oil without needing any category metadata.

It also holds a taxonomy-based identity check that is **not** on the
recommendation path: measured across all five categories it rejected ~3,300
legitimate products and caught nothing composition missed. The code is kept
as the evidence for that decision — `python src/download_taxonomy.py` then
`python src/calibrate_identity.py` reproduces it.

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
- **Plausibility filter** preventing corrupted nutrient values from winning,
  including a fat-vs-saturated-fat cross-check that catches records the
  energy rules structurally cannot.
- **Same-kind guard** keeping snacks out of the oil results: OFF tags potato
  chips as `Vegetable oils` because they are fried in it, and the previous
  energy-density band let them through.
- **Off-goal warnings**: a product that is good for the selected goal but
  high in a nutrient that goal ignores is ranked last and labelled, not
  hidden. The UI reports how many were held back and why, since with
  thousands of candidates none of them reaches the visible list.
- **Per-serving figures** shown beside every per-100 g number, where OFF
  records a serving size (9-42% of a category). Ranking stays on per-100 g;
  this is presentational, and it retires the "100 g of oil and 100 g of
  yogurt are not comparable" caveat from the displayed output.
- **Fifteen categories**: chocolate spreads, vegetable oils, breakfast
  cereals, butters, yogurts, cheeses, breads, sauces, chocolates, biscuits
  and crackers, juices and nectars, sodas, crisps, ice creams, milks —
  476,193 products, 71 MB.
- **Untrustworthy values are demoted, not just labelled.** A driver value
  below 0.001 g/100g is treated as absent rather than as the best result.
- **Data-quality warnings** surfaced in the UI rather than hidden.
- **Flavour tie-breaking** among health-equivalent alternatives (Phase 3).
- **Parser fallback** used only when a product has ingredient text but no
  tags; the app is fully usable with no `GROQ_API_KEY`.

## Test results (actually run, 2026-10-15)

```
pytest tests/ -q   ->  118 passed
```

Recommender (22), data quality (24), category identity (28), taste tie-break
(16), API with mocked Open Food Facts responses (26). The API tests need no
internet. Backend endpoints were additionally exercised over live HTTP.

## Known issues

See [KNOWN_ISSUES.md](KNOWN_ISSUES.md). The significant ones:

- ~5% of a category is missing from local files (OFF stores some products
  under untranslated category slugs its own taxonomy doesn't contain).
- 15 categories is still a fraction of OFF; scanning outside them has no
  candidates.
- The same-kind guard's composition bound (0.10) is chosen, not derived, and
  excludes 0.4%-11.6% of a category depending on how varied it is.
- Off-goal demotion is a departure from vision.md §5's two-term ranking.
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
| Human review of ground truth | Not happening; bounded by `src/sensitivity_6b.py` instead |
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
python src/download_taxonomy.py      # ~5 MB, needed by the same-kind guard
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
python src/calibrate_identity.py    # evidence for the same-kind guard's bound
python src/sensitivity_6b.py        # what the 6b result rests on
```
