# Professor updates

Short, plain-language summaries for weekly meetings.

---

## Week 3 — 15 October 2026

### What I worked on

Fixing a data problem that was blocking my evaluation, then building the
actual web application so the system can be demonstrated rather than just
described.

### What I achieved

**1. Found and fixed a serious failure.** My system recommended *coconut oil
as a healthier replacement for coconut oil*. The reason: that product's
record says 0 g saturated fat while also saying 900 kcal/100 g. Since I rank
products from lowest to highest, a zero always wins — so corrupted records
were beating genuinely good products.

The interesting part was what *not* to do. The obvious fix is to distrust
zeros, but 95.3% of vegetable oils genuinely contain zero sugar, so that
would have deleted most of my data. Instead I check whether a record
**contradicts itself** — energy has to come from somewhere, so a product
claiming 900 kcal with no fat, sugar or protein is reporting placeholders.

**Evidence:** 784 of 97,511 products flagged (0.8%). Small enough to be
surgical, and the specific failure no longer occurs. Verified by an automated
test that will fail if it ever comes back.

**2. Found a second, different bug underneath it.** Once the corrupted records
were gone, my top recommendations became **raspberries and sardines** — which
Open Food Facts files under "Vegetable oils" because they contain oil. Their
data is perfectly valid, so no data-quality rule could reject them. This is a
categorisation problem, not a data problem, and I handled it separately and
labelled it as an unvalidated heuristic rather than pretending it's a
principled rule.

**3. Genuinely fixed the multilingual bug.** Previously my system claimed a
product "does not contain palm oil" when its Arabic ingredient list said it
did — it was only matching the English words. I now use Open Food Facts'
language-independent tags. I also measured that matching one exact tag isn't
enough: only 61.7% of palm-oil products carry exactly `en:palm-oil`, while
98.9% carry some palm tag, so I match the whole family.

**4. Built the working application.** You can enter a barcode, see the real
product with its image and nutrients, pick an ingredient to avoid, choose a
health goal, and get real alternatives with reasons and links back to the
source.

### What did not work

- **The guideline evaluation still has not run.** It was blocked by the data
  problem; that blocker is now cleared, but I have no evaluation result yet.
  I should not claim anything about guideline conformance.
- **My ground truth is still unverified.** All 26 reference answers were
  drafted with AI assistance, and every parser number depends on them. I have
  prepared a review sheet but no independent person has checked it.
- **An earlier result I reported was too good.** I found my scoring code was
  too lenient — it counted "soy lecithin" and "sunflower lecithin" as the same
  thing, which is exactly the confusion that matters for allergies. Corrected
  figures are 1.2% error rather than 0.6%.

### What I learned

The most useful lesson was that **checking my own measuring tools mattered
more than collecting more results**. Two of this period's most important
findings came from auditing my scorer and my filter rather than from new
experiments. A plausible-looking number can be wrong in a way the number
itself never reveals.

I also learned that the two bugs I found this week look identical from the
outside — both produce a nonsensical recommendation — but have completely
different causes (corrupt data vs. correct data in the wrong category) and
need completely different fixes.

### Results I can now show

**The evaluation is done.** Across 1,200 products, the alternatives my system
picks meet the dietary guideline 99.9% of the time, against 49.8% for the
product the user started with.

I want to flag the weakness myself rather than have it found for me: that
number is **partly circular**, because I rank products by the same nutrient I
then test them against. With thousands of candidates, the lowest one almost
always passes. So I treat two other results as the real findings:

- Picking a *random* alternative from the same category helps **not at all**
  (49.9%, essentially identical to keeping your original). So the benefit
  comes from ranking deliberately, not from switching products.
- Some categories barely comply at all — only 48 of 4,136 butters (1.2%) meet
  the saturated-fat guideline — and the system still reliably finds them.

**Personalization is implemented.** Flavour similarity now breaks ties between
equally healthy options. This matters more than it sounds: 16,332 of 17,092
eligible vegetable oils tie at zero sugar, so without it the choice among them
was arbitrary. For a hazelnut spread it now suggests another hazelnut spread
(77% ingredient overlap) instead of a sesame one (21%). It can never promote a
less healthy product, and there's a test enforcing that.

### What I will do next

1. Run the guideline evaluation now it is unblocked.
2. Get someone to review the ground-truth sheet, so the parser results rest
   on something I did not write myself.
3. Decide whether the photo/OCR path is a demo feature or a benchmarked
   contribution — it matters because 72% of Open Food Facts products have no
   ingredient text at all, and that is the real limit on coverage.
