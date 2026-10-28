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

OFF's `categories_en` is a bag of every category a product is *associated
with*, not a statement of what it is. "Regular Potato Chips" carries
`Vegetable oils` because it is fried in vegetable oil. Exact-match building
is already in place and is not the problem — the tag is genuinely there.

**What was wrong until 2026-10-27.** The guard was an energy-density band
(0.5×–2× of the scanned product). Scanning a 900 kcal oil, that accepted
450–1800 kcal — most of the snack aisle. Confirmed in the live app: scanning
coconut oil for cardiovascular returned **"Organic Premium Roasted Seaweed"**
(600 kcal, 20 g protein) as the #2 recommendation. Potato chips, veggie
straws, almond butter and pistachio spread were all in the pool. The band
also could not see the 32% of the oils category that records no energy at
all.

**What replaced it** (`src/category_identity.py`): a *composition* check —
mass fractions of fat and protein compared against the scanned product,
bound at 0.10 mean absolute difference. It rejects all five contaminants.

A second, taxonomy-based *identity* check was built alongside it and
**withdrawn after measurement** — it rejected ~3,300 legitimate products
(1,973 yogurts, including 382 `Bifidus yogurts`) while rejecting nothing
composition did not already reject. See RESEARCH_REPORT.md §3.5.1; the
numbers reproduce with `python src/calibrate_identity.py`.

**Still unvalidated.** The 0.10 bound is chosen, not derived. It excludes
2.4% of vegetable oils, 0.4% of yogurts, 5.2% of breakfast cereals, 7.8% of
chocolate spreads and 11.6% of butters measured against each category's
median composition, and the margin to the closest contaminant (veggie
straws, 0.117) is thin. Reproduce with `python src/calibrate_identity.py`.

**One failure mode to know about.** If the *scanned* product's own fat or
protein figure is corrupt, the composition check measures against a bad
reference and can reject most of a legitimate category. Nothing currently
detects that case.

### 4b. Nothing checks a candidate's *category*, only its composition — **open**

Since the identity check was withdrawn (above), a candidate is judged
entirely on fat and protein. Two foods with similar macros are treated as
interchangeable even when they are different kinds of product — margarine
and butter, say. That is often fine and sometimes desirable, but it is not
checked, and no replacement for the category signal currently exists.

The known contaminants are all caught, but they were found by hand in one
category. A product that is both miscategorised *and* macro-similar to the
scanned product would pass unnoticed, and nothing would surface it.

### 5. Corrupted nutrient records — **mitigated**

1,054 of 97,511 products (1.1%) carry at least one contradiction. They are
excluded from ranking on the affected nutrient only. Records whose energy is
missing cannot be cross-checked, so some bad zeros certainly remain
undetected.

Two further rules were added on 2026-10-27, both only checkable once
`fat_100g` was pulled into the category files:

- **Saturated fat cannot exceed total fat**, and a product with ≥20 g fat
  cannot credibly report exactly 0 g saturated fat. 194 records, which the
  energy rules structurally could not see — 27 butters record 82 g fat
  beside 0 g saturated fat, contradicting no energy total because the fat
  still accounts for the calories. Left unflagged they sorted to the top of
  a cardiovascular ranking *and* passed the off-goal check as "low saturated
  fat", so a corrupt record read as a clean bill of health.
- **Energy cannot exceed what the product's mass allows** (`fat × 5 + 400`
  kcal per 100 g). 257 records. Found by the 6a evaluation rather than by
  inspection — see RESEARCH_REPORT.md §3.3c.

---

## Evaluation

### 6. 6a is run, but partly circular — **accepted, must be disclosed**

Re-run 2026-10-27 (1,200 scanned products) after the same-kind guard and the
fat rule narrowed the candidate pool. Results in
`docs/RESEARCH_REPORT.md` §4 and `data/evaluation/evaluation_6a.json`.

**The limitation to state out loud:** the system ranks by exactly the nutrient
the guideline thresholds, so its 99.5% pooled rate is close to arithmetically
guaranteed and is *not* evidence of clinical validity. The informative results
are that a random alternative is worth nothing (naive 49.9% vs original
51.6% — a gap that has changed sign across all four runs and should be read
as no difference), and that some categories barely comply at all (0.5% of
butters meet the saturated-fat threshold).

**The pooled figures moved four times on 2026-10-27** (system 99.9 → 99.2 →
99.2 → 99.5) with no change to the ranking logic — only to which records
were trusted. Quote the structure, not the decimals. See
RESEARCH_REPORT.md §4.0.

**The re-runs moved the system arm** from 99.9% to 99.5%, dipping to 99.2%
in between. Part of the original figure was corrupt records winning: 27 of
the 48 butters that appeared to meet the saturated-fat guideline recorded
82 g fat beside 0 g saturated fat.

Per-100g thresholds also ignore serving size: 100 g of oil and 100 g of yogurt
are not comparable acts of eating.

### 7. Ground truth is AI-drafted, not human-verified — **open**

All 26 records were written by the assistant. Every parser number rests on
them. `data/ground_truth/review_sheet.csv` is ready for a human pass, which
has not happened and is not currently expected to.

**Partially mitigated 2026-10-27, not resolved.** `src/sensitivity_6b.py`
measures how far the result moves if the most arguable labels are wrong.
Result: the ingredient-level figures (1.2% extra, 1.2% missed, 0/164
percentages, 0/164 allergen flags) do not change at all. The classification
figures (92% is_parseable, 2/5 garbage refused) depend entirely on two
disputed records. So the hallucination-rate claim is robust to the
unverified labels; the classification claim is not. See
RESEARCH_REPORT.md §5.3.

Specific items a reviewer should settle, because all three parser variants
disagreed with the ground truth in the same places:

- `Emulsifier. Rapeseed Lecithin` — merged into one ingredient; the parsers
  split it in two.
- `soy and/or sunflower lecithin vanillin` — the label has no comma, so the
  parsers merged what the ground truth separates.
- The two "ambiguous garbage" records (Becel, "octopus").

### 8. The free-form baseline is weak, and the weaker-model test falsified it — **open**

Schema-locked beat free-form by 1–4 items out of 166, on one run of one model.
That is a lean, not a demonstrated result.

**The weaker-model test has now been run and it contradicts the prediction
this item used to make.** On `gpt-oss-20b` the schema-locked advantage
disappears: level with a strict free-form prompt on extra items (3.2% vs
3.1%) and clearly worse on missed ones (3.2% vs 1.3%). It still beats a
*naive* prompt, so constraint helps against an unguided request but not
against a well-written one. See RESEARCH_REPORT.md §5.2b.

A harder test set has still not been tried, and one record is lost to API
rate limits, so this runs over 20 clean records rather than 21.

### 9. No Arabic ground-truth coverage — **open**

Arabic is the language that produced the original palm-oil bug, and it has
zero representation in the 26 records. Coverage is English, French, German,
Spanish only.

---

## Application

### 10. Only 15 categories are built — **open**

Expanded from 5 on 2026-10-28: added cheeses, breads, sauces, chocolates,
biscuits and crackers, juices and nectars, sodas, crisps, ice creams, milks.
476,193 products, 71 MB. Scanning outside them yields no candidates, and the
UI explains that rather than returning unrelated products.

Adding more is one `build_category.py` run, but note two limits. Per-category
files duplicate products — a yogurt is also in "Fermented milk products" and
"Dairies" — so size grows faster than coverage; beyond ~50 categories the
storage should become one deduplicated file plus a category index. And
picking categories by product count is wrong: the largest are "Plant-based
foods" (364,668 usable) and "Snacks" (195,954), which are not substitution
sets. You do not replace a chocolate bar with a crisp.

### 11. No camera scanning — **open**

Manual barcode entry only. Camera scanning needs a JS barcode library and
HTTPS.

### 12a. Flavour similarity is an ingredient-overlap proxy — **open**

vision.md names FlavorDB. Phase 3 uses Jaccard overlap of OFF ingredient tags
instead. It has not been validated against human taste judgement, and no
user-preference data exists, so no claim is made that users prefer these
picks. The tested guarantee is narrower: flavour never overrides health.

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

### 16. Ranking is no longer driven by the goal's nutrient alone — **open, must be disclosed**

vision.md §5 states the ranking as "rank primarily by health improvement for
the selected goal, break ties by flavour similarity". Since 2026-10-27 there
is a third term, applied last: a candidate that is 'high' on a nutrient
*outside* the selected goal, or whose value for one cannot be trusted, is
moved below every candidate without that problem and labelled.

Why: scanning coconut oil for hypertension returned another coconut oil with
85.7 g saturated fat. That is correct under the old contract — hypertension
ranks on sodium and never looks at fat — but the screen said "better for
you" and mentioned nothing about the fat.

**This is a deliberate departure from vision.md and should be stated as
one.** The verdict itself is unchanged and still deterministic; what changed
is presentation order. Nothing is filtered out, so no alternative becomes
unreachable. The ordering within each group is still purely the goal's
driver (`test_demotion_preserves_health_order_within_each_group`).

The honest limitation: "high" here uses the *other* goal's threshold, which
carries all the per-100 g modelling caveats in item 15, applied to a user
who did not select that goal.

### 17. Per-100 g thresholds applied to drinks — **open, must be disclosed**

Sodas and juices, added 2026-10-28, are the first liquids in the dataset.
Every threshold here is per 100 **g**, and for a drink the figure is per
100 **ml**. A cola at ~10.6 g sugar/100 ml lands in the "medium" band under
cutoffs derived for solid food, and a 330 ml can is 3.3 servings of that.

Ranking is unaffected — lowest sugar still wins, and the comparison is
drink-to-drink. What is affected is the traffic-light label, which means
something different for a drink than for a spread. The per-serving figures
added on 2026-10-27 partly offset this where OFF records a serving size,
which for sodas it does for a minority of products.

This is the same modelling limitation as item 15, made sharper by liquids.

### 15. Thresholds are a modelling choice — **open, must be disclosed**

DASH/WHO/AHA publish **daily** targets, not per-100g product thresholds. The
conversion is this project's own. Never describe the output as clinically
validated.
