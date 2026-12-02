import json
import requests
import os
import tempfile
import time
from pathlib import Path

import pytest

import app as dealit


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(dealit, "DB_PATH", tmp_path / "test.sqlite3")
    dealit.init_db()
    dealit.app.config.update(TESTING=True)
    with dealit.app.test_client() as test_client:
        yield test_client


def test_home_renders_brand_and_accessibility_basics(client):
    response = client.get("/")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Deal-It" in body
    assert 'href="#main-content"' in body
    assert 'id="work-monitor"' in body
    assert "Try a sample comparison" in body


def test_health_reports_retail_domains(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.get_json()
    assert data["ok"] is True
    assert data["store_domains"] >= 8
    assert data["db_ready"] is True


def test_price_parser_handles_inr_formats():
    assert dealit.extract_price("Deal price ₹24,999 with bank offer") == 24999.0
    assert dealit.extract_price("Rs. 1,499 only") == 1499.0
    assert dealit.extract_price("INR 1,05,000") == 105000.0
    assert dealit.extract_price("No price available") is None


def test_rating_and_review_parser():
    assert dealit.extract_rating("Rated 4.5 out of 5 stars") == 4.5
    assert dealit.extract_rating("customer score not provided") is None
    assert dealit.extract_review_count("3.2k ratings") == 3200
    assert dealit.extract_review_count("12,540 reviews") == 12540


def test_normalizer_keeps_only_supported_retailers_and_deduplicates():
    normalized = dealit.normalize_results([
        {"title": "Item one", "url": "https://www.amazon.in/a", "merchant": "Amazon India", "price": 100},
        {"title": "Item one duplicate", "url": "https://www.amazon.in/a?ref=two", "merchant": "Amazon India"},
        {"title": "Not a retailer", "url": "https://example.com/item", "merchant": "Other"},
    ])
    assert len(normalized) == 1
    assert normalized[0]["merchant"] == "Amazon India"
    assert normalized[0]["product_id"]


def test_external_and_local_urls_are_not_fetched_as_product_pages(monkeypatch):
    def nope(*args, **kwargs):
        raise AssertionError("HTTP should not be called for an unsupported domain")
    monkeypatch.setattr(dealit.HTTP, "get", nope)
    assert dealit.extract_product_page("https://example.com/product") is None
    assert dealit.safe_retail_url("http://127.0.0.1:8080/") is False


def test_demo_endpoint_marks_data_as_illustrative(client):
    response = client.post("/api/demo", json={"query": "running shoes"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["is_demo"] is True
    assert "fictional" in data["data_notice"].lower() or "illustrative" in data["data_notice"].lower()
    assert data["products"]
    assert all(p["demo"] for p in data["products"])
    assert all(p["price"] is not None for p in data["products"])


def test_sample_price_history_is_marked_as_demo(client):
    response = client.get("/api/product/demo-phone-a/history")
    assert response.status_code == 200
    data = response.get_json()
    assert data["is_demo"] is True
    assert len(data["points"]) >= 4
    assert "not observed" in data["notice"].lower()


def test_search_start_requires_query_or_image(client):
    response = client.post("/api/search/start", json={"query": "   "})
    assert response.status_code == 400
    assert "product" in response.get_json()["error"].lower()


def test_bad_image_mime_is_rejected(client):
    response = client.post("/api/search/start", data={"query": "phone", "image": ( __import__('io').BytesIO(b"not an image"), "text.txt", "text/plain")}, content_type="multipart/form-data")
    assert response.status_code == 400


def test_saved_list_starts_empty_and_clear_endpoint_works(client):
    assert client.get("/api/saved").get_json()["items"] == []
    response = client.post("/api/local-data/clear")
    assert response.status_code == 200
    assert response.get_json()["ok"] is True


def test_save_demo_or_untracked_listing_is_rejected(client):
    response = client.post("/api/saved", json={"product": {"product_id": "demo-phone-a", "demo": True}})
    assert response.status_code == 400


def test_url_product_intent_keeps_title_for_comparison(monkeypatch, tmp_path):
    # Exercise the worker without any public web request.
    monkeypatch.setattr(dealit, "DB_PATH", tmp_path / "worker.sqlite3")
    dealit.init_db()
    monkeypatch.setattr(dealit, "safe_retail_url", lambda url: True)
    monkeypatch.setattr(dealit, "extract_product_page", lambda url: {
        "title": "Example Phone Model", "url": url, "merchant": "Amazon India", "domain": "amazon.in",
        "snippet": "sample page description", "price": 12000, "rating": None, "review_count": None,
        "image": None, "data_source": "test fixture", "demo": False, "product_id": "test-id"
    })
    monkeypatch.setattr(dealit, "search_marketplaces", lambda query, progress=None: ([{
        "title":"Example Phone Model on Flipkart", "url":"https://www.flipkart.com/example", "merchant":"Flipkart",
        "domain":"flipkart.com", "snippet":"", "price":11500, "rating":4.2, "review_count":100,
        "product_id":"test-2", "demo":False, "data_source":"fixture"
    }], "test search", 1))
    job_id = "worker-test"
    steps = [{"key": k, "label": k, "state": "pending", "detail": ""} for k in ["prompt","image","url","intent","search","normalize","rank","history","summary"]]
    with dealit._jobs_lock:
        dealit._jobs[job_id] = {"id":job_id,"status":"running","steps":steps,"result":None,"error":None,"created_at":time.time(),"updated_at":time.time()}
    dealit._process_job(job_id, "https://www.amazon.in/example", None, None)
    with dealit._jobs_lock:
        result = dealit._jobs[job_id]
    assert result["status"] == "done"
    assert result["result"]["products"]
    assert "Example Phone Model" in result["result"]["query"]


def test_dataset_import_is_searchable_and_not_marked_as_live(client, tmp_path):
    import io
    csv_text = (
        "title,brand,category,merchant,price,rating,review_count,description,reviews\n"
        '"Northstar Demo Phone",Northstar,phone,"Local research set",21999,4.5,1200,"Good battery test record","Battery lasts well || Camera is great || Phone overheats"\n'
    )
    response = client.post("/api/dataset/import", data={"dataset": (io.BytesIO(csv_text.encode()), "products.csv", "text/csv")}, content_type="multipart/form-data")
    assert response.status_code == 200, response.get_json()
    assert response.get_json()["imported"] == 1
    matches = dealit.search_local_dataset("Northstar demo phone")
    assert len(matches) == 1
    assert matches[0]["user_dataset"] is True
    assert matches[0]["price"] == 21999
    assert matches[0]["reviews"]
    assert matches[0]["product_id"].startswith("dataset-")


def test_dataset_status_and_clear(client):
    import io
    body = b'{"products":[{"title":"Sample Monitor","category":"monitor","price":1000}]}'
    response = client.post("/api/dataset/import", data={"dataset": (io.BytesIO(body), "catalog.json", "application/json")}, content_type="multipart/form-data")
    assert response.status_code == 200
    assert client.get("/api/dataset").get_json()["count"] == 1
    assert client.delete("/api/dataset").get_json()["ok"] is True
    assert client.get("/api/dataset").get_json()["count"] == 0


def test_serper_shopping_parser_keeps_only_supported_retailers(monkeypatch):
    monkeypatch.setattr(dealit, "SERPER_API_KEY", "test-key")

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"shopping": [
                {"title": "Example Phone 128GB", "link": "https://www.amazon.in/example-phone", "price": "₹24,999", "rating": 4.5, "ratingCount": 1234, "source": "Amazon India"},
                {"title": "Unsupported listing", "link": "https://example.com/product", "price": "₹1,000"},
            ]}

    monkeypatch.setattr(dealit.HTTP, "post", lambda *args, **kwargs: FakeResponse())
    results = dealit.serper_shopping_search("phone under 30000")
    assert len(results) == 1
    assert results[0]["merchant"] == "Amazon India"
    assert results[0]["price"] == 24999
    assert results[0]["rating"] == 4.5
    assert results[0]["review_count"] == 1234


def test_public_search_fallback_uses_bing_before_duckduckgo(monkeypatch):
    monkeypatch.setattr(dealit, "SERPER_API_KEY", "")
    monkeypatch.setattr(dealit, "SERPAPI_API_KEY", "")
    monkeypatch.setattr(dealit, "TAVILY_API_KEY", "")
    monkeypatch.setattr(dealit, "bing_search", lambda query, domain=None, max_results=5: [
        {"title": "Example phone listing", "url": "https://www.amazon.in/example-phone", "merchant": "Amazon India", "domain": "amazon.in", "snippet": "", "price": 24999, "rating": None, "review_count": None, "data_source": "test fixture", "demo": False}
    ])
    monkeypatch.setattr(dealit, "ddg_search", lambda *args, **kwargs: pytest.fail("DuckDuckGo should not run when Bing returns a listing"))
    products, source, attempts = dealit.search_marketplaces("phone under 30000")
    assert products
    assert products[0]["merchant"] == "Amazon India"
    assert "Bing" in source
    assert attempts > 0


def test_home_has_one_search_box_history_and_themes_only(client):
    response = client.get("/")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert 'id="composer-card"' in body
    assert 'id="search-form"' in body
    assert body.count('id="query-input"') == 1
    assert 'id="local-ai-form"' not in body
    assert 'id="global-search-form"' not in body
    assert 'data-view="history"' in body
    assert 'data-view="themes"' in body
    assert 'data-view="compare"' not in body
    assert 'data-view="deals"' not in body
    assert 'id="settings-view"' not in body
    assert 'id="dataset-file"' not in body
    assert 'data-palette="lavender"' in body
    assert 'data-palette="rose"' in body


def test_gemini_request_sends_key_in_header_and_search_tool_in_body(monkeypatch):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "test-only-secret")
    monkeypatch.setattr(dealit, "GEMINI_MODEL", "gemini-test-model")
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "Grounded response."}]},
                                      "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://www.amazon.in/dp/example", "title": "Example listing"}}]}}]}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)
        return FakeResponse()

    monkeypatch.setattr(dealit.HTTP, "post", fake_post)
    result = dealit.gemini_request("shopping assistant", "find a phone", use_google_search=True)
    assert result["text"] == "Grounded response."
    assert result["grounding_chunks"][0]["web"]["uri"].startswith("https://www.amazon.in/")
    assert captured["url"].endswith("/models/gemini-test-model:generateContent")
    assert captured["headers"]["x-goog-api-key"] == "test-only-secret"
    assert captured["json"]["tools"] == [{"google_search": {}}]
    assert "test-only-secret" not in json.dumps(captured["json"])


def test_gemini_http_error_is_explained_without_leaking_key(monkeypatch):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "test-only-secret")
    monkeypatch.setattr(dealit, "GEMINI_MODEL", "gemini-3.8-flash")

    class FakeResponse:
        status_code = 403
        text = '{"error":{"message":"API key not valid"}}'
        def json(self):
            return {"error": {"message": "API key not valid"}}
        def raise_for_status(self):
            raise requests.HTTPError("403 Client Error", response=self)

    monkeypatch.setattr(dealit.HTTP, "post", lambda *args, **kwargs: FakeResponse())
    dealit.GEMINI_LAST_ERROR = ""
    result = dealit.gemini_request("system", "query")
    assert result is None
    assert "HTTP 403" in dealit.GEMINI_LAST_ERROR
    assert "API key" in dealit.GEMINI_LAST_ERROR
    assert "test-only-secret" not in dealit.GEMINI_LAST_ERROR


def test_gemini_grounded_search_keeps_only_allowlisted_product_sources(monkeypatch):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "test-only-secret")
    monkeypatch.setattr(dealit, "safe_retail_url", lambda url: True)
    monkeypatch.setattr(dealit, "gemini_request", lambda *args, **kwargs: {
        "text": "Results",
        "grounding_chunks": [
            {"web": {"uri": "https://www.amazon.in/dp/example-phone", "title": "Example Phone 128GB"}},
            {"web": {"uri": "https://shop-not-real.example/product", "title": "Unsupported store"}},
            {"web": {"uri": "https://www.amazon.in/s?k=example-phone", "title": "Generic search page"}},
        ],
    })

    def fake_page(url):
        return {
            "title": "Example Phone 128GB", "url": url, "merchant": "Amazon India", "domain": "amazon.in",
            "snippet": "Price ₹19,999", "price": 19999, "rating": 4.4, "review_count": 1200,
            "image": None, "data_source": "test fixture", "demo": False,
        }

    monkeypatch.setattr(dealit, "extract_product_page", fake_page)
    results = dealit.gemini_grounded_search("phone under ₹20,000")
    assert len(results) == 1
    assert results[0]["url"] == "https://www.amazon.in/dp/example-phone"
    assert results[0]["price"] == 19999



def test_local_ai_chat_endpoint_uses_local_assistant(monkeypatch, client):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "")
    monkeypatch.setattr(dealit, "local_ai_chat", lambda question, context=None: "Compare battery life, software support, and warranty.")
    response = client.post("/api/assistant/chat", json={"message": "What matters in a phone?", "products": []})
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["provider"] == "Ollama local"
    assert "battery life" in payload["answer"]


def test_local_ai_chat_rejects_empty_question(client):
    response = client.post("/api/assistant/chat", json={"message": "   "})
    assert response.status_code == 400


def test_hard_budget_excludes_over_budget_and_unknown_prices():
    products = [
        {"title": "Budget item", "price": 499},
        {"title": "Too expensive", "price": 799},
        {"title": "No surfaced price", "price": None},
        {"title": "Imported reference", "price": 250, "user_dataset": True},
    ]
    visible, over_budget, unknown_price = dealit.enforce_budget(products, 500)
    assert [item["title"] for item in visible] == ["Budget item", "Imported reference"]
    assert over_budget == 1
    assert unknown_price == 1
    assert all(item["price"] <= 500 for item in visible)


def test_budget_parser_handles_small_budgets_and_thousands():
    assert dealit.budget_from_query("pants under ₹500") == 500
    assert dealit.budget_from_query("pants under 500rs") == 500
    assert dealit.budget_from_query("pants under Rs. 500") == 500
    assert dealit.budget_from_query("shirts below 1.5k") == 1500
    assert dealit.budget_from_query("phone within INR 30,000") == 30000
    assert dealit.budget_from_query("saree under 1.2 lakh") == 120000
    assert dealit.budget_from_query("items under ₹99") == 99
    assert dealit.budget_from_query("show me some shirts") is None



def test_normalizer_preserves_distinct_per_product_store_search_links():
    products = dealit.normalize_results([
        {"title": "Phone A", "url": "https://www.amazon.in/s?k=Phone+A", "url_kind": "store_search", "merchant": "Amazon India", "price": 12999},
        {"title": "Phone B", "url": "https://www.amazon.in/s?k=Phone+B", "url_kind": "store_search", "merchant": "Amazon India", "price": 14999},
    ])
    assert len(products) == 2
    assert {p["title"] for p in products} == {"Phone A", "Phone B"}


def test_grounded_candidate_search_only_uses_prices_with_grounded_evidence(monkeypatch):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(dealit, "safe_retail_url", lambda url: True)
    monkeypatch.setattr(dealit, "gemini_request", lambda *args, **kwargs: {
        "text": json.dumps({"items": [
            {"title": "Example Phone A", "price_inr": 24999,
             "price_source_url": "https://www.gadgets360.com/mobiles/example-a-price-in-india", 
             "rating_out_of_5": 4.4, "review_count": 100,
             "rating_source_url": "https://www.gadgets360.com/mobiles/example-a-price-in-india",
             "retailer_name": "Amazon India", "retailer_product_url": "", "reason": "Strong chipset"},
            {"title": "Example Phone B", "price_inr": 19999,
             "price_source_url": "https://unverified.example/phone-b", 
             "rating_out_of_5": 4.9, "review_count": 999,
             "rating_source_url": "https://unverified.example/phone-b",
             "retailer_name": "Amazon India", "retailer_product_url": "", "reason": "Unverified result"},
        ]}),
        "grounding_chunks": [
            {"web": {"uri": "https://www.gadgets360.com/mobiles/example-a-price-in-india", "title": "Example Phone A Price in India"}},
        ],
    })
    products = dealit.gemini_grounded_candidate_search("best phone under 30000")
    assert len(products) == 2
    by_title = {p["title"]: p for p in products}
    assert by_title["Example Phone A"]["price"] == 24999
    assert by_title["Example Phone A"]["price_source_url"].startswith("https://www.gadgets360.com/")
    assert by_title["Example Phone B"]["price"] is None
    assert by_title["Example Phone B"]["rating"] is None
    assert by_title["Example Phone A"]["url_kind"] == "store_search"
    assert "Example+Phone+A" in by_title["Example Phone A"]["url"]


def test_marketplace_search_uses_grounded_candidates_when_public_search_is_empty(monkeypatch):
    monkeypatch.setattr(dealit, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(dealit, "SERPER_API_KEY", "")
    monkeypatch.setattr(dealit, "SERPAPI_API_KEY", "")
    monkeypatch.setattr(dealit, "TAVILY_API_KEY", "")
    monkeypatch.setattr(dealit, "gemini_grounded_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(dealit, "bing_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(dealit, "ddg_search", lambda *args, **kwargs: [])
    monkeypatch.setattr(dealit, "gemini_grounded_candidate_search", lambda *args, **kwargs: [
        {"title": "Example Phone A", "url": "https://www.amazon.in/s?k=Example+Phone+A", "url_kind": "store_search", "merchant": "Amazon India", "price": 24999, "rating": 4.4, "review_count": 100, "demo": False},
        {"title": "Example Phone B", "url": "https://www.amazon.in/s?k=Example+Phone+B", "url_kind": "store_search", "merchant": "Amazon India", "price": 27999, "rating": 4.5, "review_count": 130, "demo": False},
    ])
    products, source, attempts = dealit.search_marketplaces("best phone under 30000")
    assert len(products) == 2
    assert "grounded" in source.lower()
    assert any("Example+Phone+A" in p["url"] for p in products)
    assert any("Example+Phone+B" in p["url"] for p in products)
    assert attempts >= 2


def test_empty_state_store_links_are_category_relevant():
    phone_links = dealit.marketplace_links("high-performance smartphone under 35000 rupees")
    phone_names = {item["name"] for item in phone_links}
    assert {"Amazon India", "Flipkart", "Croma", "Reliance Digital"}.issubset(phone_names)
    assert "Myntra" not in phone_names
    assert "Nykaa" not in phone_names
    clothing_names = {item["name"] for item in dealit.marketplace_links("black pants under 500rs")}
    assert {"Amazon India", "Flipkart", "Myntra", "AJIO"}.issubset(clothing_names)


def test_guide_reported_prices_do_not_enter_live_price_history(client):
    products = [
        {"title": "Phone A", "merchant": "Amazon India", "url": "https://www.amazon.in/s?k=Phone+A",
         "price": 24999, "product_id": "phone-a", "demo": False, "source_reported_price": True},
        {"title": "Phone B", "merchant": "Amazon India", "url": "https://www.amazon.in/dp/phone-b",
         "price": 25999, "product_id": "phone-b", "demo": False, "source_reported_price": False},
    ]
    assert dealit.remember_products(products) == 1
    with dealit.db_connect() as conn:
        observed = conn.execute("SELECT product_id, price FROM price_observations ORDER BY product_id").fetchall()
    assert len(observed) == 1
    assert observed[0]["product_id"] == "phone-b"


def test_canonical_evidence_urls_ignore_www_and_trailing_slash():
    assert dealit._canonical_http_url("https://www.91mobiles.com/path/") == "https://91mobiles.com/path"
    assert dealit._canonical_http_url("https://www.gadgets360.com/phone?ref=search") == "https://gadgets360.com/phone"
