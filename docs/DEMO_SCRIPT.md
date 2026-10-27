# Demonstration script

A 5–7 minute walkthrough. Each step says what to do, what should appear, and
what it proves — so you can explain *why* it matters, not just show it.

---

## Before you start

```bash
cd D:\IP
venv\Scripts\activate
python -m uvicorn api:app --app-dir src --port 8000
```

Open **http://127.0.0.1:8000**.

Check in advance: the page loads, and barcode `0001200000005` returns a
product. If Open Food Facts is down, see *Fallbacks* at the end.

---

## 1. The problem (30 seconds, no clicking)

> "Open Food Facts has 4.5 million products, but the data is crowdsourced and
> often wrong. My project computes health verdicts from it *deterministically*
> — no language model decides what's healthy — and the hard part turned out to
> be not trusting the data."

---

## 2. A normal recommendation (90 seconds)

Enter **`3608580118886`** (Bonne Maman hazelnut chocolate spread).

**Point out:** the real product image, the ingredients in their original
language, and that nutrients come straight from Open Food Facts with a source
link.

Pick the **palm oil** chip, choose **Diabetes**, click *Find alternatives*.

**Point out:**
- Ranking is by **sugar**, because that's the diabetes driver — one named
  nutrient, not a mysterious composite score.
- Each result explains itself: how much lower, and what share of the WHO
  daily sugar target a 100 g serving uses.
- The top result is **"Hazelnut Spread with Cocoa" at 77% ingredient match**.

> "That 77% is Phase 3. Among products that are *equally* healthy, it prefers
> the one most like what you already eat. It can never promote a less healthy
> product — there's a test that enforces exactly that."

---

## 3. The bug that shaped the project (2 minutes — the important part)

Enter **`0001200000005`** (coconut oil), choose **Cardiovascular**, find
alternatives.

**Say this before showing the result:**

> "This product is why half my work happened. It used to recommend *coconut
> oil as a healthier replacement for coconut oil* — because that other product
> claims zero saturated fat while also claiming 900 calories per 100 grams.
> Since I rank from lowest to highest, a fake zero always won."

**Then:**

> "The obvious fix is to distrust zeros. That would have been a disaster:
> 95.3% of vegetable oils genuinely contain zero sugar. So instead I check
> whether a record contradicts *itself*. Energy has to come from somewhere."

**Result:** real olive oils. Point out the data-quality warnings on any card
that has them.

> "1,054 of 97,511 products get flagged — 1.1%. Precise enough to catch the bad
> ones without throwing away good data."

**If asked what happened next:** once the corrupt records were gone, the top
suggestions became *raspberries and sardines*, which Open Food Facts files
under vegetable oils. Their data was perfectly valid — that was
miscategorisation, a completely different bug needing a completely different
fix.

**And the fix after that one.** The first answer to miscategorisation was an
energy-density band, which worked on raspberries (31 kcal) and hid the rest
of the problem. Scanning a 900 kcal oil, the band accepted 450–1800 kcal —
most of the snack aisle. The #2 recommendation for coconut oil was *roasted
seaweed*: 600 kcal, 20 g protein.

> "The real mistake was conceptual. Open Food Facts tags potato chips with
> `Vegetable oils`, because chips are fried in it. I was reading a list of
> things a product is *associated with* as a statement of what it *is*. No
> stricter string matching fixes that — the tag is genuinely there. So I
> stopped asking what a product is *filed under* and started asking what it
> is *made of*: an oil is essentially all fat, a crisp is about a third fat
> and mostly starch, the seaweed is 20% protein."

**The part worth telling if you have time.** The first version also had a
second check, using Open Food Facts' category taxonomy — require a
candidate's own main category to sit under vegetable oils. It sounds more
principled than comparing fat and protein. Measured across all five
categories, it rejected about 3,300 legitimate products — 382 bifidus
yogurts, 98 ghee, 236 oat cereals — and caught nothing the composition
check missed. The taxonomy files bifidus yogurt under fermented dairy
desserts, not under yogurts.

> "The check that looked more principled contributed nothing, and the crude
> one did all the work. I only found that out by running both against the
> same data instead of reasoning about which should be better."

Reproduce with `python src/calibrate_identity.py`.

---

## 4. The multilingual bug (1 minute)

Enter **`8000500367582`** (Nutella with an Arabic label). Type **palm oil**
into the avoid box.

**Expected:** *Detected in this product*, with evidence "ingredient tags".

> "The old version said this product did *not* contain palm oil — a false
> safety claim. Its ingredients are in Arabic: زيت النخيل. Matching English
> text can't see that. I use Open Food Facts' language-independent tags
> instead. And matching one exact tag isn't enough either — only 61.7% of
> palm-oil products carry exactly `en:palm-oil`, so I match the whole family."

---

## 5. Honest failure (45 seconds)

Enter **`3017620425035`** (the canonical French Nutella), pick chocolate
spreads, request alternatives.

**Expected:** a clear 422 message saying the product isn't in the local
dataset.

> "Open Food Facts files this one under an untranslated French slug its own
> taxonomy doesn't contain. About 5% of a category is affected. I'd rather
> show the limitation than return a confident wrong answer."

Also try a nonsense barcode to show the error handling.

---

## 6. The research result (1 minute, slides or `docs/RESEARCH_REPORT.md`)

> "I ran the guideline evaluation over 1,200 products. The system's picks meet
> the guideline 99.5% of the time versus 51.6% for the original product.
>
> But I want to be upfront: that number is partly circular, because I rank by
> the same nutrient I then test against. The honest findings are different.
> First, picking a *random* alternative from the same category gives you
> nothing — 49.9%, within noise of keeping what you had. So deliberate
> ranking is what helps. Second, only 0.5% of butters meet the saturated-fat
> guideline at all, and the system still reliably finds them."

**If asked why the number went down:** it was 99.9% in the October 15 run.
Tightening the data-quality rules removed records claiming 82 g fat and 0 g
saturated fat. Those satisfied a saturated-fat guideline arithmetically, so
they were inflating the score — 27 of the 48 butters that looked compliant
were corrupt. The lower number is the more trustworthy one.

---

## Questions you should expect

**"Is this medically validated?"**
No, and I don't claim it is. DASH, WHO and AHA publish *daily* targets, not
per-100 g product thresholds. Converting between them was my modelling
decision and it's documented as one.

**"Where does the AI come in?"**
Deliberately almost nowhere. The LLM only parses label text, and only when a
product has ingredients but no structured tags. It never decides what's
healthy. The app runs fine with no API key at all.

**"How do you know the parser works?"**
26 hand-labelled records: 92% classification accuracy, 1.2% error on
ingredients. The honest caveat is that I wrote that ground truth myself, so
it hasn't been independently verified. The review sheet is ready for someone
to check.

**"Why not just use Nutri-Score?"**
Because it reads the same fields I rank on, so agreement would be circular
and prove nothing. That's §6a of my vision document.

---

## Fallbacks if something fails

- **Open Food Facts down or slow.** Product lookup needs it. Fall back to
  `docs/RESEARCH_REPORT.md` and `python src/audit_categories.py`, which need
  no network. Say so plainly rather than reloading repeatedly.
- **Port 8000 in use.** Use `--port 8001`.
- **No category data.** `ls data/categories` should show 5 files. Rebuilding
  needs the 1.3 GB dump, so check before the meeting, not during.
- **A product returns nothing.** That's the honest-failure path — use it as
  step 5 rather than an accident.
