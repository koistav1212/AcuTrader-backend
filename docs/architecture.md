# AcuTrader — System Architecture (Verified Dec 2026)

> **Audience:** Product Managers, Engineers, and Reviewers.  
> **Scope:** Reflects the **actual running codebase** in `backend/`, `agent/`, `ml_service/`, `render.yaml`, `docker-compose.yml`, and `.github/workflows/forecast.yml`—superseding aspirational claims in `architecture_research_report.md`.

---

## 1. Executive Summary

AcuTrader is an AI-powered equity research platform that turns 30 days of multi-source financial news and market data into two core user-facing capabilities:

1. **3-Day Probability-Weighted Forecasts (`"What will the price do over the next 3 trading days?"`)**  
   Orchestrated by `backend/` (`research` + `llm` modules), persisted in MongoDB (`forecasts`), and refreshed via GitHub Actions (`runBatch.js`) or `POST /api/research/:symbol/refresh`.
2. **Natural-Language Equity Q&A (`"Why did NVDA fall in the past week?"`)**  
   Orchestrated by `agent/` (FastAPI + LangGraph `StateGraph`), proxied via `POST /api/ask`, using FinBERT sentiment and event impact scoring imported from `ml_service/` as a Python library.

### High-Level Topology

```mermaid
flowchart LR
    FE["Frontend / Client"] -->|"REST API"| BE["backend/ (Node.js + Express)"]
    BE -->|"Forecasts, Runs, Users, Portfolios"| MONGO[("MongoDB Atlas")]
    BE -->|"symbol_catalog"| PG[("PostgreSQL / Prisma")]
    BE -->|"POST /ask"| AG["agent/ (FastAPI + LangGraph)"]
    AG -->|"GET /api/news, /api/market"| BE
    AG -->|"Python library import (FinBERT, Impact)"| ML_LIB["ml_service/news/*"]
    BE -.->|"ML_SERVICE_URL (Broken /predict)"| ML_APP["ml_service/app.py"]
    GHA["GitHub Actions (forecast.yml)"] -->|"node scripts/runBatch.js"| MONGO
```

---

## 2. Services Overview

| Service | Runtime & Framework | Role | Status |
|---|---|---|---|
| **`backend/`** | Node.js 20 / Express | Public API gateway, market/news ingestion, 3-day LLM forecast pipeline, MongoDB & Prisma persistence | **Active** |
| **`agent/`** | Python 3.11 / FastAPI + LangGraph | Multi-step RAG Q&A (`POST /ask`) and deterministic analytics (`/sentiment-trend`, `/top-events`) | **Active** |
| **`ml_service/`** | Python 3.11 / FastAPI | Shared NLP library (`FinBERT`, `MiniLM`, `impact`) imported by `agent/`; its FastAPI server (`app.py`) fails to boot `/predict` due to missing modules | **Library works; `app.py` broken** |

---

## 3. Stepwise Data Flows

### Flow A — Daily 3-Day Forecast Generation (Batch & On-Demand Refresh)

Triggered either by **GitHub Actions** (`.github/workflows/forecast.yml` → `backend/scripts/runBatch.js`) or **on-demand** (`POST /api/research/:symbol/refresh` with `x-refresh-token`):

1. **Idempotency & Concurrency Guard** (`dailyForecastJob.js` / `research.controller.js`)  
   - Checks MongoDB `AnalysisRun` for `(symbol, NY_today, pipeline_version="v1.0")`. If `SUCCESS`, skips work (`ALREADY_FRESH_TODAY`). On-demand refresh also uses an in-memory `inFlightRefreshes` lock (`IN_PROGRESS`).
2. **Market & OHLCV Ingestion** (`MarketDataService.js`)  
   - Fetches quotes in parallel from `TwelveData`, `SEC`, `Finnhub`, `AlphaVantage`, and `Yahoo` (disabled when `QUOTE_SOURCE_YAHOO=false`), merging fields and scoring `dataQuality.completeness`.  
   - Fetches 5-year daily OHLCV history (with `PythonMarketProvider` → `TwelveData` fallback) and computes technicals (`SMA20/50/200`, `EMA9/21`, `RSI14`, `MACD`, `Bollinger`, `ATR14`, `volatility`).  
   - **Gate:** If `market` is missing or `history.length < 20`, aborts with `insufficient_input_data`.
3. **30-Day News Ingestion & Deduplication** (`news.service.js`)  
   - Fetches from **Finnhub**, **Google News RSS**, and **Tavily** (`search_depth: "advanced"`, `topic: "news"`).  
   - Filters out invalid/out-of-window dates and noisy domains, then runs **exact-match + same-day Jaccard (`>= 0.7`) deduplication** (keeping the earliest article per cluster).  
   - Writes `01_raw_news.json` and `02_validated_news.json` to `ml_service/news_audit_artifacts/<SYMBOL>/<DATE>/`.
4. **Token-Budgeted LLM Synthesis** (`llm.service.js` + `llm.provider.js`)  
   - Computes `newsBudget = LLM_MAX_INPUT_TOKENS - staticTokens - contextTokens - 200` and packs newest articles up to budget.  
   - Calls Groq (`LLM_PRIMARY_MODEL`, round-robin across comma-separated models with per-model 60s token-bucket rate limiting) with OpenRouter fallback (`402` fails over immediately without retry).  
   - Validates JSON schema, probabilities, and `evidence_ids`.
5. **Self-Verification & Persistence** (`research.service.js`)  
   - Runs `verifyForecast()` (9 automated checks: NY trading dates, OHLCV close match, 48h news freshness, no future leakage, evidence ID resolution, probability sum = 1.0, direction match, and `1σ` target spread).  
   - Upserts the full payload + `verification` block into MongoDB **`forecasts`** (90-day TTL) and writes debugging JSONs to `backend/data/forecasts/<SYMBOL>/`.

### Flow B — Serving Forecasts & Provenance to the Frontend

All three read endpoints share **MongoDB `forecasts`** as the single source of truth (no disk reads):

- `GET /api/research/:symbol` (and alias `GET /api/forecast/:symbol`) → returns the latest forecast for `:symbol`, or `{ stale: true, age_days, refresh_available }` if older than `MAX_FORECAST_AGE_DAYS` (default `4`).
- `POST /api/research/batch` → returns Mongo-backed forecasts (with staleness flags) for an array of symbols.
- `GET /api/research/:symbol/provenance` → returns a lightweight audit summary (`generatedAt`, `referenceDate`, `ageDays`, `stale`, `articleCount`, `llmModel`, `inputTokens`, `outputTokens`, `finishReason`, `verification.passed`, `failedChecks`).

### Flow C — Natural-Language Q&A (`POST /api/ask` → `agent/`)

When a user asks a free-text question (e.g. *"Why did NVDA fall in the past week?"*):

1. **Gateway Proxy (`backend/src/modules/ask/`)** forwards `POST /api/ask` to `agent/` (`POST /ask`).
2. **LangGraph `StateGraph` (`agent/src/acutrader_agent/graph/builder.py`)** executes:
   ```
   START
     │
     ▼
   fetch_news ──(< ASK_MIN_ARTICLES_BEFORE_WIDEN)──► widen_news_window ──┐
     │ (>= threshold)                                                    │
     ▼                                                                   ▼
   fetch_market ◄────────────────────────────────────────────────────────┘
     │   (calls backend /api/market/history & /quote)
     ▼
   score_events
     │   (imports ml_service.news.sentiment + ml_service.news.impact)
     ▼
   rank_and_filter
     │   (keeps impact_score >= ASK_MIN_IMPACT_SCORE, top-K;
     │    falls back to top-N + low_confidence=true if none pass)
     ▼
   synthesize_answer
     │   (LLM synthesis via OpenRouter primary / Groq fallback)
     ▼
   verify_answer
     │   (checks that answer cites a real evidence_id)
     ├─(citation_ok=false & retries left)──► synthesize_answer (max 1 retry)
     └─(ok or retries exhausted)──► END
   ```
3. **Deterministic Sibling Endpoints on `agent/` (no LLM call):**
   - `GET /sentiment-trend?symbol=NVDA&days=30` — FinBERT sentiment trend over N days (`handlers/sentiment_trend.py`).
   - `GET /top-events?symbol=NVDA&days=30&top_k=3` — Top-K ranked news events (`handlers/top_events.py`).

---

## 4. `ml_service/` Complete File Inventory & Usage Map

`ml_service/` is packaged via `ml_service/pyproject.toml` so `agent/` can import its working NLP modules directly, while `ml_service/app.py` itself is currently broken at startup.

| File / Directory | What It Does | Currently Used? | Where / Status |
|---|---|---|---|
| `news/sentiment.py` | Loads FinBERT (`ProsusAI/finbert`), scores headline/summary sentiment | **Yes** | Imported by `agent/` (`models/sentiment.py`, `handlers/sentiment_trend.py`) |
| `news/impact.py` | Extracts event-type impact & materiality scores | **Yes** | Imported by `agent/` (`models/impact.py`, `handlers/top_events.py`) |
| `news/embeddings.py` | Generates MiniLM sentence embeddings | **Library OK** | Imported by `app.py`; usable standalone |
| `news/dedup.py`, `intent.py`, `verification.py` | Legacy Python news dedup/intent/verification helpers | **No** | Superseded by Node `news.service.js` & `research.service.js` |
| `calibration/probabilities.py` | Bull/neutral/bear probability & target calibration | **Library OK** | Imported by `app.py`; usable standalone |
| `features/market.py`, `technical.py`, `fusion.py` | Feature engineering helpers for tabular ML | **No** | Only imported by broken `app.py` |
| `indicators.py`, `fundamentals.py`, `extract_training_data.py`, `generate_insights.py`, `verify_pipeline.py` | Standalone/legacy indicator & training scripts | **No** | Offline utilities / legacy |
| `models/` (`lstm_global.onnx`, `xgboost_local_d1..d3.joblib`, `ridge_global_d1..d3.joblib`, `scaler.pkl`, `feature_schema.json`) | Saved ML model artifacts | **No** | Unused at runtime |
| `app.py` | FastAPI server exposing `/predict` and `/train` | **Broken** | Fails to boot: imports missing `forecasting.ensemble`, `strategy`, and `market_data` |
| `forecasting/` | Empty directory | **Broken** | Missing `ensemble.py` expected by `app.py` |
| `news_audit_artifacts/` | JSON dumps of raw/validated news & pipeline outputs | **Yes** | Written by `backend/` during `audit: true` runs; uploaded by GitHub Actions |

---

## 5. Deployment, Scheduling & Health

- **Render (`render.yaml`):**
  1. `acutrader-backend` (`web`, Node, `rootDir: backend`)
  2. `acutrader-ml` (`pserv`, Python, `rootDir: ml_service` — kept for parity; `/predict` broken)
  3. `acutrader-agent` (`pserv`, Python, `rootDir: agent`, points `BACKEND_URL` at `acutrader-backend`)
- **Local Dev (`docker-compose.yml`):** Mirrors the 3 services + `mongo` container (`agent/` builds from repo root to include sibling `ml_service/`).
- **Daily Batch (`.github/workflows/forecast.yml`):** Runs `node scripts/runBatch.js` on schedule (`17 22 * * 1-5` and `17 1 * * 2-6` UTC) or `workflow_dispatch` with optional `symbols` input, failing the job if `< 60%` of tickers succeed, and uploads `ml_service/news_audit_artifacts/` for 14 days.
- **Health Endpoints:**
  - `GET /api/health/providers` (`backend`) — LLM preflight, last success, and last failure code.
  - `GET /api/ml/health` (`backend`) — checks `ML_SERVICE_URL`.
  - `GET /health` & `GET /ready` (`agent`) — liveness vs. FinBERT + backend readiness.

---

## 6. Known Gaps & Active Issues

1. **Missing `ml_service` modules:** `forecasting/ensemble.py`, `strategy.py`, and `market_data.py` do not exist, preventing `ml_service/app.py` from booting `/predict` (and causing `PythonMarketProvider` `ECONNREFUSED` fallback to `TwelveData`).
2. **LLM reasoning token truncation at default `2000`:** Groq reasoning models (`openai/gpt-oss-120b`, `openai/gpt-oss-20b`, `qwen/qwen3.8-27b`) consume thinking tokens out of `max_tokens`; setting `LLM_MAX_OUTPUT_TOKENS=4000` with `openai/gpt-oss-20b` resolves truncation within the 8,000 TPM limit.
3. **Sequential 25-ticker batch timeout & `RUNNING` lock:** In `dailyForecastJob.js`, if a ticker throws or the 45-minute GitHub Actions job times out, `AnalysisRun` can remain stuck in `status: "RUNNING"` without being marked `FAILED`.
4. **Partial quote completeness (`35.3%–44.7%`):** `YahooProvider` fails (`429` crumb / layout change, disabled via `QUOTE_SOURCE_YAHOO=false`), `AlphaVantage` exhausts its 25 req/day free tier, and `performance`/`alpha` fields remain `null`.
