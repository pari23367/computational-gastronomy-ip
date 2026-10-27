"""Backend for the demo app.

Architecture, and why (see docs/DECISIONS.md): the scanned product is looked
up live from Open Food Facts (~1s), while candidate alternatives come from
local prebuilt category files. Fetching a category live is not viable -- OFF
caps pages at 99 products at ~7.5s/page, so one category is 5-47 minutes.

All ranking is deterministic. No LLM is called on this path.

Run:
    python -m uvicorn api:app --reload --app-dir src --port 8000
"""
from __future__ import annotations

import time
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from data_quality import assess
from fetch_category import USER_AGENT
from category_identity import taxonomy_status
from recommend import (CATEGORY_DIR, GOAL_CONFIG, NO_INGREDIENT_FILTER,
                       excludes_ingredient, excludes_ingredient_by_tags,
                       load_category, recommend_detailed, traffic_light)

# Without this the parser fallback silently never fires: GROQ_API_KEY lives
# in .env, and os.environ alone does not see it.
load_dotenv()

OFF_PRODUCT_URL = "https://world.openfoodfacts.org/api/v2/product/{code}"
OFF_TIMEOUT_SECONDS = 12
WEB_DIR = Path(__file__).resolve().parent.parent / "web"

PRODUCT_FIELDS = ",".join([
    "code", "product_name", "brands", "image_front_url", "image_url", "lang",
    "categories_tags_en", "categories_tags", "ingredients_text", "ingredients_tags",
    "allergens_tags", "traces_tags", "nutriments", "quantity", "countries_tags_en",
])

app = FastAPI(title="Computational Gastronomy IP", version="0.3.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

# The taxonomy is not on the recommendation path -- see
# category_identity.same_kind_mask for why the identity check was measured
# and dropped -- so its absence degrades nothing at request time. It is
# still reported by /api/health because src/calibrate_identity.py needs it
# to reproduce that finding.

NUTRIENT_FIELDS = ["sugars_100g", "salt_100g", "sodium_100g",
                   "saturated-fat_100g", "energy-kcal_100g", "proteins_100g"]


class RecommendRequest(BaseModel):
    code: str = Field(description="Barcode of the scanned product")
    category: str = Field(description="Category file to search for alternatives")
    goal: str = Field(description="One of GOAL_CONFIG")
    avoid_ingredient: str = Field(default="", description="Ingredient to exclude")
    top_n: int = Field(default=5, ge=1, le=20)


@lru_cache(maxsize=16)
def _category(name: str) -> pd.DataFrame:
    return load_category(name)


def available_categories() -> list[dict[str, Any]]:
    out = []
    for path in sorted(CATEGORY_DIR.glob("*.parquet")):
        label = path.stem.replace("_", " ").capitalize()
        try:
            n = len(_category(label))
        except Exception:
            n = 0
        out.append({"id": path.stem, "label": label, "products": n})
    return out


def _clean(v):
    """JSON can't carry NaN; missing must reach the UI as null, never 0."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (pd.Series, list, tuple)):
        return [_clean(x) for x in v]
    if hasattr(v, "item"):
        try:
            return v.item()
        except Exception:
            return str(v)
    return v


def _serving_payload(record) -> dict[str, Any] | None:
    """What one labelled serving of this product actually contains.

    Every threshold in this project is per 100 g, and RESEARCH_REPORT.md
    §4.2 has to disclaim that: "100 g of oil and 100 g of yogurt are not
    comparable acts of eating". Nobody eats 100 g of oil. Ranking stays on
    per-100 g, because that is where the guideline conversions are defined
    -- this is presentational only, so a reader can see what a portion
    means without redoing the arithmetic.

    None when OFF records no serving size, which is common. A missing
    serving is shown as absent rather than guessed at.
    """
    grams = record.get("serving_quantity")
    if grams is None or pd.isna(grams):
        return None
    try:
        grams = float(grams)
    except (TypeError, ValueError):
        return None
    # A "serving" of 0 g, or one heavier than the 100 g the figures are
    # quoted per, is a data error rather than a portion.
    if not 0 < grams <= 100:
        return None
    scale = grams / 100.0
    values = {}
    for field in NUTRIENT_FIELDS:
        value = record.get(field)
        values[field] = None if value is None or pd.isna(value) else round(float(value) * scale, 3)
    return {"grams": grams, "label": _clean(record.get("serving_size")),
            "nutriments": values}


def _quality_payload(record) -> dict[str, Any]:
    q = assess(record)
    return {"flags": q.flags,
            "fields": {f: v.value for f, v in q.fields.items()},
            "rankable": {f: q.is_rankable(f) for f in NUTRIENT_FIELDS}}


@app.get("/api/health")
def health() -> dict[str, Any]:
    # Reported for the diagnostic in calibrate_identity.py, not because the
    # recommender needs it: the same-kind guard is composition-only.
    return {"ok": True, "categories": len(available_categories()),
            "goals": list(GOAL_CONFIG), "taxonomy": taxonomy_status()}


@app.get("/api/categories")
def categories() -> dict[str, Any]:
    return {"categories": available_categories()}


@app.get("/api/goals")
def goals() -> dict[str, Any]:
    return {"goals": [
        {"id": gid, "label": gid.replace("_", " ").capitalize(),
         "driver_field": cfg["driver_field"], "driver_label": cfg["driver_label"],
         "daily_budget_g": cfg["daily_budget_g"], "source": cfg["daily_budget_source"]}
        for gid, cfg in GOAL_CONFIG.items()]}


@app.get("/api/product/{code}")
def product(code: str) -> dict[str, Any]:
    """Live Open Food Facts lookup for one scanned barcode."""
    code = code.strip()
    if not code.isdigit() or not (6 <= len(code) <= 14):
        raise HTTPException(400, "A barcode should be 6-14 digits.")

    started = time.perf_counter()
    try:
        r = requests.get(OFF_PRODUCT_URL.format(code=code),
                         params={"fields": PRODUCT_FIELDS},
                         headers={"User-Agent": USER_AGENT},
                         timeout=OFF_TIMEOUT_SECONDS)
    except requests.Timeout:
        raise HTTPException(504, "Open Food Facts did not respond in time. Try again.")
    except requests.RequestException as e:
        raise HTTPException(502, f"Could not reach Open Food Facts: {type(e).__name__}")

    if r.status_code == 404:
        raise HTTPException(404, f"No product with barcode {code} in Open Food Facts.")
    if r.status_code != 200:
        raise HTTPException(502, f"Open Food Facts returned HTTP {r.status_code}.")

    try:
        payload = r.json()
    except ValueError:
        raise HTTPException(502, "Open Food Facts returned a malformed response.")

    if payload.get("status") == 0 or not payload.get("product"):
        raise HTTPException(404, f"No product with barcode {code} in Open Food Facts.")

    p = payload["product"]
    nutriments = p.get("nutriments") or {}
    flat = {f: _clean(nutriments.get(f)) for f in NUTRIENT_FIELDS}

    # Match the scanned product to a local category we can search.
    cats = p.get("categories_tags_en") or []
    cats_lower = {str(c).lower() for c in cats}
    matched = [c for c in available_categories()
               if c["label"].lower() in cats_lower or c["id"].replace("_", " ") in cats_lower]

    return {
        "code": p.get("code", code),
        "product_name": p.get("product_name") or None,
        "brands": p.get("brands") or None,
        "quantity": p.get("quantity") or None,
        "image_url": p.get("image_front_url") or p.get("image_url") or None,
        "lang": p.get("lang"),
        "ingredients_text": p.get("ingredients_text") or None,
        "ingredients_tags": p.get("ingredients_tags") or [],
        "allergens_tags": p.get("allergens_tags") or [],
        "traces_tags": p.get("traces_tags") or [],
        "categories_tags_en": cats,
        "nutriments": flat,
        "quality": _quality_payload(pd.Series(flat)),
        "matched_categories": matched,
        "lookup_seconds": round(time.perf_counter() - started, 2),
        "source_url": f"https://world.openfoodfacts.org/product/{code}",
    }


@app.get("/api/ingredient-check")
def ingredient_check(code: str, avoid: str, allow_parser: bool = True) -> dict[str, Any]:
    """Does this product contain `avoid`? Reports *how* it was established,
    and says 'unknown' rather than guessing when evidence is missing.

    Evidence is tried in order of reliability (see docs/DECISIONS.md #7):
      1. OFF's normalized tags -- language-independent, already computed
      2. raw ingredient text    -- English substring match, can miss languages
      3. the LLM parser         -- only when text exists but tags do not
    The parser is never called when tags already answer the question, which
    is the overwhelming majority of products that have any text at all."""
    data = product(code)
    tags = data["ingredients_tags"]
    by_tags = excludes_ingredient_by_tags(tags, avoid) if tags else None
    if by_tags is not None:
        return {"status": "absent" if by_tags else "present", "evidence": "tags",
                "detail": "Matched against Open Food Facts' language-independent "
                          "ingredient tags."}

    text = data["ingredients_text"]
    if not text:
        return {"status": "unknown", "evidence": "none",
                "detail": "This product has no ingredient tags and no ingredient "
                          "text, so presence cannot be established either way."}

    # Tags are missing but text exists -- the one case where parsing adds
    # something the database does not already provide.
    if allow_parser:
        parsed = _try_parse(text, code)
        if parsed is not None:
            names = [i["name"].lower() for i in parsed["ingredients"]]
            hit = any(avoid.lower() in n or n in avoid.lower() for n in names)
            return {"status": "present" if hit else "absent", "evidence": "parser",
                    "detail": f"No ingredient tags available, so the label text was "
                              f"parsed into {len(names)} structured ingredients and "
                              f"matched against those.",
                    "parsed_ingredients": names}

    absent = excludes_ingredient(text, avoid)
    return {"status": "absent" if absent else "present", "evidence": "text",
            "detail": "Matched against raw ingredient text only. This is an "
                      "English substring match and can miss other languages."}


@lru_cache(maxsize=256)
def _try_parse(text: str, code: str) -> Optional[dict]:
    """Run the LLM parser on label text, returning None on any failure.

    Deliberately defensive: the parser is optional infrastructure. A missing
    GROQ_API_KEY, an unreachable provider, a rate limit, or output that fails
    schema validation must all degrade to the text matcher rather than break
    the request. Results are cached per barcode so a product is parsed once."""
    try:
        from parse_ingredients import build_client, parse_one
    except Exception:
        return None
    import os
    if not os.environ.get("GROQ_API_KEY"):
        return None
    try:
        result = parse_one(build_client(), code, text)
    except Exception:
        return None
    if not result.is_parseable or not result.ingredients:
        return None
    return result.model_dump()


@app.get("/api/parser-status")
def parser_status() -> dict[str, Any]:
    """Whether the optional parser fallback is available. The app is fully
    usable when it is not."""
    import os
    configured = bool(os.environ.get("GROQ_API_KEY"))
    try:
        import instructor, groq  # noqa: F401
        installed = True
    except Exception:
        installed = False
    return {"available": configured and installed, "credentials": configured,
            "libraries": installed,
            "role": "Fallback only -- used when a product has ingredient text but "
                    "no normalized tags. Never used for ranking."}


@app.post("/api/recommend")
def recommendations(req: RecommendRequest) -> dict[str, Any]:
    if req.goal not in GOAL_CONFIG:
        raise HTTPException(400, f"Unknown goal. Supported: {list(GOAL_CONFIG)}")
    label = req.category.replace("_", " ").capitalize()
    try:
        df = _category(label)
    except FileNotFoundError:
        raise HTTPException(404, f"No local data for category '{req.category}'.")

    cfg = GOAL_CONFIG[req.goal]
    driver = cfg["driver_field"]

    if df[df["code"] == req.code].empty:
        # The scanned product may be absent from the local snapshot (OFF
        # stores some products under untranslated category slugs, ~5%).
        raise HTTPException(
            422,
            f"Product {req.code} is not in the local '{label}' dataset, so it "
            f"cannot be compared against it. This affects roughly 5% of "
            f"products -- see docs/KNOWN_ISSUES.md.")

    try:
        results, demoted = recommend_detailed(
            df, req.code, req.avoid_ingredient or NO_INGREDIENT_FILTER,
            req.goal, top_n=req.top_n, category_label=label)
    except ValueError as e:
        raise HTTPException(422, str(e))

    original = df[df["code"] == req.code].iloc[0]
    orig_value = _clean(original[driver])
    by_code = df.set_index("code")

    def item(r) -> dict[str, Any]:
        row = by_code.loc[r.candidate_code]
        if isinstance(row, pd.DataFrame):
            row = row.iloc[0]
        return {
            "code": r.candidate_code,
            "product_name": _clean(r.candidate_name),
            "brands": _clean(row.get("brands")),
            "driver_value": _clean(r.candidate_value),
            "driver_band": traffic_light(req.goal, r.candidate_value),
            "improvement_pct": _clean(r.improvement_pct),
            "reasons": r.reasons,
            "taste_similarity": r.taste_similarity,
            "needs_verification": r.needs_verification,
            "exclusion_unverified": r.exclusion_unverified,
            # Nutrients outside the selected goal on which this product is
            # 'high' or unverifiable. The product is still offered -- these
            # are shown as a warning and sort it below the clean candidates,
            # rather than being filtered out of sight.
            "off_goal_risks": r.off_goal_risks,
            "has_off_goal_risk": r.has_off_goal_risk,
            "verified_by": _clean(row.get("verified_by")) or "text",
            "nutriments": {f: _clean(row.get(f)) for f in NUTRIENT_FIELDS},
            "serving": _serving_payload(row),
            "quality": _quality_payload(row),
            "source_url": f"https://world.openfoodfacts.org/product/{r.candidate_code}",
        }

    items = [item(r) for r in results]

    return {
        "goal": req.goal,
        "driver_field": driver,
        "driver_label": cfg["driver_label"],
        "daily_budget_g": cfg["daily_budget_g"],
        "daily_budget_source": cfg["daily_budget_source"],
        "original": {
            "code": req.code,
            "product_name": _clean(original.get("product_name")),
            "driver_value": orig_value,
            "driver_band": traffic_light(req.goal, orig_value),
            "serving": _serving_payload(original),
            "quality": _quality_payload(original),
        },
        "category": {"id": req.category, "label": label, "searched": len(df)},
        "count": len(items),
        "results": items,
        # What off-goal demotion pushed below the visible list. Without this
        # the warning is unreachable: demoted candidates sort behind every
        # clean one and never reach top_n, whose ceiling is 20.
        "demoted": {
            "total": demoted["total"],
            "reasons": demoted["reasons"],
            "examples": [item(r) for r in demoted["examples"]],
        },
    }


if WEB_DIR.exists():
    app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

    @app.get("/")
    def index():
        return FileResponse(WEB_DIR / "index.html")
