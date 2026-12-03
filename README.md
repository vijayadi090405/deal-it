<div align="center">

# Deal-It

**An AI-assisted shopping research and price-comparison application for Indian online retail.**

![Python](https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-000000?logo=flask&logoColor=white)
![Java](https://img.shields.io/badge/Java%20Ranker-ED8B00?logo=openjdk&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

[Demo](#[demo](https://deal-it.onrender.com/)) · [Setup](#getting-started) · [Architecture](#architecture)

</div>

## Overview

Deal-It is a shopping research assistant that searches supported retailer sources, gathers product information, applies budget constraints, and helps users compare available listings. It combines AI-assisted, evidence-grounded research with deterministic filtering and ranking so users can make more informed shopping decisions.

The application is designed to be transparent about the limits of public search results: retailer pages may block automated access, surfaced prices may be incomplete or stale, and a source-reported price is not a guaranteed checkout price.

## Features

- Product search using natural-language queries.
- Supported retailer discovery and product-URL lookup.
- AI-assisted product research and concise comparison/follow-up responses when a provider is configured.
- Optional image-based product query assistance.
- Hard budget filtering: listings without a usable price or above the requested cap are not treated as qualifying matches.
- Product sorting/ranking using price, rating, review volume, and a ranking score.
- Alternate retailer search links for products.
- Local search history, saved products, and observation-based price history.
- Python ranking fallback and an optional Java ranking microservice.
- Tests, Docker/Compose configuration, Jenkins pipeline, SonarQube configuration, and educational Kubernetes manifests.

## Technology stack

- Python, Flask
- HTML, CSS, JavaScript
- SQLite for local persistence
- Gemini API as the primary configured AI/research provider; optional provider integrations are controlled by environment variables
- Java 17, Maven, JUnit 5 for the optional ranking service
- pytest and optional Selenium tests
- Docker, Docker Compose, Jenkins, SonarQube configuration, Kubernetes manifests

> The application uses prompt/configuration-based AI research and retrieval. It is **not described as a custom fine-tuned shopping model**. Provider availability and search coverage depend on configured services and their current policies.

## Screenshots and demo

- **Live demo:** `<!-- Add deployment URL when available -->`
- **Walkthrough:** `<!-- Add video URL -->`
- **Screenshots:** add compressed images under `assets/screenshots/`.

## Architecture

```text
Browser UI (templates/ + static/)
          |
          v
Flask application (app.py)
   |        |          |
   |        |          +--> External search / AI providers (optional keys)
   |        +------------> SQLite (local history / saved items / price observations)
   |
   +---------------------> Optional Java ranking service (ranking-service/)
```

The Python application includes a deterministic ranking fallback when the Java service is not configured. The Java service is optional for the normal application flow.

## Repository structure

```text
deal-it/
├── app.py
├── launcher.py
├── requirements.txt
├── requirements-dev.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── run.sh
├── run.bat
├── configure-gemini.ps1
├── templates/
├── static/
├── ranking-service/
│   ├── pom.xml
│   └── src/
├── tests/
├── docs/
├── k8s/
├── data/                 # Runtime database; keep local and ignored
├── assets/
│   └── screenshots/
├── README.md
└── .gitignore
```

## Getting started

### Prerequisites

- Python 3.10+ (the supplied project guide recommends Python 3.11+).
- Git.
- Optional: Java 17 and Maven for the Java ranking service.
- Optional: Docker Desktop for containerised startup.
- A provider API key for live AI-assisted research. Do not commit provider keys.

### 1. Clone the repository

```bash
git clone https://github.com/vijayadi090405/deal-it.git
cd deal-it
```

### 2. Create a virtual environment

Windows PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

macOS/Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. Install Python dependencies

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

For development tests:

```bash
pip install -r requirements-dev.txt
```

### 4. Configure environment variables

```bash
cp .env.example .env
```

On Windows PowerShell:

```powershell
Copy-Item .env.example .env
```

Add your own API key(s) to the local `.env` file. Gemini is the primary AI provider in the supplied configuration. Other providers and the optional ranker are controlled by the variables documented in `.env.example`. Never paste real keys into source files, screenshots, issues, or commits.

### 5. Start the application

```bash
python app.py
```

Open `http://127.0.0.1:8787` (unless `DEALIT_HOST` / `DEALIT_PORT` changes the local address).

The supplied `run.bat` / `run.sh` launchers can also be used after reviewing their behaviour and creating the local environment file.

## Optional Java ranking service

The Java ranking microservice is under `ranking-service/` and targets Java 17. From that directory:

```bash
mvn clean test package
```

Configure `RANKER_URL` only when the service is running and reachable. The Python fallback ranker remains available otherwise.

## Tests

```bash
python -m pytest -q tests/test_app.py
```

The Selenium UI test is optional and requires a running application plus a compatible browser/driver. See the project test notes before running it. Java tests:

```bash
cd ranking-service
mvn clean test
```

## Docker Compose

After configuring `.env` with your own credentials:

```bash
docker compose up --build
```

Open `http://127.0.0.1:8787`. Review the Compose file and environment configuration before using it outside a local development environment.

## Price-history behaviour

Price history is observation-based. Deal-It records price points when a product is encountered by this installation; it cannot reconstruct a product's historical prices from before the application began observing it. A single observation is not enough to establish a price trend.

## Limitations and responsible use

- Public search results can be blocked, throttled, incomplete, or stale.
- Prices, ratings, review counts, product variants, shipping charges, and offers must be verified on the retailer's checkout page.
- A direct product page may not be available; some actions therefore link to a product-specific retailer search instead.
- Image search assistance is not a dedicated reverse-image product index.
- The ranking score is a heuristic, not an objective guarantee of the best purchase.
- External AI/search providers may incur usage charges and are subject to their own rate limits and terms.
- Add authentication, rate limiting, secure secret management, and a production database before exposing a public deployment.

## Demo data

Use clearly labelled synthetic/demo catalogue data for screenshots and public demos. Do not upload customer information, API keys, local databases, logs, `.venv/`, or provider responses containing private information.

## Roadmap

- [ ] Add screenshots and a short end-to-end demo.
- [ ] Add a hosted demo with strict API quotas and abuse protection.
- [ ] Add deployment-specific environment documentation.
- [ ] Add CI checks for Python tests and Java tests.
- [ ] Document measured search coverage and ranking evaluation methodology.

## Free hosted demo (Render)

This repository can be deployed as a single Flask web service on Render. Use Python 3, build command `pip install -r requirements.txt`, and start command `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120`. Select the Free instance.

### Demo limitations and optional API keys

- The app opens without API keys. The bundled demo catalogue and deterministic ranking/follow-up behavior can be demonstrated without paid services.
- Live retailer discovery uses public Bing/DuckDuckGo fallbacks when no search-provider key is configured. These public sources can block automated requests or return incomplete results; this is not guaranteed live Google Shopping data.
- Set `GEMINI_API_KEY` in Render's Environment settings to enable Gemini-powered query understanding, summaries, and assistant responses.
- Set `SERPAPI_API_KEY` or `SERPER_API_KEY` to enable structured shopping-result providers. Provider accounts may have quotas or charges; check their current pricing before use.
- Image-based product identification requires a working vision provider. A local Ollama server at `127.0.0.1` on Render will not exist, so configure a supported remote vision provider before promising image recognition in the hosted demo.
- The optional Java ranker is not required; Python ranking fallback is included.

Do not put API keys in this repository. Add them only in Render → your service → Environment. Do not commit `.env`.

### Important free-host behavior

Render Free services sleep after 15 minutes without traffic and can take about a minute to wake. Their filesystem is temporary: SQLite history, saved products, imported datasets, and other runtime changes can disappear on restart, redeploy, or spin-down. Treat this deployment as a portfolio demo, not a persistent production service.
