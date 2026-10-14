# Progress log

Reverse chronological. Only work actually performed is recorded; test results
are copied from real runs.

---

## 2026-10-15 (later) — Evaluation 6a, Phase 3, parser integration

**Objective.** Finish the outstanding research: run the guideline evaluation,
implement flavour tie-breaking, and settle the parser integration question.

### Files added
`src/evaluate_6a.py`, `src/taste_similarity.py`, `tests/test_api.py`,
`tests/test_taste_similarity.py`, `docs/RESEARCH_REPORT.md`,
`docs/DEPLOYMENT.md`, `docs/DEMO_SCRIPT.md`,
`data/evaluation/evaluation_6a.json`.

### Work completed

**1. Evaluation 6a run** over 1,200 scanned products (5 categories x 3 goals,
80 each, seed 7). Pooled: original 49.8%, system 99.9%, naive 49.9%, with an
alternative always found. Reported with its circularity stated plainly rather
than as a headline.

**2. A performance blocker found and fixed.** The first evaluation run did not
finish: `rankable_mask` applied `assess` row-by-row across tens of thousands
of products on every call. Vectorised it — **50-105x faster**, verified to
produce **0 mismatches** against the row-wise rules on 4,000 real rows, and
that equivalence is now a permanent test. This also sped up every API request.

**3. Hand-verified one evaluation cell.** Butters/cardiovascular was the only
cell below 100%, so I checked it: 48 of 4,136 butters (1.2%) meet the
threshold; median original 54.0 g vs median recommendation 0.0 g. The
asymmetry is evidence the measurement is real, not hard-coded.

**4. Phase 3 implemented.** Measured first whether ties even occur — they
dominate: 16,332 of 17,092 eligible vegetable oils tie at 0 g sugar. Built
Jaccard overlap over OFF ingredient tags, applied only within health-
equivalent groups. Demonstrated effect: for a hazelnut spread the top pick
moves from a sesame vegan spread (21% overlap) to "Hazelnut Spread with
Cocoa" (77%).

**5. Parser integrated as a fallback.** Evidence order is tags, then text,
then LLM. Tested that the parser is *not* called when tags already answer.

**6. A real bug found while testing.** `/api/parser-status` reported no
credentials despite `.env` containing the key — `api.py` never called
`load_dotenv()`, so the parser fallback would have silently never fired.
Fixed and verified.

### Tests run (actual)

```
pytest tests/ -q
69 passed in 5.30s
```

Up from 32. The 20 new API tests mock Open Food Facts, so they need no
internet and cover timeouts, connection errors, malformed JSON, 404/400, and
the missing-evidence "unknown" path.

### Decisions

Evaluation output is now tracked in git (`!data/evaluation/`) so the numbers
in the research report stay checkable against the run that produced them.

### Remaining problems

Ground truth still unverified by a human. No Arabic coverage. Flavour
similarity is an unvalidated ingredient-overlap proxy, not FlavorDB. Not
deployed. No camera or OCR path.

---

## 2026-10-15 — Fix the data blocker, build the application

**Objective.** Unblock the Week 3 evaluation by stopping corrupted nutrient
records from winning recommendations, then turn the research code into a
runnable web application.

### Files added

| File | Purpose |
|---|---|
| `src/data_quality.py` | Nutrient plausibility verdicts |
| `src/audit_categories.py` | Data-quality report across categories |
| `src/api.py` | FastAPI backend |
| `web/index.html`, `web/styles.css`, `web/app.js` | Frontend |
| `tests/test_data_quality.py` | 16 regression tests |
| `docs/*.md` | This documentation set |

### Files changed

- `src/recommend.py` — added `load_category()`, tag-based ingredient
  exclusion with family matching, the plausibility gate, and the
  comparability guard.

### Work completed

**1. Reproduced the failure.** Coconut oil `0001200000005` (89 g saturated
fat, 900 kcal) was being offered `8436542190787` — also coconut oil, recorded
as **0 g saturated fat with 900 kcal/100g**. A second record,
`0041220414789`, had every field including energy set to 0.

**2. Built the plausibility filter.** The key insight was that a zero is not
itself evidence of a problem: 95.3% of vegetable oils genuinely record zero
sugar, so rejecting zeros would delete most of the category. Every rule is
therefore a cross-field contradiction check. Four verdicts are kept distinct:
`ok`, `missing`, `suspicious_zero`, `implausible`.

**3. Found a second, different bug.** With the bad records gone, the top
alternatives became **raspberries and sardines**. Their data is valid —
raspberries really do have 0 g saturated fat — so this is miscategorisation,
not data corruption. Added a separate, explicitly unvalidated comparability
guard on energy density. Afterwards the results were olive oils.

**4. Audited all five categories.** 784 of 97,511 products flagged (0.8%).
Per-goal candidate losses were small (e.g. vegetable oils, cardiovascular:
17,649 → 17,487). No source values were modified.

**5. Built the application.** FastAPI backend plus a no-build frontend.
Live barcode lookup, product display with images and data-quality warnings,
ingredient avoidance with evidence reporting, goal selection, deterministic
ranking, results with reasons and source links.

### Tests run (actual output)

```
pytest tests/ -q
32 passed in 2.79s
```

Backend verified over live HTTP:

| Check | Result |
|---|---|
| `/api/health` | 200, 5 categories, 3 goals |
| `/api/product/3017620425035` | 200, "Nutella", 1.83 s, 20 tags |
| `/api/product/abc` | 400 |
| `/api/product/0000000000999` | 404 |
| ingredient-check, Arabic Nutella + palm oil | `present` via `tags` |
| recommend, coconut oil | 200, 3 olive oils, bad records excluded |
| recommend, French Nutella | 422 with the ~5% explanation |
| `/`, `/assets/styles.css`, `/assets/app.js` | 200 |

### Bugs found and fixed

1. Coconut oil recommended as its own replacement — fixed, regression-tested.
2. Raspberries/sardines offered as oil substitutes — mitigated by the
   comparability guard.
3. Arabic palm-oil false "absent" claim — now genuinely fixed via tags, where
   previously it was only flagged with a caveat.

### Decisions made

See `DECISIONS.md`. The notable ones: FastAPI plus no-build frontend rather
than React/Vite; the parser stays off the recommendation path; the
comparability guard is labelled unvalidated rather than presented as a rule.

### Remaining problems

- 6a evaluation still not run (unblocked, but not started).
- Ground truth still not human-verified.
- Only 5 categories; ~5% of each is missing.
- No camera scanning, no photo/OCR path, not deployed.

### Next steps

1. Run the 6a evaluation now the blocker is cleared.
2. Get the ground-truth review sheet in front of a human.
3. Decide the photo/OCR scope.

---

## Earlier work (summarised from repository history)

Reconstructed from commits and README sections; dates are commit dates.

- **Data foundation.** 500 chocolate spreads fetched via the OFF API with the
  category tag verified first. Audit found ~91% usable, ~6% nutrient
  missingness, multilingual text, OCR junk, and broken records including a
  ×100 salt error on a mistagged baking powder.
- **Parser (Phase 1).** Pydantic schema with an `is_parseable` refusal flag;
  26 hand-labelled ground-truth records (21 clean, 5 garbage; English,
  French, German, Spanish); parser on `gpt-oss-120b` via Groq after
  discovering the key had no Llama 3 model; Instructor's default TOOLS mode
  failed and was switched to MD_JSON.
- **Scoring correction.** The original scorer was too lenient in two ways —
  one predicted item could satisfy several ground-truth items, and any shared
  word counted as a match ("soy lecithin" matched "sunflower lecithin").
  Corrected to one-to-one matching with both lenient and strict reporting.
  Published figures moved from 0.6%/0.0% to 1.2%/1.2%.
- **6b free-form baseline.** Naive and strict prompts run so differences
  could be attributed to the schema rather than prompt wording. Schema-locked
  led by 1–4 items out of 166.
- **Recommender (Phase 2).** Deterministic filter/rank/explain with
  clinically-sourced thresholds and 16 tests.
- **Scale work.** Measured OFF's 99-product page cap and 7.5 s/page, which
  ruled out live category fetching; downloaded the 1.28 GB bulk CSV and built
  five categories.
