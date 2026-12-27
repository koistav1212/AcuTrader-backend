# AcuTrader — current architecture (verified against the code, Dec 2026)

This supersedes the aspirational claims in `architecture_research_report.md` (Hawkes processes,
SHAP, PostgreSQL-only, LSTM fusion ensemble) with what is actually running, as verified by
import-checking and live runs.

## Services

1. **`backend/` (Node/Express)** — the gateway. Owns Mongo (forecasts, analysis runs, users,
   holdings) and a thin Postgres/Prisma slice (`symbol_catalog` lookups only). Modules:
   `market`, `news`, `research`, `llm`, `forecast`, and `ask` (new).
2. **`ml_service/` (Python/FastAPI)** — **partially broken, pre-existing**. `app.py` imports
   `forecasting.ensemble`, `strategy`, and `market_data`, none of which exist in this repo, so the
   process fails to boot `/predict` as a usable endpoint. The forecasting ensemble described in
   `architecture_research_report.md` is not actually present. **What does work and is reused**:
   `news/sentiment.py` (FinBERT), `news/impact.py`, `news/embeddings.py` (MiniLM),
   `calibration/probabilities.py` — all verified importable in isolation, now packaged
   (`pyproject.toml`) so other services can depend on them without duplicating the logic.
3. **`agent/` (Python/FastAPI + LangGraph)** — new. Answers free-text questions like *"why did
   NVDA fall in the past week"*. Does **not** call `ml_service`'s FastAPI app — it imports
   `news/sentiment.py` and `news/impact.py` directly as a library dependency, bypassing the
   broken `app.py`/`forecasting` path entirely.

## The two "agents" in this codebase — they answer different questions

| | `backend/.../research` + `llm` | `agent/` (new) |
|---|---|---|
| Question answered | "What will the price do in the next 3 trading days?" | "Why did the price move the way it did?" |
| Shape | Single straight-line async function, one LLM call, hard pass/fail | LangGraph `StateGraph` with threshold-gated retry/fallback nodes |
| Data sources | Node-native (Finnhub, Tavily, market providers) | Calls the **same backend `/api/news` and `/api/market` routes** — no duplicated fetch logic |
| Failure mode (observed live, NVDA, 2026-12-15) | Hard-fails to `llmSynthesis: {}` on LLM output truncation; nothing persisted | Never hard-fails to empty — falls back to top-N evidence by impact score, flags `low_confidence` instead |

## `agent/` graph

```
fetch_news ──(< MIN_ARTICLES)──► widen_news_window ──┐
     │ (>= MIN_ARTICLES)                              │
     ▼                                                 ▼
fetch_market ◄────────────────────────────────────────┘
     │
     ▼
score_events (FinBERT sentiment + impact score, via ml_service.news.*)
     │
     ▼
rank_and_filter  (threshold: impact_score >= MIN_IMPACT_SCORE, top-K;
                  falls back to top-N if nothing clears the bar)
     │
     ▼
synthesize_answer (LLM: OpenRouter primary / Groq fallback)
     │
     ▼
verify_answer  (threshold: answer must cite a real evidence_id)
     │
     ├─(fails, retries left)──► synthesize_answer (retry, max 1)
     └─(ok / retries exhausted)──► done
```

All thresholds are named env-var-driven constants in `agent/src/acutrader_agent/config.py`
(`ASK_MIN_IMPACT_SCORE`, `ASK_TOP_K_EVENTS`, `ASK_MIN_ARTICLES_BEFORE_WIDEN`, etc.) and are
returned in the API response under `thresholds_applied` for auditability.

## API

`POST /api/ask` (backend) → proxies to `POST /ask` (agent):

```json
{ "symbol": "NVDA", "question": "why did Nvidia stocks fall in the past week" }
```

```json
{
  "success": true,
  "answer": "...",
  "status": "ok",
  "price_move": { "pct_change": -6.68, "start_date": "...", "end_date": "...", "window_days": 7 },
  "ranked_events": [ { "evidence_id": "...", "title": "...", "impact_score": 0.81 } ],
  "thresholds_applied": { "min_impact_score": 0.3, "fallback_used": false }
}
```

## Deployment

`render.yaml` now has three services: `acutrader-backend` (web), `acutrader-ml` (pserv, kept for
parity though `/predict` is broken), `acutrader-agent` (pserv, new). `docker-compose.yml` mirrors
this for local dev, plus a `mongo` container. The agent's Docker build context is the repo root
(not `agent/`) because it needs `ml_service/` as a sibling local dependency.

## Known pre-existing issues (not fixed by this change, flagged for a separate task)
- `ml_service/forecasting/ensemble.py`, `ml_service/strategy.py`, `ml_service/market_data.py` are
  referenced by `app.py` but don't exist.
- The Node forecast pipeline (`research.service.js`) truncates LLM output for NVDA under the
  default `LLM_MAX_INPUT_TOKENS`/`LLM_MAX_OUTPUT_TOKENS` budget with the current GROQ model,
  hard-failing instead of persisting a forecast.
