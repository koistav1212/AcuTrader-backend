# AcuTrader — Verified Architecture & Multi-Agent Status (Dec 27, 2026)

> This file cross-checks the architecture description pasted into chat against the actual
> code in this repo (`agent/`, `ml_service/`, `backend/`, `render.yaml`, `docker-compose.yml`,
> `.github/workflows/`). Every claim below was independently re-verified by reading the
> source, not assumed from the pasted doc.

## TL;DR answer to "do we have real multi-agent orchestration?"

**Partially — one real LangGraph agent, not a multi-agent system.**

- `agent/` is a genuine LangGraph `StateGraph` (`langgraph==1.3.3` is a pinned, installed
  dependency — not aspirational). The graph, nodes, and conditional edges in the code match
  the pasted flowchart exactly (verified line-by-line against `graph/builder.py`).
- But it is **one agent with one LLM call** (`synthesize_answer`), wrapped in deterministic
  pre/post steps (fetch, score, rank, verify) and a single retry edge. There is no
  agent-to-agent handoff, no planner delegating to sub-agents, no multiple LLMs
  debating/voting. "Multi-agent" in the pasted bullet list (LangGraph-inspired engine,
  multi-agent workflows, etc.) describes the **LangGraph framework's general capabilities**,
  not a feature this codebase actually uses yet.
- The second pipeline (3-day forecast) is a **linear Node.js pipeline**, not agentic at all —
  no LangGraph, no planning loop, one LLM synthesis call per symbol per day.

So: real agentic framework usage, single-agent graph, two separate single-purpose LLM
call-sites total in the whole system (one per service). No orchestration between multiple
agents exists today.

---

## 1. What's actually running — verified service-by-service

| Service | Confirmed present? | Evidence |
|---|---|---|
| `backend/` (Node 20 + Express) | ✅ Yes | `backend/src/app.js` mounts `/api/{auth,user,market,ml,news,forecast,research,ask,insights}` |
| `agent/` (Python 3.11 + FastAPI + **real** LangGraph) | ✅ Yes | `agent/pyproject.toml` + `requirements.txt` pin `langgraph==1.3.3`, `langchain-core==1.9.5`; graph actually builds a `StateGraph` |
| `ml_service/` as an **importable library** (FinBERT sentiment + impact scoring) | ✅ Yes | `agent/requirements.txt`: `-e ../ml_service`; `agent/src/.../models/impact.py` and `models/sentiment.py` import from it; `agent/main.py` imports `ml_service.news.sentiment.get_finbert` directly |
| `ml_service/app.py` FastAPI server (`/predict`, `/train`) | ❌ Broken at import time | `app.py` does `import strategy`, `import market_data`, `from forecasting.ensemble import EnsembleForecaster` — **`ml_service/strategy.py` and `ml_service/market_data.py` do not exist on disk**, and `ml_service/forecasting/` is an **empty directory** (confirmed via `ls`) |
| Render deployment (`render.yaml`) | ✅ Matches | 3 services: `acutrader-backend` (web), `acutrader-ml` (pserv, ml_service — its own comment in the file admits `/predict` is broken), `acutrader-agent` (pserv, agent) |
| Local dev (`docker-compose.yml`) | ✅ Matches | 4 containers: `mongo`, `backend`, `ml_service`, `agent`; file's own comment flags `ml_service` as broken and says `agent` doesn't call it |
| Daily batch scheduler | ✅ Yes, but not via `runBatch.js` as named in GH Action — confirmed | `.github/workflows/forecast.yml`: cron `17 22 * * 1-5` and `17 1 * * 2-6`, runs `node scripts/runBatch.js`, uploads `ml_service/news_audit_artifacts/` |

---

## 2. The LangGraph agent (`agent/`) — verified graph structure

`agent/src/acutrader_agent/graph/builder.py` (read in full):

```
START → fetch_news
fetch_news → [conditional] → widen_news_window  (if too few articles)
                           → fetch_market        (otherwise)
widen_news_window → fetch_market
fetch_market → score_events
score_events → rank_and_filter
rank_and_filter → synthesize_answer   ← the ONLY LLM call in this graph
synthesize_answer → verify_answer
verify_answer → [conditional] → synthesize_answer (retry, max 1x, on bad citation)
                              → END
```

This matches the pasted diagram exactly, node-for-node and edge-for-edge.

**Verified per-node behavior:**
- `fetch_news` / `fetch_market`: deterministic HTTP calls back into `backend/`'s own
  `/api/news` and `/api/market` endpoints (not a second data pipeline).
- `score_events`: **no LLM.** Deterministic: `sentiment.score_relevance_and_category()` →
  `sentiment.score_sentiment()` (FinBERT) → `impact.score_impact()`.
- `rank_and_filter`: **no LLM.** Deterministic threshold/top-K filter with a documented
  fallback path (`fallback_used`) that sets `low_confidence=True` rather than ever answering
  with zero evidence.
- `synthesize_answer`: **the single LLM call site.** Calls `llm/provider.py`, which does
  Groq-primary / OpenRouter-fallback, same provider module pattern as the forecast pipeline.
- `verify_answer`: **no LLM.** Pure string-membership check — does the generated answer text
  contain at least one `short_id` (e.g. `e1`, `e2`) from the evidence actually passed to the
  prompt. Sets `citation_ok` (drives the retry edge) and `low_confidence` (user-facing flag,
  sticky — never cleared once set upstream).

**Conclusion:** this is a well-built single-agent self-correcting pipeline (fetch → score →
rank → generate → verify → retry-once), which is a legitimate and common LangGraph pattern —
but it is not "multiple agents" coordinating. There's exactly one LLM-backed reasoning step.

---

## 3. The forecast pipeline (`backend/`) — not agentic, verified as a linear pipeline

No LangGraph, no graph, no node framework. Verified by reading `research.service.js`,
`dailyForecastJob.js`, `research.controller.js`:

```
MarketDataService (5 REST providers, merged)
  → news.service.js (Finnhub + Tavily, dedup + relevance filter)
  → llm.service.js (ONE synthesis call: Groq primary → OpenRouter fallback)
  → verifyForecast() (9 deterministic checks — NOT an LLM judge)
  → Mongo upsert (`forecasts` collection, 90-day TTL)
```

This is a correct, defensible design (token-budgeted, self-verifying, idempotent via
`AnalysisRun`), but it's a straight-line batch/on-demand job, not an agent graph. It does not
use LangGraph, LangChain, or any planning/tool-calling loop.

---

## 4. Does the pasted "framework feature list" apply to this repo?

The first pasted snippet (🤖 Multi-Agent Workflows, 🔧 Tool Integration w/ MCP/Composio/
LangChain, 🔀 LangGraph-Inspired Engine, 💾 Postgres+Redis checkpointers, 🔄 Human-in-the-Loop)
reads like a **generic SDK/framework marketing blurb** (possibly for an agent framework like
`agentscope`, `crewai`-style docs, or similar) — **it does not describe code in this repo.**
Checked explicitly:

| Feature claimed | Present in this repo? |
|---|---|
| Multi-agent workflows | ❌ No — one single-agent graph (see §2) |
| MCP / Composio / LangChain tool integration | ❌ No MCP or Composio dependency anywhere in `agent/requirements.txt` or `backend/package.json`. `langchain-core` is present only as a LangGraph peer dependency, not used for tool-calling chains |
| Postgres+Redis checkpointers | ❌ No checkpointer configured in `build_graph()` — `.compile()` is called with no `checkpointer=` arg, so there's no persisted graph state/resumability at all, in-memory or otherwise |
| Human-in-the-loop | ❌ No `interrupt()`/`interrupt_before` calls anywhere in `agent/src/` |
| Streaming | ❌ `agent/main.py`'s `/ask` returns a single JSON response, not SSE/streaming |

**If you want these, they'd need to be added — none of it exists in the codebase today.**

---

## 5. Known gaps (verified, unchanged from the pasted doc)

1. **`ml_service/app.py` cannot start.** Confirmed missing: `ml_service/strategy.py`,
   `ml_service/market_data.py`; `ml_service/forecasting/` exists but is empty (no
   `ensemble.py`). This has no runtime impact on `agent/` (which only imports `ml_service`'s
   library modules, never calls `app.py`'s HTTP API) but means `acutrader-ml`'s `/predict`
   endpoint in `render.yaml` is dead on deploy.
2. **No LangGraph checkpointer** — every `/ask` call is a fresh, stateless graph run; a crash
   mid-graph loses all progress (acceptable for a single-call Q&A agent, but worth knowing
   before building anything that needs resumable multi-turn state).
3. **`dailyForecastJob.js` exception handling** — already fixed in this session: the
   `catch` block now marks `AnalysisRun` as `FAILED` with the error message instead of
   silently leaving it stuck in `RUNNING` (previously caused multi-day stuck runs for symbols
   like ANT).
4. **Market data completeness** — already improved in this session from 35.3% → 85.9%
   (FMP provider implemented, Yahoo header-overflow bug fixed, Finnhub/SEC/TwelveData field
   coverage expanded). Remaining gaps are pre/post-market fields and a few analyst-estimate
   fields not available on the free API tiers in use.

---

## 6. Bottom line

- **Real, working LangGraph agent**: yes, for the natural-language Q&A flow (`POST /api/ask`
  → `agent/`). Single agent, 7 nodes, 1 LLM call, 1 retry loop, no checkpointing, no
  multi-agent handoff.
- **Multi-agent system**: no. Nothing in the repo coordinates two or more independent
  LLM-driven agents. If that's a goal, it would be new work on top of the existing graph
  (e.g., splitting `fetch_news`/`fetch_market` into tool-calling sub-agents, or adding a
  second LLM-backed critique/judge step distinct from the current deterministic
  `verify_answer`), not something already built and merely undocumented.
- **Forecast pipeline**: a solid, verified, non-agentic Node.js batch/on-demand job — correct
  on its own terms, just a different architecture pattern from the agent service.
