# Design decisions

Each entry records what was chosen, why, and what evidence supported it.
Measurements quoted here were run against the real data.

---

## 1. Bulk dump instead of live category pagination

**Decision.** Candidate alternatives come from category files built ahead of
time from Open Food Facts' bulk CSV export, not from live API calls.

**Why.** Measured, not assumed:

- OFF caps search pages at **99 products** regardless of the `page_size`
  requested (asked for 1000, got 99).
- A paginated fetch ran at **7.5 s/page**, with 8 retries needed across 10
  pages (OFF returns intermittent 503s).

That makes a full category 5–47 minutes:

| Category | Products | Time to fetch live |
|---|---|---|
| Chocolate spreads | 3,972 | ~5 min |
| Vegetable oils | 27,559 | ~35 min |
| Yogurts | 37,338 | ~47 min |

Nobody scans a product and waits 35 minutes. The bulk CSV is 1.28 GB and one
download replaces roughly 48,000 API calls.

**Why CSV and not JSONL.** The JSONL export is 13.13 GB. The CSV is 1.28 GB
and was checked to contain **all 17 fields** this project needs, including
`ingredients_tags`. The extra 12 GB is nested data we don't use.

**Cost.** The dump is a snapshot, so it goes stale. Acceptable for a project;
worth stating in the report.

---

## 2. Live lookup for the scanned product only

**Decision.** The scanned barcode is fetched live; everything else is local.

**Why.** A single-product lookup measured **0.6–1.0 s** across three products,
which is fine interactively. It also means the app can identify *any* of OFF's
4.8 M products, not only the ones in our local files.

---

## 3. Ingredient tags with family matching, not exact string matching

**Decision.** Ingredient avoidance uses OFF's `ingredients_tags`, matched by
ingredient *family*, falling back to raw text only when tags are absent.

**Why.** Two measured failures of the obvious approaches:

- **English substring matching is wrong.** "Nutella 600g"
  (`8000500367582`) has Arabic ingredient text containing زيت النخيل — palm
  oil. The string "palm oil" does not appear, so the system reported "does not
  contain palm oil", a **false safety claim**.
- **Exact tag matching is also wrong.** Across the 4.5 M-product dump, of
  products whose text mentions palm, only **61.7%** carry exactly
  `en:palm-oil`, while **98.9%** carry *some* palm tag. Checking one exact
  string would wrongly clear ~38%. The misses are real variants:
  `en:palm-oil-and-fat` (99,919), `en:palm-kernel-oil` (22,361),
  `en:palm-fat` (15,850).

Family matching also needs an allow-list: `en:retinyl-palmitate` appears
19,418 times and is vitamin A, not palm oil.

**Honesty requirement.** When a product has neither tags nor text, the answer
is "cannot determine" — never "absent".

---

## 4. Recommendation decisions stay deterministic

**Decision.** No LLM participates in filtering, ranking, or verdicts.

**Why.** This is the project's central claim (vision.md §2): a verdict computed
from validated fields cannot hallucinate, because nothing in it is generative.
Keeping the LLM out of this path is what makes the claim true rather than
aspirational.

Ranking is also **single-driver per goal**, not a weighted blend. vision.md §6a
rejects Nutri-Score precisely because an arbitrary formula over the same fields
can only be validated against itself. A hand-weighted blend would have the same
flaw.

---

## 5. Corrupted nutrient records are flagged by cross-field contradiction

**Decision.** `src/data_quality.py` judges each nutrient field, and the
recommender refuses to *rank* on a field it cannot trust. Source values are
never modified.

**Why this rule and not "reject zeros".** A real failure started this: coconut
oil was recommended as a healthier replacement for coconut oil, because
`8436542190787` records 0 g saturated fat alongside 900 kcal/100g.

But rejecting zeros would be catastrophic — **95.3% of vegetable oils
genuinely record zero sugar**. A zero is only untrustworthy when the record
contradicts *itself*. Hence every rule is a cross-field check:

| Rule | Contradiction |
|---|---|
| `energy_without_macros` | Real energy, but every macronutrient is 0 |
| `macros_exceed_stated_energy` | Macros imply more kcal than claimed |
| `all_reported_values_zero` | Nothing was ever entered |
| `salt_sodium_disagree` | salt ≠ sodium × 2.5 |

**Result:** 784 of 97,511 products flagged (**0.8%**) — surgical, not
destructive. Four verdict levels are kept distinct: `ok`, `missing`,
`suspicious_zero`, `implausible`. A suspicious zero never becomes a trusted
measurement.

*Updated 2026-10-27:* two further rules were added once `fat_100g` was
pulled into the category files. Every rule above reasons from energy, which
is why none could see the 27 butters recording 82 g fat beside 0 g saturated
fat — the fat accounts for the calories, so nothing contradicts.

- *saturated fat vs total fat*: the part cannot exceed the whole, and ≥20 g
  fat with exactly 0 g saturated fat is not credible.
- *energy vs mass*: a product cannot supply more than `fat × 5 + 400` kcal
  per 100 g. This is the flat 900 kcal cap generalised — that cap is this
  bound at fat = 100.

Total **1,054 of 97,511 (1.1%)**.

---

## 6. Comparability guard (heuristic, explicitly unvalidated)

**Decision.** A candidate whose energy density is outside 0.5×–2× of the
scanned product is not offered.

**Why.** After the plausibility filter, the top alternatives to coconut oil
were **raspberries and sardines** — OFF files them under "Vegetable oils"
because they contain or relate to oil. Their data is *valid*: raspberries
really do have 0 g saturated fat and their 31 kcal matches their macros. No
plausibility rule can reject them, because nothing is wrong with them.

**This is a heuristic, not physics.** The bounds were chosen to exclude
obviously different foods, not derived from a source. It is kept in a separate
constant (`ENERGY_COMPARABILITY`) and documented as unvalidated. Products with
no energy value are kept, since absence of evidence isn't evidence of mismatch.

---

## 7. The LLM parser is research, not infrastructure

**Decision.** The parser stays benchmarked but **off** the recommendation
path. The app works with no `GROQ_API_KEY` at all.

**Why.** Measured: where a product has ingredient text, OFF has already tagged
it — **0 of 275** sampled oils and **1 of 239** Indian products had text but no
tags. Re-parsing that with an LLM duplicates work the database already did, at
~3 s and one API call per product.

**The honest limitation.** Only **28%** of OFF products (1.29 M of 4.53 M) have
ingredient text at all. For the other 72% there is nothing to parse, so an LLM
on the text path cannot help. Reaching those products requires reading the
physical label (photo + OCR), which is **not built**. That is the real scaling
path, and it is the strongest argument for keeping LLM work alive.

---

## 8. FastAPI plus a no-build frontend

**Decision.** FastAPI backend serving plain HTML/CSS/JS, rather than React +
Vite.

**Why.** The repository was pure Python with no frontend and no Node
toolchain. A no-build frontend has no `npm install`, no bundler config, no
second dev server, and no CORS dance in development — it runs with one
command. The user journey is four steps, which does not require a component
framework.

**Cost.** If the UI grows substantially, this becomes harder to maintain than
a component framework, and migrating later means a rewrite of the view layer.
Accepted for now; revisit if the interface outgrows one page.

---

## 9. Nutrient thresholds: daily targets, converted

**Decision.** Goals use DASH (1,500 mg sodium/day), WHO (25 g free sugar/day)
and AHA (13 g saturated fat/day).

**The modelling assumption, stated plainly.** None of these bodies publishes a
per-100g-of-product threshold — they are **whole-day dietary targets**.
Converting "1,500 mg/day" into "0.6 g/100g is high" is this project's own
decision, not something citable from the source. The app therefore reports
what fraction of a daily budget a 100 g serving uses, rather than claiming an
official product classification.

Nothing here is clinically validated.
