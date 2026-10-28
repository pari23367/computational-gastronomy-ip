# Final handoff — 15 October 2026

## Running it

```bash
cd D:\IP
venv\Scripts\activate
pip install -r requirements.txt

python -m uvicorn api:app --app-dir src --port 8000
```

Open **http://127.0.0.1:8000**. No API key required.

Add `--reload` during development. If port 8000 is busy, use `--port 8001`.

If `data/categories/` is empty, rebuild it (needs the 1.3 GB dump, so do this
before a meeting, not during one):

```bash
python src/download_dump.py
python src/download_taxonomy.py
python src/build_category.py "Chocolate spreads" "Vegetable oils" \
    "Breakfast cereals" "Butters" "Yogurts"
```

See **`docs/DEMO_SCRIPT.md`** for a 5–7 minute walkthrough with the exact
barcodes and what each one demonstrates.

---

## Status of every claim

Evidence levels are kept distinct deliberately.

| Item | Status |
|---|---|
| Web application runs locally | **End-to-end verified** over HTTP |
| Live product lookup | **End-to-end verified** (~1–2 s) |
| Ingredient avoidance (tags → text → parser) | **Automated-test verified** |
| Deterministic ranking | **Automated-test verified** |
| Plausibility filter | **Automated-test verified** + audited across 97,511 products |
| Flavour tie-breaking (Phase 3) | **Automated-test verified** + demonstrated on real data |
| Parser fallback + graceful degradation | **Automated-test verified** |
| Evaluation 6a | **Experimentally evaluated** (1,200 products) |
| Parser benchmark 6b | **Experimentally evaluated**, ground truth **not independently reviewed** |
| Browser UI | **Not automation-tested** — manual check needed |
| Deployment | **Planned only**, not attempted |
| Camera scanning / OCR | **Not implemented** |

## Tests

```
pytest tests/ -q     ->  118 passed
```

Recommender 22 · data quality 24 · category identity 28 · taste tie-break 16
· API 26 (mocked OFF, no internet needed).

Other reproducible commands:

```bash
python src/audit_categories.py                  # data-quality report
python src/calibrate_identity.py                # same-kind guard calibration
python src/evaluate_6a.py --sample 80 --seed 7  # the 6a evaluation
python src/score_parser.py                      # parser benchmark
python src/compare_baseline.py                  # schema-locked vs free-form
python src/sensitivity_6b.py                    # what 6b rests on (§5.3)
```

## Headline results

- **Data quality:** 5,310 of 476,193 products flagged (1.1%). The coconut-oil
  failure is fixed and regression-tested.
- **Same-kind guard:** snacks that OFF files under "Vegetable oils" (potato
  chips, veggie straws, roasted seaweed) can no longer be recommended as
  alternatives to an oil. Replaced an energy-density band that passed them.
  A taxonomy-based identity check was built alongside it and withdrawn after
  measurement -- it rejected ~3,300 legitimate products and caught nothing
  the composition check missed. See RESEARCH_REPORT.md §3.5.1.
- **6a:** pooled original 51.6% → system 99.5%, naive 49.9%, no product
  unservable. Re-run four times on 2026-10-27 as the data-quality rules
  changed; the system arm moved 99.9 → 99.2 → 99.2 → 99.5 on identical
  inputs, so quote the structure, not the decimals (RESEARCH_REPORT §4.0).
  **Partly
  circular** — see `RESEARCH_REPORT.md` §4.1 before quoting it.
- **6b:** 92% clean/garbage classification; 1.2% extra and 1.2% missed
  ingredients (strict); 0/164 percentage errors; 0/164 allergen-flag errors.
  The ingredient-level figures are unaffected by the two disputed ground-truth
  labels; the 92% depends on them entirely (RESEARCH_REPORT §5.3).
- **6b weaker-model test:** run on gpt-oss-20b and the schema-locked
  advantage does not survive — §5.2's prediction that the gap would widen is
  falsified (§5.2b).
- **Multilingual:** exact-tag matching would miss ~38% of palm-oil products;
  family matching fixes it.

## What is deliberately not claimed

Clinical validity. Medical safety. That 6a shows more than internal
consistency. Arabic parser accuracy. Any user-preference result for flavour
similarity.

## Known limitations

Full list in `docs/KNOWN_ISSUES.md`. The ones that matter most:

1. **Ground truth is AI-drafted** and no human review is expected.
   `src/sensitivity_6b.py` bounds what that costs: the hallucination-rate
   figures are robust to it, the classification figures are not.
2. **~5% of each category is missing** — OFF files some products under
   untranslated slugs its own taxonomy lacks. The app says so rather than
   guessing.
3. **Only 5 categories.** Anything else has no candidates.
4. **Per-100 g thresholds ignore serving size.**
5. **The comparability guard is an unvalidated heuristic.**

## Configuration

- `.env.example` documents `GROQ_API_KEY`, needed only by the parser scripts
  and the optional fallback. `.env` is gitignored.
- `data/` is gitignored except `data/ground_truth/` and `data/evaluation/`,
  which hold non-reproducible annotation work and cited results.

## Git

All work is committed and pushed. The two `.pptx` decks remain untracked by
prior choice and were not modified.

## Next three things

1. **Get the ground-truth sheet reviewed by a person.** It is the single
   weakest link — every 6b number depends on labels written without
   independent checking.
2. **Decide the photo/OCR scope.** 72% of OFF products have no ingredient
   text at all; that, not parsing quality, is the real coverage ceiling.
3. **Attempt deployment** following `docs/DEPLOYMENT.md`, starting with the
   bundle-size question.
