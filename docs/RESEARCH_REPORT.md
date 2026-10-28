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
| Categories built | 15 — chocolate spreads, vegetable oils, breakfast cereals, butters, yogurts, cheeses, breads, sauces, chocolates, biscuits and crackers, juices and nectars, sodas, crisps, ice creams, milks |
| Products | 476,193 (71 MB as Parquet) |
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

**784 of 97,511 products flagged (0.8%)** by these four rules; a fifth
and a sixth take it to 1,054 (1.1%), see §3.3b and §3.3c. Candidate pools
shrink only
slightly (vegetable oils / cardiovascular: 17,649 → 17,487 rankable). Source
values are never modified; verdicts are derived separately. Four states are
kept distinct: `ok`, `missing`, `suspicious_zero`, `implausible`.

### 3.3b A fifth rule, only checkable once total fat was pulled

The four rules above all reason from *energy*. That leaves a gap they
cannot close: a record where the energy adds up but a component of it does
not. **27 butters record 82 g fat alongside 0 g saturated fat.** The fat
accounts for the calories, so no energy rule fires — yet butter without
saturated fat does not exist.

`fat_100g` was in the OFF dump all along and the pipeline never read it.
Pulling it makes a fifth cross-field check possible:

| Rule | Contradiction detected |
|---|---|
| `saturated_fat_exceeds_total_fat` | the part exceeds the whole |
| `fat_without_saturated_fat` | ≥20 g fat, exactly 0 g saturated fat |

**194 further records flagged** (71 + 123), taking the total from 784 to
879; a sixth rule in §3.3c takes it to **1,054 of 97,511 (1.1%)**.

These matter more than their count suggests: a
0 g saturated-fat record sorts to the top of a cardiovascular ranking, and
until this rule existed it also passed the off-goal safety check in §7b as
"low saturated fat" — a corrupt record reading as a clean bill of health.

### 3.3c A sixth rule, found by the evaluation rather than by inspection

The 6a re-run reported, for the first time, a product the system could not
serve at all: `8052440073177`, **"Olio di cocco" — 9 g fat, 86 g protein,
828 kcal.** A coconut oil with its fat and protein apparently swapped.

Every rule up to this point passes it. The macros do not overshoot the
stated energy, nothing is zero, salt agrees with sodium, saturated fat does
not exceed total fat. It is internally consistent in every way those rules
can see. But 95 g of macronutrients cannot yield 828 kcal whatever they
are, so:

> A product cannot provide more energy than its own mass allows. Fat gives
> 9 kcal/g and nothing else gives more than 4, so with total fat known the
> ceiling per 100 g is `fat x 9 + (100 - fat) x 4`, which is `fat x 5 + 400`.

This is the generalised form of the flat 900 kcal cap already in
`PLAUSIBLE_MAX` — that cap is simply this bound evaluated at fat = 100.
**257 further products flagged (0.26%)**, bringing the total to **1,054 of
97,511 (1.1%)**. Pure fat at 900 kcal sits exactly on the ceiling and is
not touched.

All macros are discredited together rather than just the one that looks
wrong. Flagging only fat was tried and is worse: the composition reference
then becomes "86% protein", which rejects every genuine oil, and the
product still gets no alternatives. The record says fat 9 and protein 86;
either could be the error, and picking one would be the same mistake as
trusting it.

**Why this one is worth recording.** The five rules before it came from
looking at data. This one came from the evaluation failing on a single
product out of 1,200 and that failure being written down with its barcode
rather than counted. `evaluate_6a.py` now records which products it cannot
serve, not just how many — a count says the system failed, the code says
whether it failed on junk or on something it should have handled.

### 3.3d The caveat that was attached to the wrong product

Expanding from 5 categories to 15 changed nothing in the code and exposed a
failure the smaller set had been hiding.

**38 of 45 top recommendations (84%) were an unverified exact zero.** A
mustard claiming 0 g sodium. Bread claiming 0 g sodium. Cheese claiming
0 g sodium. These are blank fields stored as `0`, and since ranking sorts
ascending they win.

The system already *detected* this — `needs_verification` has existed since
the recommender was written, and the card says "CAVEAT: unverified exact 0".
But detecting is not demoting. A fake 0.0 still outranked a genuine 0.1, so
**the caveat was being attached to the one product the user was most likely
to act on.**

At five categories this was nearly invisible: oils and butters contain
enough genuinely low values that the top pick was usually honest. The bug
did not change; the sample did.

**Fix: demote, do not drop.** An untrustworthy driver value now sorts below
every trustworthy one. Dropping would be wrong — a sugar-free soda really
does contain 0 g sugar, and filtering would discard real answers along with
the placeholders.

Ordering, with the reasoning, since there are now two demotion reasons:

| tier | meaning |
|---|---|
| 0 | nothing wrong |
| 1 | risky on a nutrient outside the goal |
| 2 | the ranked value itself cannot be trusted |
| 3 | both |

An untrustworthy driver is placed *below* a known off-goal risk
deliberately. A product that is definitely low in sugar but high in
saturated fat is a better answer to "lower my sugar" than one whose sugar
figure may be a blank field.

**And the threshold was wrong too.** The test was `== 0.0`, which several
real failures walked straight past: a hazelnut cocoa spread recording
**5e-05 g sugar**, a dipping sauce at **3e-10 g sodium**, a cheese at
**6e-08**. A label states values to about 0.01 g and no per-serving
conversion turns that into a tenth of a nanogram. The floor is now
**0.001 g/100 g** — 1 mg, below anything a label reports — which covers
2,897 of 1,316,188 driver values (0.22%) on top of the 11.9% that are
exactly zero.

**Effect.** Chocolate spreads for diabetes previously returned four
products all claiming 0.0 g sugar; it now returns keto and sugar-free
spreads at 2.5, 2.6, 3.7 and 4.2 g — real products with real numbers.

The transferable point: **a caveat on a result is not a substitute for
ranking the result correctly.** The warning had been there all along,
honest and visible, on the product the system was actively recommending.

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

### 3.5 The energy guard was not enough either

The comparability guard above fixed the case it was built from and hid the
rest of the problem for twelve days. Scanning coconut oil in the running
application on 2026-10-27 returned, as the **#2 recommendation for
cardiovascular**, "Organic Premium Roasted Seaweed — Extra Virgin Olive
Oil": 600 kcal, 20 g protein. Also sitting in `vegetable_oils.parquet`:
Regular Potato Chips, Veggie Straws, Smooth Almond Butter, Crema da
pistacchio.

The guard could not have caught them. An energy band of 0.5×–2× around a
900 kcal oil accepts **450–1800 kcal**, which is most of the snack aisle,
and 8,559 of 26,363 oils (32%) carry no energy value at all, which the guard
deliberately passes.

**The underlying mistake was conceptual, not numerical.** `categories_en` is
a bag of categories a product is *associated with*; it was being read as a
statement of what the product *is*. OFF genuinely tags Regular Potato Chips
with `Vegetable oils`, because chips are fried in it:

```
Regular Potato Chips → Snacks, Salty snacks, Crisps, Chips and fries,
                       Fats, Vegetable fats, Vegetable oils, Potato crisps
```

No amount of stricter string matching on our side can fix that; the tag is
really there. Identity has to come from somewhere else.

**The fix is a composition check**: compare the candidate's mass fractions
of fat and protein against the scanned product's. An oil is ~100 g fat per
100 g; the seaweed is 50 g fat and 20 g protein; a crisp is ~35 g fat.

| | seaweed | chips | veggie straws | almond butter | pistachio |
|---|---|---|---|---|---|
| composition | ✓ | ✓ | ✓ | ✓ | ✓ |
| taxonomy identity *(not used)* | ✗ | ✗ | ✗ | ✓ | ✓ |

### 3.5.1 A second check was built, measured, and withdrawn

This correction is recorded rather than quietly removed, because the
withdrawn check sounded more principled than the one that works.

The original design paired composition with an **identity** check: resolve
the product's own `main_category_en` in OFF's 14,774-node category taxonomy
and require it to be the searched category or a descendant. An earlier
version of this section claimed the two were complementary and published the
table above with four ✓ in the identity row. **That table was wrong.**

It was produced by asking `is_within(resolve(name), target)`, which is
`False` for potato chips (`Groceries`) and veggie straws
(`Veggie-straws`) — but those names resolve to *no taxonomy node at all*,
and `identity_mask` deliberately **keeps** unresolvable categories rather
than guessing. The deployed check therefore kept them. Running the two masks
against each other, rather than reasoning about them, gives the real
picture: composition rejects all five contaminants; identity rejects two,
both of which composition also rejects. **Its marginal contribution was
zero.**

What it cost was not zero. Measured across all five categories instead of
only the one it was built against:

| category | rejected by identity | most common rejections |
|---|---|---|
| Yogurts | 1,973 | `Bifidus yogurts` ×382, `Kefir` ×81, `Skyrs` ×66 |
| Breakfast cereals | 949 | `Oat` ×236, `Extruded flakes` ×85 |
| Butters | 264 | `Ghee` ×98, `Butter fat` ×30 |
| Chocolate spreads | 59 | `Hazelnut butters` ×15 |
| Vegetable oils | 71 | `Margarines` ×4, `Whey powder` ×3 |

Bifidus yogurt is yogurt. Ghee is butter. Oat is a breakfast cereal. The
check was discarding ~3,300 legitimate alternatives.

**The cause is structural, not a tuning problem.** OFF's taxonomy does not
place `en:bifidus-yogurts` under `en:yogurts` — it sits under
`en:fermented-dairy-desserts` — and `en:oat` sits under `en:cereal-grains`,
not `en:breakfast-cereals`. A relaxed shared-ancestor rule was tried and
fails too: `Extruded flakes` (legitimate) and `Almond butters` (contaminant)
share exactly one ancestor with their target, and it is the same node,
`en:plant-based-foods`. **A taxonomy encodes what a food is descended from,
which is not the question "is this a reasonable substitute".**

The generalisable point: the check that reads as more principled — real
taxonomy, authoritative source, explainable rule — contributed nothing,
while the crude one that just compares fat and protein did all the work.
The difference was only visible by measuring both against the same data.

The taxonomy resolution code is kept, because it is the evidence for this
decision and `src/calibrate_identity.py` reproduces the comparison. Nothing
in the recommendation path calls it.

**A detail worth keeping from it.** Resolution had to walk the tree, not
match text: 146 products are filed under `it:olio-extravergine-di-oliva`,
more under `de:öl`, `Олио`, `ro:ulei-de-măsline`. A rule rejecting names
that do not contain "oil" flags 609 products of which only ~100 are
genuinely not oils — it would delete real alternatives in exactly the way
the Arabic palm-oil bug missed them.

**Two design errors found while building it**, both worth recording because
both produced plausible-looking output:

- *Shares of energy* were used first instead of mass fractions. Energy
  figures in OFF are noisy, and normalising by them dropped genuine products
  — `Organic virgin coconut oil` records 99.8 g fat with an inconsistent
  energy value, giving a fat share of 1.34 and the appearance of a different
  food. Mass fractions need no energy field at all.
- *Sugar was in the composition profile.* Sugar is the axis producers vary
  **within** a kind of food. Including it rejected 20.3% of chocolate
  spreads, disproportionately the low-sugar ones — the identity check was
  discarding exactly the alternatives the diabetes goal exists to surface.
  Fat and protein describe what a food is; sugar describes a choice made
  about it.

**Cost of the bound** (0.10 mean absolute difference, chosen not derived),
measured against each category's median composition: vegetable oils 2.4%,
yogurts 0.4%, breakfast cereals 5.2%, chocolate spreads 7.8%, butters 11.6%.
The margin to the closest contaminant (veggie straws, 0.117) is thin.
Reproduce with `python src/calibrate_identity.py`.

**Unvalidated, and one known failure mode:** if the scanned product's own
fat or protein figure is corrupt, the comparison runs against a bad
reference and can reject most of a legitimate category. Nothing detects that.

---

## 4. Evaluation 6a — guideline conformance

```
python src/evaluate_6a.py --sample 80 --seed 7
```

80 scanned products per category × goal, 1,200 total. "Satisfies" means the
driver nutrient falls in the goal's `low` band.

| Category / goal | n | original | **system** | naive | no alt. |
|---|---|---|---|---|---|
| Breakfast cereals / hypertension | 80 | 48.8% | **100.0%** | 52.5% | 0 |
| Breakfast cereals / diabetes | 80 | 27.5% | **100.0%** | 17.5% | 0 |
| Breakfast cereals / cardiovascular | 80 | 66.2% | **100.0%** | 46.2% | 0 |
| Butters / hypertension | 80 | 57.5% | **97.5%** | 58.8% | 0 |
| Butters / diabetes | 80 | 98.8% | **100.0%** | 98.8% | 0 |
| Butters / cardiovascular | 80 | 0.0% | **97.5%** | 1.2% | 0 |
| Chocolate spreads / hypertension | 80 | 91.2% | **100.0%** | 95.0% | 0 |
| Chocolate spreads / diabetes | 80 | 5.0% | **100.0%** | 1.2% | 0 |
| Chocolate spreads / cardiovascular | 80 | 1.2% | **97.5%** | 2.5% | 0 |
| Vegetable oils / hypertension | 80 | 100.0% | **100.0%** | 98.8% | 0 |
| Vegetable oils / diabetes | 80 | 100.0% | **100.0%** | 100.0% | 0 |
| Vegetable oils / cardiovascular | 80 | 0.0% | **100.0%** | 0.0% | 0 |
| Yogurts / hypertension | 80 | 97.5% | **100.0%** | 98.8% | 0 |
| Yogurts / diabetes | 80 | 28.8% | **100.0%** | 28.8% | 0 |
| Yogurts / cardiovascular | 80 | 51.2% | **100.0%** | 48.8% | 0 |
| **POOLED** | **1200** | **51.6%** | **99.5%** | **49.9%** | **0** |

### 4.0 Scope of the published run

**These figures cover the original five categories, not all fifteen.** Ten
more were built on 2026-10-28 (§2), after this run. The evaluation now takes
`--categories` and records what it covered in its output, so a published
figure always says what it was measured over; reproduce this one with:

```
python src/evaluate_6a.py --sample 80 --seed 7     --categories "Chocolate spreads" "Vegetable oils"     "Breakfast cereals" "Butters" "Yogurts"
```

A fifteen-category run is pending and will change these numbers again.

### 4.0b This was run four times in one day, and that is the result

Every re-run was forced by a change to which candidates the system ranks,
and `_eligible_pool` in `evaluate_6a.py` was updated alongside each one — a
naive arm drawing from a different pool than the system would measure the
gap between two pools rather than what the ranking contributes.

| run | original | system | naive | no alt. | what changed |
|---|---|---|---|---|---|
| 15 Oct | 49.8% | 99.9% | 49.9% | 0 | — |
| 27 Oct (a) | 50.2% | 99.2% | 49.9% | 0 | same-kind guard; fat-vs-saturated-fat rule |
| 27 Oct (b) | 50.8% | 99.2% | 52.0% | **1** | taxonomy identity check withdrawn (§3.5.1) |
| 27 Oct (c) | 51.6% | 99.5% | 49.9% | 0 | mass-ceiling rule (§3.3c) |

**Read this table before quoting any single figure from the one above it.**

The system arm moved 99.9 → 99.2 → 99.2 → 99.5 and the original arm 49.8 →
51.6, on the same 1,200 products with the same seed. Nothing in the ranking
logic changed across these runs. What changed was which records were
trusted, and that moved the headline by more than half a point in both
directions.

The stable findings are the ones that survived all four runs: the system
arm is near-100% and arithmetically close to guaranteed; the naive arm is
indistinguishable from the original; and a handful of categories barely
comply at all. **The decimal places are not a result.**

Run (b) is the one worth keeping in view. It is the only run where a
product could not be served at all, and chasing that single failure is what
produced the mass-ceiling rule — which is why run (c) exists.

### 4.1 What this does and does not show

**It is partly circular, and that must be said first.** The system ranks by
exactly the nutrient the guideline thresholds. With thousands of candidates,
the minimum is almost certainly below the threshold, so a near-100% system
column is close to arithmetically guaranteed. **This is not evidence of
clinical validity.**

**The genuinely informative results:**

1. **A random alternative is worth nothing** (naive 49.9% vs original
   51.6%). Choosing deliberately is what helps, not switching per se. This
   isolates what the ranking contributes rather than what the category does.

   The gap is ~1.7 points and it has **changed sign across the four runs**
   (−0.1, +0.3, −1.2, +1.7). Report this as "no meaningful difference
   between keeping your product and picking a random one from the same
   category", which is what the data supports. Do not report the direction.

2. **Some categories almost entirely fail a guideline.** Only **0.5% of
   butters (21 of 4,086)** meet the saturated-fat threshold; chocolate
   spreads meet the sugar threshold 4.6% of the time. These are descriptive
   findings about the food supply, independent of our ranking.

3. **Half of the apparently-compliant butters were corrupt records.** The
   15 October run put butter compliance at 1.2% (48 of 4,136). Adding the
   fat-vs-saturated-fat rule (§3.3b) removed 27 of those 48 — records
   claiming 82 g fat beside 0 g saturated fat. A product that reports no
   saturated fat satisfies a saturated-fat guideline arithmetically, so
   **the apparent compliance of a food category can be an artifact of its
   worst data.** This is the clearest instance yet of the pattern in §9:
   auditing the instrument moved the number more than any new experiment.

4. **The system still finds the rare compliant options.** For butters /
   cardiovascular the median original is 54.0 g saturated fat and the median
   recommendation 0.11 g, drawn from the 0.5% that genuinely comply. The
   previous run reported a median recommendation of 0.0 g — which was the
   corrupt records.

5. **It is not 100% everywhere.** Butters / cardiovascular and chocolate
   spreads / cardiovascular both reach 97.5%. The shortfall grew once corrupt
   zeros stopped counting as compliant, which is evidence the measurement is
   real rather than hard-coded.

6. **One product could not be served, and fixing that produced §3.3c.**
   `no alt.` was 0 in every cell until run (b), where it reached 1 in
   vegetable oils / hypertension. Because `evaluate_6a.py` had just been
   changed to record *which* product rather than only how many, the failure
   could be opened: `8052440073177`, a coconut oil recording 9 g fat and
   86 g protein. The composition guard was comparing every candidate
   against a reference that was nonsense.

   That single row is what produced the mass-ceiling rule, after which the
   product is served normally and the column returns to 0. A count would
   have said "the guard is slightly too strict"; the barcode said "the
   guard is working and the record is broken". Those call for opposite
   fixes.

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

### 5.2b The weaker-model test, and the prediction it falsified

§5.2 said a weaker model would be a fairer test and that *"the gap would
likely widen with one."* That prediction has now been tested and **it is
wrong.**

`openai/gpt-oss-20b` is the same family as the default at a sixth the size,
which varies capability while holding family, training and tokenizer
constant. Reproduce with:

```
python src/parse_ingredients.py  --model openai/gpt-oss-20b --out data/ground_truth/parser_output_20b.json
python src/baseline_freeform.py  --model openai/gpt-oss-20b --out data/ground_truth/baseline_output_20b.json
python src/compare_baseline.py   --parser data/ground_truth/parser_output_20b.json                                  --baseline data/ground_truth/baseline_output_20b.json
```

Strict scoring, extra / missed items:

| | schema-locked | free-form (strict) | free-form (naive) |
|---|---|---|---|
| **120b** (166 items) | **1.2% / 1.2%** | 1.8% / 2.4% | 3.6% / 2.4% |
| **20b** (157 items) | 3.2% / 3.2% | **3.1% / 1.3%** | 5.5% / 1.9% |

**On the weaker model the schema-locked advantage disappears.** Against a
carefully written free-form prompt it is level on extra items and clearly
worse on missed ones. It still beats the *naive* prompt on extra items
(3.2% vs 5.5%), so constraint helps against an unguided request — but not
against a good one, and not more as the model gets weaker.

Absolute error roughly triples on the smaller model (1.2% → 3.2%), which is
expected and is not the point. The point is the *ordering* between arms,
which reverses.

**A methodological failure found while running this, worth recording
because the flawed version produced a cleaner-looking answer.** The first
run showed free-form beating schema-locked by a wide margin. The cause was
not the models: `baseline_freeform.py` had rate-limit backoff and
`parse_ingredients.py` did not, so when the API throttled, the free-form arm
retried and kept all 26 records while the schema-locked arm recorded a
failure and lost 4. The two arms were scored over **different record sets**
— 17 clean records against 21. Matching the backoff and re-running produced
the table above. An asymmetry in error handling between two arms of a
benchmark is indistinguishable from a result until you look.

**Limitations.** One run per cell. One record (`4099100146066`) is still lost
to rate limits, so this is 20 clean records, not 21. The ground truth is the
same unverified set §5.3 bounds. This falsifies a prediction; it does not
establish the converse.

### 5.3 How much of this rests on two judgement calls

Independent review was not available, so the next best thing was done:
measure how far the result could move if the most arguable labels are
wrong. `python src/sensitivity_6b.py` reproduces this.

Five records are labelled unparseable garbage. The parser refused three and
produced ingredient lists for two — **and those two are exactly the records
whose label is arguable.** Becel still reads `sugar, ... hazelnut 13%, ...
emulsifier (sunflower lecithin` under the OCR damage; Mister Choc reads
`rapeseed, ... palm, ... 2% avellanas, emulgent: lecithin`. The three it
refused are genuinely unreadable: OCR mush, a company address, and a
fragment of a nutrition table.

| measure | as labelled | disputed held out |
|---|---|---|
| is_parseable correct | 24/26 (92.3%) | 24/24 (100%) |
| garbage not refused | 2/5 | 0/3 |
| extra ingredients (strict) | 2/166 (1.2%) | **2/166 (1.2%)** |
| missed ingredients (strict) | 2/166 (1.2%) | **2/166 (1.2%)** |
| percentages wrong | 0/164 | **0/164** |
| allergen flags wrong | 0/164 | **0/164** |

**The useful finding is the bottom four rows: they do not move at all.** The
ingredient-level figures — which are the actual hallucination-rate claim —
are independent of the two judgement calls. The classification figures are
entirely dependent on them.

**The 92% is reported, not the 100%.** Every one of the parser's
classification errors falls on a record whose label is disputed, which is
evidence the ground truth is wrong rather than the parser. It is also
exactly the kind of evidence that must not be acted on: the ground truth
and the parser share an author, and adjusting ground truth until it agrees
with the system under test is how a result gets fabricated. The two records
were annotated with the reasoning and **left unchanged**.

Relabelling them "parseable" was considered and rejected for the same
reason — it would require inventing the ingredient list they should have
had: more unverified annotation, by the same author, in the direction that
flatters the result.

### 5.4 Limitations

- **Ground truth is AI-drafted and not independently reviewed.** Every number
  above rests on it, and §5.3 bounds rather than removes that. A review
  sheet exists at `data/ground_truth/review_sheet.csv`; no human has
  completed it, and a sensitivity analysis is not a substitute for one.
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

## 7b. Risk outside the stated goal

Ranking is driven by one nutrient per goal. That is what makes a verdict a
deterministic function of the goal — and it means a product can be returned
as "better" while being bad in a way the user did not ask about.

**Observed:** scanning coconut oil for *hypertension* returned another
coconut oil with **85.7 g saturated fat** as the #3 recommendation. Nothing
was wrong with the computation. Hypertension ranks on sodium; the candidate
has almost none. The output simply never mentioned the fat.

Three options were available: leave it, warn, or filter. Filtering was
rejected because it would make legitimate alternatives unreachable for a
user whose doctor cares only about sodium. The behaviour implemented is
**warn and demote**:

- the goal's driver still determines the ranking, unchanged;
- a candidate that is 'high' on another goal's driver, or whose value for
  one cannot be trusted, moves below every candidate without that problem;
- it carries an explicit warning naming the nutrient and the goal it matters
  for;
- nothing is removed.

Two properties are pinned by test rather than asserted here:
ordering within each group is still purely the goal's driver
(`test_demotion_preserves_health_order_within_each_group`), and the demotion
runs after the Phase 3 tie-break so flavour cannot promote a flagged product
back above a clean one.

**An unverifiable value is not treated as a safe one.** The 27 butters with
82 g fat and 0 g saturated fat (§3.3b) would otherwise have read as "low
saturated fat" and passed silently. They are now reported as *cannot be
checked*, which is a different claim from *low*.

**How often this is reached:** rarely. Across all five categories and all
three goals, no flagged candidate appeared in the top 20 — with thousands of
candidates there is almost always a clean one. The warning is a floor, not a
common case.

**This is a departure from vision.md §5**, which specifies health-for-the-goal
then flavour, with no third term. The verdict is unchanged and still
deterministic; the presentation order is not what that section describes.
See KNOWN_ISSUES.md #16.

---

## 8. Engineering verification

```
pytest tests/ -q        ->  116 passed
```

Coverage includes the coconut-oil regression, genuine zeros that must
survive, the Arabic palm-oil case, missing-evidence handling, deterministic
ordering, API failures (timeout, connection error, malformed response, 404,
400), parser-unavailable fallback, and the guarantee that the parser is not
called when tags already answer the question.

Added with the same-kind guard (§3.5): that none of the five known
contaminants can be recommended as an alternative to oil under any goal;
that whatever survives the guard is actually a fat; that an unresolvable
foreign-language category is kept rather than dropped; that sugar is not
part of identity; and the two new plausibility rules of §3.3b.

Three vectorised fast paths are each tested for exact equivalence with the
row-wise implementation they stand in for — the plausibility mask (50–105×
faster, 0 mismatches on 4,000 real rows), the composition mask, and the
off-goal risk mask. All three exist only because the row-wise version was
too slow at pool scale, and all three would otherwise be free to drift from
the behaviour the rest of these tests describe.

---

## 9. Honest summary

**What is established.**
Deterministic recommendation works and is reproducible. Data-quality
safeguards catch real corruption without discarding valid data (1.1% flagged).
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
