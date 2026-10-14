# Known issues

Status key: **open** (unresolved), **mitigated** (reduced, not eliminated),
**accepted** (understood, not worth fixing now).

---

## Data

### 1. ~5% of each category is missing from local files — **open**

OFF stores some products under untranslated category slugs that its own
taxonomy does not contain. The canonical French Nutella (`3017620425035`) is
filed as `en:pates-a-tartiner-au-chocolat` — a French slug wearing an `en:`
prefix. OFF's category taxonomy (14,739 entries) has no such entry, so it
cannot be mapped.

**Measured:** 3,763 products built from the dump vs 3,972 the search API
reports for chocolate spreads. 487 of our 500 API-fetched products were found
in the dump-built file.

**Impact.** Scanning such a product returns HTTP 422 with an explanation
rather than a wrong answer. The search API resolves these; the raw dump does
not.

### 2. Only 28% of OFF products have ingredient text — **accepted**

1,286,171 of 4,532,767. For the rest, ingredient avoidance cannot be
established from the database at all. Reported honestly as "cannot determine".

### 3. India has only 24,789 products in OFF — **accepted**

Small for the market. Relevant if the demo is framed around Indian products.

### 4. Miscategorised products — **mitigated**

OFF files sardines-in-olive-oil and even raspberries under "Vegetable oils".
Their nutrient data is valid, so no plausibility rule rejects them. The
comparability guard (energy density within 0.5×–2× of the scanned product)
filters them in practice, but it is an unvalidated heuristic that could
exclude a legitimate alternative.

### 5. Corrupted nutrient records — **mitigated**

784 of 97,511 products (0.8%) carry at least one contradiction. They are
excluded from ranking on the affected nutrient only. Records whose energy is
missing cannot be cross-checked, so some bad zeros certainly remain
undetected.

---

## Evaluation

### 6. The 6a guideline evaluation has not been run — **open**

It was blocked by corrupted nutrient data. That blocker is now fixed, so it
can proceed, but **no evaluation result exists yet**. Nothing about guideline
conformance should be claimed.

### 7. Ground truth is AI-drafted, not human-verified — **open**

All 26 records were written by the assistant. Every parser number rests on
them. `data/ground_truth/review_sheet.csv` is ready for a human pass.

Specific items a reviewer should settle, because all three parser variants
disagreed with the ground truth in the same places:

- `Emulsifier. Rapeseed Lecithin` — merged into one ingredient; the parsers
  split it in two.
- `soy and/or sunflower lecithin vanillin` — the label has no comma, so the
  parsers merged what the ground truth separates.
- The two "ambiguous garbage" records (Becel, "octopus").

### 8. The free-form baseline result is weak — **open**

Schema-locked beat free-form by 1–4 items out of 166, on one run of one model.
That is a lean, not a demonstrated result. A weaker model or harder test set
would be a fairer test; neither has been run.

### 9. No Arabic ground-truth coverage — **open**

Arabic is the language that produced the original palm-oil bug, and it has
zero representation in the 26 records. Coverage is English, French, German,
Spanish only.

---

## Application

### 10. Only 5 categories are built — **open**

Scanning anything outside chocolate spreads, vegetable oils, breakfast
cereals, butters or yogurts yields no candidates. The UI explains this rather
than returning unrelated products. Adding a category is one
`build_category.py` run.

### 11. No camera scanning — **open**

Manual barcode entry only. Camera scanning needs a JS barcode library and
HTTPS.

### 12. No photo/OCR path — **open**

The acknowledged route to products missing from OFF, and the strongest
justification for the LLM parser. Not built, not benchmarked.

### 13. `lru_cache` on category loading — **accepted**

Categories are cached in memory on first use (~5 MB each). Fine for a demo,
would need revisiting for serverless deployment.

### 14. Not deployed — **open**

Vercel's read-only filesystem and Python function limits are understood but
untested. Parquet files would need bundling with the deploy.

---

## Research framing

### 15. Thresholds are a modelling choice — **open, must be disclosed**

DASH/WHO/AHA publish **daily** targets, not per-100g product thresholds. The
conversion is this project's own. Never describe the output as clinically
validated.
