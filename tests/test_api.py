"""API tests with mocked Open Food Facts responses.

Mocked on purpose: these must pass with no internet and must not depend on
OFF being up or a product's data staying unchanged.
"""
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

fastapi_testclient = pytest.importorskip("fastapi.testclient")
import requests  # noqa: E402

from api import app  # noqa: E402

client = fastapi_testclient.TestClient(app)


class FakeResponse:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        if self._payload is None:
            raise ValueError("malformed")
        return self._payload


NUTELLA = {
    "status": 1,
    "product": {
        "code": "3017620425035", "product_name": "Nutella", "brands": "Ferrero",
        "lang": "fr", "image_front_url": "https://example.test/n.jpg",
        "ingredients_text": "Sucre, huile de palme, NOISETTES 13%",
        "ingredients_tags": ["en:sugar", "en:palm-oil", "en:hazelnut"],
        "allergens_tags": ["en:milk", "en:nuts"], "traces_tags": [],
        "categories_tags_en": ["Chocolate spreads", "Spreads"],
        "nutriments": {"sugars_100g": 56.3, "salt_100g": 0.107, "sodium_100g": 0.0428,
                       "saturated-fat_100g": 10.6, "energy-kcal_100g": 539, "proteins_100g": 6.3},
    },
}


def mock_off(payload, status=200):
    return patch("api.requests.get", return_value=FakeResponse(payload, status))


# ---- basic endpoints, no network ----

def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_goals_expose_their_source():
    data = client.get("/api/goals").json()["goals"]
    assert {g["id"] for g in data} == {"hypertension", "diabetes", "cardiovascular"}
    # every goal must name the guideline it came from, not just a number
    assert all(g["source"] and g["daily_budget_g"] > 0 for g in data)


def test_categories_listed():
    assert isinstance(client.get("/api/categories").json()["categories"], list)


def test_parser_status_reports_availability():
    body = client.get("/api/parser-status").json()
    assert set(body) >= {"available", "credentials", "libraries", "role"}


# ---- product lookup ----

def test_product_lookup_success():
    with mock_off(NUTELLA):
        body = client.get("/api/product/3017620425035").json()
    assert body["product_name"] == "Nutella"
    assert body["nutriments"]["sugars_100g"] == 56.3
    assert any(c["id"] == "chocolate_spreads" for c in body["matched_categories"])


def test_invalid_barcode_rejected_without_calling_off():
    with patch("api.requests.get") as g:
        assert client.get("/api/product/not-a-barcode").status_code == 400
        g.assert_not_called()


def test_unknown_product_is_404():
    with mock_off({"status": 0, "product": None}):
        assert client.get("/api/product/0000000000999").status_code == 404


def test_timeout_is_reported_as_504():
    with patch("api.requests.get", side_effect=requests.Timeout):
        r = client.get("/api/product/3017620425035")
    assert r.status_code == 504 and "did not respond" in r.json()["detail"]


def test_connection_failure_is_502():
    with patch("api.requests.get", side_effect=requests.ConnectionError):
        assert client.get("/api/product/3017620425035").status_code == 502


def test_malformed_response_is_502():
    with mock_off(None):
        assert client.get("/api/product/3017620425035").status_code == 502


def test_missing_nutrients_are_null_not_zero():
    """A missing value must never be presented as a measured 0."""
    payload = {"status": 1, "product": {**NUTELLA["product"], "nutriments": {}}}
    with mock_off(payload):
        body = client.get("/api/product/3017620425035").json()
    assert body["nutriments"]["sugars_100g"] is None


# ---- ingredient checking ----

def test_ingredient_present_via_tags():
    with mock_off(NUTELLA):
        body = client.get("/api/ingredient-check",
                          params={"code": "3017620425035", "avoid": "palm oil"}).json()
    assert body["status"] == "present" and body["evidence"] == "tags"


def test_ingredient_absent_via_tags():
    with mock_off(NUTELLA):
        body = client.get("/api/ingredient-check",
                          params={"code": "3017620425035", "avoid": "soy"}).json()
    assert body["status"] == "absent" and body["evidence"] == "tags"


def test_no_evidence_returns_unknown_not_absent():
    """The safety-critical case: no tags and no text must never be reported
    as 'does not contain'."""
    payload = {"status": 1, "product": {**NUTELLA["product"],
                                        "ingredients_tags": [], "ingredients_text": ""}}
    with mock_off(payload):
        body = client.get("/api/ingredient-check",
                          params={"code": "3017620425035", "avoid": "palm oil"}).json()
    assert body["status"] == "unknown"


def test_falls_back_to_text_when_parser_unavailable():
    payload = {"status": 1, "product": {**NUTELLA["product"], "ingredients_tags": []}}
    with mock_off(payload), patch("api._try_parse", return_value=None):
        body = client.get("/api/ingredient-check",
                          params={"code": "3017620425035", "avoid": "palme"}).json()
    assert body["evidence"] == "text" and body["status"] == "present"


def test_parser_used_only_when_tags_missing():
    """With tags present the parser must not be called at all -- it would be
    a wasted LLM call on a question already answered."""
    with mock_off(NUTELLA), patch("api._try_parse") as p:
        client.get("/api/ingredient-check",
                   params={"code": "3017620425035", "avoid": "palm oil"})
        p.assert_not_called()


# ---- recommendations ----

def test_recommend_rejects_unknown_goal():
    r = client.post("/api/recommend", json={"code": "x", "category": "vegetable_oils",
                                            "goal": "not-a-goal"})
    assert r.status_code == 400


def test_recommend_unknown_category_is_404():
    r = client.post("/api/recommend", json={"code": "0001200000005",
                                            "category": "nonexistent", "goal": "diabetes"})
    assert r.status_code == 404


def test_recommend_product_missing_locally_explains_itself():
    """The ~5% gap must produce an explanation, not a wrong answer."""
    r = client.post("/api/recommend", json={"code": "9999999999999",
                                            "category": "vegetable_oils", "goal": "diabetes"})
    assert r.status_code == 422 and "not in the local" in r.json()["detail"]


def test_recommend_returns_real_results_and_excludes_bad_records():
    r = client.post("/api/recommend", json={
        "code": "0001200000005", "category": "vegetable_oils",
        "goal": "cardiovascular", "avoid_ingredient": "palm oil", "top_n": 5})
    if r.status_code == 404:
        pytest.skip("category data not built")
    assert r.status_code == 200
    body = r.json()
    codes = {x["code"] for x in body["results"]}
    assert "8436542190787" not in codes   # 0g fat / 900 kcal coconut oil
    assert "0041220414789" not in codes   # all-zero record
    assert body["original"]["code"] not in codes
    assert body["daily_budget_source"]
    for item in body["results"]:
        assert item["reasons"]
