# Weekly progress

Organised by project week. Week 1 and 2 are reconstructed from repository
history and commit dates; where a date is uncertain it is marked as such.
Week 3 is recorded from work performed directly.

---

## Week 1 — Data foundation

**Question:** is the data good enough to build on?

- Fetched 500 chocolate-spread products from Open Food Facts, verifying the
  category tag against the live API before pulling (a typo'd tag returns
  HTTP 200 with `count: 0`, so it fails silently).
- Audited the result: ~91% of rows usable, each nutrient missing ~6%,
  ingredient text multilingual and sometimes containing OCR junk or text from
  the wrong part of the label.
- Found concrete broken records, including one with a ×100 salt error that
  turned out to be **baking powder mistagged as a chocolate spread**.
- Discovered two OFF API quirks that shaped later work: intermittent 503s
  under light use, and a `page_count` field that does not mean "total pages".

**Outcome:** the data is usable but demonstrably dirty, which justified
building validation rather than trusting the source.

---

## Week 2 — Parser and deterministic recommender

**Question:** can an LLM read messy labels faithfully, and can recommendations
be computed without one?

### Parser (Phase 1)

- Defined a schema for a valid parse, including an explicit `is_parseable`
  refusal flag so the model can say "this is garbage" instead of inventing.
- Hand-labelled **26 ground-truth records**: 21 clean (English, French,
  German, Spanish) and 5 deliberately unusable.
- Built the parser on `gpt-oss-120b` via Groq — the key has no Llama 3 model,
  which `vision.md` had named. Documented as a substitution.
- Instructor's default mode failed outright (the model emitted a malformed
  tool call that Groq rejected before Instructor could retry); switched to
  `MD_JSON`.

**Corrected results (strict scoring):**

| Measure | Result |
|---|---|
| Clean vs garbage classification | 24/26 (92%) |
| Extra ingredients | 2/166 (1.2%) |
| Missed ingredients | 2/166 (1.2%) |
| Percentages wrong | 0/164 |
| Allergen flags wrong | 0/164 |
| Allergen lists wrong | 1/42 |

An earlier, more flattering set of figures (0.6% / 0.0%) was **withdrawn**
after I found the scorer was too lenient: one predicted item could be credited
to several ground-truth items, and any shared word counted as a match, so
"soy lecithin" matched "sunflower lecithin" — exactly the confusion that
matters for allergens.

- **6b baseline:** schema-locked parsing beat free-form by 1–4 items out of
  166. A lean, not a demonstrated result. The clearer advantage was
  structural: free-form turned a "contains:" allergen sentence into
  ingredient entries.

### Recommender (Phase 2)

- Deterministic filter → rank → explain, with no LLM anywhere in the path.
- Thresholds sourced to DASH, WHO and AHA daily targets, with the per-100g
  conversion documented as a modelling assumption.
- 16 automated tests.

---

## Week 3 (current) — Data-quality blocker and the application

**Question:** can the system be trusted enough to evaluate, and can it be
demonstrated?

### The blocker

A test run recommended **coconut oil as a healthier replacement for coconut
oil**, because the candidate records 0 g saturated fat alongside 900 kcal/100g.
Since ranking sorts ascending, placeholder zeros always win. Until fixed, the
Week 3 evaluation would have measured data errors, not the system.

### What was done

- **Plausibility filter.** Rules check for *self-contradiction* rather than
  rejecting zeros — essential, because 95.3% of vegetable oils genuinely
  record zero sugar. Result: **784 of 97,511 products flagged (0.8%)**,
  excluded from ranking on the affected nutrient only, with source values
  untouched.
- **A second bug surfaced.** With bad records gone, the top alternatives became
  raspberries and sardines, which OFF files under "Vegetable oils". Their data
  is *valid*, so this is miscategorisation, not corruption. Added a separate
  comparability guard, explicitly labelled as an unvalidated heuristic.
- **Arabic palm-oil bug genuinely fixed.** Previously flagged with a caveat;
  now detected using OFF's language-independent tags with family matching,
  after measuring that exact-tag matching misses ~38% of palm-oil products.
- **Working web application built.** Live barcode lookup, product display with
  data-quality warnings, ingredient avoidance with evidence reporting, goal
  selection, deterministic ranking with reasons and source links.
- **Scale infrastructure.** Measured that live category fetching is
  unworkable (5–47 min/category), downloaded the 1.28 GB bulk export, and
  built five categories totalling 97,511 products.

**Tests:** 32 passed (16 recommender + 16 new data-quality).

### Also completed this week

- **Evaluation 6a run** over 1,200 products. Pooled: original 49.8%, system
  99.9%, naive 49.9%. Reported with its partial circularity stated up front —
  the system ranks by the nutrient the guideline tests, so the honest findings
  are that a random alternative helps not at all (49.9% vs 49.8%) and that
  only 1.2% of butters meet the saturated-fat guideline.
- **Phase 3 implemented**: flavour tie-breaking among health-equivalent
  candidates, which matters because 16,332 of 17,092 eligible oils tie at
  0 g sugar.
- **Parser settled as a fallback**, used only when tags are absent.
- **Tests: 69 passing**, up from 32.

### Not done this week
- Ground truth remains AI-drafted; the review sheet is prepared but no human
  has reviewed it.
- Phase 3 not started. No camera scanning, no photo/OCR, not deployed.

### For the meeting

The honest headline: the blocker is fixed and there is now a demonstrable
application, but **no evaluation result exists yet**, and the parser figures
still rest on ground truth I wrote myself.
