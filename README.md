<div align="center">

# 🛒 Deal-It

**An AI shopping research assistant for Indian e-commerce. Describe what you want and your budget, and Deal-It finds, filters and ranks listings across major retailers.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)
![Flask](https://img.shields.io/badge/Flask-3.1-000000?style=flat-square&logo=flask&logoColor=white)
![Gemini](https://img.shields.io/badge/Google-Gemini-8E75B2?style=flat-square&logo=googlegemini&logoColor=white)
![Java](https://img.shields.io/badge/Java%2017-Ranker-ED8B00?style=flat-square&logo=openjdk&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-ready-2496ED?style=flat-square&logo=docker&logoColor=white)
![Tests](https://img.shields.io/badge/tests-pytest%20%7C%20JUnit%205-0A9EDC?style=flat-square&logo=pytest&logoColor=white)

### [🌐 Live demo](https://deal-it.onrender.com/) · [Quick start](#-quick-start) · [Architecture](#%EF%B8%8F-architecture) · [DevOps](#-devops--testing)

</div>

---

## 💡 What it does

Type something like *"wireless earbuds with ANC under ₹5,000"*. Deal-It works out what you mean, searches supported Indian retailers, **drops anything over budget or without a usable price**, ranks what's left, and lets you ask follow-up questions about the results.

**Retailers covered:** Amazon · Flipkart · Croma · Reliance Digital · Vijay Sales · Tata CLiQ · Myntra · AJIO · Nykaa · Snapdeal

## ✨ Features

- 💬 **Natural-language search** with Gemini-powered query understanding and search grounding
- 💰 **Hard budget filter:** over-budget or unpriced listings never count as matches
- 🏆 **Ranking** by price, rating and review volume, using a Python ranker or an optional **Java microservice**
- 🤖 **Assistant chat** for follow-up questions and comparisons on your results
- 🖼️ **Image-assisted queries** when a vision provider (Gemini/Ollama) is configured
- 🔗 **Alternate-retailer links** to check the same product elsewhere
- 📈 **Price history** from prices observed by your installation
- ⭐ **Saved products and recent searches**, stored locally in SQLite
- 🧪 **Demo mode:** runs with **no API keys**, using a bundled sample catalogue

## 🚀 Quick start

**Prerequisites:** Python 3.10+ (3.12 recommended) and Git.

```bash
git clone https://github.com/vijayadi090405/deal-it.git
cd deal-it

python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate

pip install -r requirements.txt
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
python app.py
```

Open **http://127.0.0.1:8787**. 🎉

> [!TIP]
> **One-command launch:** `./run.sh` (macOS/Linux) or `run.bat` (Windows) creates the venv, installs dependencies, copies `.env` and starts the app.

### 🔑 API keys (optional)

The app works without keys in demo mode. Add keys to `.env` to unlock live features:

| Variable | Unlocks | Get one |
|---|---|---|
| `GEMINI_API_KEY` | Query understanding, grounded search, summaries, assistant chat | [Google AI Studio](https://aistudio.google.com/apikey) (free tier) |
| `SERPAPI_API_KEY` / `SERPER_API_KEY` | Structured shopping results | [serpapi.com](https://serpapi.com) / [serper.dev](https://serper.dev) |
| `TAVILY_API_KEY`, `OPENAI_API_KEY` | Extra search / AI providers | optional |
| `OLLAMA_BASE_URL` | Local vision model for image queries | [ollama.com](https://ollama.com) |
| `RANKER_URL` | Use the Java ranking service (e.g. `http://127.0.0.1:8790`) | see below |
| `DEALIT_HOST` / `DEALIT_PORT` | Bind address (default `127.0.0.1:8787`) | – |

Without a search key, Deal-It falls back to public Bing/DuckDuckGo results. These can be rate-limited or incomplete.

## 🏗️ Architecture

![Deal-It architecture](docs/dealit-architecture.png)

```mermaid
flowchart LR
    UI[Browser UI<br/>HTML · CSS · JS] --> API[Flask API<br/>app.py]
    API --> G[Gemini<br/>query understanding + grounding]
    API --> S[Search providers<br/>SerpAPI · Serper · Bing/DDG fallback]
    API --> DB[(SQLite<br/>history · saved · prices)]
    API -. optional .-> R[Java ranker<br/>:8790 /rank]
    API --> PR[Python ranker<br/>fallback]
```

## ☕ Optional: Java ranking service

```bash
cd ranking-service
mvn clean package
java -jar target/ranking-service-1.0.0.jar   # listens on :8790 (override with RANKER_PORT)
```

Then set `RANKER_URL=http://127.0.0.1:8790` in `.env`. If the service is unreachable, Deal-It switches to the Python ranker on its own.

## 🧪 DevOps & testing

| | |
|---|---|
| **Unit tests** | `pip install -r requirements-dev.txt` → `python -m pytest -q tests/test_app.py` |
| **UI tests** | `tests/test_ui_selenium.py` (needs a running app and a browser driver) |
| **Java tests** | `cd ranking-service && mvn test` (JUnit 5) |
| **Docker** | `docker compose up --build` → http://127.0.0.1:8787 |
| **CI** | `Jenkinsfile` pipeline + `sonar-project.properties` for SonarQube |
| **Kubernetes** | example manifests in `k8s/` |
| **Docs** | release plan, monitoring, source-control and bug workflow in `docs/` |

## 📁 Project structure

```text
deal-it/
├── app.py                 # Flask API: search, ranking, assistant, history
├── launcher.py            # used by run.sh / run.bat
├── templates/ · static/   # UI
├── data/                  # sample catalogue (SQLite DB is created here at runtime)
├── ranking-service/       # Java 17 ranking microservice (Maven)
├── tests/                 # pytest + Selenium
├── docs/                  # architecture diagram & process docs
├── k8s/                   # Kubernetes manifests
├── Dockerfile · docker-compose.yml · Jenkinsfile
└── .env.example
```

## ☁️ Deploy your own (Render, free)

| Setting | Value |
|---|---|
| Build command | `pip install -r requirements.txt` |
| Start command | `gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 4 --timeout 120` |
| Environment | add `GEMINI_API_KEY` (optional) in Render → Environment, never in the repo |

Free instances sleep after 15 minutes and have an ephemeral disk, so saved items and history reset on restart.

## ⚠️ Good to know

- Prices come from public sources and can be stale. Always check the final price at checkout.
- Price history only starts when *your* installation first sees a product.
- The ranking score is a heuristic, not a verdict on the "best" product.
