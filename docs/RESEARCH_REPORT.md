# Research report

**Personalized healthy food product recommendation using computational gastronomy**
Independent Project · Run date: 2026-10-15

All figures here were produced by the commands shown and can be reproduced.
Where a result is weak, preliminary, or partly circular, it is labelled as
such rather than presented as a finding.

---

## 1. What the project claims

From `vision.md` §2: a health verdict should be **computed** from validated
structured fields, not asserted by a model. Hallucination is then structurally
impossible in the reasoning layer, because nothing in it is generative. The
language model is confined to one measurable sub-task — turning messy label
text into structured form.

Two evaluations test this:

- **6a** — do recommended products meet condition-specific dietary guidelines
  more often than the original product and a naive baseline?
- **6b** — is the parser faithful, and does schema-locking reduce
  hallucination relative to free-form prompting?

---

## 2. Dataset

| | |
|---|---|
| Source | Open Food Facts bulk CSV export (1.28 GB, ~4.53 M products) |
| Categories built | 5 — chocolate spreads, vegetable oils, breakfast cereals, butters, yogurts |
| Products | 97,511 (12.6 MB as Parquet) |
| Scanned-product lookup | Live OFF API, measured 0.6–1.0 s |

**Why a bulk dump rather than live fetching.** Measured: OFF caps search
pages at 99 products regardless of requested size, at ~7.5 s/page. One
category therefore takes 5–47 minutes to fetch live — unusable at scan time.

**Known coverage gap.** OFF stores some products under untranslated category
slugs its own 14,739-entry taxonomy does not contain (the canonical French
Nutella is filed as `en:pates-a-tartiner-au-chocolat`). Measured at ~5%:
3,763 products built from the dump vs 3,972 the search API reports for
chocolate spreads.

---

## 3. Data quality

### 3.1 The failure that forced this work

The recommender offered **coconut oil as a healthier replacement for coconut
oil**. The candidate (`8436542190787`) records 0 g saturated fat alongside
900 kcal/100 g. Ranking sorts ascending, so a placeholder zero always wins.

### 3.2 Why "reject zeros" would have been wrong

**95.3% of vegetable oils genuinely record zero sugar.** Treating zeros as
invalid would discard most of the category. A zero is only untrustworthy when
the record contradicts *itself*, so every rule is a cross-field check:

| Rule | Contradiction detected |
|---|---|
| `energy_without_macros` | Real energy, every macronutrient zero |
| `macros_exceed_stated_energy` | Macros imply more kcal than claimed |
| `all_reported_values_zero` | Nothing ever entered |
| `salt_sodium_disagree` | salt ≠ sodium × 2.5 |

### 3.3 Result

```
python src/audit_categories.py
```

**784 of 97,511 products flagged (0.8%).** Candidate pools shrink only
slightly (vegetable oils / cardiovascular: 17,649 → 17,487 rankable). Source
values are never modified; verdicts are derived separately. Four states are
kept distinct: `ok`, `missing`, `suspicious_zero`, `implausible`.

### 3.4 A second, different bug

With corrupt records removed, the top alternatives to coconut oil became
**raspberries and sardines** — which OFF files under "Vegetable oils". Their
data is *valid* (raspberries really do have 0 g saturated fat, and their 31
kcal matches their macros), so no plausibility rule can reject them. This is
miscategorisation, not corruption, and it needed a separate fix: a
comparability guard on energy density, **documented as an unvalidated
heuristic**.

This distinction matters for the thesis: two failures that look identical
from the outside (a nonsensical recommendation) had completely different
causes and required completely different remedies.

---

## 4. Evaluation 6a — guideline conformance

```
python src/evaluate_6a.py --sample 80 --seed 7
```

80 scanned products per category × goal, 1,200 total. "Satisfies" means the
driver nutrient falls in the goal's `low` band.

| Category / goal | n | original | **system** | naive | no alt. |
|---|---|---|---|---|---|
| Breakfast cereals / hypertension | 80 | 45.0% | **100.0%** | 52.5% | 0 |
| Breakfast cereals / diabetes | 80 | 18.8% | **100.0%** | 18.8% | 0 |
| Breakfast cereals / cardiovascular | 80 | 58.8% | **100.0%** | 51.2% | 0 |
| Butters / hypertension | 80 | 63.8% | **100.0%** | 55.0% | 0 |
| Butters / diabetes | 80 | 98.8% | **100.0%** | 100.0% | 0 |
| Butters / cardiovascular | 80 | 0.0% | **98.8%** | 0.0% | 0 |
| Chocolate spreads / hypertension | 80 | 91.2% | **100.0%** | 98.8% | 0 |
| Chocolate spreads / diabetes | 80 | 5.0% | **100.0%** | 6.2% | 0 |
| Chocolate spreads / cardiovascular | 80 | 3.8% | **100.0%** | 1.2% | 0 |
| Vegetable oils / hypertension | 80 | 100.0% | **100.0%** | 100.0% | 0 |
| Vegetable oils / diabetes | 80 | 100.0% | **100.0%** | 97.5% | 0 |
| Vegetable oils / cardiovascular | 80 | 0.0% | **100.0%** | 1.2% | 0 |
| Yogurts / hypertension | 80 | 97.5% | **100.0%** | 100.0% | 0 |
| Yogurts / diabetes | 80 | 18.8% | **100.0%** | 25.0% | 0 |
| Yogurts / cardiovascular | 80 | 45.0% | **100.0%** | 41.2% | 0 |
| **POOLED** | **1200** | **49.8%** | **99.9%** | **49.9%** | **0** |

### 4.1 What this does and does not show

**It is partly circular, and that must be said first.** The system ranks by
exactly the nutrient the guideline thresholds. With thousands of candidates,
the minimum is almost certainly below the threshold, so a near-100% system
column is close to arithmetically guaranteed. **This is not evidence of
clinical validity.**

**The genuinely informative results:**

1. **A random alternative is no better than keeping your product**
   (naive 49.9% vs original 49.8%). Choosing deliberately is what helps, not
   switching products per se. This is the honest baseline comparison, and it
   isolates what the ranking contributes.

2. **Some categories almost entirely fail a guideline.** Only 1.2% of butters
   (48 of 4,136) meet the saturated-fat threshold; chocolate spreads meet the
   sugar threshold 5.0% of the time. These are descriptive findings about the
   food supply, independent of our ranking.

3. **The system still finds the rare compliant options.** For butters /
   cardiovascular the median original is 54.0 g saturated fat and the median
   recommendation is 0.0 g, drawn from the 1.2% that comply.

4. **It is not 100% everywhere.** Butters / cardiovascular reaches 98.8%, not
   100% — the asymmetry is evidence the measurement is real rather than
   hard-coded.

5. **An alternative was always found** (`no alt.` = 0 across all 1,200).

### 4.2 Limitations

- Thresholds are **converted** from DASH/WHO/AHA *daily* targets to per-100 g
  figures. No such official product threshold exists. This is our modelling
  assumption, not a clinical classification.
- Per-100 g ignores serving size. 100 g of oil and 100 g of yogurt are not
  comparable acts of eating.
- Only 5 categories, one snapshot, one random seed.
- Nothing here establishes medical safety.

---

## 5. Evaluation 6b — parser reliability

26 hand-labelled records: 21 clean (English, French, German, Spanish) and 5
deliberately unusable. Parser: `openai/gpt-oss-120b` via Groq.

| Measure | Result |
|---|---|
| Clean vs garbage classification | 24/26 (92%) |
| Extra ingredients (strict) | 2/166 (1.2%) |
| Missed ingredients (strict) | 2/166 (1.2%) |
| Stated percentages wrong | 0/164 |
| Per-ingredient allergen flags wrong | 0/164 |
| Allergen lists wrong | 1/42 |

### 5.1 A correction worth recording

Earlier figures of 0.6% / 0.0% were **withdrawn**. Auditing the scorer found
two flaws: one predicted item could be credited to several ground-truth items,
and any shared word counted as a match — so "soy lecithin" matched "sunflower
lecithin", precisely the confusion that matters for allergens. Scoring is now
one-to-one with both lenient and strict reporting.

This is itself a result: **checking the measuring instrument changed the
headline number more than any new experiment did.**

### 5.2 Schema-locked vs free-form

| | schema-locked | free-form (strict) | free-form (naive) |
|---|---|---|---|
| Extra items (strict) | 2/166 (1.2%) | 3/165 (1.8%) | 6/168 (3.6%) |
| Missed items (strict) | 2/166 (1.2%) | 4/166 (2.4%) | 4/166 (2.4%) |
| Garbage refused | 3/5 | 3/5 | 3/5 |

The ordering favours the thesis, but the gap is **1–4 items out of 166, from
one run of one model**. That is a lean, not a demonstrated result. The clearer
advantage is structural: free-form turned a `contains:` allergen *sentence*
into ingredient entries, which the schema prevents by giving allergen
statements their own field.

### 5.3 Limitations

- **Ground truth is AI-drafted and not independently reviewed.** Every number
  above rests on it. A review sheet exists at
  `data/ground_truth/review_sheet.csv`; no human has completed it.
- All three systems disagree with the ground truth in the *same* places,
  which points at the ground truth rather than the parsers.
- **No Arabic coverage**, despite Arabic producing the original palm-oil bug.
- No weaker-model comparison; the gap would likely widen with one.

---

## 6. Multilingual ingredient matching

The original bug: the system reported "does not contain palm oil" for a
product whose Arabic ingredient list said زيت النخيل. English substring
matching cannot see it.

Measured across the 4.53 M-product dump, of products whose text mentions palm:

- **61.7%** carry exactly `en:palm-oil`
- **98.9%** carry *some* palm tag

So exact-tag matching would silently clear ~38%. The misses are real variants:
`en:palm-oil-and-fat` (99,919), `en:palm-kernel-oil` (22,361), `en:palm-fat`
(15,850). Family matching also needs an allow-list — `en:retinyl-palmitate`
appears 19,418 times and is vitamin A.

The fix is tested by
`tests/test_recommend.py::test_regression_arabic_palm_oil_false_negative_is_flagged`.

---

## 7. Phase 3 — flavour as a tie-breaker

`vision.md` §3 is explicit that flavour must be a **tie-breaker only**;
if it were the primary term this would become the BTP's problem restated.

**Why it is needed, measured:** among vegetable oils ranked for diabetes,
**16,332 of 17,092 eligible candidates tie at 0 g sugar**. Without a
tie-break, which one the user sees is arbitrary.

**Implementation.** Jaccard overlap of OFF's normalized ingredient tags,
applied only within health-equivalent groups (driver values within 0.05
g/100 g). Uninformative tags (emulsifiers, water, salt) are excluded so
unrelated products do not look similar.

**Demonstrated effect.** For a hazelnut chocolate spread, the top
recommendation changes from a sesame-based vegan spread (21% ingredient
overlap) to **"Hazelnut Spread with Cocoa" (77%)**, with both health-equivalent.

**Limitations.** `vision.md` names FlavorDB; this uses ingredient overlap as a
proxy, which is **not** flavour-compound similarity and has **not** been
validated against human taste judgement. No user-preference data exists, so
no claim is made that users prefer these picks. The guarantee that is tested
is narrower and verifiable: flavour never overrides health
(`test_tiebreak_never_reorders_across_health_groups`).

---

## 8. Engineering verification

```
pytest tests/ -q        ->  69 passed
```

Coverage includes the coconut-oil regression, genuine zeros that must
survive, the Arabic palm-oil case, missing-evidence handling, deterministic
ordering, API failures (timeout, connection error, malformed response, 404,
400), parser-unavailable fallback, and the guarantee that the parser is not
called when tags already answer the question.

The vectorised plausibility mask is tested for exact equivalence with the
row-wise implementation (50–105× faster, 0 mismatches on 4,000 real rows).

---

## 9. Honest summary

**What is established.**
Deterministic recommendation works and is reproducible. Data-quality
safeguards catch real corruption without discarding valid data (0.8% flagged).
Multilingual ingredient matching is fixed and tested. Flavour tie-breaking
works and provably never overrides health.

**What is suggested but not established.**
Schema-locking reduces hallucination (1–4 items, one run). The parser is
accurate (ground truth unverified). The comparability heuristic is correct
(unvalidated bounds).

**What is explicitly not claimed.**
Clinical validity. Medical safety. That 6a demonstrates anything beyond
internal consistency, given the system optimises the measured nutrient.
Arabic parser accuracy. Any user-preference result.

**The most transferable finding** is methodological: two of the project's most
consequential corrections — the over-lenient scorer and the placeholder-zero
ranking bug — came from auditing instruments rather than gathering results. A
plausible number can be wrong in ways the number itself never reveals.
