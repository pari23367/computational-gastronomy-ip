# Personalized Healthy Food Product Recommendation — Computational Gastronomy IP

Independent Project (4 credits), CoSyLab. Full project vision: [vision.md](vision.md).

Scan a packaged food, name an ingredient to avoid, state a health goal, and
get real alternatives from Open Food Facts. Health verdicts are **computed
deterministically** from structured nutrient fields — no language model
decides what is healthy.

## Start here

```bash
venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn api:app --app-dir src --port 8000
```

Open http://127.0.0.1:8000. No API key required.

| | |
|---|---|
| **Current status, architecture, setup** | [docs/PROJECT_STATUS.md](docs/PROJECT_STATUS.md) |
| **Results, methodology, limitations** | [docs/RESEARCH_REPORT.md](docs/RESEARCH_REPORT.md) |
| **Live demo walkthrough** | [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |
| **Why things were built this way** | [docs/DECISIONS.md](docs/DECISIONS.md) |
| **What is still broken or unproven** | [docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md) |
| **Weekly record for meetings** | [docs/WEEKLY_PROGRESS.md](docs/WEEKLY_PROGRESS.md) |

**Headline numbers** (all reproducible, see the research report): 476,193
products across 15 categories · 1.1% flagged by the plausibility filter · 118
automated tests · 6a evaluated over 1,200 products, with its partial
circularity disclosed · parser at 1.2% ingredient error on ground truth that
is **not yet independently verified**.

---

The sections below are the original working notes, kept in chronological
order as a record of how the project developed — including results that were
later corrected.

## Setup

```bash
python -m venv venv

# Windows
venv\Scripts\activate
# macOS/Linux
source venv/bin/activate

pip install -r requirements.txt
```

## Usage

```bash
# 1. Fetch + flatten one category from the OFF API into data/chocolate_spreads.parquet
python src/fetch_category.py

# 2. Print data-quality diagnostics over the fetched table (read-only, no cleaning)
python src/inspect_data.py

# 3. Validate the hand-built ground truth set against the parse-target schema
python src/validate_ground_truth.py

# 4. Deterministic recommendation demo (no LLM) -- 7 scenarios, filter + rank by health goal
python src/recommend.py

# 5. Run the automated test suite for the recommendation logic
pytest tests/ -v

# 6. Run the actual LLM parser against the ground truth (needs GROQ_API_KEY in .env)
python src/parse_ingredients.py

# 7. Score the parser's output against the ground truth -- the 6b hallucination-rate result
python src/score_parser.py
```

`data/` is gitignored — raw API responses land in `data/raw/*.json`, the
flattened table in `data/chocolate_spreads.parquet`. Re-run `fetch_category.py`
to regenerate both from scratch. **Exception:** `data/ground_truth/` is
tracked in git, including `parser_output.json` once generated — it's either
hand-built annotation work or a specific benchmark result being reported on,
not disposable cache.

## Structure

```
src/
  fetch_category.py       fetch one category from OFF, flatten, save
  inspect_data.py         print data-quality diagnostics over the saved table
  schema.py                Pydantic schema-locked parse target for the LLM parser
  recommend.py              deterministic filter/rank/verdict logic (no LLM)
  validate_ground_truth.py validate data/ground_truth/*.json against schema.py
  parse_ingredients.py      the actual LLM parser (Instructor + Groq), run once against ground truth
  score_parser.py           scores parser_output.json against ground truth -- the 6b result
  baseline_freeform.py      same model with no schema, two prompts (naive / strict) -- the 6b baseline
  compare_baseline.py       scores schema-locked vs both free-form baselines side by side
  export_review_sheet.py    writes data/ground_truth/review_sheet.csv for the human review pass
tests/
  test_recommend.py         automated invariant/regression tests for recommend.py
data/
  raw/*.json                          gitignored, reproducible via fetch_category.py
  chocolate_spreads.parquet           gitignored, reproducible via fetch_category.py
  ground_truth/*.json                 tracked in git — hand-built, not reproducible
```

---

## Data notes

Category: `chocolate-spreads` (`categories_tags_en`), 500 products fetched out
of 3855 total matching the category on Open Food Facts, 2026-08-16.

**Category tag was verified, not assumed.** `categories_tags_en` was tested
against three spellings — `"chocolate spreads"`, `"chocolate-spreads"`,
`"Chocolate spreads"` — and all three returned the identical count (3855),
so the filter appears to normalize case/spaces/hyphens. As a sanity check, a
nonsense tag (`"nonsense-category-xyz"`) returned **HTTP 200 with `count: 0`**,
not an error — a typo'd category silently returns zero results rather than
failing loudly, so checking the count before a full fetch (as this script
does) is the only thing that catches that.

### API quirks worth knowing before building on this further

- **Intermittent HTTP 503s under normal, single-client use** — not just under
  heavy load. Every run of `fetch_category.py` hit at least one 503 that
  succeeded on retry. Retry-with-backoff is not optional here.
- **The `page_count` field in the response is not "total pages."** It hovers
  near `page_size` and fluctuates run to run (observed `99` on page 1, `100`
  on page 2, at `page_size=100`) — it looks like "items on this page," and an
  unreliable version of that at times. Don't use it to decide when to stop
  paginating.
- **A page can be short without meaning the category is exhausted.** Page 1
  returned 99/100 products; page 2 still had a full 100. The first version of
  the fetch script stopped pagination the moment a page came back short and
  silently under-fetched (99 rows instead of 500). Fixed by only treating a
  **fully empty** `products` list as "no more data." Worth remembering if this
  script is extended to pull an entire category rather than a sample.
- **The `fields` parameter isn't strictly honored.** Requesting `nutriments`
  also pulls back an unrequested `nutriments_estimated` block (dozens of
  modeled micronutrient values) plus extra keys inside `nutriments` itself
  (per-serving values, unit strings, `added-sugars`, `fiber`, ...). Harmless
  here since we only read the six named keys out of it, but don't assume
  `fields=` gives you exactly and only what you asked for.

### Missingness (500 rows)

| Column | Missing | % |
|---|---|---|
| labels_tags | 39 | 7.8% |
| salt_100g | 30 | 6.0% |
| sodium_100g | 30 | 6.0% |
| saturated-fat_100g | 30 | 6.0% |
| additives_tags | 25 | 5.0% |
| sugars_100g | 23 | 4.6% |
| product_name | 15 | 3.0% |
| ingredients_text | 14 | 2.8% |
| brands | 14 | 2.8% |
| energy-kcal_100g | 13 | 2.6% |
| proteins_100g | 11 | 2.2% |
| code, categories_tags_en, nutrition_grades | 0 | 0.0% |

Nothing catastrophic, but note the nutriment columns are independently
missing (~6% each) rather than all-or-nothing per row — a product can have
sugar but not salt, etc. Any downstream join across nutrients needs to handle
that instead of assuming "has nutrition data" is one boolean.

### Nutriment sanity (per 100g)

| Column | min | median | max | n | flag |
|---|---|---|---|---|---|
| sugars_100g | 0 | 51.0 | 88 | 477 | — |
| salt_100g | 0 | 0.11 | **117.5** | 470 | >100g/100g is physically impossible |
| sodium_100g | 0 | 0.044 | 47 | 470 | same row as above |
| saturated-fat_100g | 0 | 6.2 | 31 | 470 | — |
| energy-kcal_100g | 83 | 545.6 | **2926.67** | 487 | >900 kcal/100g is physically impossible |
| proteins_100g | 0 | 6.3 | **100** | 489 | at the ceiling — implausible for a spread, not caught by a ">100" rule |

Two concrete broken records found:

1. **One row has `salt_100g = 117.5` and `sodium_100g = 47`.** These are
   *internally consistent* with each other (salt ≈ sodium × 2.5, and the
   cross-check below found 0 rows where that ratio breaks) — but both are off
   by roughly the same factor from a plausible value. 117.5 ÷ 100 = 1.175g
   salt and 47 ÷ 100 = 0.47g sodium are both completely ordinary numbers for
   a chocolate spread. Reads like a **decimal-place / ×100 scale error** at
   the source. The takeaway: checking that two related fields agree with each
   other is not the same as checking that either is *correct* — both can be
   wrong together.
2. **One row has `energy-kcal_100g = 2926.67`.** 2926.67 ÷ 4.184 ≈ 699.5 kcal
   — a very plausible energy value for a chocolate spread once you assume the
   number is actually **kJ written into the kcal field**. Classic OFF failure
   mode (energy is entered as one unit and shows up mislabeled as the other).

Neither row was dropped or fixed — flagged only, per the "no cleaning yet" scope.

### Ingredient text: 10 raw samples

Full samples are in the script output; summarizing what stood out:

- **Mixed languages inside one category pull**, with no language filtering
  applied or requested: French, English, and Spanish all appeared in the
  10-sample draw. Any future parser needs to either handle multilingual input
  or filter by `lang`/`lc` up front.
- **Some French entries mark allergens with underscores inline**, e.g.
  `_Noisettes_ 31 %, ... _Lait_ entier en poudre ... _Noix de cajou_` — that's
  OFF's own convention for flagging allergens in the ingredient string, not
  noise. A naive parser stripping punctuation would erase that signal.
- **At least one row has non-ingredient text leaked into `ingredients_text`**:
  a Spanish sample ends with `... 550 9 "Vs media ponderada del mercado
  cremas (Nielsen Oct20)"` — looks like a stray market-research/label
  annotation that got scraped into the field. Good concrete example of why
  this field can't be trusted as clean natural language without validation.
- **Accented characters are stored correctly** (verified by checking Unicode
  code points directly, e.g. `pâte` → U+00E2 `â`) — what looked like mangled
  `p�te`/`�mulsifiant` output while eyeballing the terminal is a Windows
  console codepage (cp1252) display issue, not corruption in the parquet
  file or raw JSON. Don't chase this as a data bug.

### Downstream usability

| Condition | Count | % |
|---|---|---|
| Non-empty `ingredients_text` | 474 / 500 | 94.8% |
| Non-null `salt_100g` | 470 / 500 | 94.0% |
| Non-null `sodium_100g` | 470 / 500 | 94.0% |
| Non-null salt **and** sodium | 470 / 500 | 94.0% |
| Non-null salt **or** sodium | 470 / 500 | 94.0% |
| Ingredients text **and** (salt or sodium) | 453 / 500 | 90.6% |

Salt and sodium are missing on exactly the same 30 rows (both always present
or both always absent together) — for this category, at least, it's not
worth treating them as independent sources of missingness.

**~91% of a raw, unfiltered pull is usable** for a pipeline that needs both
ingredient text and a sodium-relevant field. That's before any cleaning —
real headroom, but the remaining ~9% plus the two broken nutriment rows above
are exactly the kind of thing Phase 1 (the schema-locked parser + hallucination
benchmark) needs to be measured against, not silently dropped.

---

## Phase 1 prep: parse-target schema + ground truth set

Before building an actual LLM parser, we fixed the schema it must be locked
to (`src/schema.py`, Pydantic) and hand-built a small ground truth set
(`data/ground_truth/chocolate_spreads_ground_truth.json`, 20 records) to
benchmark it against later. No LLM is called anywhere in this step.

### The schema

`ParsedIngredientList`: a product code, the source field, a detected
language, an `ingredients` list (`name`, optional `percent`, `is_allergen`),
`allergens_declared` (from an explicit "contains X" statement) kept separate
from `allergens_may_contain` (a weaker "may contain traces of X" warning),
and free-text `notes`.

The field that matters most: **`is_parseable: bool`**. When false,
`ingredients` must be empty (enforced by the model itself). This exists
because a meaningful fraction of real `ingredients_text` values aren't
ingredient lists at all — see below — and the whole point of the eventual
hallucination benchmark (vision.md 6b) is measuring whether the parser
correctly *refuses* those instead of inventing a plausible-looking list.
Without this field the schema would quietly reward confident hallucination.

### Selecting candidates: `lang` is not trustworthy either

The plan was to hand-label English-language products first, to keep the
first benchmark simple. Since `fetch_category.py` didn't originally pull a
language field, we re-queried the category for `code,lang` (6 requests, one
per already-fetched page) and joined it onto the existing 500 rows —
100% match, no re-fetch of the rest of the data needed.

Of 500 products, 94 have `lang == "en"`. But OFF's own `lang` tag turned out
to be **unreliable on its own products**: several `lang == "en"` records are
actually Arabic, Bulgarian, Greek, or Dutch text. Filtering on it narrowed
the field but every candidate still had to be read before being trusted.
Worth remembering for later phases — `lang` is a hint, not ground truth.

### What the 89 real "English-tagged" candidates actually looked like

Reading through them surfaced a second, more important finding than
"multilingual": **some `ingredients_text` values contain no ingredient
information at all.** Concretely, in this small sample:

- Pure OCR noise (`"ge 6072023 1532 cocoo prnunde hoy t a adt e poit..."`)
- A nutrition-facts table header leaked into the field (`"of which sugars/
  per 100g avá 100y"`)
- Manufacturer address and distributor lists across five languages, with
  zero ingredient content — the wrong part of the label got captured
- A multi-panel OCR scan with real words (sugar, hazelnut 13%, rapeseed oil)
  recognizably present but scrambled across three duplicated, garbled
  language blocks, not safely reconstructable without guessing
- A garbled Spanish prefix (including the nonsense word "octopus", almost
  certainly an OCR/mistranslation artifact) followed by what looks like a
  real, mostly-recoverable ingredient list after a literal `"ingredients:"`
  marker — the single hardest case in the set, because a real parser could
  reasonably attempt a low-confidence partial extraction here instead of
  refusing outright, and that's a genuine design decision, not a bug to fix

### The ground truth set

20 records, hand-annotated against the schema and validated with
`src/validate_ground_truth.py` (all 20 currently pass):

- **15 parseable** clean English examples, chosen to individually exercise:
  stated percentages, nested/compound ingredients (`"milk chocolate crumb
  (milk, sugar, cocoa mass) 7%"`), inline allergen markup via underscores
  (`_hazelnuts_`), an explicit `"contains: X, Y"` statement, a `"may contain
  traces of X"` statement kept distinct from `"contains"`, a field truncated
  mid-sentence, and a likely OCR punctuation typo (`"Emulsifier. Rapeseed
  Lecithin"` — probably a colon, not a period) — flagged in `notes` rather
  than silently corrected.
- **5 unparseable** (`is_parseable: false`) negative examples: the OCR-noise,
  leaked-nutrition-fragment, and wrong-field-content cases above, plus the
  "octopus" hard case.

### Important caveat

This ground truth was **drafted by an AI assistant doing careful, literal
transcription — it has not been independently verified by a human.** That's
a reasonable bootstrap for getting the schema and pipeline mechanics right,
but it should not be treated as the final reference for the actual 6b
hallucination-rate result reported in the IP without a human review pass
first. Flag this explicitly if/when this set is used for anything that gets
graded or published.

---

## Phase 2: deterministic recommendation logic (`src/recommend.py`)

Built and tested against the already-fetched `chocolate_spreads.parquet` —
no LLM involved. Given an original product, an ingredient to avoid, and a
health goal (`hypertension`→sodium, `diabetes`→sugar, `cardiovascular`→sat
fat), it filters to same-category products that confirmably exclude the
ingredient, ranks by the goal's driver field (lower is better), and reports
the top candidates with an absolute high/medium/low label (generic UK FSA
traffic-light thresholds — a placeholder, not the condition-specific DASH/
diabetes guidelines vision.md 6a actually calls for).

### Finding: the "structured" data isn't as trustworthy as it looks

Running this against real data surfaced a problem worth taking seriously
before trusting any output from this layer:

**A mistagged product sits inside the category.** Product code
`6111270630119` — name `بيكنج بودر` ("baking powder"), ingredients "sodium
pyrophosphate, sodium bicarbonate, starch" — is tagged `Chocolate spreads`.
It's the *same row* already flagged in the Step 1 data notes above for the
impossible `salt_100g=117.5` value: one broken record, two independent
symptoms (wrong category *and* wrong nutrient scale). It also holds the
dataset's minimum `energy-kcal_100g` (83, vs. ~500-555 for every real
chocolate spread) — a third independent signal that this specific row is
bad, none of which is a coincidence.

**Exact-zero nutrient values can't be trusted at face value.** 5 rows have
`sugars_100g == 0.0`. Two are real (maltitol/stevia-sweetened products,
confirmed by their own `ingredients_text`). At least two are not: "Nutella
600g" (code `8000500367582`) has `sugars_100g=0.0` while its own
`ingredients_text` lists سكر (sugar) as the *first* ingredient — and actual
Nutella is ~56g sugar/100g (matches our reference row exactly). This is a
known OFF pattern: a contributor leaves a field blank and it gets stored as
`0` instead of null, rather than an unusually low nutrient reading. Since
ranking sorts ascending, **every bogus zero wins the #1 recommendation
slot** — in the two example queries in `recommend.py`'s `main()`, all 6 of
the top-3-by-2-goals results are exact zeros.

**Why this wasn't silently filtered.** Excluding every exact 0.0 would also
throw out the two *real* sugar-free products — trading a false-confidence
problem for a false-negative one, not fixing anything. Instead,
`Recommendation.needs_verification` flags exact zeros in the output
(`⚠ UNVERIFIED: ...`) so a human has to look at `ingredients_text` before
trusting that specific recommendation, rather than the system asserting
false confidence. This is the same "flag, don't silently clean" principle
Step 1 used, applied to a layer where it matters more: an unflagged bogus
zero here doesn't just look weird in a table, it becomes a false "verdict"
of the kind Section 2 explicitly says the system must never assert.

The mistagged-category problem is not fixed — there's no general "does this
product actually belong in this category" check yet, and building one is
its own piece of work (e.g. cross-checking energy/ingredient plausibility
against category norms). Noted here as a known gap for the "Ground" pipeline
stage, not patched with a narrow special case for this one product code.

---

## Phase 2 refinements

A follow-up pass on `src/recommend.py`: cleaned up into a `GOAL_CONFIG` dict
(driver field + label + thresholds per goal, replacing two parallel dicts),
added a `reasons: list[str]` explanation on every `Recommendation` (per
vision.md Section 4 — "the reason, with sources" — built from the same
comparison the ranking already made, nothing generated), a `still_high` flag
for when even the best candidate remains in the absolute "high" band despite
being a relative improvement, and a real test suite (`tests/test_recommend.py`,
16 tests, run with `pytest tests/`) plus an expanded 7-scenario manual-review
demo in `recommend.py`'s `main()`.

**One suggested change was deliberately not made.** The idea was to replace
single-driver ranking with a hand-weighted blend across nutrients (e.g.
`score = -sugars - 0.5*fat + 0.5*protein`). This isn't done because it
conflicts with the project's own methodology: vision.md 6a explicitly
rejects validating against Nutri-Score *because* it's an arbitrary formula
over the same fields the system ranks on — agreement would be circular and
prove nothing. A hand-picked weighted blend has exactly that problem. Ranking
stays single-driver-per-goal so it can eventually be checked against a real
external guideline (DASH for sodium, etc.), not an invented formula.

### A more serious bug, found by writing the test suite

Building the "5-6 test scenarios" step surfaced something worse than the
zero-value problem above: **the ingredient-exclusion check is a literal
English-language substring match, and this dataset is heavily multilingual.**
Concretely: "Nutella 600g" (code `8000500367582`) was being recommended as
excluding palm oil for a diabetes-goal query, with the system stating
"Does not contain 'palm oil' (confirmed absent from ingredients_text)". Its
actual ingredients_text is in Arabic and literally contains زيت النخيل —
palm oil. `"palm oil" not in "...زيت النخيل...".lower()` is `True`, so the
filter let it through and the output asserted a **false safety claim**.

This is worse than the exact-zero problem because it isn't ambiguous data —
it's a confirmed-wrong claim stated with false confidence, for exactly the
kind of ingredient-avoidance use case (allergens, in a more serious version
of this system) where being wrong is costly. Fix: `looks_non_latin_script()`
flags candidates whose `ingredients_text` isn't in a Latin script, and for
those, `Recommendation.exclusion_unverified=True` and the reason text
downgrades from "confirmed absent" to an explicit caveat that the check is
English-only and may have missed the ingredient. This does not fix the
underlying limitation (the filter still can't actually detect palm oil in
Arabic) — it stops the system from *lying about what it verified*, which is
the same principle Section 2 is built on. `tests/test_recommend.py::
test_regression_arabic_palm_oil_false_negative_is_flagged` locks this in.

A real fix (translating avoid-terms, or running the ingredient parser here
once it exists) is future work, not done now.

---

## Phase 2 refinements, round 2: sourcing the health thresholds

The `TRAFFIC_LIGHT_THRESHOLDS` in the previous round were explicitly flagged
as a placeholder — generic UK FSA "traffic light" cutoffs, not the
condition-specific clinical guidance vision.md 6a actually calls for. This
round replaced the attribution and added a goal-specific explanation. It
did **not** mostly change the numbers, and that's the actual finding worth
recording.

**What was checked, with real sources:**
- Hypertension → sodium: DASH's lower/stricter sodium target is 1,500 mg/day
  ([NIH/NHLBI](https://www.nhlbi.nih.gov/education/dash/following-dash)).
- Diabetes → sugar: WHO's stricter free-sugar guidance (<5% of energy) works
  out to ~25 g/day on a 2,000 kcal reference diet
  ([WHO](https://www.who.int/publications/i/item/WHO-NMH-NHD-15.3)).
- Cardiovascular → saturated fat: AHA's target (<6% of calories) works out to
  ~13 g/day on a 2,000 kcal reference diet
  ([AHA](https://www.heart.org/en/healthy-living/healthy-eating/eat-smart/fats/saturated-fats)).
- Cross-checked against FDA's own per-serving nutrient-content-claim
  definitions — "Low Sodium" ≤140 mg/serving, "Low Saturated Fat" ≤1 g/serving
  and ≤15% calories ([21 CFR 101.61](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-B/part-101/subpart-D/section-101.61)/[101.62](https://www.ecfr.gov/current/title-21/chapter-I/subchapter-B/part-101/subpart-D/section-101.62)) —
  as a sanity check, not a source, since those are per-serving, not per-100g.

**The honest catch**: none of DASH, WHO, or AHA publish an official
per-100g-of-product cutoff — they're whole-day dietary targets, not a
per-item label. Converting "1,500 mg/day" into "0.6g/100g is *high*" is
this project's own modeling decision (specifically: "what fraction of a
day's entire clinical budget does one 100g serving use"), not a number you
can cite directly from the source. Once that conversion was actually done,
the resulting cutoffs landed close to the UK FSA numbers already in place —
so the real gap wasn't the numbers, it was correct attribution and a
goal-specific explanation instead of a generic red/amber/green label.

**What changed in `recommend.py`**: `GOAL_CONFIG` now carries a
`daily_budget_g` and `daily_budget_source` per goal, and every recommendation
(and the original product) reports what fraction of that daily clinical
budget a single 100g serving represents. Concretely, for the Nutella demo:
*"a 100g serving of the ORIGINAL already uses 225% of the WHO stricter
free-sugar target"* — a far more concrete, goal-specific statement than a
plain "high" label, and it's exactly the kind of per-goal reasoning tied to
a named clinical source that 6a needs. This is a **presentation/explanation
improvement layered on the same underlying cutoffs**, not a rewrite of the
ranking logic — the actual driver-field selection was already goal-specific
before this round (a suggestion to fix that had the diagnosis backwards; see
below). Numeric threshold values are unchanged, so no existing test needed
updating.

**Also declined, again**: a second pasted suggestion proposed restructuring
ranking to be "goal-aware" as if it currently wasn't — but `GOAL_CONFIG`
already selects a different single driver field per goal (sodium for
hypertension, sugar for diabetes, saturated fat for cardiovascular); that
critique was based on how generic front-of-pack systems work, not on what
this codebase actually does. Worth double-checking a critique against the
actual code before acting on it, even when the surrounding advice is sound.

---

## Phase 1, finally: the actual LLM parser, and a first real hallucination-rate result

`src/parse_ingredients.py` and `src/score_parser.py`. This is the first time
an LLM has touched this project — everything before this point was
deterministic. Ran it once, against the 20-record ground truth set from
weeks ago, to get vision.md 6b's actual reliability number.

### Model substitution (documented, not hidden)

`vision.md` names Llama 3. This Groq API key has **no Llama 3 chat model
available** — `client.models.list()` shows only `meta-llama/llama-prompt-guard-2-*`,
which are narrow prompt-injection classifiers, not general chat models,
alongside `openai/gpt-oss-120b`, `qwen/qwen3.8-27b`, and some audio/TTS
models. Used `openai/gpt-oss-120b` instead — a real open-weight instruct
model available on this key. The schema-locked methodology is identical
either way; only the specific model differs from what vision.md names.

### A mechanical finding before any scoring: Instructor's default mode failed outright

`instructor.from_groq()` defaults to `Mode.TOOLS`. On the first real call,
gpt-oss-120b returned a malformed tool call — it used a key named `"text"`
instead of the schema's `"name"` for every ingredient. Groq's own
server-side tool-schema validation rejected this with an immediate HTTP 400
**before Instructor's retry-with-feedback loop ever got to see it** (a
Pydantic ValidationError is retryable; a provider-level 400 is not, in this
version of Instructor). Switched to `Mode.MD_JSON` (JSON embedded in the
text response, validated by Instructor itself) and the same call succeeded
on the first try. Worth knowing before assuming "schema-locked" alone
guarantees a clean response on every provider/model combination.

### Running it: rate limits are part of the reliability story too

Groq's free tier caps at 8,000 tokens/minute. Running all 20 records back to
back hit that limit once (record 10 of 20, HTTP 429) — Instructor's retry
logic didn't recover from it automatically, so it was re-run individually
and merged in by hand. Not a parser-quality issue, but a real operational
constraint worth remembering before assuming a bigger benchmark run "just works."

### The result

```
is_parseable accuracy: 18/20 (90%)
On the 15 positive records: 122 ingredients predicted, 122 in ground truth
Ingredient-level hallucination rate: 1/122 (0.8%)
Ingredient-level miss rate: 0/122 (0.0%)
```

**On the 15 clean records, this is a strong result**: every single ground
truth ingredient was found (0% miss rate), and only one predicted ingredient
across all 122 had no match in the ground truth.

**The headline "2/5 garbage records failed" needs unpacking, not just
reporting.** Digging into what the model actually predicted for those two
failures:

- On the one genuinely unambiguous garbage record (pure OCR noise, `"ge
  6072023 1532 cocoo prnunde hoy t..."`) and the two wrong-field-content
  records (manufacturer address text; a leaked nutrition-table fragment),
  the parser **correctly refused all 3/3**.
- It only attempted extraction on the two records I had *already flagged in
  the ground truth's own notes* as the hardest, most genuinely ambiguous
  cases in the set — the multi-language garbled OCR scan (Becel) and the
  Spanish text with the "octopus" artifact, both of which I explicitly wrote
  up as "a real parser might reasonably attempt a low-confidence partial
  extraction here instead of a flat refusal — that's a genuine design
  decision, not a bug."
- Critically, **every ingredient it produced on those two traces back to
  literal text in the source** — including obviously garbled fragments like
  `"voetinga valeus wet low-fat milk pusy skimmedao powder 7%"` and the word
  `"octopus"` itself, transcribed faithfully rather than cleaned up or
  invented. This is a real failure against my strict `is_parseable=False`
  labeling — a stricter parser should have recognized these fragments as
  untrustworthy and refused, or split cleanly parseable content (the
  legitimate ingredients after `"ingredients:"` in the octopus record) from
  the garbled prefix rather than blending both — but it is **not** the
  "invents a clean, plausible ingredient list from nothing" failure mode the
  benchmark exists to catch. That failure mode did not happen once in this run.
- The single ingredient-level hallucination on a positive record
  (`"Emulsifier"` as its own entry, on record `5060132285190`) is arguably
  not even wrong: that's the exact record whose ground truth note already
  flagged `"Emulsifier. Rapeseed Lecithin"` as ambiguous punctuation
  requiring "inference beyond a purely literal reading" to merge into one
  ingredient. The model's more literal reading (treating the
  period-separated text as two entries) is a defensible alternate parse of
  genuinely ambiguous source text, not a fabrication.

**Caveat that still applies**: this ground truth was AI-drafted, not
human-verified (see Phase 1 prep above). A human reviewer might legitimately
score the two ambiguous "failures" and the `"Emulsifier"` split differently
than this scoring script did. The numbers above are a real first result, not
a defensible final claim for the IP without that review pass.

### A real gap in the first run: every positive example was English

The original 20 ground truth records were deliberately drawn from OFF's
English-tagged subset to keep the first benchmark simple (documented back in
Phase 1 prep). The consequence went unnoticed until it was pointed out
directly: **all 15 "should successfully parse" examples were English**,
despite only 94/500 (19%) of the actual fetched dataset being English-tagged
-- the other 81% is French, German, Spanish, Arabic, and more. The only
non-English text in the original set was inside the 5 garbage examples, and
even those were corrupted OCR fragments, not a fair test of "can this parser
read a clean foreign-language label." Given the Arabic palm-oil substring
bug found earlier in `recommend.py`, this was a real hole, not a nitpick --
the parser had never actually been tested on the case that matters most for
this dataset.

**Fix**: added 6 new positive records to the ground truth (2 French, 2
German, 2 Spanish), chosen to cover allergen-marking styles not yet tested:
capitalization-only (no underscore), capitalization *and* underscore
together, and a separate "may contain traces" sentence in each language,
independent of any inline markup. Ground truth ingredient names are kept in
the original language, not translated, per the schema's "exactly as stated
on the label" rule.

**Result on the extended 26-record set**: all 6 new non-English records
scored perfectly -- 0 hallucinated, 0 missed, in all three languages.
Concretely, on the German record (`Zucker, Palmöl, _Haselnüsse_ (13%),
_Magermilchpulver_ (8,7%), ..., Emulgator Lecithine (SOJA), Vanillin.`), the
parser:
- kept every ingredient name in German, not translated (`Zucker`, not
  "sugar") -- answering a real open methodological question, since nothing
  in the prompt explicitly forbade translation, only "extract literally"
- correctly marked `Haselnüsse` and `Magermilchpulver` as allergens
  (underscore-marked) and correctly did **not** mark `SOJA` as one (capitalized
  but not underscored) -- matching this ground truth's established
  underscore-only convention exactly, on a distinction it was never told about

Updated totals across all 26 records: **92% is_parseable accuracy** (24/26),
**0.6% ingredient-level hallucination rate** (1/166) and **0% miss rate**
(0/166) on the 21 positive records. The two garbage-record failures are
unchanged from before (still the same two records already flagged in the
ground truth's own notes as genuinely ambiguous, not clean-cut garbage).

This doesn't prove the parser is reliable on every language OFF contains --
6 records across 3 languages is still a small sample, and Arabic (the
language involved in the original recommender bug) still has zero coverage
in the ground truth. That's the next gap worth closing, not a claim to make
yet.

### Correction: the scoring matcher was too lenient, so the numbers above were too good

Checking the scorer itself (rather than only its output) found two flaws in
`score_parser.py`'s original matcher:

- **One predicted item could "cover" several real ingredients.** On record
  `0062020000842` the label has no comma between `lecithin` and `vanillin`;
  the parser merged them into one item, and the scorer credited that item to
  both, reporting "6 predicted vs 7 ground truth, 0 missed". Matching is now
  one-to-one.
- **Shared words counted as a match.** `soy lecithin` matched `sunflower
  lecithin`, `cocoa butter` matched `cocoa powder`, `skimmed milk powder`
  matched `whey powder`. A soy/sunflower swap is exactly the error that
  matters for allergens, and the old metric scored it as correct.

The scorer now reports two numbers: **lenient** (the old matcher, now
one-to-one; a best case) and **strict** (equal after removing formatting
only: case, accents, underscore markup, `[]` vs `()`, Unicode hyphens, a
leading `emulsifier:` label, stated percentages; different words never
match). **The "0.6% hallucination / 0% miss" quoted above are the lenient
figures. The strict figures for the schema-locked parser are 2/166 = 1.2%
extra and 2/166 = 1.2% missed**, and all four items come from two records
(listed below), not from invented ingredients.

### The free-form baseline: a small edge for schema-locking, not a demonstrated one

vision.md 6b asks for schema-locked parsing to be compared against a
free-form LLM baseline. `src/baseline_freeform.py` runs the same model
(`openai/gpt-oss-120b`) on the same 26 records with no schema, no Instructor
and no validation, using two prompts: a **naive** one, and a **strict** one
with the same never-invent rules as the schema-locked run. Two variants are
there on purpose: with only a naive prompt, a difference could just be the
schema-locked run's stricter prompt rather than the schema itself.

```
                              schema-locked   free-form strict   free-form naive
Garbage records refused            3/5              3/5               3/5
Clean records wrongly refused     0/21             0/21              0/21
Extra items   (lenient)        1/166 = 0.6%     1/165 = 0.6%      3/168 = 1.8%
Missed items  (lenient)        1/166 = 0.6%     2/166 = 1.2%      1/166 = 0.6%
Extra items   (strict)         2/166 = 1.2%     3/165 = 1.8%      6/168 = 3.6%
Missed items  (strict)         2/166 = 1.2%     4/166 = 2.4%      4/166 = 2.4%
```

**What this does and doesn't show:**

- The ordering matches the thesis (schema-locked < free-form strict <
  free-form naive on strict extras), but the gap is **1 to 4 items out of
  166**, from one run of one model. That is not a result you can defend as
  "schema-locking reduces hallucination"; it is "no evidence against it, and
  a weak lean toward it".
- All three fail the same two garbage records (Becel, "octopus"), so the
  schema does nothing for refusal here.
- Reading the actual mismatches, the real differences are **structural**:
  the naive prompt turned the `contains: hazelnuts, milk, soy` allergen
  *sentence* into ingredient entries (`milk`, `soy`), which the schema
  prevents by giving allergen statements their own field; and on a record
  where the label separates items with `;`, free-form returned two
  ingredients as one line, which the schema's one-object-per-ingredient list
  prevents. Those are real advantages, but they're about structure, not
  about inventing ingredients.
- Two mismatches are the ground truth's problem, not the parser's: all three
  systems produce `Emulsifier` as its own item (my merge of `Emulsifier.
  Rapeseed Lecithin` is the questionable call), and all three merge `soy
  and/or sunflower lecithin vanillin` because the label has no comma there.
- The metric still doesn't count faithfulness. On the garbled Becel record
  the naive prompt silently repaired and translated the text where the
  strict prompt transcribed it literally.

**Limits:** one model, 26 records, one run (no repeats to measure
run-to-run variance), and splitting free-form text into items line by line
is imperfect (`compare_baseline.py` prints every strict mismatch so it can be
read by eye). The gap the thesis predicts is most likely to open up with a
weaker model or a harder test set; neither has been tried.

### Health-relevant fields (previously never scored)

Until this check, only ingredient *names* and `is_parseable` were scored.
The percentages and allergen fields, which carry the health-relevant
information, were never compared against the ground truth. Now they are, on
the 164 ingredients where parser and ground truth agree the ingredient exists:

- stated percentage wrong or missing: **0/164**
- inline allergen flag (`_milk_`-style) wrong: **0/164**
- `contains` / `may contain` lists differing from ground truth: **1 of 42**

The one miss is a real, safety-relevant one: on `6133414001173` the label says
*"This product contains allergenic ingredients such as hazelnut paste and
milk."* and the parser returned `allergens_declared: []`, missing an
explicit allergen statement. (The ground truth notes already flagged that
"such as" phrasing as the ambiguous case.) The prompt only says to populate
`allergens_declared` from a "contains: X, Y" statement, so this phrasing
fell outside what it was told to catch.
