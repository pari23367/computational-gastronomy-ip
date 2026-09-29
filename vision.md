# Personalized Healthy Food Product Recommendation using Computational Gastronomy

*Project vision — Independent Project (4 credits), CoSyLab*

---

## 1. What this is, in one paragraph

A user scans a packaged food product, names an ingredient they want to avoid, and states a health goal (e.g. "managing blood pressure"). The system returns **real alternative products** — pulled from a food database, not invented — that drop the unwanted ingredient and are measurably better for that person's health goal. Every recommendation comes with a verdict ("better for you because…") and every number behind that verdict traces back to a real database record.

The research framing, in one line:

> A method for **auditable, database-grounded health reasoning** over food products, in which health verdicts are *computed* from structured data and are therefore correct by construction, and a language model is confined to the single sub-task where it is actually reliable: turning messy label text into validated structured form.

---

## 2. The core claim (why this is a contribution, not an app)

The interesting question in this project is not "can you recommend a healthier product." It's: **how do you make a health verdict that a reviewer can trust and audit, rather than one a model asserts?**

The answer is a design decision about *where* intelligence is allowed to live:

- A health verdict is a **deterministic function of validated structured fields** — sugar, sodium, saturated fat, and so on. It is a lookup, a threshold comparison, and arithmetic. Given faithful input, it *cannot* hallucinate, because there is nothing generative in it. Every value has a source you can point to.
- The only place uncertainty can enter the system is **parsing** — reading a real-world label (which is messy, inconsistent, sometimes an image) into that structured form. So parsing is the single component we isolate, constrain, and measure.

This is the whole thesis. Hallucination isn't a bug we patch after the fact — the architecture **structurally rules it out** of the reasoning layer and quarantines it into one measurable component. That's the sentence that separates this from "I built a recommender."

Contrast:

| A model-driven system | This system |
| --- | --- |
| "This is healthy" is *asserted* by a model | "This is healthy" is *computed* from fields, with sources |
| Correctness is unverifiable | Correctness is defined against clinical guidelines and measured |
| Errors can appear anywhere | Errors can only enter at parsing, which is benchmarked |
| Personalization is vague advice | Personalization is condition-specific ranking logic |

---

## 3. How this is different from the BTP (state this up front)

The BTP did **ingredient-level substitution ranked by flavour similarity** — given an ingredient, find a similar-tasting one. That's a flavour problem.

This IP is a **product-level, health-driven recommendation** problem. The driver is a personalized health goal, not taste. Flavour similarity survives only as a *secondary tiebreaker* — when two alternatives are equally good for the health goal, prefer the one closer in taste to the original. If flavour similarity were the main ranking term, this would just be the BTP again at the product level, and it isn't. Keeping health as the driver and taste as the tiebreaker is what makes the two projects genuinely distinct contributions.

---

## 4. The pipeline, and where trust comes from

Read this less as "steps in an app" and more as "where does correctness enter or fail at each stage."

**Input.** Barcode, product image, or product name. Real, messy, user-supplied.

**Parse — the one model step.** Convert unstructured label text into a validated structured record (ingredient list + nutrient values). This is the *only* generative component, and its output is schema-locked and validated, not free text. Everything downstream trusts this record, which is exactly why it's the thing we benchmark (Section 6).

**Ground.** Map the parsed product and each ingredient to real database records — nutrient profiles, known dietary flags. No inference; this is joining against Open Food Facts / reference nutrition data.

**Retrieve.** Query the database for products in the same category that (a) exclude the unwanted ingredient and (b) are candidates for the health goal. This is **structured retrieval over fields (pandas/SQL)** — filtering and querying, not semantic vector search. The core logic stays deterministic and inspectable on purpose.

**Rank.** Score candidates by *health improvement for the stated goal first* (e.g. lower sodium for hypertension), with flavour similarity as a tiebreaker only. Pure scoring logic, no model.

**Output.** Real product, real numbers, a side-by-side comparison with the original, and the reason — with sources. Nothing on this screen was generated; it was all looked up and computed.

---

## 5. Personalization

The health goal selects **which fields matter and which thresholds apply**, drawn from condition-specific standards rather than a generic "healthiness" score:

- Hypertension → sodium is the driver (DASH-style thresholds)
- Diabetes → added sugar / glycaemic load is the driver
- General cardiovascular → saturated fat, and so on

Ranking, stated honestly:

```
rank primarily by: health improvement for the selected goal
break ties by:      flavour similarity to the original product
```

Health match is the driver. Flavour similarity is the tiebreaker. That ordering is deliberate and load-bearing — see Section 3.

---

## 6. Evaluation (the part that makes it research)

Everything above is design. This section is what actually gets defended. There are two independent questions, and each has its own benchmark.

### 6a. Are the health verdicts correct?

Validate the system's per-product health verdicts against **independent, condition-specific dietary guidelines** — DASH thresholds for sodium/hypertension, glycaemic-load / added-sugar guidance for diabetes, saturated-fat guidance for cardiovascular goals.

Why these and not Nutri-Score: **Nutri-Score reads from the same nutrition fields the system itself ranks on.** Checking our output against it would compare one formula over the fields against another formula over the same fields — agreement would be tautological and would prove nothing about real-world correctness. Condition-specific clinical guidelines are *external* — they are the accepted specification of what a person with that condition should limit. Validating against them tests whether the end-to-end system, running on noisy real inputs, actually surfaces products that meet the clinical standard, and how often it fails to. That's a real, non-circular measurement.

Concretely, this measures: for a given condition, do the products the system recommends as "better" satisfy the relevant guideline *more often* than the original product and than a naive baseline?

### 6b. Is the parsing reliable? (the reliability benchmark)

Because a correct verdict computed on a *hallucinated input* is still wrong, the guarantee "verdicts are non-hallucinated by construction" only holds if the parsed inputs are faithful. So we benchmark the one place errors can enter:

- On a labelled set of real product labels, measure extraction accuracy against ground truth.
- Measure the **hallucination rate** specifically — how often the parser invents an ingredient or a nutrient value that isn't on the label.
- Compare schema-locked parsing (Pydantic + Instructor, validated) against a free-form LLM baseline, to show that constraining the model drives hallucination toward zero.

This is the reliability benchmark that backs the personalization claim. Together, 6a proves the verdicts are clinically right; 6b proves the inputs those verdicts run on are faithful. That pair is the contribution.

---

## 7. Tech stack (matching the decisions already made)

- **Data:** Open Food Facts (bulk dump + REST API) as primary; USDA nutrition, DietRx for dietary flags; FlavorDB for the flavour-similarity tiebreaker.
- **Parsing (only model step):** Llama 3, schema-locked with **Pydantic + Instructor** for validated JSON; **Tesseract OCR** as image fallback.
- **Retrieval + core logic:** **pandas / SQL** over structured fields. Vector search is deliberately *not* used for the core logic.
- **Ranking:** Python / NumPy scoring.
- **Optional extensions (explicitly out of the core):** FAISS for semantic similarity, learning-to-rank for the ranking layer — noted as future work, not load-bearing.

---

## 8. Roadmap, phased by research question answered

Feature-phasing ("add barcode scanning", "add a web UI") reads as product work. Phasing by the question each stage *answers* foregrounds the contribution.

**Phase 1 — Can we parse real labels faithfully?**
Build and benchmark the schema-locked parser; establish the hallucination-rate result (6b). This is the foundation everything else trusts.

**Phase 2 — Can we compute verdicts that match clinical standards?**
Implement the deterministic verdict + retrieval over structured fields; validate against condition-specific guidelines (6a).

**Phase 3 — Does personalization improve recommendation quality?**
Add health-goal-driven ranking (flavour as tiebreaker); measure whether personalized recommendations meet the relevant guideline more often than baselines.

**Phase 4 — Extensions (optional).**
FlavorDB-richer tiebreaking, FAISS, learning-to-rank — only if the core results are solid.

---

## 9. Summaries

**For the professor / a reviewer:**
> A method for auditable, database-grounded health reasoning over packaged foods. Health verdicts are computed deterministically from validated structured fields — correct by construction and fully traceable — while a language model is confined to parsing messy labels into validated form. Correctness is evaluated against independent condition-specific clinical guidelines (not a circular in-system score), and the parser's hallucination rate is benchmarked as the system's reliability guarantee.

**The one insight:**
> The system does not *decide* what is healthy using a model — it *computes* it from real data, and confines the model to the one sub-task where it can be measured and constrained.