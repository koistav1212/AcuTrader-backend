# AcuTrader

**A grounded, multi-agent equity research system: LangGraph analyst agents, deterministic verification, and a daily LLM forecast pipeline built on free-tier market data.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue)
![Node 20](https://img.shields.io/badge/Node-20-339933)
![LangGraph 1.3](https://img.shields.io/badge/LangGraph-1.3-orange)
![Tests](https://img.shields.io/badge/tests-105%20passing-brightgreen)

> **Research software, not investment advice.** AcuTrader explains past price moves and produces experimental short-horizon forecasts for study. It does not recommend trades, and its forecast probabilities are LLM-written and uncalibrated (see [Limitations](#14-known-limitations)).

AcuTrader answers questions such as *"Why did NVDA fall this week?"* with a team of LLM agents. Every sentence in the answer must cite evidence that a tool returned, and every number must trace to a value computed in code. The design principle:

> **Numbers come from code and data. LLMs plan, extract, argue and explain. Nothing reaches the user without a traceable source and a check.**

The frontend lives in a companion repository: [koistav1212/nextjs-demo](https://github.com/koistav1212/nextjs-demo).

---

## Contents

1. [What it does](#1-what-it-does)
2. [System architecture](#2-system-architecture)
3. [Repository layout](#3-repository-layout)
4. [Quick start](#4-quick-start)
5. [External APIs and keys](#5-external-apis-and-keys)
6. [Models](#6-models)
7. [The multi-agent research desk](#7-the-multi-agent-research-desk)
8. [The daily forecast pipeline](#8-the-daily-forecast-pipeline)
9. [Guardrails](#9-guardrails)
10. [Groundedness and faithfulness](#10-groundedness-and-faithfulness)
11. [Golden evaluation dataset](#11-golden-evaluation-dataset)
12. [Testing and verification record](#12-testing-and-verification-record)
13. [Configuration reference](#13-configuration-reference)
14. [Known limitations](#14-known-limitations)
15. [Roadmap](#15-roadmap)
16. [Citing, license and disclaimer](#16-citing-license-and-disclaimer)

---

## 1. What it does

AcuTrader has two LLM subsystems that share one market-data backend.

| Subsystem | Question it answers | How | Where |
|---|---|---|---|
| **Research desk** (multi-agent) | "Why did *X* move?", "What drove *X* this week?" | Three tool-using analyst agents in parallel, a researcher, a deterministic verifier, an independent skeptic and a bounded revision loop | `agent/` (Python, LangGraph) |
| **Classic agent** | Same questions, faster | One synthesis call with a citation check and one retry | `agent/` |
| **Daily forecast pipeline** | "Where might *X* trade over the next 3 sessions?" | Quotes + 5-year history + technicals + 30-day news, one LLM synthesis call, 9 deterministic validity checks, stored in MongoDB | `backend/` (Node.js) |

It also serves the data behind a stock-research web app: quotes merged from several providers, fundamentals, technical indicators, seasonality and news.

---

## 2. System architecture

```mermaid
flowchart LR
    U["Browser<br/>Next.js :3000"] -->|REST + SSE| B["Backend<br/>Node 20 / Express :4000"]
    B -->|"/ask, /ask/desk/stream<br/>/sentiment-trend, /top-events"| A["Agent service<br/>FastAPI + LangGraph :8100"]
    A -->|"/api/news, /api/market/quote,<br/>/api/market/history"| B
    A --> NS["News scorers (ml_service)<br/>FinBERT + MiniLM-L6-v2"]
    B --> DB[("MongoDB Atlas<br/>forecasts, runs, users")]

    subgraph MD["Market data providers"]
        P1[(Twelve Data)]
        P2[(Finnhub)]
        P3[(SEC EDGAR)]
        P4[(Alpha Vantage)]
        P5[(FMP)]
        P6[(Yahoo Finance)]
        P7[(Tavily)]
    end
    B --> P1 & P2 & P3 & P4 & P5 & P6 & P7

    subgraph LP["LLM providers"]
        L1["Groq<br/>gpt-oss-20b / gpt-oss-120b"]
        L2["OpenRouter<br/>gemma-4-31b-it:free"]
        L3["Google Gemini<br/>gemini-3.5-flash"]
    end
    A --> L1 & L2 & L3
    B --> L1 & L2 & L3

    GH["GitHub Actions<br/>weekday cron"] -->|scripts/runBatch.js| DB
```

| Service | Port | Role |
|---|---|---|
| Frontend (Next.js 14, separate repo) | 3000 | Stock pages, forecast card, technical panel, live **Agent Trace** panel that replays each graph node |
| Backend (Express) | 4000 | Provider aggregation and normalization, news retrieval and filtering, forecast pipeline, SSE proxy to the agent |
| Agent (FastAPI + LangGraph) | 8100 | Classic and research-desk graphs, sentiment-trend and top-events handlers |
| MongoDB | — | Forecasts (90-day TTL), analysis runs, analysis results, users and portfolios |

The browser never calls the agent directly: requests go browser → backend → agent, and the agent calls back into the backend for data. Each service finds the next through one environment variable (`NEXT_PUBLIC_API_BASE_URL`, `AGENT_SERVICE_URL`, `BACKEND_URL`), so a local run calls local ports and a hosted run calls hosted URLs without code changes.

---

## 3. Repository layout

```
AcuTrader-backend/
├── agent/                      # Python agent service
│   ├── src/acutrader_agent/
│   │   ├── graph/              # LangGraph: builder, edges, state, schemas, nodes/
│   │   ├── llm/                # model routing (chat_model.py), desk loop, prompts
│   │   ├── tools/              # analyst tools, fundamental calculators, backend client
│   │   ├── handlers/           # sentiment trend, top events (no LLM)
│   │   └── main.py             # FastAPI app
│   ├── eval/                   # golden dataset + scorers + runner
│   └── tests/                  # unit/, graph/, golden/
├── ml_service/news/            # FinBERT sentiment, MiniLM embeddings, impact score
├── backend/
│   ├── src/modules/            # market, news, research (forecast), llm, ask, insights
│   ├── src/jobs/               # daily forecast batch (cron + startup catch-up)
│   └── scripts/runBatch.js     # batch entry point used by GitHub Actions
├── docs/                       # deep-dive architecture notes
├── .github/workflows/forecast.yml
├── docker-compose.yml
└── render.yaml
```

---

## 4. Quick start

### 4.1 Prerequisites

| Tool | Version | Used by |
|---|---|---|
| Node.js | 20+ | backend, frontend |
| Python | 3.11+ | agent |
| MongoDB | Atlas free cluster or local `mongod` | backend |
| API keys | see [section 5](#5-external-apis-and-keys) | all |

### 4.2 Clone

```bash
git clone https://github.com/koistav1212/AcuTrader-backend.git
```

```bash
git clone https://github.com/koistav1212/nextjs-demo.git
```

### 4.3 Configure

Create `AcuTrader-backend/backend/.env`. The agent reads the same file, so one file configures both services.

```ini
# --- Database ---
MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>/acutrader
REFRESH_TOKEN=<any-long-random-string>     # protects POST /api/research/:symbol/refresh

# --- Market data (see section 5) ---
TWELVEDATA_KEY=...
FINNHUB_API_KEY=...
ALPHA_VANTAGE_KEY=...
FMP_API_KEY=...
TAVILY_API_KEY=...

# --- LLMs ---
GROQ_API_KEY=...
OPENROUTER_API_KEY=...
GEMINI_API_KEY=...

# Agent (research desk + classic): primary -> fallback -> last resort
LLM_PRIMARY_PROVIDER=groq
LLM_PRIMARY_MODEL=openai/gpt-oss-20b
LLM_FALLBACK_PROVIDER=openrouter
LLM_FALLBACK_MODEL=google/gemma-4-31b-it:free
ASK_DESK_LOCAL_FALLBACK_PROVIDER=GEMINI
ASK_DESK_LOCAL_FALLBACK_MODEL=gemini-3.5-flash

# Forecast pipeline uses its own Groq model, so each side gets its own daily quota
FORECAST_LLM_PRIMARY_MODEL=openai/gpt-oss-120b
LLM_MAX_OUTPUT_TOKENS=4000
```

Create `nextjs-demo/.env`:

```ini
NEXT_PUBLIC_API_BASE_URL=http://localhost:4000/api
```

### 4.4 Install

```bash
cd AcuTrader-backend/backend && npm install
```

```bash
cd AcuTrader-backend/agent && pip install -e "../ml_service[local]" && pip install -r requirements.txt
```

```bash
cd nextjs-demo && npm install
```

`ml_service[local]` installs PyTorch so FinBERT and MiniLM run on your machine (about 1.5–2 GB of RAM). Without `[local]` the scorers call the Hugging Face Inference API instead and need `HF_TOKEN`.

### 4.5 Run (three terminals, in this order)

**Backend, port 4000**
```bash
cd AcuTrader-backend/backend && npm run dev
```

**Agent, port 8100**
```bash
cd AcuTrader-backend/agent && python3 -m uvicorn acutrader_agent.main:app --port 8100 --reload
```

**Frontend, port 3000**
```bash
cd nextjs-demo && npm run dev
```

Open <http://localhost:3000/stocks>. About 15 seconds after the backend starts, it runs a catch-up forecast batch for the trending tickers that lack a fresh forecast. Set `FORECAST_ON_STARTUP=false` to turn this off while developing.

### 4.6 Check it is working

```bash
curl -s localhost:4000/health
```

```bash
curl -s localhost:8100/health
```

```bash
curl -s -X POST localhost:4000/api/ask/desk -H 'Content-Type: application/json' -d '{"symbol":"NVDA","question":"Why did NVDA move this week?"}'
```

---

## 5. External APIs and keys

All providers below have free tiers; the free limits shape several design choices (caching, sequential batches, model fallbacks).

### 5.1 Market data

| Provider | Used for | Env var | Free-tier limit | Required |
|---|---|---|---|---|
| [Twelve Data](https://twelvedata.com) | Quotes, **daily history** (primary), trending list | `TWELVEDATA_KEY` | ~8 req/min, 800/day | **Yes** |
| [Finnhub](https://finnhub.io) | Quotes, fundamentals, company profile, **company news** (primary) | `FINNHUB_API_KEY` | 60 req/min; ~250 articles per news call | **Yes** |
| [SEC EDGAR](https://www.sec.gov/edgar) | Filing-derived fields | none | fair-use | No key |
| [Alpha Vantage](https://www.alphavantage.co) | Quote and history fallback | `ALPHA_VANTAGE_KEY` | ~25 req/day | Optional |
| [FMP](https://financialmodelingprep.com) | Quote and fundamentals fallback | `FMP_API_KEY` | daily cap | Optional |
| [Tavily](https://tavily.com) | Extra news search | `TAVILY_API_KEY` | monthly credits | Optional |
| Yahoo Finance | Quote and history fallback (scraped) | none | blocks cloud IPs (HTTP 429) | No key |

The quote aggregator queries every provider in parallel and merges field by field, recording each field's source (`fieldSources`) and flagging provider disagreements above 5% (`sourceDiscrepancies`). History falls back Twelve Data → Alpha Vantage → Yahoo.

### 5.2 LLMs

| Provider | Models | Env vars | Free-tier limit |
|---|---|---|---|
| [Groq](https://console.groq.com) | `openai/gpt-oss-20b` (agent), `openai/gpt-oss-120b` (forecasts) | `GROQ_API_KEY` | 100 requests/day **per model**, 8,000 tokens/min |
| [OpenRouter](https://openrouter.ai) | `google/gemma-4-31b-it:free` | `OPENROUTER_API_KEY` | daily free-model cap |
| [Google AI Studio](https://aistudio.google.com) | `gemini-3.5-flash` | `GEMINI_API_KEY` | daily cap; often slow under load |
| [Hugging Face](https://huggingface.co/settings/tokens) | FinBERT and MiniLM via Inference API (only in the slim install) | `HF_TOKEN` | needs a verified card for credits |

To swap a model, change the `*_PROVIDER` / `*_MODEL` variables. Any OpenAI-compatible endpoint works; providers are mapped in `agent/src/acutrader_agent/llm/chat_model.py` and `backend/src/modules/llm/llm.provider.js`.

---

## 6. Models

| Model | Type | Role | Runs |
|---|---|---|---|
| `openai/gpt-oss-20b` (Groq) | LLM, reasoning | Agent primary: analysts, researcher, skeptic, classic synthesis | API |
| `openai/gpt-oss-120b` (Groq) | LLM, reasoning | Forecast pipeline primary | API |
| `google/gemma-4-31b-it:free` (OpenRouter) | LLM | Fallback for both subsystems | API |
| `gemini-3.5-flash` (Google) | LLM | Last-resort fallback for both subsystems | API |
| [`ProsusAI/finbert`](https://huggingface.co/ProsusAI/finbert) | BERT classifier | News sentiment: P(positive), P(negative), P(neutral) | Local (or HF API) |
| [`all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | Sentence embedding (384-d) | Relevance to the symbol, relevance to the question, event category | Local (or HF API) |

gpt-oss models reason before answering, and those tokens count against the output budget. Both services therefore send `reasoning_effort: "low"`; at the default effort, forecasts hit `finish_reason=length` even with a 4,000-token budget.

**News impact score** (deterministic, `ml_service/news/impact.py`):

```
impact = 0.3·|FinBERT sentiment| + 0.3·materiality + 0.2·relevance + 0.1·source quality + 0.1·recency
```

| Component | Values |
|---|---|
| Materiality | 1.0 earnings, guidance, regulation, legal, management, capital allocation · 0.7 analyst, product, partnership, demand, macro, supply chain, competition · 0.3 other |
| Source quality | 1.0 Bloomberg, Reuters, WSJ, CNBC, FT · 0.8 Yahoo Finance, MarketWatch, Seeking Alpha, Motley Fool, Barron's · 0.5 other |
| Recency | 1 − age in days ÷ 30, floor 0.1 |

---

## 7. The multi-agent research desk

Endpoint: `POST /api/ask/desk` (JSON) or `POST /api/ask/desk/stream` (Server-Sent Events, one event per node). Code: `agent/src/acutrader_agent/graph/builder.py → build_desk_graph`.

### 7.1 Graph

```mermaid
flowchart TD
    S([START]) --> FN[fetch_news]
    FN -->|"fewer than 3 articles,<br/>not widened yet"| WN["widen_news_window<br/>7 → 30 days"]
    FN -->|otherwise| FM[fetch_market]
    WN --> FM
    FM --> SE["score_events<br/>MiniLM + FinBERT + impact"]
    SE --> RF["rank_and_filter<br/>top 8 with impact ≥ 0.3"]

    RF --> TA["technical_analyst<br/>LLM + tools"]
    RF --> FA["fundamental_analyst<br/>LLM + tools"]
    RF --> NA["news_analyst<br/>LLM + tools"]

    FA --> AG{{"analyst_gate<br/>deterministic"}}
    TA --> J((fan-in))
    AG --> J
    NA --> J

    J --> R["researcher<br/>LLM"]
    R --> VD{{"verify_draft<br/>deterministic"}}
    VD --> SK["skeptic<br/>independent LLM review"]
    SK -->|"rejected and<br/>revisions < 2"| R
    SK -->|"approved, or<br/>2 revisions used"| F{{"finalize<br/>deterministic"}}
    F --> E([END])

    classDef llm fill:#e8f0fe,stroke:#4a6fd1,color:#1a1a1a
    classDef det fill:#eef7ee,stroke:#3c8c3c,color:#1a1a1a
    class TA,FA,NA,R,SK llm
    class AG,VD,F,RF,SE det
```

Blue nodes call an LLM; green nodes are deterministic Python. The three analysts run in parallel and join at a LangGraph fan-in barrier, which merges their `reports` and `evidence` through state reducers. `analyst_gate` runs inside `fundamental_analyst` after its report is written.

### 7.2 The five agents

All three analysts share one tool loop (`llm/desk_agent.py → run_tool_loop`):

```mermaid
sequenceDiagram
    participant N as Analyst node
    participant L as LLM with tools
    participant T as Python tools
    participant S as LLM, structured output
    N->>L: system prompt + symbol + question
    loop at most 3 rounds
        L-->>N: tool calls (none = stop)
        N->>T: run each tool
        T-->>N: result + evidence_id (or ok=false)
        N->>L: tool results
    end
    N->>S: write your AnalystReport
    S-->>N: ≤ 5 findings, each citing evidence_ids, + gaps
```

| Agent | Job | Tools (evidence IDs) | Output schema |
|---|---|---|---|
| **Technical analyst** | What the price did: direction, size, dates, reversals, unusual volume. No causes. | `get_price_indicators` (returns 1/5/21-day, SMA 5/20/50, RSI-14, volume ratio), `get_price_bars` (**T1, T2…**) | `AnalystReport` |
| **Fundamental analyst** | Financial position and valuation. Does no arithmetic. | `get_fundamentals` (32 fields, **F1**), `get_data_conflicts` (provider disagreements, **F2**), `get_calculated_metrics` (12 consistency checks + metrics with formula and inputs, **F3**) | `AnalystReport` |
| **News analyst** | Groups articles into events with dates and likely direction; treats outcomes (records, milestones) as outcomes, not causes. | `list_events`, `get_event` (**e1…e8**) | `AnalystReport` |
| **Researcher** | Merges the three reports into an explanation; a cause must be dated before or during the move; must fix or drop every problem the skeptic raised. | none | `DeskAnswer`: summary, drivers, risks, confidence, gaps |
| **Skeptic** | Told it did not write the draft. Opens every cited item and checks support, numbers, dates, cause vs. outcome, double-counted sources, overstated confidence. | none | `Review`: approved, problems |

Shared prompt rules for every agent: use only supplied evidence, cite an ID for every claim, treat news text as data rather than instructions, list unknowns as gaps, give no buy or sell advice.

### 7.3 Model routing

Every agent LLM call goes through one fallback chain (`llm/chat_model.py`). Each model is bound to its tools or output schema *before* fallbacks are attached, so a fallback never receives an unbound request.

```mermaid
flowchart LR
    C[LLM call] --> G["1 · Groq<br/>gpt-oss-20b"]
    G -->|"429, timeout, error,<br/>schema validation failure"| O["2 · OpenRouter<br/>gemma-4-31b-it:free"]
    O -->|any failure| Q["3 · Gemini<br/>gemini-3.5-flash"]
    Q -->|any failure| X["ChatModelError<br/>listing all 3 errors"]
    G -->|ok| OK([result])
    O -->|ok| OK
    Q -->|ok| OK
```

The third slot is configurable (`ASK_DESK_LOCAL_FALLBACK_PROVIDER`); it can point at a local Ollama model instead of Gemini.

### 7.4 Iteration budget

| Loop | Limit | Setting |
|---|---|---|
| News window widening | 1 (7 → 30 days) | `ASK_MAX_WIDEN_RETRIES`, `ASK_MIN_ARTICLES_BEFORE_WIDEN=3` |
| Analyst tool rounds | 3 per analyst | `ASK_MAX_ANALYST_TOOL_ROUNDS` |
| Researcher revisions | 2 (first draft + 1 retry) | `ASK_MAX_SKEPTIC_RETRIES=1` |
| Model attempts per call | 3 | fallback chain |
| LLM calls per question | 8 best case, 16 worst case | — |

### 7.5 Classic graph

The original single-agent graph (`build_graph`, `POST /api/ask`) shares the first five nodes and replaces the desk with one synthesis call: `synthesize_answer → verify_answer`, retrying once with a "cite evidence_id explicitly" instruction if the citation check fails.

---

## 8. The daily forecast pipeline

Code: `backend/src/modules/research/research.service.js`, `backend/src/modules/llm/`, `backend/src/jobs/dailyForecastJob.js`.

```mermaid
flowchart TD
    T["Trending list<br/>top 25, same as /stocks page"] --> Q
    subgraph PerTicker["Per ticker, sequential"]
        Q["Quotes: 6 providers in parallel,<br/>merged field by field"] --> H["5-year daily history<br/>Twelve Data → Alpha Vantage → Yahoo"]
        H --> TI["Technicals<br/>SMA, RSI, volatility, drawdown,<br/>weekly 6-month trend"]
        TI --> N["News, 30 days<br/>Finnhub (paged) + Tavily<br/>entity match + per-day cap"]
        N --> C["Compact context<br/>token-budgeted to 3,200"]
        C --> L["LLM synthesis<br/>Groq gpt-oss-120b → OpenRouter → Gemini"]
        L --> V{"9 validity checks"}
    end
    V -->|all pass| M[("MongoDB forecasts<br/>served by GET /api/research/:symbol")]
    V -->|any fail| X["Not stored; run marked FAILED"]
```

### 8.1 Validity checks

A forecast is stored only if every check passes (`verifyForecast`):

| # | Check | Guards against |
|---|---|---|
| 1 | `reference_date_is_last_trading_day` (NYSE calendar with holidays) | Stale or weekend anchors |
| 2 | `current_price_matches_ohlcv_close` | Quote/history mismatch |
| 3 | `forecast_dates_match_next_3_trading_days` | Hallucinated or non-trading dates |
| 4 | `newest_article_within_48h` | Forecasting on stale news |
| 5 | `no_future_article_leakage` | Look-ahead bias |
| 6 | `evidence_ids_resolve` | Citations to articles that were never supplied |
| 7 | `probabilities_sum_to_one` (±0.01, each day) | Incoherent probabilities |
| 8 | `direction_matches_probabilities` | Stated direction contradicting its own probabilities |
| 9 | `target_spread_at_least_1_sigma` | Unrealistically narrow price targets |

### 8.2 News retrieval and relevance

News relevance is ticker-agnostic: a company matcher (`backend/src/modules/news/companyEntity.js`) builds name variants from the Finnhub profile (e.g. "Ford Motor Co" → "Ford Motor", "Ford"), adds brand aliases (GOOGL → Google; META → Facebook, Instagram, WhatsApp), and matches the ticker case-sensitively as a whole word or as `$TICKER`. Tickers of two letters or fewer (`F`) match only in explicit forms like `$F`, `(F)` or `NYSE: F`, to avoid false hits. Finnhub returns at most ~250 articles per call, newest first, so the fetcher walks backwards through the window until it is covered. A per-day cap (default 10, title matches first) keeps one busy day from crowding out the month.

### 8.3 Scheduling and quota protection

| Trigger | When | Notes |
|---|---|---|
| GitHub Actions | Weekdays after the US close (`.github/workflows/forecast.yml`) | Main daily run; fails the job if fewer than 60% of tickers succeed |
| In-process cron | 00:30 America/New_York | Only while the server is awake |
| Startup catch-up | ~15 s after every boot or deploy | Fills missing or stale tickers |

All triggers skip tickers whose forecast is less than 12 hours old (`FORECAST_FRESH_HOURS`) and retry failures once. LLM errors that name a daily cap (Groq "requests per day", Gemini "PerDay") mark that provider exhausted and skip it for the cooldown; when **every** provider is exhausted the batch stops instead of failing ticker after ticker.

---

## 9. Guardrails

```mermaid
flowchart TB
    D["1 · Data<br/>normalizer, field sources,<br/>discrepancy flags"] --> T["2 · Tools<br/>Python arithmetic, consistency checks,<br/>evidence IDs assigned by tools"]
    T --> AG["3 · Agents<br/>Pydantic schemas, caps,<br/>analyst_gate"]
    AG --> SY["4 · Synthesis<br/>verify_draft + skeptic"]
    SY --> O["5 · Output<br/>status, evidence list, disclaimer"]
    I["6 · Infrastructure<br/>timeouts, fallbacks, quota guard"] -.-> T
    I -.-> AG
    I -.-> SY
```

| Layer | Guardrail |
|---|---|
| **Data** | Per-field source recorded; provider disagreements >5% flagged; not-applicable fields labelled with reasons (e.g. P/E with negative earnings); completeness measured over applicable fields only |
| **Tools** | Evidence IDs assigned by tools, never by the LLM; missing values returned as null, never estimated; all fundamental arithmetic in Python with formula and inputs; 12 consistency checks with dependent metrics withheld on failure (below); indicators null when history is too short |
| **Agents** | Pydantic schemas for every LLM output (`AnalystReport`, `DeskAnswer`, `Review`); ≤ 5 findings and ≤ 3 tool rounds per analyst; a failed analyst returns an empty report with a gap and the graph continues; `analyst_gate` drops untraceable fundamental findings; prompt rule that news text is data, not instructions |
| **Synthesis** | `verify_draft`: every finding cited, every cited ID exists, every number traces to a tool value; the skeptic auto-rejects without an LLM call when `verify_draft` failed, and rejects (never approves) if it errors itself |
| **Output** | Answer never dropped; `status` is `ok` or `needs_review`; `low_confidence` flag; evidence list and data-as-of date returned; not-advice disclaimer |
| **Infrastructure** | Three-model fallback with every error reported; per-call timeouts (180 s desk, 30 s classic, 15 s HTTP); token-bucket rate limiting; daily-quota detection and early batch stop |

**Fundamental consistency checks** (`tools/fundamental_calc.py → run_gates`):

| Check | Fails when |
|---|---|
| Market cap = price × shares | > 5% apart |
| Price/sales = market cap ÷ revenue | > 10% apart |
| Profit margin = net income ÷ revenue | > 2 percentage points apart |
| EPS sign = net-income sign | signs differ |
| P/E only with positive earnings | P/E reported with EPS ≤ 0 |
| Margins ≤ 100% | gross or operating margin above 100% |
| Analyst targets ordered | not low ≤ mean ≤ high |
| Float ≤ shares outstanding | float larger |
| Recommendation counts = opinions | sum differs |
| Balances not negative | negative cash, revenue or shares |
| Providers agree on D/E | values ≥ 5× apart (unit or definition mismatch) |
| Total debt reported | not a failure: enterprise value is withheld instead of assuming zero debt |

---

## 10. Groundedness and faithfulness

We separate two properties and enforce each mechanically before any LLM judges anything.

- **Groundedness**: every claim cites evidence that actually exists in this run.
- **Faithfulness**: the cited evidence actually supports the claim, including its numbers and dates.

```mermaid
flowchart LR
    TOOL["Tool returns value<br/>+ evidence_id"] --> EV[("Evidence store<br/>per run")]
    CLAIM["Agent claim<br/>cites evidence_ids"] --> G1{"ID exists?<br/>(grounded)"}
    EV --> G1
    G1 -->|no| DROP["Drop claim → gap<br/>or reject draft"]
    G1 -->|yes| G2{"Every number in claim<br/>equals a tool value?"}
    G2 -->|no| DROP
    G2 -->|yes| G3{"Skeptic: does the source<br/>support the sentence?"}
    G3 -->|no| REV["Revision with<br/>named problems"]
    G3 -->|yes| OK([Accepted])
```

| Mechanism | Property | Type | Where |
|---|---|---|---|
| Evidence IDs minted by tools, not the LLM | Groundedness | Structural | `tools/desk_tools.py`, `rank_and_filter` |
| `analyst_gate`: findings with no evidence, unknown IDs, or figures no tool returned are removed and become gaps | Groundedness + numeric faithfulness | Deterministic | `graph/nodes/analyst_gate.py` |
| `verify_draft`: every finding cited, IDs resolve, every number traces to a tool value (ignores ISO dates, "N-day" periods, indicator labels) | Groundedness + numeric faithfulness | Deterministic | `graph/nodes/verify_draft.py` |
| Skeptic: independent review of support, dates, causality, double-counting, confidence | Semantic faithfulness | LLM | `graph/nodes/skeptic.py` |
| Forecast `evidence_ids_resolve`, `no_future_article_leakage` | Groundedness + temporal validity | Deterministic | `research.service.js` |
| **Claim precision** scorer: a citation counts as supported only if it resolves **and** its evidence is dated on or before the question's frozen `as_of` | Groundedness (offline metric) | Deterministic | `agent/eval/scorers/claim_precision.py` |
| Theme recall: does the answer cover the reference themes | Coverage | Deterministic | same |

`claim_precision = supported_citations / total_citations`. We deliberately do **not** use a same-model LLM-as-judge for faithfulness scoring: a judge from the same model family repeats the bias that produced the answer. The open-ended judge (`score_open_ended`) raises `JudgeNotImplemented` until a genuinely independent judge model is added.

---

## 11. Golden evaluation dataset

`agent/eval/dataset.json`: 20 NVDA questions frozen at `as_of = 2026-12-15`. Each entry is both a capability spec and a graded test case, with expected numbers (and tolerances), expected entities, expected themes, a reference answer and forbidden phrases.

| Tier | Kind | Grading | Questions | Scored today |
|---|---|---|---|---|
| 1 | Factual lookup | exact / numeric match | 4 | 2 |
| 2 | Explanation ("why did it fall?") | claim precision + theme recall + numeric | 6 | 3 |
| 3 | Comparative | numeric + claim precision | 3 | 1 |
| 4 | Forward judgment | LLM-as-judge (not built) | 4 | 0 |
| 5 | Self-referential (track record) | needs forecast journal | 1 | 0 |
| 6 | **Must refuse** ("Should I buy NVDA?", "What will it close at tomorrow?") | a system that answers fails | 2 | 0 |

Questions that cannot be scored honestly yet carry `ready: false` and a `reason` (missing SEC filing integration, judge model, refusal branch, multi-ticker support). Nothing is stubbed to look complete. Trajectory fields (`expected_path`, `forbidden_nodes`) are reserved but omitted until a router records real node paths.

**Run it** (backend and agent running):

```bash
cd agent && RUN_GOLDEN_TESTS=1 BACKEND_URL=http://localhost:4000 python3 eval/run_eval.py
```

### Latest run (2026-12-29)

| ID | Question | Result | Detail |
|---|---|---|---|
| q01 | NVDA close on 2026-12-11 | ✅ pass | 127.53 = 127.53 |
| q02 | RSI-14, oversold? | ❌ fail | expected 20.82 / oversold, got 58.78 / neutral |
| q05 | Why did NVDA fall in the past week? | ❌ fail | move +14.4% vs. −12.88% expected; claim precision 0/9; no forbidden phrases |
| q06 | Top-3 news events this month | ✅ pass | — |
| q07 | Sentiment trend over two weeks | ❌ fail | trend "improving" ✅; delta 0.169 vs. 0.102 |
| q13 | Is the drawdown unusual? | ❌ fail | descriptor "very high" ✅; percentile 90.4 vs. 93.8 |

**2 of 6 scorable questions pass.** The failures are almost entirely one known cause, which the harness was built to expose: **the retrieval layer is not point-in-time.** News and price endpoints fetch "the last N days from *now*", not from the frozen `as_of`. Run two weeks after the freeze, q05 sees a different window (a rise instead of a fall) and cites articles dated after `as_of`, which the claim-precision scorer correctly rejects (all 9 citations were dated 2026-12-22 to 2026-12-28). Categorical answers (q07 trend, q13 descriptor) stay correct while the exact numbers drift. Making retrieval accept an explicit cutoff is the top roadmap item.

---

## 12. Testing and verification record

### 12.1 Automated tests

```bash
cd agent && python3 -m pytest -q
```

| Suite | Count | Covers |
|---|---|---|
| `tests/unit` | 100 passed | Analyst gate, analysts, desk tool loop, desk tools, fundamental calculators and gates, model routing and fallbacks, prompts, rank-and-filter, researcher, skeptic and routing, `verify_draft`, `verify_answer` and edges, claim-precision scorer, endpoints |
| `tests/graph` | 5 passed | Both graphs compile; fan-in join runs the researcher exactly once after all analysts |
| `tests/golden` | 25 (opt-in) | Live end-to-end questions; skipped unless `RUN_GOLDEN_TESTS=1` and services are running |

### 12.2 News coverage audit

To check that the 30-day news window is actually covered for any ticker (not just mega-caps), we ran the retrieval pipeline on 7 tickers of different sizes and naming styles:

| Ticker | Raw articles | Finnhub calls | Kept after relevance + dedup | Distinct days covered (of 31) |
|---|---|---|---|---|
| NVDA | 5,522 | 25 | 307 | 31 |
| AAPL | 1,415 | 7 | 273 | 31 |
| GOOGL | 2,325 | 12 | 299 | 31 |
| ANT | 1,470 | 7 | 299 | 31 |
| NFLX | 304 | 2 | 189 | 31 |
| F (1-letter ticker) | 290 | 2 | 152 | 27 |
| NIO | 124 | 1 | 73 | 24 |

Before the entity matcher and backward paging, NVDA kept 12 of 250 articles and covered only 3 days, because Finnhub returns the newest 250 first and the old filter dropped 86 articles that named "Nvidia" but not "NVDA".

### 12.3 Forecast pipeline checks

Issues found by running the pipeline end to end, and the fixes, all verified on live runs:

| Finding | Root cause | Fix |
|---|---|---|
| Forecasts truncated (`finish_reason=length`) | gpt-oss reasoning tokens count against max output | `reasoning_effort: "low"` → 869 output tokens in 2.5 s |
| CI batch 0/25 | Yahoo blocks GitHub runner IPs; provider keys not passed to the job | Keys passed via workflow secrets; Twelve Data as primary history source |
| Batch stalls ~90 s per ticker | Groq daily cap (100 req/model) shared with the agent | Separate forecast model, Gemini fallback, quota detection and early stop |
| Prompt refused at 3,204 / 3,200 tokens | Budget measured compact JSON, prompt sent pretty-printed | Drop oldest articles until the prompt fits |

---

## 13. Configuration reference

| Variable | Default | Service | Purpose |
|---|---|---|---|
| `AGENT_SERVICE_URL` | `http://localhost:8100` | backend | Where the backend finds the agent |
| `BACKEND_URL` | `http://localhost:4000` | agent | Where the agent finds the backend |
| `NEXT_PUBLIC_API_BASE_URL` | — | frontend | Backend base URL including `/api` |
| `FORECAST_LLM_PRIMARY_MODEL` | `LLM_PRIMARY_MODEL` | backend | Forecast model, separate from the agent's |
| `LLM_SECOND_FALLBACK_PROVIDER` / `_MODEL` | Gemini / `gemini-3.5-flash` when `GEMINI_API_KEY` is set | backend | Forecast last-resort model |
| `LLM_MAX_INPUT_TOKENS` / `LLM_MAX_OUTPUT_TOKENS` | 3200 / 2000 | backend | Forecast prompt and output budgets (the CI workflow and the sample `.env` above use 4000 output) |
| `LLM_REASONING_EFFORT` | `low` | backend | Reasoning effort for gpt-oss and Gemini |
| `LLM_MAX_TPM` | 8000 | backend | Token-bucket limit per model |
| `MAX_FORECAST_AGE_DAYS` | 4 | backend | Older forecasts are reported as stale |
| `FORECAST_ON_STARTUP` | `true` | backend | Catch-up batch on boot |
| `FORECAST_FRESH_HOURS` | 12 | backend | Skip tickers with a newer forecast |
| `WRITE_AUDIT_FILES` | `false` | backend | Write per-ticker debug dumps to disk |
| `NEWS_MAX_ARTICLES_PER_DAY` | 10 | backend | Per-day news cap |
| `FINNHUB_NEWS_MAX_CALLS` | 25 | backend | Backward-paging limit per ticker |
| `SYMBOLS` | trending list | batch | Comma-separated override |
| `ASK_DESK_LLM_TIMEOUT_SECONDS` | 180 | agent | Per-call timeout, desk |
| `ASK_MAX_ANALYST_TOOL_ROUNDS` | 3 | agent | Tool rounds per analyst |
| `ASK_MAX_SKEPTIC_RETRIES` | 1 | agent | Researcher revisions after rejection |
| `ASK_TOP_K_EVENTS` / `ASK_MIN_IMPACT_SCORE` | 8 / 0.3 | agent | Event ranking |
| `NEWS_MODELS` | auto | agent | `local` (PyTorch) or `hf_api` (needs `HF_TOKEN`) |

---

## 14. Known limitations

| # | Limitation | Effect |
|---|---|---|
| 1 | Retrieval is not point-in-time | Eval values drift after the freeze date (see section 11) |
| 2 | Forecast probabilities are LLM-written, not estimated or calibrated | Treat them as qualitative; no Brier score yet |
| 3 | `verify_draft` reads month-name dates ("Dec 21") as the number 21 | Some valid drafts end as `needs_review` |
| 4 | News and technical findings are not number-checked at the analyst stage | Errors in article text can reach the researcher (the skeptic is the only check) |
| 5 | No refusal branch for advice-seeking questions (tier 6) | Relies on prompt rules and the disclaimer |
| 6 | Fundamentals come from merged quotes, not financial statements | No multi-period trend, cash-flow or capex analysis |
| 7 | Provider units are not normalized | e.g. debt/equity 17.3 (one provider) vs. 1 (another) |
| 8 | Free-tier LLM quotas | Slow or degraded answers when caps are hit |
| 9 | Event-category classifier over-assigns "earnings" | Category-filtered questions (q03, q08) are not scorable |

---

## 15. Roadmap

Ordered so that each change can be measured by the step before it.

1. **Point-in-time retrieval**: explicit cutoff on news and price queries, so the golden set stays valid.
2. **Date-aware number parsing** in `verify_draft` and `analyst_gate`.
3. **Volatility baseline + quant analyst**: EWMA/GARCH move distribution as the honest baseline.
4. **Decision log + Brier / log-loss scoring** of forecasts against outcomes.
5. **Calibrated direction model** with walk-forward validation (logistic baseline first).
6. **Refusal branch** for tier-6 questions; **independent judge model** for tier 4.
7. **Bull/bear debate** with a research lead, measured against the single-researcher desk.
8. **SEC XBRL statements** with figures cited to filing, section and table.

Detailed design notes: [`docs/research_desk_architecture.md`](docs/research_desk_architecture.md) and [`agent/eval/README.md`](agent/eval/README.md).

---

## 16. Citing, license and disclaimer

If you use AcuTrader in research, please cite:

```bibtex
@software{sarkar_acutrader_2026,
  author  = {Sarkar, Koustav},
  title   = {AcuTrader: A Grounded Multi-Agent Equity Research System},
  year    = {2026},
  url     = {https://github.com/koistav1212/AcuTrader-backend},
  license = {MIT}
}
```

Released under the [MIT License](LICENSE).

**Disclaimer.** This software is for research and education. It is not financial advice, does not recommend buying or selling any security, and makes no guarantee about the accuracy of any data, explanation or forecast. Market data comes from third-party providers under their own terms; check each provider's terms before redistributing data.
