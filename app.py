from __future__ import annotations

import base64
import csv
import io
import hashlib
import ipaddress
import json
import logging
import os
import re
import socket
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, unquote, urlparse

import requests
from bs4 import BeautifulSoup
from flask import Flask, jsonify, render_template, request

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)

def load_local_env(path: Path) -> None:
    """Load simple KEY=VALUE lines without requiring a dotenv runtime dependency."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip(); value = value.strip().strip("\"").strip("'")
        if key and key not in os.environ:
            os.environ[key] = value

load_local_env(ROOT / ".env")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger("dealit")
DB_PATH = Path(os.environ.get("DEALIT_DB", str(DATA_DIR / "deallit.sqlite3")))
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
# Last safe diagnostic from a real Gemini request; never contains credentials.
GEMINI_LAST_ERROR = ""
OPENAI_API_KEY = os.environ.get("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini"
OLLAMA_BASE_URL = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip().rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5vl:3b").strip() or "qwen2.5vl:3b"
OLLAMA_VISION_MODEL = os.environ.get("OLLAMA_VISION_MODEL", OLLAMA_MODEL).strip()
OLLAMA_TIMEOUT_SECONDS = int(os.environ.get("OLLAMA_TIMEOUT_SECONDS", "90"))
SERPAPI_API_KEY = os.environ.get("SERPAPI_API_KEY", "").strip()
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "").strip()
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "").strip()
RANKER_URL = os.environ.get("RANKER_URL", "").strip().rstrip("/")
HOST = os.environ.get("DEALIT_HOST", "127.0.0.1")
PORT = int(os.environ.get("DEALIT_PORT", "8787"))

STORES = [
    {"name": "Amazon India", "domain": "amazon.in", "search": "https://www.amazon.in/s?k={q}"},
    {"name": "Flipkart", "domain": "flipkart.com", "search": "https://www.flipkart.com/search?q={q}"},
    {"name": "Myntra", "domain": "myntra.com", "search": "https://www.myntra.com/search?q={q}"},
    {"name": "AJIO", "domain": "ajio.com", "search": "https://www.ajio.com/search/?text={q}"},
    {"name": "Croma", "domain": "croma.com", "search": "https://www.croma.com/searchB?q={q}"},
    {"name": "Reliance Digital", "domain": "reliancedigital.in", "search": "https://www.reliancedigital.in/search?q={q}"},
    {"name": "Tata CLiQ", "domain": "tatacliq.com", "search": "https://www.tatacliq.com/search/?searchCategory=all&text={q}"},
    {"name": "Nykaa", "domain": "nykaa.com", "search": "https://www.nykaa.com/search/result/?q={q}"},
    {"name": "Vijay Sales", "domain": " vijaysales.com".strip(), "search": "https://www.vijaysales.com/search/{q}"},
    {"name": "Snapdeal", "domain": "snapdeal.com", "search": "https://www.snapdeal.com/search?keyword={q}"},
    {"name": "FoneZone", "domain": "fonezone.com", "search": "https://www.fonezone.com/catalogsearch/result/?q={q}"},
    {"name": "Desertcart India", "domain": "desertcart.in", "search": "https://www.desertcart.in/search/{q}"},
]
ALLOWED_DOMAINS = tuple(s["domain"] for s in STORES)
USER_AGENT = "Deal-It/1.0 (local shopping comparison app; contact: local installation)"
HTTP = requests.Session()
HTTP.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-IN,en;q=0.9"})

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()


def utc_now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def db_connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db_connect() as conn:
        conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS products (
            product_id TEXT PRIMARY KEY, title TEXT NOT NULL, merchant TEXT NOT NULL,
            url TEXT NOT NULL, last_price REAL, currency TEXT DEFAULT 'INR',
            last_seen TEXT NOT NULL, data_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS price_observations (
            observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id TEXT NOT NULL, price REAL NOT NULL, captured_at TEXT NOT NULL,
            FOREIGN KEY(product_id) REFERENCES products(product_id)
        );
        CREATE INDEX IF NOT EXISTS idx_prices_product_time ON price_observations(product_id, captured_at);
        CREATE TABLE IF NOT EXISTS saved_products (
            product_id TEXT PRIMARY KEY, saved_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS search_history (
            search_id INTEGER PRIMARY KEY AUTOINCREMENT, query TEXT NOT NULL,
            searched_at TEXT NOT NULL, result_count INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS dataset_products (
            product_id TEXT PRIMARY KEY, title TEXT NOT NULL, brand TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '', merchant TEXT NOT NULL DEFAULT 'Imported dataset',
            domain TEXT NOT NULL DEFAULT '', price REAL, rating REAL, review_count INTEGER,
            description TEXT NOT NULL DEFAULT '', reviews_json TEXT NOT NULL DEFAULT '[]',
            url TEXT NOT NULL DEFAULT '', imported_at TEXT NOT NULL
        );
        """)


def allowed_domain(host: str) -> bool:
    h = (host or "").lower().split(":")[0].strip(".")
    return any(h == d or h.endswith("." + d) for d in ALLOWED_DOMAINS)


def safe_retail_url(url: str) -> bool:
    try:
        p = urlparse(url.strip())
        if p.scheme not in ("http", "https") or not p.hostname or not allowed_domain(p.hostname):
            return False
        if p.username or p.password:
            return False
        try:
            ips = [ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(p.hostname, p.port or (443 if p.scheme == "https" else 80))]
            if not ips or any(not ip.is_global for ip in ips):
                return False
        except (OSError, ValueError):
            # DNS can be unavailable while offline. Only known retailer domains are accepted.
            return True
        return True
    except Exception:
        return False


def clean_text(s: str | None, limit: int = 500) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def extract_price(text: str) -> float | None:
    if not text:
        return None
    patterns = [
        r"(?:₹|INR\s*|Rs\.?\s*)([0-9][0-9,]*(?:\.\d{1,2})?)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, flags=re.I)
        if m:
            try:
                value = float(m.group(1).replace(",", ""))
                if 1 <= value <= 100000000:
                    return value
            except ValueError:
                pass
    return None


def extract_rating(text: str) -> float | None:
    if not text:
        return None
    patterns = [r"\b([1-5](?:\.\d{1,2})?)\s*(?:out of 5|/\s*5|stars?\b)"]
    for pattern in patterns:
        m = re.search(pattern, text, flags=re.I)
        if m:
            try:
                value = float(m.group(1))
                if 0 <= value <= 5:
                    return value
            except ValueError:
                pass
    return None


def parse_count_value(value) -> int | None:
    """Parse numeric review counts from APIs, including abbreviated 1.2K/3.4M values."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value >= 0 else None
    text = str(value).strip().lower().replace(",", "").replace(" ", "")
    match = re.fullmatch(r"(\d+(?:\.\d+)?)([km]?)", text)
    if not match:
        return None
    number = float(match.group(1))
    multiplier = {"": 1, "k": 1_000, "m": 1_000_000}[match.group(2)]
    return int(number * multiplier)


def extract_review_count(text: str) -> int | None:
    if not text:
        return None
    patterns = [
        r"\b([0-9][0-9,.]*\s*[kK]?)\s+(?:ratings|reviews|customer reviews|global ratings)\b",
        r"\((\d[\d,.]*)\s+(?:ratings|reviews)\)",
    ]
    for pattern in patterns:
        m = re.search(pattern, text, flags=re.I)
        if m:
            try:
                raw = m.group(1).lower().replace(",", "").replace(" ", "")
                mult = 1000 if raw.endswith("k") else 1
                return int(float(raw.rstrip("k")) * mult)
            except ValueError:
                pass
    return None


def merchant_for_url(url: str) -> str:
    host = (urlparse(url).hostname or "").lower()
    for store in STORES:
        if host == store["domain"] or host.endswith("." + store["domain"]):
            return store["name"]
    return host or "Web result"


def product_id(title: str, merchant: str) -> str:
    key = re.sub(r"[^a-z0-9]+", " ", (title + " " + merchant).lower()).strip()
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def marketplace_links(query: str) -> list[dict]:
    """Return retailer searches plus a visual Google Images search for the same query."""
    links = product_store_links(query, query)
    links.append({
        "name": "Google Images", "domain": "google.com",
        "url": "https://www.google.com/search?tbm=isch&q=" + quote_plus(clean_text(query, 200)),
    })
    return links


def product_store_links(product_title: str, query_context: str = "", exclude_merchant: str | None = None) -> list[dict]:
    """Create per-model search links for relevant large Indian stores, not links for the user's full sentence."""
    context = (query_context + " " + product_title).lower()
    if re.search(r"\b(phone|mobile|smartphone|iphone|android|laptop|tablet|monitor|camera|headphone|earbud|electronics)\b", context):
        preferred = ("Amazon India", "Flipkart", "Croma", "Reliance Digital", "Vijay Sales")
    elif re.search(r"\b(pants?|jeans|shirt|dress|clothing|kurta|saree|fashion|shoes|sneakers|apparel)\b", context):
        preferred = ("Amazon India", "Flipkart", "Myntra", "AJIO")
    elif re.search(r"\b(makeup|beauty|skincare|cosmetic|perfume|nykaa)\b", context):
        preferred = ("Amazon India", "Flipkart", "Nykaa", "Myntra")
    else:
        preferred = ("Amazon India", "Flipkart", "Croma", "Reliance Digital")
    q = quote_plus(clean_text(product_title, 200) or "shopping")
    excluded = (exclude_merchant or "").lower()
    links = []
    for name in preferred:
        if excluded and (name.lower() == excluded or (name == "Amazon India" and excluded == "amazon")):
            continue
        store = next((entry for entry in STORES if entry["name"] == name), None)
        if store:
            links.append({"name": name, "domain": store["domain"], "url": store["search"].format(q=q)})
    return links


def ddg_search(query: str, domain: str | None = None, max_results: int = 5) -> list[dict]:
    q = f"site:{domain} {query}" if domain else query
    response = HTTP.get(
        "https://html.duckduckgo.com/html/",
        params={"q": q},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36", "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"},
        timeout=(3, 6),
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    found: list[dict] = []
    for row in soup.select(".result"):
        a = row.select_one("a.result__a")
        if not a:
            continue
        href = a.get("href", "").strip()
        p = urlparse(href)
        if "duckduckgo.com" in (p.hostname or ""):
            target = parse_qs(p.query).get("uddg", [""])[0]
            if target:
                href = unquote(target)
        if not href.startswith("http") or not allowed_domain(urlparse(href).hostname or ""):
            continue
        title = clean_text(a.get_text(" ", strip=True), 250)
        snippet_el = row.select_one(".result__snippet")
        snippet = clean_text(snippet_el.get_text(" ", strip=True) if snippet_el else "", 600)
        if not title:
            continue
        blend = title + " " + snippet
        found.append({
            "title": title,
            "url": href,
            "merchant": merchant_for_url(href),
            "domain": (urlparse(href).hostname or "").lower().removeprefix("www."),
            "snippet": snippet,
            "price": extract_price(blend),
            "rating": extract_rating(blend),
            "review_count": extract_review_count(blend),
            "image": None,
            "data_source": "DuckDuckGo web search snippet",
            "demo": False,
        })
        if len(found) >= max_results:
            break
    return found


def serper_shopping_search(query: str) -> list[dict]:
    """Retrieve Google Shopping listings through the Serper API when configured."""
    response = HTTP.post(
        "https://google.serper.dev/shopping",
        headers={"X-API-KEY": SERPER_API_KEY, "Content-Type": "application/json"},
        json={"q": query, "gl": "in", "hl": "en", "num": 30},
        timeout=(4, 12),
    )
    response.raise_for_status()
    payload = response.json()
    products: list[dict] = []
    for item in payload.get("shopping", payload.get("shopping_results", [])):
        url = clean_text(item.get("link") or item.get("product_link") or "", 2000)
        if not url.startswith(("http://", "https://")) or not allowed_domain(urlparse(url).hostname or ""):
            continue
        price_raw = item.get("extractedPrice", item.get("price"))
        try:
            price = float(price_raw) if price_raw is not None and isinstance(price_raw, (int, float)) else extract_price(str(price_raw or ""))
        except (ValueError, TypeError):
            price = extract_price(str(price_raw or ""))
        rating_raw = item.get("rating")
        try:
            rating = float(rating_raw) if rating_raw is not None else None
        except (ValueError, TypeError):
            rating = extract_rating(str(rating_raw or ""))
        reviews_raw = item.get("ratingCount", item.get("reviews", item.get("review_count")))
        reviews = parse_count_value(reviews_raw)
        host = urlparse(url).hostname or ""
        products.append({
            "title": clean_text(item.get("title"), 250), "url": url,
            "merchant": merchant_for_url(url), "domain": host.lower().removeprefix("www."),
            "snippet": clean_text(item.get("snippet") or item.get("delivery") or item.get("source") or "", 600),
            "price": price, "rating": rating, "review_count": reviews,
            "image": item.get("imageUrl") or item.get("thumbnail"),
            "data_source": "Google Shopping via Serper", "demo": False,
        })
    return products


def bing_search(query: str, domain: str | None = None, max_results: int = 5) -> list[dict]:
    """Secondary public HTML search fallback; results are kept only for supported retailers."""
    q = f"site:{domain} {query}" if domain else query
    response = HTTP.get(
        "https://www.bing.com/search",
        params={"q": q, "count": max_results, "setlang": "en"},
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"},
        timeout=(3, 6),
    )
    response.raise_for_status()
    soup = BeautifulSoup(response.text, "html.parser")
    found: list[dict] = []
    rows = soup.select("li.b_algo")
    if not rows:
        rows = soup.select(".b_algo")
    for row in rows:
        a = row.select_one("h2 a") or row.select_one("a")
        if not a:
            continue
        href = a.get("href", "").strip()
        if not href.startswith(("http://", "https://")) or not allowed_domain(urlparse(href).hostname or ""):
            continue
        title = clean_text(a.get_text(" ", strip=True), 250)
        snippet_el = row.select_one(".b_caption p") or row.select_one("p")
        snippet = clean_text(snippet_el.get_text(" ", strip=True) if snippet_el else "", 600)
        if not title:
            continue
        blend = title + " " + snippet
        found.append({
            "title": title, "url": href, "merchant": merchant_for_url(href),
            "domain": (urlparse(href).hostname or "").lower().removeprefix("www."),
            "snippet": snippet, "price": extract_price(blend), "rating": extract_rating(blend),
            "review_count": extract_review_count(blend), "image": None,
            "data_source": "Bing public search snippet", "demo": False,
        })
        if len(found) >= max_results:
            break
    return found

def _serpapi_store_for_source(source: str) -> dict | None:
    """Map SerpAPI's retailer label to one of our supported Indian stores."""
    text = clean_text(source, 200).lower().replace("www.", "")
    aliases = {
        "amazon": ("amazon", "amazon.in"),
        "flipkart": ("flipkart",),
        "myntra": ("myntra",),
        "ajio": ("ajio",),
        "croma": ("croma",),
        "reliance digital": ("reliance digital", "reliancedigital"),
        "tata cliq": ("tata cliq", "tatacliq"),
        "nykaa": ("nykaa",),
        "vijay sales": ("vijay sales", "vijaysales"),
        "snapdeal": ("snapdeal",),
        "fonezone": ("fonezone",),
        "desertcart india": ("desertcart.in", "desertcart india", "desertcart"),
    }
    for store in STORES:
        names = aliases.get(store["name"].lower(), (store["name"].lower(), store["domain"].lower()))
        if any(name in text for name in names):
            return store
    return None


def serpapi_search(query: str) -> list[dict]:
    """Retrieve Google Shopping products and retain supported retailer results.

    SerpAPI often returns a Google Shopping product URL rather than a direct retailer
    URL. The app intentionally filters non-retailer domains, so use the source label
    to create a clearly retailer-specific search link when a direct store URL is absent.
    The displayed price/rating remain the values returned by Google Shopping; the
    generated URL is a retailer search, not a claimed exact product-detail URL.
    """
    # Shopping requests can be slower than ordinary search. Retry one transient
    # timeout/connection failure or temporary upstream rate/server response.
    params = {
        "engine": "google_shopping", "q": query, "location": "India",
        "gl": "in", "hl": "en", "api_key": SERPAPI_API_KEY,
    }
    response = None
    for attempt in range(2):
        try:
            response = HTTP.get(
                "https://serpapi.com/search.json", params=params,
                timeout=(5, 18),
            )
            if response.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                logger.warning("serpapi_transient_status status=%s retry=1", response.status_code)
                time.sleep(0.7)
                continue
            response.raise_for_status()
            break
        except (requests.Timeout, requests.ConnectionError):
            if attempt == 0:
                logger.warning("serpapi_transient_network_error retry=1 timeout_seconds=18")
                time.sleep(0.7)
                continue
            raise
    if response is None:
        raise requests.RequestException("SerpAPI request did not return a response")
    data = response.json()
    if not isinstance(data, dict):
        raise ValueError("SerpAPI returned an unexpected JSON response")

    # SerpAPI can return HTTP 200 with an API-level error object. Treat that as
    # a provider failure instead of silently reporting "no supported listings".
    api_error = data.get("error")
    if api_error:
        detail = clean_text(str(api_error), 240)
        logger.warning("serpapi_api_error detail=%s response_keys=%s",
                       detail, ",".join(sorted(str(k) for k in data.keys())[:20]))
        raise RuntimeError(f"SerpAPI API error: {detail}")

    shopping_results = data.get("shopping_results", [])
    if not isinstance(shopping_results, list):
        raise ValueError("SerpAPI shopping_results was not a list")

    if not shopping_results:
        metadata = data.get("search_metadata") or {}
        logger.warning(
            "serpapi_empty_shopping_results metadata_status=%s metadata_id_present=%s response_keys=%s",
            clean_text(str(metadata.get("status", "unknown")), 80),
            bool(metadata.get("id")),
            ",".join(sorted(str(k) for k in data.keys())[:20]),
        )
    out = []
    for item in shopping_results[:30]:
        if not isinstance(item, dict):
            continue
        try:
            title = clean_text(item.get("title"), 250)
            if not title:
                continue
            source = clean_text(item.get("source") or item.get("merchant") or "", 200)

            # Prefer a direct URL only when it belongs to a supported retailer.
            url = ""
            for candidate in (item.get("link"), item.get("product_link")):
                candidate = clean_text(candidate, 2000)
                if candidate.startswith(("http://", "https://")) and allowed_domain(urlparse(candidate).hostname or ""):
                    url = candidate
                    break

            # Some responses expose direct retailer links only in multiple_sources.
            if not url:
                for offer in item.get("multiple_sources", []) or []:
                    if not isinstance(offer, dict):
                        continue
                    candidate = clean_text(offer.get("link") or offer.get("product_link") or "", 2000)
                    if candidate.startswith(("http://", "https://")) and allowed_domain(urlparse(candidate).hostname or ""):
                        url = candidate
                        source = clean_text(offer.get("source") or source, 200)
                        break

            store = _serpapi_store_for_source(source)
            url_kind = "product"
            if not url and store:
                # A truthful retailer search link is better than discarding a valid result
                # or pretending a Google Shopping URL is a direct retailer product page.
                url = store["search"].format(q=quote_plus(title))
                url_kind = "store_search"
            if not url:
                continue

            host = urlparse(url).hostname or ""
            price = item.get("extracted_price")
            try:
                price = float(price) if price is not None else extract_price(str(item.get("price", "")))
            except (ValueError, TypeError):
                price = extract_price(str(item.get("price", "")))
            rating = item.get("rating")
            try:
                rating = float(rating) if rating is not None else None
            except (TypeError, ValueError):
                rating = None
            reviews = parse_count_value(item.get("reviews") or item.get("review_count"))
            merchant = store["name"] if store else merchant_for_url(url)
            out.append({
                "title": title, "url": url, "url_kind": url_kind,
                "merchant": merchant, "domain": host.lower().removeprefix("www."),
                "snippet": clean_text(item.get("snippet") or item.get("delivery") or source, 600),
                "price": price, "rating": rating, "review_count": reviews,
                "image": item.get("thumbnail"), "data_source": "Google Shopping via SerpAPI", "demo": False,
            })
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            logger.debug("serpapi_item_skipped error_type=%s detail=%s", type(exc).__name__, clean_text(str(exc), 160))
    if shopping_results and not out:
        # Results existed, but all were filtered because they did not resolve to
        # supported retailer URLs and did not expose a recognized retailer source.
        source_labels = []
        for item in shopping_results[:8]:
            if isinstance(item, dict):
                source_labels.append(clean_text(item.get("source") or item.get("merchant") or "(no source)", 80))
        logger.warning(
            "serpapi_all_results_filtered shopping_count=%s source_labels=%s",
            len(shopping_results), " | ".join(source_labels)[:400],
        )
    logger.info("serpapi_search_complete shopping_count=%s accepted_count=%s", len(shopping_results), len(out))
    return out


def tavily_search(query: str) -> list[dict]:
    response = HTTP.post("https://api.tavily.com/search", json={
        "api_key": TAVILY_API_KEY, "query": query, "search_depth": "advanced",
        "topic": "general", "max_results": 30,
        "include_domains": list(ALLOWED_DOMAINS), "include_answer": False,
    }, timeout=(4, 12))
    response.raise_for_status()
    data = response.json()
    out = []
    for item in data.get("results", []):
        url = item.get("url", "")
        if not url.startswith("http") or not allowed_domain(urlparse(url).hostname or ""):
            continue
        title = clean_text(item.get("title"), 250)
        snippet = clean_text(item.get("content"), 600)
        blend = title + " " + snippet
        out.append({
            "title": title, "url": url, "merchant": merchant_for_url(url),
            "domain": (urlparse(url).hostname or "").lower().removeprefix("www."),
            "snippet": snippet, "price": extract_price(blend),
            "rating": extract_rating(blend), "review_count": extract_review_count(blend),
            "image": None, "data_source": "Tavily web search", "demo": False,
        })
    return out


def search_marketplaces(query: str, progress=None) -> tuple[list[dict], str, int]:
    """Search structured shopping APIs first so Gemini quota exhaustion cannot block live listings."""
    provider_errors: list[str] = []
    attempts = 0
    budget = budget_from_query(query)
    pending_results: list[dict] = []

    def has_usable_budget_price(items: list[dict]) -> bool:
        if budget is None:
            return bool(items)
        return any(isinstance(p.get("price"), (int, float)) and not isinstance(p.get("price"), bool)
                   and float(p["price"]) <= budget for p in items)

    # Prefer real shopping feeds first. These continue working even when the Gemini quota is exhausted.
    structured = [
        ("SerpAPI / Google Shopping", SERPAPI_API_KEY, serpapi_search),
        ("Serper / Google Shopping", SERPER_API_KEY, serper_shopping_search),
        ("Tavily", TAVILY_API_KEY, tavily_search),
    ]
    for provider_name, api_key, provider_fn in structured:
        if not api_key:
            continue
        if progress:
            progress("search", "running", f"Searching with configured {provider_name} provider.")
        attempts += 1
        try:
            results = normalize_results(provider_fn(query))
            if results and has_usable_budget_price(results):
                return normalize_results(results + pending_results), provider_name, attempts
            pending_results.extend(results)
            if not results:
                provider_errors.append(f"{provider_name} returned no supported-retailer listings")
        except Exception as exc:
            safe_detail = clean_text(str(exc), 240)
            for secret in (SERPAPI_API_KEY, SERPER_API_KEY, TAVILY_API_KEY, GEMINI_API_KEY):
                if secret:
                    safe_detail = safe_detail.replace(secret, "[redacted-key]")
            logger.warning("search_provider_failed provider=%s error_type=%s detail=%s", provider_name, type(exc).__name__, safe_detail)
            provider_errors.append(f"{provider_name} failed ({type(exc).__name__}: {safe_detail[:120]})")

    # Google Search grounding is disabled: this project is on the Gemini API free
    # tier, where grounding for Gemini 3+ has a zero limit. Gemini remains enabled
    # for ungrounded query understanding and summaries; product listings come from
    # structured shopping providers or public retailer search fallbacks.

    if progress:
        progress("search", "running", "Trying public Bing search across supported retailer domains.")
    bing_results: list[dict] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(bing_search, query, store["domain"], 4) for store in STORES]
        for future in as_completed(futures):
            attempts += 1
            try:
                bing_results.extend(future.result())
            except Exception as exc:
                logger.debug("public_search_failed provider=Bing error_type=%s", type(exc).__name__)
    bing_results = normalize_results(bing_results)
    if not bing_results:
        try:
            attempts += 1
            bing_results = normalize_results(bing_search(query, None, 30))
        except Exception as exc:
            logger.debug("public_search_failed provider=Bing-general error_type=%s", type(exc).__name__)
    if bing_results and has_usable_budget_price(bing_results):
        source = "Public Bing search across retailer domains"
        if provider_errors:
            source += " · configured provider fallback used"
        return normalize_results(bing_results + pending_results), source, attempts
    pending_results.extend(bing_results)

    if progress:
        progress("search", "running", "Trying DuckDuckGo public search as a second fallback.")
    ddg_results: list[dict] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = [pool.submit(ddg_search, query, store["domain"], 4) for store in STORES]
        for future in as_completed(futures):
            attempts += 1
            try:
                ddg_results.extend(future.result())
            except Exception as exc:
                logger.debug("public_search_failed provider=DuckDuckGo error_type=%s", type(exc).__name__)
    if not ddg_results:
        try:
            attempts += 1
            ddg_results = ddg_search(query, None, 20)
        except Exception as exc:
            logger.debug("public_search_failed provider=DuckDuckGo-general error_type=%s", type(exc).__name__)
    ddg_results = normalize_results(ddg_results)
    if ddg_results and has_usable_budget_price(ddg_results):
        source = "Public DuckDuckGo search across retailer domains"
        if provider_errors:
            source += " · configured provider fallback used"
        return normalize_results(ddg_results + pending_results), source, attempts
    pending_results.extend(ddg_results)

    # If a strict budget prevents a match, keep the evidence for the worker's explicit budget explanation.
    if pending_results:
        return normalize_results(pending_results), "Web search found retailer pages, but current prices could not be verified", attempts
    source = "No live product feed returned listings; retailer search links are available"
    if provider_errors:
        source += " · " + "; ".join(provider_errors[:3])
    return [], source, attempts

def normalize_results(results: list[dict]) -> list[dict]:
    deduped: dict[str, dict] = {}
    for r in results:
        url = (r.get("url") or "").strip()
        title = clean_text(r.get("title"), 250)
        if not url or not title:
            continue
        host = urlparse(url).hostname or ""
        if not allowed_domain(host):
            continue
        if r.get("url_kind") == "store_search":
            # Store-search fallback URLs differ mainly by the query string (Amazon /s?k=...,
            # Flipkart /search?q=...). Preserve that query so distinct products don't collapse.
            key = url.rstrip("/").lower()
        else:
            key = re.sub(r"[?#].*$", "", url).rstrip("/").lower()
        current = deduped.get(key)
        r["title"] = title
        r["snippet"] = clean_text(r.get("snippet"), 600)
        r["merchant"] = r.get("merchant") or merchant_for_url(url)
        r["domain"] = (host or "").lower().removeprefix("www.")
        if not r.get("product_id") or not r.get("user_dataset") and not r.get("demo"):
            r["product_id"] = product_id(title, r["merchant"])
        if current is None or ((r.get("price") is not None) and current.get("price") is None):
            deduped[key] = r
    return list(deduped.values())[:30]


def extract_product_page(url: str) -> dict | None:
    if not safe_retail_url(url):
        return None
    try:
        response = HTTP.get(url, timeout=(3, 5), allow_redirects=False, stream=True)
        if response.status_code >= 400 or "text/html" not in response.headers.get("content-type", "").lower():
            response.close()
            return None
        chunks = []
        size = 0
        for chunk in response.iter_content(16384):
            size += len(chunk)
            chunks.append(chunk)
            if size >= 900_000:
                break
        html = b"".join(chunks).decode(response.encoding or "utf-8", errors="ignore")
        response.close()
        soup = BeautifulSoup(html, "html.parser")
        title_el = soup.find("meta", property="og:title") or soup.find("title")
        title = (title_el.get("content") if title_el and title_el.name == "meta" else title_el.get_text(" ", strip=True) if title_el else "")
        desc_el = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", property="og:description")
        description = desc_el.get("content", "") if desc_el else ""
        price = None
        rating = None
        review_count = None
        image_el = soup.find("meta", property="og:image")
        image = image_el.get("content") if image_el else None
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or script.get_text())
                entries = data if isinstance(data, list) else [data]
                for entry in entries:
                    if isinstance(entry, dict) and entry.get("@type") in ("Product", ["Product"], None):
                        offers = entry.get("offers", {})
                        if isinstance(offers, list):
                            offers = offers[0] if offers else {}
                        if isinstance(offers, dict) and offers.get("price") is not None:
                            try: price = float(str(offers["price"]).replace(",", ""))
                            except ValueError: pass
                        agg = entry.get("aggregateRating", {})
                        if isinstance(agg, dict):
                            try: rating = float(agg.get("ratingValue")) if agg.get("ratingValue") is not None else None
                            except (ValueError, TypeError): pass
                            try: review_count = int(agg.get("reviewCount") or agg.get("ratingCount")) if (agg.get("reviewCount") or agg.get("ratingCount")) else None
                            except (ValueError, TypeError): pass
                        title = title or entry.get("name", "")
                        description = description or entry.get("description", "")
            except (json.JSONDecodeError, TypeError):
                continue
        title = clean_text(title, 250)
        if not title:
            title = clean_text(unquote(urlparse(url).path.rsplit("/", 1)[-1].replace("-", " ")), 250) or urlparse(url).hostname
        body_text = clean_text(soup.get_text(" ", strip=True), 3000)
        if price is None:
            price = extract_price(body_text[:1500])
        if rating is None:
            rating = extract_rating(body_text[:1500])
        if review_count is None:
            review_count = extract_review_count(body_text[:1500])
        return {
            "title": title, "url": url, "merchant": merchant_for_url(url),
            "domain": (urlparse(url).hostname or "").lower().removeprefix("www."),
            "snippet": clean_text(description, 600), "price": price, "rating": rating,
            "review_count": review_count, "image": image, "data_source": "Retailer product page metadata",
            "demo": False, "product_id": product_id(title, merchant_for_url(url)),
        }
    except requests.RequestException:
        return None


def remember_products(results: list[dict]) -> int:
    observations = 0
    with db_connect() as conn:
        for item in results:
            # Grounded buying-guide prices are useful reference points, but they are not
            # retailer observations and must not contaminate the actual price-history chart.
            if item.get("demo") or item.get("user_dataset") or item.get("source_reported_price") or item.get("price") is None:
                continue
            pid = item.get("product_id") or product_id(item["title"], item["merchant"])
            item["product_id"] = pid
            now = utc_now()
            conn.execute("""INSERT INTO products(product_id,title,merchant,url,last_price,currency,last_seen,data_json)
                VALUES(?,?,?,?,?,'INR',?,?)
                ON CONFLICT(product_id) DO UPDATE SET title=excluded.title, merchant=excluded.merchant,
                url=excluded.url, last_price=excluded.last_price, last_seen=excluded.last_seen, data_json=excluded.data_json""",
                (pid, item["title"], item["merchant"], item["url"], item["price"], now, json.dumps(item, ensure_ascii=False)))
            # Avoid recording duplicate observations every few seconds for the same price.
            last = conn.execute("SELECT price FROM price_observations WHERE product_id=? ORDER BY observation_id DESC LIMIT 1", (pid,)).fetchone()
            if not last or abs(float(last["price"]) - float(item["price"])) > 0.001:
                conn.execute("INSERT INTO price_observations(product_id,price,captured_at) VALUES(?,?,?)", (pid, float(item["price"]), now))
                observations += 1
    return observations


def save_search_history(query: str, count: int) -> None:
    with db_connect() as conn:
        conn.execute("INSERT INTO search_history(query,searched_at,result_count) VALUES(?,?,?)", (query[:500], utc_now(), count))


def ollama_chat(system: str, user: str, max_tokens: int = 550) -> str | None:
    """Use a model running on the user's own computer; no API key or cloud call."""
    try:
        resp = HTTP.post(
            f"{OLLAMA_BASE_URL}/api/chat",
            json={"model": OLLAMA_MODEL,
                  "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                  "stream": False,
                  "options": {"temperature": 0.2, "num_predict": max_tokens}},
            timeout=(2, OLLAMA_TIMEOUT_SECONDS),
        )
        resp.raise_for_status()
        return clean_text(resp.json().get("message", {}).get("content", ""), 5000) or None
    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
        logger.info("local_ollama_unavailable error_type=%s", type(exc).__name__)
        return None


def ollama_status() -> dict:
    """Report local Ollama availability without making a generation request."""
    try:
        resp = HTTP.get(f"{OLLAMA_BASE_URL}/api/tags", timeout=(1.5, 2.5))
        resp.raise_for_status()
        models = [str(item.get("name", "")) for item in resp.json().get("models", [])]
        installed = any(name == OLLAMA_MODEL or (":" not in OLLAMA_MODEL and name.split(":", 1)[0] == OLLAMA_MODEL) for name in models)
        return {"running": True, "model": OLLAMA_MODEL, "model_installed": installed, "models": models[:20]}
    except (requests.RequestException, ValueError, TypeError):
        return {"running": False, "model": OLLAMA_MODEL, "model_installed": False, "models": []}


def gemini_request(
    system: str,
    user: str,
    max_tokens: int = 450,
    use_google_search: bool = False,
    image_bytes: bytes | None = None,
    image_mime: str | None = None,
) -> dict | None:
    """Call Gemini through the official REST generateContent interface.

    API credentials are read only from the local environment/.env file and are
    never returned in status or error payloads.
    """
    global GEMINI_LAST_ERROR
    if not GEMINI_API_KEY:
        return None
    parts = [{"text": clean_text(user, 18000)}]
    if image_bytes:
        parts.append({"inline_data": {
            "mime_type": image_mime or "image/jpeg",
            "data": base64.b64encode(image_bytes).decode("ascii"),
        }})
    body = {
        "systemInstruction": {"parts": [{"text": clean_text(system, 6000)}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {"temperature": 0.15, "maxOutputTokens": max(80, min(int(max_tokens), 1500))},
    }
    # Free-tier-safe: never attach the Google Search grounding tool. The argument
    # remains for backward compatibility with older internal callers.
    if use_google_search:
        logger.info("gemini_google_search_grounding_skipped reason=free_tier model=%s", GEMINI_MODEL)
    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{quote_plus(GEMINI_MODEL, safe='')}:generateContent"
    try:
        response = HTTP.post(
            endpoint,
            headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
            json=body,
            timeout=(5, 40),
        )
        response.raise_for_status()
        payload = response.json()
        candidates = payload.get("candidates") or []
        if not candidates:
            GEMINI_LAST_ERROR = "Gemini accepted the request but returned no candidate output. Check model availability and the API response in the local log."
            logger.warning("gemini_empty_response model=%s", GEMINI_MODEL)
            return None
        candidate = candidates[0]
        content = candidate.get("content") or {}
        texts = [part.get("text", "") for part in content.get("parts", []) if isinstance(part, dict) and part.get("text")]
        metadata = candidate.get("groundingMetadata") or payload.get("groundingMetadata") or {}
        GEMINI_LAST_ERROR = ""
        return {
            "text": "\n".join(texts).strip(),
            "grounding_chunks": metadata.get("groundingChunks") or [],
            "grounding_metadata": metadata,
        }
    except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
        status = None
        api_message = ""
        api_status = ""
        api_code = None
        error_details: list[dict] = []
        retry_delay = ""
        response_obj = getattr(exc, "response", None)
        if response_obj is not None:
            status = getattr(response_obj, "status_code", None)
            try:
                response_json = response_obj.json()
                error_payload = response_json.get("error", {}) if isinstance(response_json, dict) else {}
                if isinstance(error_payload, dict):
                    api_message = str(error_payload.get("message", ""))
                    api_status = str(error_payload.get("status", ""))
                    api_code = error_payload.get("code")
                    raw_details = error_payload.get("details", [])
                    if isinstance(raw_details, list):
                        error_details = [d for d in raw_details if isinstance(d, dict)]
                    for detail in error_details:
                        type_name = str(detail.get("@type", ""))
                        if type_name.endswith("RetryInfo"):
                            retry_delay = str(detail.get("retryDelay", ""))
            except (ValueError, TypeError, AttributeError):
                api_message = ""
        # Google can return HTTP 429 for several distinct reasons. Keep the full
        # provider message in the local log (after credential scrubbing), and
        # include the structured status/details so the next diagnosis is actionable.
        detail_types = [str(d.get("@type", "")).rsplit(".", 1)[-1] for d in error_details]
        quota_failure = any("QuotaFailure" in name for name in detail_types)
        if status in (401, 403):
            diagnostic = f"Gemini rejected the API key or denied model access (HTTP {status}). Check the key's Google AI Studio project and model access."
        elif status == 404:
            diagnostic = f"Gemini model or endpoint was not found (HTTP 404) for '{GEMINI_MODEL}'. Verify the model ID is available to this project."
        elif status == 429:
            diagnostic = "Gemini returned HTTP 429. Check the detailed quota/billing reason in the local launcher log; limits can be model- or project-specific."
            if quota_failure:
                diagnostic += " Google identified a quota failure in the response."
            if retry_delay:
                diagnostic += f" Suggested retry delay: {retry_delay}."
        elif status == 400:
            diagnostic = "Gemini rejected the request (HTTP 400). Check model/tool compatibility and the request configuration."
        elif status is not None and status >= 500:
            diagnostic = f"Gemini service returned HTTP {status}. Retry shortly or check Google AI status."
        elif isinstance(exc, requests.Timeout):
            diagnostic = "Gemini request timed out. Check network access and retry."
        elif isinstance(exc, requests.ConnectionError):
            diagnostic = "Could not connect to Gemini. Check internet/DNS/proxy access."
        elif isinstance(exc, requests.HTTPError):
            diagnostic = "Gemini returned an HTTP error; check the key, model access and network."
        else:
            diagnostic = f"Gemini response could not be read ({type(exc).__name__})."
        GEMINI_LAST_ERROR = diagnostic
        # Never log the API key or raw provider payload. Scrub key-like strings
        # and cap message length; log only the structured detail types, not arbitrary details.
        safe_message = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[redacted-key]", api_message)
        safe_message = re.sub(r"(?i)(key|token|authorization)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", safe_message)[:500]
        logger.warning(
            "gemini_request_failed model=%s status=%s api_status=%s api_code=%s error_type=%s "
            "detail_types=%s retry_delay=%s api_message=%s",
            GEMINI_MODEL, status, api_status[:80], api_code, type(exc).__name__,
            ",".join(detail_types)[:160], retry_delay[:80], safe_message,
        )
        return None


def gemini_grounded_search(query: str, progress=None) -> list[dict]:
    """Use Gemini's Google Search grounding to discover actual retailer URLs.

    Only URLs present in the API's grounding metadata and on our retailer
    allowlist can become cards. Prices/ratings/review counts come from retailer
    page metadata when available, never from unsupported model-generated claims.
    """
    if not GEMINI_API_KEY:
        return []
    system = (
        "You are the search planner for Deal-It, an Indian-market shopping assistant. "
        "Use Google Search grounding to locate actual product/listing pages, not articles or generic buying guides. "
        "Prefer Amazon India, Flipkart, Myntra, AJIO, Croma, Reliance Digital, Tata CLiQ, Nykaa, Vijay Sales and Snapdeal. "
        "Do not fabricate retailer URLs, prices, ratings, review counts or stock. The application will only use URLs that "
        "appear in grounding metadata and will extract listing values from source pages. Keep the answer brief."
    )
    prompt = (
        f"Find relevant, buyable product listing pages for this Indian shopping request: {clean_text(query, 500)}. "
        "Search for exact matches first; for an alternatives request, find visually/category-relevant alternatives. "
        "Prefer direct product detail URLs on mainstream Indian retailer sites. Use INR where a source exposes a price."
    )
    response = gemini_request(system, prompt, max_tokens=500, use_google_search=True)
    if not response:
        return []
    sources: list[dict] = []
    seen: set[str] = set()
    for item in response.get("grounding_chunks", []):
        if not isinstance(item, dict):
            continue
        web = item.get("web") or {}
        url = clean_text(web.get("uri"), 2000)
        title = clean_text(web.get("title"), 250)
        if not url or not title or not url.startswith(("https://", "http://")):
            continue
        parsed = urlparse(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path or "/"
        if not allowed_domain(host) or not safe_retail_url(url):
            continue
        if re.search(r"/(?:search(?:/|$)|s/?$|searchB(?:/|$)|searchresults(?:/|$))", path, flags=re.I):
            continue
        canonical = re.sub(r"[?#].*$", "", url).rstrip("/").lower()
        if canonical in seen:
            continue
        seen.add(canonical)
        sources.append({"url": url, "title": title})
        if len(sources) >= 18:
            break
    if not sources:
        return []
    if progress:
        progress("search", "running", f"Gemini Google Search found {len(sources)} supported retailer source(s); checking accessible product-page metadata.")

    results: list[dict] = []
    def fetch_source(source: dict) -> dict:
        page = extract_product_page(source["url"])
        if page:
            page["data_source"] = "Gemini Google Search + retailer page metadata"
            return page
        url = source["url"]
        return {
            "title": source["title"], "url": url, "merchant": merchant_for_url(url),
            "domain": (urlparse(url).hostname or "").lower().removeprefix("www."),
            "snippet": "Product page discovered using Gemini Google Search grounding; price and rating were not exposed in accessible page metadata.",
            "price": None, "rating": None, "review_count": None, "image": None,
            "data_source": "Gemini Google Search grounding (page metadata unavailable)", "demo": False,
        }
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(fetch_source, source) for source in sources]
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:
                logger.debug("gemini_product_metadata_failed error_type=%s", type(exc).__name__)
    return normalize_results(results)[:20]


def _canonical_http_url(url: str) -> str:
    parsed = urlparse(clean_text(url, 2000))
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return ""
    host = parsed.hostname.lower().removeprefix("www.")
    return f"{parsed.scheme.lower()}://{host}{parsed.path.rstrip('/') or '/'}"


def _retailer_search_link(product_title: str, retailer_name: str | None = None) -> tuple[str, str]:
    """Build a per-product search link, never a search link for the user's entire sentence."""
    choices = {
        "amazon": "Amazon India", "amazon india": "Amazon India", "flipkart": "Flipkart",
        "croma": "Croma", "reliance digital": "Reliance Digital", "vijay sales": "Vijay Sales",
        "tata cliq": "Tata CLiQ", "snapdeal": "Snapdeal",
        "fonezone": "FoneZone", "fonezone.com": "FoneZone",
        "desertcart": "Desertcart India", "desertcart india": "Desertcart India",
    }
    wanted = (retailer_name or "").strip().lower()
    selected_name = choices.get(wanted, "Amazon India")
    store = next((x for x in STORES if x["name"].lower() == selected_name.lower()), STORES[0])
    url = store["search"].format(q=quote_plus(clean_text(product_title, 200)))
    return url, store["name"]


def _parse_json_object(text: str) -> dict | None:
    raw = (text or "").strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
    try:
        loaded = json.loads(raw)
        return loaded if isinstance(loaded, dict) else None
    except json.JSONDecodeError:
        pass
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        loaded = json.loads(raw[start:end + 1])
        return loaded if isinstance(loaded, dict) else None
    except json.JSONDecodeError:
        return None


def gemini_grounded_candidate_search(query: str, progress=None) -> list[dict]:
    """Return recommendation candidates only with a Google-grounded evidence URL.

    If retailers block crawlers, the product link becomes a *model-specific retailer search*
    and is labelled as such. Source-reported prices are separated from live seller prices.
    """
    if not GEMINI_API_KEY:
        return []
    system = (
        "You are Deal-It, a rigorous India-market shopping researcher. Use Google Search grounding. "
        "Find concrete product models suitable for the user's request. Prefer current, dated Indian sources "
        "such as 91mobiles, Gadgets 360, Beebom, Cashify, brand sites and major Indian retailers. "
        "Return JSON only. Never invent prices, ratings, review counts, specs, stock or URLs. "
        "Every non-null price/rating/review count must have an evidence_source_url copied exactly from a page "
        "you actually used in grounded web research. Use null when no grounded evidence was found. "
        "A source-reported price is not necessarily the current checkout price at a retailer."
    )
    prompt = (
        f"Shopping request: {clean_text(query, 500)}.\n"
        "Return exactly this JSON structure and no markdown: {\"items\":[{"
        "\"title\":\"exact brand and model\",\"price_inr\":number_or_null,"
        "\"price_source_url\":\"exact grounded evidence URL or empty string\","
        "\"rating_out_of_5\":number_or_null,\"review_count\":integer_or_null,"
        "\"rating_source_url\":\"exact grounded evidence URL or empty string\","
        "\"retailer_name\":\"Amazon India or Flipkart or Croma or Reliance Digital or other\","
        "\"retailer_product_url\":\"exact grounded retailer product URL or empty string\","
        "\"reason\":\"one concise reason based on evidence\","
        "\"image_url\":\"grounded product image URL or empty string\"}]}\n"
        "Return up to 8 distinct products. For broad recommendation requests, rank by the user's stated priority. "
        "For strict budgets, do not include products whose evidenced price exceeds the limit; if uncertain, set price_inr to null. "
        "Use Indian rupee pricing, and prefer listings or guide pages current as of today. Do not use a generic store search URL as retailer_product_url. "
        "All source URLs should be copied exactly from the grounded search sources."
    )
    response = gemini_request(system, prompt, max_tokens=1500, use_google_search=True)
    if not response:
        return []

    grounded_sources: list[dict] = []
    source_urls: set[str] = set()
    for item in response.get("grounding_chunks", []):
        if not isinstance(item, dict):
            continue
        web = item.get("web") or {}
        url = clean_text(web.get("uri"), 2000)
        title = clean_text(web.get("title"), 250)
        canonical = _canonical_http_url(url)
        if canonical and title:
            grounded_sources.append({"url": url, "title": title, "canonical": canonical})
            source_urls.add(canonical)
    if not grounded_sources:
        return []

    data = _parse_json_object(response.get("text", ""))
    if not data:
        logger.warning("gemini_candidate_json_parse_failed")
        return []
    items = data.get("items", data.get("products", data.get("recommendations", [])))
    if not isinstance(items, list):
        return []

    results: list[dict] = []
    for item in items[:12]:
        if not isinstance(item, dict):
            continue
        title = clean_text(item.get("title") or item.get("product_name"), 250)
        if len(title) < 5 or re.search(r"^(best phones?|smartphones?|product [0-9]+)$", title, re.I):
            continue
        price_source_url = clean_text(item.get("price_source_url") or item.get("evidence_source_url"), 2000)
        price_source_canonical = _canonical_http_url(price_source_url)
        rating_source_url = clean_text(item.get("rating_source_url") or price_source_url, 2000)
        rating_source_canonical = _canonical_http_url(rating_source_url)
        # A model-supplied link not present in grounding metadata is not accepted as evidence.
        price = item.get("price_inr")
        if not (price_source_canonical and price_source_canonical in source_urls):
            price = None
            price_source_url = ""
        elif isinstance(price, bool) or not isinstance(price, (int, float)) or not (1 <= float(price) <= 100000000):
            price = None
        else:
            price = float(price)
        rating_source_is_grounded = bool(rating_source_canonical and rating_source_canonical in source_urls)
        rating = item.get("rating_out_of_5")
        if not rating_source_is_grounded or isinstance(rating, bool) or not isinstance(rating, (int, float)) or not (0 <= float(rating) <= 5):
            rating = None
            rating_source_url = ""
        else:
            rating = float(rating)
        review_count = item.get("review_count")
        if not rating_source_is_grounded or isinstance(review_count, bool) or not isinstance(review_count, int) or review_count < 0:
            review_count = None
        retailer_url = clean_text(item.get("retailer_product_url"), 2000)
        retailer_host = urlparse(retailer_url).hostname or ""
        retailer_is_grounded = bool(_canonical_http_url(retailer_url) in source_urls and allowed_domain(retailer_host) and not re.search(r"/(?:s|search|searchB)(?:/|$|\?)", urlparse(retailer_url).path, re.I))
        if retailer_is_grounded and safe_retail_url(retailer_url):
            product_url = retailer_url
            merchant = merchant_for_url(retailer_url)
            url_kind = "product"
        else:
            product_url, merchant = _retailer_search_link(title, clean_text(item.get("retailer_name"), 80))
            url_kind = "store_search"
        price_source = next((source for source in grounded_sources if _canonical_http_url(source["url"]) == price_source_canonical), None)
        rating_source = next((source for source in grounded_sources if _canonical_http_url(source["url"]) == rating_source_canonical), None)
        reason = clean_text(item.get("reason"), 350)
        image_url = clean_text(item.get("image_url"), 2000)
        image_host = urlparse(image_url).hostname or ""
        if not image_url.startswith(("https://", "http://")) or not image_host:
            image_url = None
        # Candidate prices came from model interpretation of grounded source material; mark them
        # as reported until a seller page itself yielded machine-readable price metadata.
        source_reported_price = bool(price is not None)
        # When grounding returned a real seller PDP, try to extract the seller's own structured
        # product metadata. Prefer this over a guide price when it is actually available.
        if url_kind == "product":
            live_page = extract_product_page(product_url)
            if live_page:
                title = clean_text(live_page.get("title") or title, 250)
                if isinstance(live_page.get("price"), (int, float)) and live_page.get("price") > 0:
                    price = float(live_page["price"])
                    price_source_url = product_url
                    price_source = {"url": product_url, "title": f"{merchant} product page metadata"}
                    source_reported_price = False
                if isinstance(live_page.get("rating"), (int, float)) and 0 <= live_page["rating"] <= 5:
                    rating = float(live_page["rating"])
                    rating_source_url = product_url
                    rating_source = {"url": product_url, "title": f"{merchant} product page metadata"}
                if isinstance(live_page.get("review_count"), int) and live_page["review_count"] >= 0:
                    review_count = int(live_page["review_count"])
                image_url = live_page.get("image") or image_url
                reason = clean_text(live_page.get("snippet") or reason, 350)
        results.append({
            "title": title, "url": product_url, "url_kind": url_kind,
            "merchant": merchant, "domain": (urlparse(product_url).hostname or "").lower().removeprefix("www."),
            "snippet": reason, "price": price, "rating": rating, "review_count": review_count,
            "image": image_url, "data_source": "Gemini-grounded research; retailer checkout price must be confirmed",
            "price_source_url": price_source["url"] if price_source else "",
            "price_source_title": price_source["title"] if price_source else "",
            "rating_source_url": rating_source["url"] if rating_source else "",
            "rating_source_title": rating_source["title"] if rating_source else "",
            "demo": False, "source_reported_price": source_reported_price,
            "product_id": product_id(title, merchant),
        })
    # The worker applies the hard budget filter centrally so excluded over-budget and
    # unpriced counts remain accurate in the monitor and result notice.
    return results[:12]


def local_ai_chat(question: str, context: list[dict] | None = None) -> str:
    """Compatibility facade: Gemini is primary; Ollama remains an optional fallback."""
    safe_context = []
    for item in (context or [])[:12]:
        if not isinstance(item, dict):
            continue
        safe_context.append({key: item.get(key) for key in ("title", "merchant", "price", "rating", "review_count", "snippet", "url") if item.get(key) is not None})
    system = (
        "You are Deal-It, a concise shopping assistant for the Indian market. Answer the actual question directly. "
        "Use supplied product results when present. Never invent or infer current prices, links, discounts, ratings, "
        "review counts, specifications, stock status, or reviews. If the data does not support a claim, say what is unknown. "
        "When presenting products, format every option individually as: number, exact product name, store, price (or 'not surfaced'), "
        "and a source link from the supplied data. Keep the answer short and skimmable, ideally 3-6 lines."
    )
    prompt = json.dumps({"question": clean_text(question, 1200), "current_results": safe_context}, ensure_ascii=False)
    if GEMINI_API_KEY:
        response = gemini_request(system, prompt, max_tokens=500)
        if response and response.get("text"):
            return clean_text(response["text"], 3000)
        logger.info("gemini_chat_unavailable_falling_back_to_ollama")
    answer = ollama_chat(system, prompt, 420)
    if answer:
        return answer
    # Deterministic, evidence-only fallback means common shopping follow-ups still work without an LLM,
    # including when a configured Gemini key is rate-limited (HTTP 429).
    q = clean_text(question, 1200).lower()
    usable = [p for p in safe_context if p.get("url")]
    if usable:
        if re.search(r"\b(most reviews|most reviewed|number of ratings|number of reviews|review count|ratings count)\b", q):
            usable.sort(key=lambda p: parse_count_value(p.get("review_count")) or -1, reverse=True)
            heading = "Sorted by the largest reported review/rating count"
        elif re.search(r"\b(highest rated|best rating|sort by rating|rating score|top rated)\b", q):
            usable.sort(key=lambda p: float(p.get("rating") or -1), reverse=True)
            heading = "Sorted by the highest reported rating"
        elif re.search(r"\b(lowest price|cheapest|sort by price)\b", q):
            usable.sort(key=lambda p: float(p.get("price") or float("inf")))
            heading = "Sorted by the lowest surfaced price"
        else:
            usable.sort(key=lambda p: (float(p.get("rating") or 0), parse_count_value(p.get("review_count")) or 0), reverse=True)
            heading = "Here is a source-based comparison of the current results"
        lines = [heading + ":"]
        for index, item in enumerate(usable[:8], 1):
            price = f"₹{float(item['price']):,.0f}" if isinstance(item.get("price"), (int, float)) else "price not surfaced"
            rating = f"{item['rating']}/5" if item.get("rating") is not None else "rating unavailable"
            count = f"{parse_count_value(item.get('review_count')):,} ratings/reviews" if parse_count_value(item.get("review_count")) is not None else "rating count unavailable"
            lines.append(f"{index}. {item.get('title', 'Product')} — {item.get('merchant', 'Store')}; {price}; {rating}; {count}. {item['url']}")
        lines.append("Only surfaced data is shown; missing prices, ratings or counts are not guessed.")
        return "\n".join(lines)
    status = ollama_status()
    if not status["running"]:
        return ("I couldn't retrieve verified product listings for this search, and the configured AI service is unavailable. "
                "You can still open the retailer search links shown on the results page. For live product tables, configure SERPAPI_API_KEY (Google Shopping) in .env; "
                "for photo searches, configure a working vision model as well. I won't invent products, prices or ratings.")
    return f"Neither Gemini nor local model '{OLLAMA_MODEL}' responded. Check the API key/model and Ollama installation."


def openai_chat(system: str, user: str, max_tokens: int = 550) -> str | None:
    if not OPENAI_API_KEY:
        return None
    try:
        resp = HTTP.post("https://api.openai.com/v1/chat/completions", headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json",
        }, json={"model": OPENAI_MODEL, "temperature": 0.2, "max_tokens": max_tokens,
                 "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}, timeout=(5, 20))
        resp.raise_for_status()
        return clean_text(resp.json()["choices"][0]["message"]["content"], 3000)
    except (requests.RequestException, KeyError, ValueError, IndexError):
        return None


def vision_extract(image_bytes: bytes, mime: str) -> str | None:
    b64 = base64.b64encode(image_bytes).decode("ascii")
    if GEMINI_API_KEY:
        vision_prompt = (
            "Inspect this shopping photo for Indian retail search. Return a short searchable description: product category; "
            "visible brand/model text if legible; colour; silhouette/shape; material or texture; pattern/print; and distinctive "
            "visible features. Prefer cues useful for finding similar-looking alternatives. Do not guess hidden specs, price, "
            "brand or model. Keep it under 70 words."
        )
        response = gemini_request("You identify shopping products from images. Be conservative and exact.", vision_prompt,
                                  max_tokens=160, image_bytes=image_bytes, image_mime=mime)
        if response and response.get("text"):
            return clean_text(response["text"], 300)
    if OLLAMA_VISION_MODEL:
        try:
            resp = HTTP.post(f"{OLLAMA_BASE_URL}/api/chat", json={
                "model": OLLAMA_VISION_MODEL,
                "messages": [{"role": "user", "content": (
                    "Inspect this shopping photo for Indian retail search. Return a short, searchable description: "
                    "product category; visible brand/model text if legible; colour; silhouette/shape; material or texture; "
                    "pattern/print; and distinctive visible features. If exact-identification text is not legible, say so. "
                    "Prefer visual attributes useful for finding similar-looking alternatives. Never guess hidden specs, "
                    "price, brand, or model. Keep it under 70 words."
                ), "images": [b64]}],
                "stream": False, "options": {"temperature": 0, "num_predict": 160}}, timeout=(3, OLLAMA_TIMEOUT_SECONDS))
            resp.raise_for_status()
            text = clean_text(resp.json().get("message", {}).get("content", ""), 300)
            if text:
                return text
        except (requests.RequestException, KeyError, ValueError, TypeError) as exc:
            logger.info("local_ollama_vision_failed error_type=%s", type(exc).__name__)
    if not OPENAI_API_KEY:
        return None
    try:
        resp = HTTP.post("https://api.openai.com/v1/chat/completions", headers={
            "Authorization": f"Bearer {OPENAI_API_KEY}", "Content-Type": "application/json",
        }, json={"model": OPENAI_MODEL, "temperature": 0, "max_tokens": 120,
                 "messages": [{"role": "system", "content": "You extract product information from shopping screenshots or product photos. Return only a concise searchable product name, brand, model, and visible variant. If uncertain, state the visible text; do not guess specs."},
                              {"role": "user", "content": [{"type": "text", "text": "Identify the product shown for shopping search. Extract visible brand/model/variant text."},
                               {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}]}]}, timeout=(5, 25))
        resp.raise_for_status()
        return clean_text(resp.json()["choices"][0]["message"]["content"], 300)
    except (requests.RequestException, KeyError, ValueError, IndexError):
        return None


def choose_query(query: str) -> str:
    q = clean_text(query, 500)
    # Normalize common typos and shopping-assistant phrasing before sending the
    # actual product keywords to Google Shopping / retailer search providers.
    q = re.sub(r"\bbesrt\b|\bbset\b|\bteh\b", lambda m: {"besrt": "best", "bset": "best", "teh": "the"}[m.group(0).lower()], q, flags=re.I)
    q = re.sub(
        r"^(?:please\s+)?(?:(?:can|could) you\s+)?(?:what(?:'s| is)\s+)?"
        r"(?:(?:the\s+)?best\s+(?:buy|purchase)\s+link\s+for|"
        r"best\s+(?:place|site|website|price|deal)\s+to\s+buy\s+(?:the\s+)?|"
        r"(?:find|search for|look for|show me|help me find|suggest|recommend)(?:\s+me)?\s+(?:(?:the\s+)?best\s+(?:buy|purchase)\s+links?\s+for\s+)?|"
        r"(?:buy|purchase)\s+link\s+for|i want to buy|i want)\s*",
        "", q, flags=re.I,
    )
    # Remove a request-only tail; keep the product name and variant intact.
    q = re.sub(r"\s+(?:and\s+)?(?:give|show|find)\s+me\s+(?:the\s+)?(?:best\s+)?(?:buy\s+)?links?\s*$", "", q, flags=re.I)
    q = re.sub(r"\bbest\s+performanced?\s+phone\b", "high-performance smartphone", q, flags=re.I)
    q = re.sub(r"\bbest\s+performance\s+phone\b", "high-performance smartphone", q, flags=re.I)
    q = re.sub(r"\bphones?\b", lambda m: "smartphones" if m.group(0).lower().endswith("s") else "smartphone", q, flags=re.I)
    q = re.sub(r"\b(?:like|shown in|from) (?:the )?(?:photo|picture|image)\b", " ", q, flags=re.I)
    q = re.split(r"\.\s+(?:keep|show|preserve|only|do not)\b", q, maxsplit=1, flags=re.I)[0]
    q = re.sub(r"\s+", " ", q).strip(" ,:-")
    return q or clean_text(query, 500)


def rank_results(products: list[dict]) -> str:
    """Call the optional Java ranking microservice; fall back to transparent local scoring."""
    if not products:
        return "Python fallback ranker (no listings to score)"
    if RANKER_URL:
        try:
            response = HTTP.post(f"{RANKER_URL}/rank", json={"products": products}, timeout=(1, 2))
            response.raise_for_status()
            payload = response.json()
            ranks = payload.get("ranked", [])
            for item in ranks:
                pid = item.get("product_id")
                match = next((p for p in products if p.get("product_id") == pid), None)
                if match is not None:
                    match["ranking_score"] = item.get("score")
                    match["ranking_position"] = item.get("rank")
                    match["ranking_method"] = item.get("method")
            return payload.get("engine", "Java ranking service")
        except (requests.RequestException, ValueError, KeyError):
            pass
    prices = [float(p["price"]) for p in products if isinstance(p.get("price"), (int, float))]
    min_price = min(prices) if prices else 0
    max_price = max(prices) if prices else 0
    max_reviews = max((int(p["review_count"]) for p in products if isinstance(p.get("review_count"), int)), default=0)
    def score(p: dict) -> float:
        price = p.get("price")
        rating = p.get("rating")
        reviews = p.get("review_count")
        known = sum(v is not None for v in (price, rating, reviews))
        price_score = (1 - (float(price) - min_price) / (max_price - min_price)) if isinstance(price, (int, float)) and max_price > min_price else (0.5 if isinstance(price, (int, float)) else 0)
        rating_score = max(0, min(5, float(rating))) / 5 if isinstance(rating, (int, float)) else 0
        review_score = __import__("math").log1p(max(0, reviews)) / __import__("math").log1p(max_reviews) if isinstance(reviews, int) and max_reviews > 0 else 0
        return round(price_score * .35 + rating_score * .40 + review_score * .15 + (known / 3) * .10, 4)
    for p in products:
        p["ranking_score"] = score(p)
        p["ranking_method"] = "35% price position + 40% rating + 15% review-volume log score + 10% data completeness"
    products.sort(key=lambda p: p.get("ranking_score", 0), reverse=True)
    for i, p in enumerate(products, 1): p["ranking_position"] = i
    return "Python fallback ranker"


def search_local_dataset(query: str, limit: int = 10) -> list[dict]:
    """Retrieve relevant user-imported records without presenting them as live listings."""
    q = re.sub(r"[^a-z0-9]+", " ", query.lower()).strip()
    stop = {"the", "a", "an", "for", "of", "to", "with", "and", "or", "find", "best", "buy", "compare", "product", "products", "under", "below", "price", "review", "reviews", "similar", "show", "me", "please", "analyse", "analyze", "summarise", "summarize", "deals", "offer", "offers"}
    tokens = [t for t in q.split() if len(t) > 1 and t not in stop]
    if not tokens:
        return []
    with db_connect() as conn:
        rows = conn.execute("SELECT * FROM dataset_products").fetchall()
    found = []
    for row in rows:
        item = dict(row)
        review_list = json.loads(item.get("reviews_json") or "[]")
        searchable = " ".join([item.get("title", ""), item.get("brand", ""), item.get("category", ""), item.get("description", ""), " ".join(map(str, review_list))]).lower()
        matched = sum(1 for token in tokens if token in searchable)
        if not matched:
            continue
        score = matched / max(1, len(tokens))
        url = item.get("url") or marketplace_links(item.get("title") or query)[0]["url"]
        found.append({
            "product_id": item["product_id"], "title": item["title"], "brand": item.get("brand"),
            "category": item.get("category"), "merchant": item.get("merchant") or "Imported dataset",
            "domain": item.get("domain") or (urlparse(url).hostname or "").removeprefix("www."),
            "price": item.get("price"), "rating": item.get("rating"), "review_count": item.get("review_count"),
            "snippet": item.get("description", ""), "description": item.get("description", ""),
            "reviews": review_list, "url": url, "image": None, "data_source": "Imported user dataset",
            "user_dataset": True, "demo": False, "match_score": round(score, 3),
        })
    return sorted(found, key=lambda p: (p["match_score"], p.get("review_count") or 0), reverse=True)[:limit]


def make_summary(query: str, products: list[dict], source: str, budget: float | None = None) -> str:
    if not products:
        return (f"Deal-It couldn't retrieve verified listings for “{query}” from the available search sources. "
                "No products, prices, ratings, discounts or review counts have been invented. "
                "Use the direct retailer searches below. Public search can be blocked; AI helps analyse returned data but does not itself guarantee live retailer prices.")
    data = [{"title": p.get("title"), "store": p.get("merchant"), "price_inr": p.get("price"),
             "rating_out_of_5": p.get("rating"), "review_count": p.get("review_count"),
             "source_type": "user_imported_dataset_reference" if p.get("user_dataset") else p.get("data_source", "retailer_search_result"),
             "price_basis": "reported by a grounded shopping guide; verify at retailer" if p.get("source_reported_price") else "surfaced by retailer metadata or search result",
             "price_source_url": p.get("price_source_url"), "rating_source_url": p.get("rating_source_url"),
             "retailer_link_type": p.get("url_kind", "product"),
             "snippet": p.get("snippet", "")[:220], "reviews": p.get("reviews", [])[:12] if isinstance(p.get("reviews"), list) else [], "url": p.get("url")} for p in products[:20]]
    summary_system = (
        "You are Deal-It, a specialist shopping research assistant for the Indian market. Use only supplied results. "
        "Never invent or infer prices, links, ratings, review counts, specs, discounts, stock or reviews. Respect hard budgets and product variants. "
        "Do not repeat a generic intro or create an unsourced product list. In at most three concise sentences, state the best evidence-based fit, "
        "one trade-off, and one checkout/specification check. Product-by-product name, price and links are displayed separately by the app."
    )
    summary_prompt = json.dumps({"query": query, "source": source, "budget_inr": budget, "results": data}, ensure_ascii=False)
    gemini_result = gemini_request(summary_system, summary_prompt, max_tokens=260) if GEMINI_API_KEY else None
    ai = (clean_text(gemini_result.get("text", ""), 1800) if gemini_result else None) or ollama_chat(summary_system, summary_prompt, 260)
    if ai:
        return ai
    prices = [p for p in products if isinstance(p.get("price"), (int, float)) and not p.get("user_dataset")]
    rated = [p for p in products if isinstance(p.get("rating"), (int, float)) and not p.get("user_dataset")]
    reviews = [p for p in products if isinstance(p.get("review_count"), int) and not p.get("user_dataset")]
    reference_prices = [p for p in products if isinstance(p.get("price"), (int, float)) and p.get("user_dataset")]
    lines = [f"Found {len(products)} result(s) for “{query}” using {source}."]
    if prices:
        low = min(prices, key=lambda p: p["price"])
        lines.append(f"Lowest surfaced price: ₹{low['price']:,.0f} at {low['merchant']} for {low['title']}. Verify the final checkout price, delivery fee and seller details on the retailer page.")
    else:
        lines.append("The retailer result snippets did not expose a reliable price, so there is no defensible live low-to-high comparison yet.")
        if reference_prices:
            ref_low = min(reference_prices, key=lambda p: p["price"])
            lines.append(f"Your imported reference dataset includes a recorded value of ₹{ref_low['price']:,.0f} for {ref_low['title']}; it is not a current retailer offer.")
    if rated:
        best = max(rated, key=lambda p: (p["rating"], p.get("review_count") or 0))
        lines.append(f"Highest surfaced rating: {best['rating']:.1f}/5 at {best['merchant']} ({best.get('review_count'):,} reviews/ratings surfaced)." if best.get("review_count") else f"Highest surfaced rating: {best['rating']:.1f}/5 at {best['merchant']}; review count was not surfaced.")
    else:
        lines.append("Reliable ratings were not exposed in the retrieved snippets; check the linked retailer listings rather than treating missing ratings as zero.")
    if reviews:
        most = max(reviews, key=lambda p: p["review_count"])
        lines.append(f"Most review volume surfaced: {most['review_count']:,} at {most['merchant']}. Review volume is not the same as review quality.")
    if budget is not None:
        inside = [p for p in prices if p["price"] <= budget]
        lines.append(f"{len(inside)} live-source listing(s) with a surfaced price fall at or below ₹{budget:,.0f}; listings without a displayed price cannot be budget-filtered reliably.")
    review_records = [(p, review) for p in products if p.get("user_dataset") for review in (p.get("reviews") or []) if isinstance(review, str) and review.strip()]
    if review_records:
        positive_terms = ("battery", "value", "quality", "comfortable", "fast", "bright", "durable", "lightweight", "smooth", "good", "great", "excellent", "reliable", "worth")
        negative_terms = ("broken", "poor", "slow", "drain", "overheat", "bad", "issue", "defect", "uncomfortable", "fake", "damaged", "lag", "warranty", "refund", "disappoint")
        pos_counts = {term: sum(1 for _, review in review_records if term in review.lower()) for term in positive_terms}
        neg_counts = {term: sum(1 for _, review in review_records if term in review.lower()) for term in negative_terms}
        positives = [k for k, v in sorted(pos_counts.items(), key=lambda kv: kv[1], reverse=True) if v][:4]
        negatives = [k for k, v in sorted(neg_counts.items(), key=lambda kv: kv[1], reverse=True) if v][:4]
        lines.append(f"Imported review text available: {len(review_records)} review(s) across your local dataset. A transparent keyword scan finds recurring positive themes: {', '.join(positives) if positives else 'no matched positive keywords'}; possible concerns: {', '.join(negatives) if negatives else 'no matched negative keywords'}. This is a rough keyword scan, not a validated sentiment model; read the review text before deciding.")
    lines.append("Only details found in result snippets or your explicitly imported dataset are compared. Open retailer listings to confirm current price, selected variant, seller, delivery, bank offers and return policy.")
    return " ".join(lines)


def budget_from_query(query: str) -> float | None:
    """Read a hard ceiling such as 'under ₹500', 'below 500rs', or 'within 1.5k'."""
    pattern = (
        r"\b(?:under|below|less than|upto|up to|max(?:imum)?|within)\s*"
        r"(?:(?:₹|rs\.?|inr)\s*)?"
        r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs|lac|lacs)?"
        r"(?:\s*(?:rs\.?|inr|rupees?))?\b"
    )
    m = re.search(pattern, query, flags=re.I)
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
        multiplier = (m.group(2) or "").lower()
        if multiplier in ("k", "thousand"):
            n *= 1000
        elif multiplier in ("lakh", "lakhs", "lac", "lacs"):
            n *= 100000
        return n if 0 < n < 100000000 else None
    except (ValueError, TypeError):
        return None


def enforce_budget(products: list[dict], budget: float | None) -> tuple[list[dict], int, int]:
    """For a hard budget request, include only listings with a surfaced price <= budget.

    Return visible matches, over-budget count, and unknown-price count. Missing price is
    not proof of affordability. Imported records remain labelled as reference data.
    """
    if budget is None:
        for item in products:
            item["budget_match"] = None
        return products, 0, 0
    visible: list[dict] = []
    over_budget = 0
    unknown_price = 0
    for item in products:
        price = item.get("price")
        numeric = isinstance(price, (int, float)) and not isinstance(price, bool)
        matches = bool(numeric and float(price) <= budget)
        item["budget_match"] = matches
        if matches:
            visible.append(item)
        elif numeric:
            over_budget += 1
        else:
            unknown_price += 1
    return visible, over_budget, unknown_price


def set_step(job_id: str, key: str, state: str, detail: str = "") -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return
        for item in job["steps"]:
            if item["key"] == key:
                item["state"] = state
                item["detail"] = clean_text(detail, 220)
                if state == "running": item["started_at"] = time.time()
                if state in ("done", "warning", "error"): item["finished_at"] = time.time()
                break
        job["updated_at"] = time.time()
    # Keep request content out of logs; job/stage status is enough for operational tracing.
    logger.info("pipeline_stage job=%s stage=%s state=%s", job_id, key, state)


def finish_job(job_id: str, result: dict | None = None, error: str | None = None) -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job:
            job["status"] = "error" if error else "done"
            job["result"] = result
            job["error"] = error
            job["updated_at"] = time.time()
            result_count = len(result.get("products", [])) if isinstance(result, dict) else 0
            logger.info("pipeline_finished job=%s state=%s result_count=%s", job_id, job["status"], result_count)
            if error:
                logger.warning("pipeline_failed job=%s error_type=%s", job_id, "validation" if error else "unknown")


def _process_job(job_id: str, query: str, image_bytes: bytes | None, image_mime: str | None) -> None:
    try:
        set_step(job_id, "prompt", "done", "Request received by the local Deal-It server.")
        url_match = re.search(r"https?://[^\s]+", query, flags=re.I)
        product_url = url_match.group(0).rstrip(".,);]") if url_match else None
        intent_text = (query[:url_match.start()] + " " + query[url_match.end():]).strip() if url_match else query.strip()
        if image_bytes:
            if GEMINI_API_KEY or OLLAMA_VISION_MODEL or OPENAI_API_KEY:
                set_step(job_id, "image", "running", "Reading the uploaded image using the configured vision model.")
                vision_text = vision_extract(image_bytes, image_mime or "image/jpeg")
                if vision_text:
                    query = (query.strip() + " " + vision_text).strip()
                    set_step(job_id, "image", "done", f"Extracted searchable text: {vision_text}")
                else:
                    set_step(job_id, "image", "warning", "Image received, but automatic extraction failed. Add product text to the prompt or check the API key/model.")
            else:
                set_step(job_id, "image", "warning", "Image was received, but no configured vision model could read it. Configure GEMINI_API_KEY or a local vision model, or type the visible product name.")
        elif "image" in [s["key"] for s in _jobs[job_id]["steps"]]:
            set_step(job_id, "image", "done", "No image was attached to this search.")
        set_step(job_id, "intent", "running", "Preserving the product, variant and budget constraints from your request.")
        query = clean_text(query, 700)
        if product_url:
            set_step(job_id, "url", "running", "Reading public product metadata from the supported retailer link.")
            if safe_retail_url(product_url):
                linked = extract_product_page(product_url)
            else:
                linked = None
            if linked:
                q_from_url = linked["title"]
                query = f"{q_from_url} {intent_text}".strip() if intent_text else q_from_url
                set_step(job_id, "url", "done", "Product page metadata extracted; dynamic or blocked fields may still be unavailable.")
            else:
                parsed = urlparse(product_url)
                if not allowed_domain(parsed.hostname or ""):
                    set_step(job_id, "url", "warning", "This link is not from a supported mainstream retailer domain. Paste a link from one of the listed stores, or search by product name.")
                    query = ""
                else:
                    slug = unquote(parsed.path.rsplit("/", 1)[-1]).replace("-", " ").replace("_", " ")
                    query = " ".join(part for part in (slug or parsed.hostname, intent_text) if part).strip()
                    linked = None
                    set_step(job_id, "url", "warning", "The retailer blocked automatic metadata access; searching by the link's product slug instead.")
        else:
            linked = None
            set_step(job_id, "url", "done", "No pasted product link; proceeding with the typed product search.")
        if not query.strip():
            raise ValueError("Enter a product name or a product link from a supported retailer.")
        set_step(job_id, "intent", "done", f"Search phrase prepared: {choose_query(query)}")
        search_query = choose_query(query)
        set_step(job_id, "search", "running", "Searching supported marketplace domains; listings depend on search-provider availability.")
        products, source, query_count = search_marketplaces(search_query, lambda k, st, dt: set_step(job_id, k, st, dt))
        dataset_matches = search_local_dataset(search_query)
        if dataset_matches:
            products.extend(dataset_matches)
            source += " + imported local dataset"
        if linked:
            products.insert(0, linked)
        products = normalize_results(products)
        for product in products:
            if not product.get("alternate_store_links"):
                product["alternate_store_links"] = product_store_links(product.get("title", ""), search_query, product.get("merchant"))
        set_step(job_id, "search", "done" if products else "warning", f"Completed {query_count} search request(s) via {source}; {len(products)} supported-retailer listing(s) returned before filters.")
        set_step(job_id, "normalize", "running", "Normalizing retailer names and extracting surfaced INR prices, ratings and review counts.")
        budget = budget_from_query(search_query)
        retrieved_products = list(products)
        products, over_budget_count, unknown_price_count = enforce_budget(retrieved_products, budget)
        set_step(job_id, "normalize", "done", f"Kept {len(products)} result(s) after applying request constraints; missing price data is never assumed affordable.")
        set_step(job_id, "rank", "running", "Ranking eligible results with the Java ranking microservice when available, otherwise the transparent Python fallback.")
        ranking_engine = rank_results(products)
        set_step(job_id, "rank", "done", f"Ranking engine: {ranking_engine}. Price, rating and review-count sorts are also available.")
        set_step(job_id, "history", "running", "Recording each price actually surfaced by a retrieved result.")
        observed = remember_products(retrieved_products)
        set_step(job_id, "history", "done", f"Saved {observed} new price observation(s). A real trend needs repeated observations over time.")
        set_step(job_id, "summary", "running", "Writing a brief recommendation from retrieved data only.")
        if budget is not None and not products:
            summary = (f"No retrieved listing could be verified at or below ₹{budget:,.0f}. "
                       f"{over_budget_count} surfaced result(s) were above budget and {unknown_price_count} had no usable price, so they are not shown as matches. "
                       "No structured shopping provider returned usable listings. Check SerpAPI/Serper/Tavily configuration and provider responses, then retry.")
        else:
            summary = make_summary(search_query, products, source, budget)
        set_step(job_id, "summary", "done", "Recommendation summary completed; missing evidence is called out.")
        save_search_history(search_query, len(products))
        if budget is not None and not retrieved_products:
            data_notice = (f"No source-backed listings were retrieved, so no matches can be verified against the ₹{budget:,.0f} ceiling. "
                           "Deal-It did not relax the budget or invent prices; check the configured shopping-provider keys/network and retry.")
        elif budget is not None:
            data_notice = (f"Hard budget applied: showing only listings with a surfaced price at or below ₹{budget:,.0f}. "
                           f"Excluded {over_budget_count} over-budget and {unknown_price_count} unpriced result(s); unpriced items are not assumed affordable.")
        else:
            data_notice = ("No eligible product listing was retrieved from the configured search providers. The buttons below open category-relevant retailer searches; they are not verified product listings. Check SerpAPI/Serper/Tavily keys and network access if this persists."
                           if not products else "Retailer listing snippets can be incomplete or stale. Confirm details on the linked product page.")
        if GEMINI_API_KEY and GEMINI_LAST_ERROR and not retrieved_products:
            data_notice += f" Gemini diagnostic: {GEMINI_LAST_ERROR}"
        if dataset_matches:
            data_notice += f" {len(dataset_matches)} relevant record(s) from your imported dataset are reference data, not live offers."
        offer_hints = [p for p in retrieved_products if not p.get("user_dataset") and not p.get("demo") and re.search(r"\b(coupon|bank offer|exchange offer|no cost emi|cashback|discount|save \d+%|\d+% off)\b", p.get("snippet", ""), re.I)]
        result = {
            "query": search_query, "products": products, "summary": summary, "source": source,
            "store_links": marketplace_links(search_query), "is_demo": False, "data_notice": data_notice,
            "budget": budget, "budget_excluded_over": over_budget_count, "budget_excluded_unpriced": unknown_price_count,
            "retrieved_listing_count": len(retrieved_products), "searched_at": utc_now(), "search_request_count": query_count,
            "ranking_engine": ranking_engine, "local_dataset_matches": len(dataset_matches), "offer_hints": offer_hints,
        }
        finish_job(job_id, result=result)
    except Exception as exc:
        for key in ("intent", "search", "normalize", "rank", "history", "summary"):
            set_step(job_id, key, "error" if key == "search" else "warning", "Stopped because the previous stage could not finish.")
        finish_job(job_id, error=str(exc) if isinstance(exc, ValueError) else "The search could not complete. Check the network/provider configuration and try again.")


def demo_results(query: str = "smartphone") -> dict:
    data = json.loads((DATA_DIR / "sample_catalog.json").read_text(encoding="utf-8"))
    q = query.lower()
    if any(w in q for w in ("shoe", "sneaker", "running", "footwear")):
        category = "shoes"
    elif any(w in q for w in ("laptop", "notebook", "coding pc", "student pc")):
        category = "laptop"
    elif any(w in q for w in ("shirt", "clothing", "jeans", "fashion", "apparel", "dress", "t-shirt")):
        category = "clothing"
    elif any(w in q for w in ("headphone", "earbud", "earphone", "audio")):
        category = "headphones"
    else:
        category = "phone"
    products = [p for p in data["products"] if p["category"] == category]
    # Clone to avoid accidental mutation of the fixture.
    products = [dict(p, image=None, budget_match=None) for p in products]
    for p in products:
        p["product_id"] = p["product_id"]
        p["data_source"] = "Bundled illustrative demo dataset"
    return {
        "query": query, "products": products,
        "summary": "You are viewing illustrative sample records bundled with Deal-It. Prices, ratings, review counts and monthly chart points are fictional examples, not current store offers. Use a real search for purchase decisions.",
        "source": "Bundled illustrative demo dataset", "store_links": marketplace_links(query),
        "is_demo": True, "data_notice": data["notice"], "budget": budget_from_query(query),
        "searched_at": utc_now(), "search_request_count": 0, "offer_hints": [],
        "demo_histories": data["price_histories"],
    }


@app.get("/")
def index():
    return render_template("index.html", port=PORT)


@app.get("/api/ready")
def readiness():
    # Intentionally lightweight: launcher readiness must not depend on Ollama, Gemini,
    # retailer APIs, or any other external service.
    return jsonify({"ok": True, "app": "Deal-It", "ready": True})

@app.get("/api/health")
def health():
    local_ollama = ollama_status()
    local_ready = bool(local_ollama["running"] and local_ollama["model_installed"])
    ai_provider = "Gemini API" if GEMINI_API_KEY else "Local Ollama" if local_ready else "AI not configured"
    search_provider = (
        "SerpAPI / Google Shopping" if SERPAPI_API_KEY else
        "Serper / Google Shopping" if SERPER_API_KEY else
        "Tavily" if TAVILY_API_KEY else
        "Gemini Google Search grounding + public fallback" if GEMINI_API_KEY else
        "Public search fallback (Bing + DuckDuckGo)"
    )
    return jsonify({
        "ok": True, "app": "Deal-It", "version": "1.6.0", "time": utc_now(),
        "ai_configured": bool(GEMINI_API_KEY) or local_ready,
        "gemini_configured": bool(GEMINI_API_KEY), "gemini_model": GEMINI_MODEL if GEMINI_API_KEY else None,
        "gemini_last_error": GEMINI_LAST_ERROR or None,
        "ollama": local_ollama, "ai_provider": ai_provider,
        "search_provider": search_provider,
        "structured_search_configured": bool(GEMINI_API_KEY or SERPER_API_KEY or SERPAPI_API_KEY or TAVILY_API_KEY),
        "store_domains": len(STORES), "db_ready": DB_PATH.parent.exists(),
        "java_ranker_configured": bool(RANKER_URL),
    })

@app.post("/api/assistant/chat")
def assistant_chat():
    payload = request.get_json(silent=True) or {}
    question = clean_text(payload.get("message", ""), 1200)
    context = payload.get("products", [])
    if not question:
        return jsonify({"error": "Type a question for Deal-It first."}), 400
    provider = "Gemini API" if GEMINI_API_KEY else "Ollama local"
    model = GEMINI_MODEL if GEMINI_API_KEY else OLLAMA_MODEL
    try:
        answer = local_ai_chat(question, context if isinstance(context, list) else [])
        return jsonify({"answer": answer, "provider": provider, "model": model})
    except RuntimeError as exc:
        return jsonify({"error": str(exc), "provider": provider, "model": model}), 503

@app.post("/api/search/start")
def start_search():
    query = request.form.get("query", "") if request.content_type and request.content_type.startswith("multipart/form-data") else (request.get_json(silent=True) or {}).get("query", "")
    file = request.files.get("image") if request.files else None
    image_bytes = None
    image_mime = None
    steps = [
        {"key": "prompt", "label": "Request received", "state": "running", "detail": "Waiting for the search pipeline."},
        {"key": "image", "label": "Image scan / OCR", "state": "pending", "detail": "No image scan requested yet."},
        {"key": "url", "label": "Product link analysis", "state": "pending", "detail": "No pasted product link detected yet."},
        {"key": "intent", "label": "Product & intent parsing", "state": "pending", "detail": "Waiting."},
        {"key": "search", "label": "Marketplace research", "state": "pending", "detail": "Waiting."},
        {"key": "normalize", "label": "Price & review extraction", "state": "pending", "detail": "Waiting."},
        {"key": "rank", "label": "Comparison rankings", "state": "pending", "detail": "Waiting."},
        {"key": "history", "label": "Price history recording", "state": "pending", "detail": "Waiting."},
        {"key": "summary", "label": "Recommendation summary", "state": "pending", "detail": "Waiting."},
    ]
    if file and file.filename:
        if not file.mimetype or not file.mimetype.startswith("image/"):
            return jsonify({"error": "Please upload a supported image file."}), 400
        image_bytes = file.read(10 * 1024 * 1024 + 1)
        if len(image_bytes) > 10 * 1024 * 1024:
            return jsonify({"error": "Image too large. Maximum size is 10 MB."}), 413
        image_mime = file.mimetype
    if not clean_text(query, 700) and not image_bytes:
        return jsonify({"error": "Enter a product or attach an image."}), 400
    job_id = hashlib.sha256(f"{time.time_ns()}-{query}".encode()).hexdigest()[:18]
    with _jobs_lock:
        # Keep this in-memory queue modest for a local single-user app.
        for old_id in list(_jobs):
            if time.time() - _jobs[old_id]["created_at"] > 1800:
                _jobs.pop(old_id, None)
        _jobs[job_id] = {"id": job_id, "status": "running", "steps": steps, "result": None, "error": None, "created_at": time.time(), "updated_at": time.time()}
    thread = threading.Thread(target=_process_job, args=(job_id, clean_text(query, 700), image_bytes, image_mime), daemon=True)
    thread.start()
    return jsonify({"job_id": job_id}), 202


@app.get("/api/jobs/<job_id>")
def get_job(job_id: str):
    with _jobs_lock:
        job = _jobs.get(job_id)
        if not job:
            return jsonify({"error": "Search session expired or not found."}), 404
        return jsonify({k: v for k, v in job.items() if k not in ("created_at", "updated_at")})


@app.post("/api/demo")
def demo():
    payload = request.get_json(silent=True) or {}
    query = clean_text(payload.get("query") or "smartphone", 500)
    data = demo_results(query)
    return jsonify(data)


@app.get("/api/dataset")
def dataset_status():
    with db_connect() as conn:
        count = conn.execute("SELECT COUNT(*) AS n FROM dataset_products").fetchone()["n"]
        latest = conn.execute("SELECT MAX(imported_at) AS t FROM dataset_products").fetchone()["t"]
    return jsonify({"count": count, "last_imported_at": latest, "storage": "local SQLite", "note": "Imported records are knowledge-base/reference data, not verified live offers."})


@app.post("/api/dataset/import")
def dataset_import():
    uploaded = request.files.get("dataset")
    if not uploaded or not uploaded.filename:
        return jsonify({"error": "Choose a CSV or JSON dataset file first."}), 400
    if not uploaded.filename.lower().endswith((".csv", ".json")):
        return jsonify({"error": "Only .csv and .json datasets are supported."}), 400
    raw = uploaded.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        return jsonify({"error": "Dataset too large. Maximum size is 10 MB."}), 413
    try:
        decoded = raw.decode("utf-8-sig")
        if uploaded.filename.lower().endswith(".json"):
            loaded = json.loads(decoded)
            records = loaded.get("products", []) if isinstance(loaded, dict) else loaded
        else:
            records = list(csv.DictReader(io.StringIO(decoded)))
    except (UnicodeDecodeError, json.JSONDecodeError, csv.Error):
        return jsonify({"error": "Could not parse file. Use UTF-8 CSV or valid JSON."}), 400
    if not isinstance(records, list) or not records:
        return jsonify({"error": "Dataset must contain a non-empty list of product records."}), 400
    if len(records) > 20000:
        return jsonify({"error": "Dataset limit is 20,000 records per import."}), 400
    prepared = []
    skipped = 0
    for index, row in enumerate(records):
        if not isinstance(row, dict):
            skipped += 1; continue
        title = clean_text(row.get("title") or row.get("product_name") or row.get("name"), 250)
        if not title:
            skipped += 1; continue
        brand = clean_text(row.get("brand"), 100)
        category = clean_text(row.get("category"), 100)
        merchant = clean_text(row.get("merchant") or row.get("store") or "Imported dataset", 100)
        url = clean_text(row.get("url") or row.get("product_url"), 1000)
        if url:
            parsed_url = urlparse(url)
            if parsed_url.scheme not in ("http", "https") or not allowed_domain(parsed_url.hostname or "") or parsed_url.username or parsed_url.password:
                # Preserve local knowledge, but don't expose an unsafe/off-scope destination.
                url = ""
        domain = (urlparse(url).hostname or "").lower().removeprefix("www.") if url else ""
        def parse_num(value):
            if value is None or str(value).strip() == "": return None
            raw_value = re.sub(r"[^0-9.\-]", "", str(value))
            try: return float(raw_value) if raw_value else None
            except ValueError: return None
        price = parse_num(row.get("price"))
        rating = parse_num(row.get("rating"))
        reviews_num = parse_num(row.get("review_count") or row.get("ratings_count") or row.get("reviews_count"))
        if price is not None and price < 0: price = None
        if rating is not None and not 0 <= rating <= 5: rating = None
        review_count = max(0, int(reviews_num)) if reviews_num is not None and reviews_num >= 0 else None
        description = clean_text(row.get("description") or row.get("summary") or row.get("features"), 2000)
        raw_reviews = row.get("reviews") or row.get("review_texts") or []
        if isinstance(raw_reviews, str):
            try:
                maybe = json.loads(raw_reviews)
                raw_reviews = maybe if isinstance(maybe, list) else [raw_reviews]
            except json.JSONDecodeError:
                raw_reviews = [x.strip() for x in raw_reviews.split(" || ") if x.strip()]
        if not isinstance(raw_reviews, list): raw_reviews = [str(raw_reviews)]
        reviews = [clean_text(v, 800) for v in raw_reviews if clean_text(v, 800)][:50]
        pid = "dataset-" + hashlib.sha256(f"{title}|{brand}|{merchant}|{url}".lower().encode()).hexdigest()[:14]
        prepared.append((pid, title, brand, category, merchant, domain, price, rating, review_count, description, json.dumps(reviews, ensure_ascii=False), url, utc_now()))
    if not prepared:
        return jsonify({"error": "No valid product rows found. Each row needs a title/product_name/name column."}), 400
    with db_connect() as conn:
        for row in prepared:
            conn.execute("""INSERT INTO dataset_products(product_id,title,brand,category,merchant,domain,price,rating,review_count,description,reviews_json,url,imported_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(product_id) DO UPDATE SET
                title=excluded.title,brand=excluded.brand,category=excluded.category,merchant=excluded.merchant,domain=excluded.domain,
                price=excluded.price,rating=excluded.rating,review_count=excluded.review_count,description=excluded.description,
                reviews_json=excluded.reviews_json,url=excluded.url,imported_at=excluded.imported_at""", row)
    return jsonify({"ok": True, "imported": len(prepared), "skipped": skipped, "note": "Imported rows are reference data, not current verified retailer offers."})


@app.delete("/api/dataset")
def clear_dataset():
    with db_connect() as conn:
        conn.execute("DELETE FROM dataset_products")
    return jsonify({"ok": True})


@app.get("/api/product/<pid>/history")
def product_history(pid: str):
    if pid.startswith("demo-"):
        data = json.loads((DATA_DIR / "sample_catalog.json").read_text(encoding="utf-8"))
        product = next((p for p in data["products"] if p["product_id"] == pid), None)
        if not product:
            return jsonify({"error": "Product not found."}), 404
        values = data["price_histories"].get(pid, [])
        months = ["May", "Jun", "Jul", "Aug", "Sep", "Oct"][-len(values):]
        return jsonify({"product": product, "points": [{"label": m, "price": val} for m, val in zip(months, values)], "is_demo": True,
                        "notice": "Illustrative monthly sample data, not observed marketplace prices."})
    with db_connect() as conn:
        product = conn.execute("SELECT * FROM products WHERE product_id=?", (pid,)).fetchone()
        rows = conn.execute("SELECT price,captured_at FROM price_observations WHERE product_id=? ORDER BY observation_id", (pid,)).fetchall()
    if not product:
        return jsonify({"error": "No saved price observation for this item yet."}), 404
    return jsonify({"product": json.loads(product["data_json"]), "points": [{"label": r["captured_at"], "price": r["price"]} for r in rows],
                    "is_demo": False, "notice": "History contains only prices Deal-It actually observed during searches on this device. It is not a third-party historical price feed."})


@app.get("/api/saved")
def get_saved():
    with db_connect() as conn:
        rows = conn.execute("SELECT p.data_json, s.saved_at FROM saved_products s JOIN products p ON p.product_id=s.product_id ORDER BY s.saved_at DESC").fetchall()
    return jsonify({"items": [{**json.loads(r["data_json"]), "saved_at": r["saved_at"]} for r in rows]})


@app.post("/api/saved")
def add_saved():
    payload = request.get_json(silent=True) or {}
    item = payload.get("product") or {}
    pid = clean_text(item.get("product_id"), 80)
    if not pid or item.get("demo"):
        return jsonify({"error": "Only real search listings can be saved to the local watchlist. Demo data is temporary."}), 400
    with db_connect() as conn:
        exists = conn.execute("SELECT product_id FROM products WHERE product_id=?", (pid,)).fetchone()
        if not exists:
            return jsonify({"error": "This listing has no saved real-price observation yet. Search again after price details are available."}), 400
        conn.execute("INSERT OR IGNORE INTO saved_products(product_id,saved_at) VALUES(?,?)", (pid, utc_now()))
    return jsonify({"ok": True, "product_id": pid})


@app.delete("/api/saved/<pid>")
def remove_saved(pid: str):
    with db_connect() as conn:
        conn.execute("DELETE FROM saved_products WHERE product_id=?", (pid,))
    return jsonify({"ok": True})


@app.post("/api/local-data/clear")
def clear_local_data():
    with db_connect() as conn:
        conn.execute("DELETE FROM price_observations")
        conn.execute("DELETE FROM products")
        conn.execute("DELETE FROM saved_products")
        conn.execute("DELETE FROM search_history")
    return jsonify({"ok": True})


@app.get("/api/recent-searches")
def recent_searches():
    with db_connect() as conn:
        rows = conn.execute("SELECT query,searched_at,result_count FROM search_history ORDER BY search_id DESC LIMIT 12").fetchall()
    return jsonify({"items": [dict(r) for r in rows]})


@app.get("/privacy")
def privacy():
    return render_template("index.html", legal_page="privacy", port=PORT)


@app.get("/terms")
def terms():
    return render_template("index.html", legal_page="terms", port=PORT)


@app.errorhandler(413)
def too_large(_exc):
    return jsonify({"error": "Request too large. Images must be 10 MB or smaller."}), 413


init_db()

if __name__ == "__main__":
    # Local-only by default; do not expose this development server directly to the internet.
    app.run(host=HOST, port=PORT, debug=False, threaded=True)
