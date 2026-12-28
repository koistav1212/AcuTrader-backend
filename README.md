# AcuTrader

**A grounded, multi-agent equity research system built on LangGraph, with deterministic verification and a daily LLM forecast pipeline.**

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue)
![Node 20](https://img.shields.io/badge/Node-20-339933)
![LangGraph](https://img.shields.io/badge/LangGraph-1.3-orange)

> **Research software, not investment advice.** AcuTrader explains past price moves and produces experimental short-term forecasts for study. It does not recommend trades.

AcuTrader answers questions like *"Why did NVDA fall this week?"* using a team of LLM agents. Every claim in an answer must cite evidence returned by a tool, and every number must trace back to a value computed in code.

The web frontend lives in a separate repository: [koistav1212/nextjs-demo](https://github.com/koistav1212/nextjs-demo).

## Contents

- [Features](#features)
- [Architecture](#architecture)
- [Models](#models)
- [Data sources](#data-sources)
- [Getting started](#getting-started)
- [Usage](#usage)
- [Guardrails and evaluation](#guardrails-and-evaluation)
- [Project structure](#project-structure)
- [Limitations](#limitations)
- [Contributing](#contributing)
- [Citation](#citation)
- [License](#license)

## Features

- **Multi-agent research desk.** Technical, fundamental and news analyst agents run in parallel. A researcher combines their reports, and an independent skeptic reviews the draft.
- **Grounded answers.** Evidence IDs are assigned by tools, never by the LLM. Uncited or untraceable claims are removed before the answer is returned.
- **Daily forecasts.** A batch pipeline writes a 3-day outlook for trending tickers. Each forecast is stored only after passing deterministic validity checks.
- **Multi-provider market data.** Quotes, history, fundamentals and news are merged from several providers, with automatic fallback when one fails.
- **Free-tier friendly.** LLM fallback chains, rate limiting and quota detection keep the system running on free API plans.
- **Live agent trace.** The frontend streams each graph step as it runs.

## Architecture

```mermaid
flowchart LR
    U["Frontend<br/>Next.js :3000"] -->|REST + SSE| B["Backend<br/>Node / Express :4000"]
    B -->|research questions| A["Agent service<br/>FastAPI + LangGraph :8100"]
    A -->|news, quotes, history| B
    A --> NS["News scoring<br/>FinBERT + MiniLM"]
    B --> DB[("MongoDB")]
    B --> MD["Market data and news APIs"]
    A --> LLM["LLM providers<br/>Groq · OpenRouter · Gemini"]
    B --> LLM
    GH["GitHub Actions<br/>daily schedule"] --> B
```

| Service | Port | Responsibility |
|---|---|---|
| **Frontend** (Next.js, separate repo) | 3000 | Stock pages, forecast cards, live agent trace |
| **Backend** (Node.js / Express) | 4000 | Market data aggregation, news retrieval, forecast pipeline, proxy to the agent |
| **Agent** (Python / FastAPI / LangGraph) | 8100 | Multi-agent research desk and single-agent Q&A |
| **MongoDB** | — | Forecasts, run history, users |

Each service finds the next one through a single environment variable (`NEXT_PUBLIC_API_BASE_URL`, `AGENT_SERVICE_URL`, `BACKEND_URL`), so the same code runs locally or hosted.

### Research desk

```mermaid
flowchart TD
    S([Question]) --> FN[Fetch news]
    FN --> FM[Fetch market data]
    FM --> SE["Score events<br/>sentiment, relevance, impact"]
    SE --> RF[Rank and filter]
    RF --> TA[Technical analyst]
    RF --> FA[Fundamental analyst]
    RF --> NA[News analyst]
    TA --> R[Researcher]
    FA --> R
    NA --> R
    R --> VD{{"Deterministic check<br/>citations and numbers"}}
    VD --> SK[Skeptic review]
    SK -->|rejected, one retry| R
    SK -->|approved| F([Final answer + evidence])

    classDef llm fill:#e8f0fe,stroke:#4a6fd1,color:#1a1a1a
    classDef det fill:#eef7ee,stroke:#3c8c3c,color:#1a1a1a
    class TA,FA,NA,R,SK llm
    class SE,RF,VD det
```

Blue steps call an LLM; green steps are deterministic Python. The analysts use tools to fetch indicators, fundamentals and news events, and every tool result carries an evidence ID. A simpler single-agent graph (`/api/ask`) is also available for faster answers.

### Forecast pipeline

For each trending ticker, the backend collects quotes, five years of daily history, technical indicators and 30 days of company news. It then asks an LLM for a 3-day bull/neutral/bear outlook that cites the supplied articles. A forecast is saved only if it passes checks for correct trading dates, price consistency, valid citations, no future-dated articles, and coherent probabilities. The pipeline runs on a GitHub Actions schedule and whenever the backend starts.

## Models

| Model | Provider | Used for |
|---|---|---|
| `openai/gpt-oss-20b` | Groq | Agent: analysts, researcher, skeptic |
| `openai/gpt-oss-120b` | Groq | Daily forecast synthesis |
| `google/gemma-4-31b-it:free` | OpenRouter | First fallback |
| `gemini-3.5-flash` | Google AI Studio | Second fallback |
| [`ProsusAI/finbert`](https://huggingface.co/ProsusAI/finbert) | Hugging Face | News sentiment |
| [`all-MiniLM-L6-v2`](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) | Hugging Face | News relevance and categorization |

You can swap in any OpenAI-compatible endpoint through the `*_PROVIDER` and `*_MODEL` environment variables. FinBERT and MiniLM run locally by default; set `NEWS_MODELS=hf_api` with an `HF_TOKEN` to use the Hugging Face Inference API instead.

## Data sources

| Source | Data | Key |
|---|---|---|
| [Twelve Data](https://twelvedata.com) | Quotes, daily history, trending tickers | `TWELVEDATA_KEY` (required) |
| [Finnhub](https://finnhub.io) | Quotes, fundamentals, company profiles, company news | `FINNHUB_API_KEY` (required) |
| [Tavily](https://tavily.com) | Additional news search | `TAVILY_API_KEY` |
| [Alpha Vantage](https://www.alphavantage.co) | Quote and history fallback | `ALPHA_VANTAGE_KEY` |
| [Financial Modeling Prep](https://financialmodelingprep.com) | Quote and fundamentals fallback | `FMP_API_KEY` |
| [SEC EDGAR](https://www.sec.gov/edgar) | Filing data | none |
| Yahoo Finance | Quote and history fallback | none |

News is filtered by company name and ticker, de-duplicated, and capped per day so a single busy day doesn't dominate the window.

## Getting started

### Prerequisites

- Node.js 20+
- Python 3.11+
- MongoDB (Atlas free tier or local)
- API keys for at least Twelve Data, Finnhub and one LLM provider

### 1. Clone

```bash
git clone https://github.com/koistav1212/AcuTrader-backend.git
```

```bash
git clone https://github.com/koistav1212/nextjs-demo.git
```

### 2. Configure

Create `AcuTrader-backend/backend/.env`. The agent reads the same file.

```ini
MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>/acutrader
REFRESH_TOKEN=<random-string>

TWELVEDATA_KEY=
FINNHUB_API_KEY=
TAVILY_API_KEY=
ALPHA_VANTAGE_KEY=
FMP_API_KEY=

GROQ_API_KEY=
OPENROUTER_API_KEY=
GEMINI_API_KEY=

LLM_PRIMARY_PROVIDER=groq
LLM_PRIMARY_MODEL=openai/gpt-oss-20b
LLM_FALLBACK_PROVIDER=openrouter
LLM_FALLBACK_MODEL=google/gemma-4-31b-it:free
FORECAST_LLM_PRIMARY_MODEL=openai/gpt-oss-120b
```

Create `nextjs-demo/.env`:

```ini
NEXT_PUBLIC_API_BASE_URL=http://localhost:4000/api
```

### 3. Install

```bash
cd AcuTrader-backend/backend && npm install
```

```bash
cd AcuTrader-backend/agent && pip install -e "../ml_service[local]" && pip install -r requirements.txt
```

```bash
cd nextjs-demo && npm install
```

### 4. Run

Start each service in its own terminal, in this order.

```bash
cd AcuTrader-backend/backend && npm run dev
```

```bash
cd AcuTrader-backend/agent && python3 -m uvicorn acutrader_agent.main:app --port 8100 --reload
```

```bash
cd nextjs-demo && npm run dev
```

Open <http://localhost:3000/stocks>.

## Usage

Ask the research desk a question:

```bash
curl -s -X POST localhost:4000/api/ask/desk -H 'Content-Type: application/json' -d '{"symbol":"NVDA","question":"Why did NVDA move this week?"}'
```

Get the latest forecast for a ticker:

```bash
curl -s localhost:4000/api/research/NVDA
```

Run the forecast batch manually:

```bash
cd AcuTrader-backend/backend && node scripts/runBatch.js
```

Two useful settings: `FORECAST_ON_STARTUP=false` stops the forecast run at startup, and `SYMBOLS=AAPL,MSFT` limits the batch to specific tickers.

## Guardrails and evaluation

**Guardrails**

- Evidence IDs are created by tools, so the LLM cannot invent a source.
- All financial arithmetic happens in Python, with consistency checks (for example, market cap = price × shares). Metrics that fail a check are withheld.
- Every LLM output is validated against a Pydantic schema.
- A deterministic verifier rejects drafts with uncited claims, unknown evidence IDs, or numbers no tool returned.
- An independent skeptic agent checks that sources actually support each claim, and never approves a draft it could not check.
- Forecasts are rejected if they cite missing articles, use news dated after the analysis cutoff, or contain inconsistent probabilities.
- Tool rounds, revisions and timeouts are bounded, and LLM calls fall back across providers.

**Evaluation**

- **Golden dataset** ([`agent/eval/dataset.json`](agent/eval/dataset.json)): 20 questions with a frozen reference date. They range from factual lookups and explanations to questions the system must refuse (such as "Should I buy NVDA?").
- **Groundedness (claim precision):** the share of citations that resolve to real evidence dated on or before the reference date.
- **Coverage (theme recall):** whether the answer covers the expected themes.
- **Numeric accuracy:** values compared to reference answers within a tolerance.
- **Faithfulness:** enforced at run time by the deterministic verifier and the skeptic. A same-model LLM judge is deliberately not used.
- **Unit and graph tests** cover the graph nodes, tools, verifiers and routing rules.

```bash
cd agent && python3 -m pytest -q
```

```bash
cd agent && RUN_GOLDEN_TESTS=1 python3 eval/run_eval.py
```

The golden evaluation needs the backend and agent running. See [`agent/eval/README.md`](agent/eval/README.md) for details.

## Project structure

```
AcuTrader-backend/
├── agent/            # Python agent service (LangGraph graphs, tools, prompts)
│   ├── eval/         # Golden dataset, scorers, runner
│   └── tests/        # Unit, graph and golden tests
├── backend/          # Node.js API, data providers, forecast pipeline, batch job
├── ml_service/       # FinBERT sentiment, embeddings, news impact scoring
├── docs/             # Architecture notes
└── .github/workflows # Scheduled forecast batch
```

## Limitations

- News and price lookups use a window relative to today rather than a fixed point in time, so evaluation results drift over time.
- Forecast probabilities are written by an LLM and are not statistically calibrated.
- Fundamentals come from provider quotes, not full financial statements, so multi-period trend analysis isn't supported.
- Units aren't yet normalized across providers, which can produce false data conflicts.
- There is no refusal branch yet for advice-seeking questions; the system relies on prompt rules and a disclaimer.
- Free-tier rate limits on LLMs and data providers can slow or degrade results.

See [`docs/research_desk_architecture.md`](docs/research_desk_architecture.md) for the full design notes and roadmap.

## Contributing

Contributions are welcome.

1. Fork the repository and create a branch from `main`.
2. Make your change, adding tests where it makes sense.
3. Run the agent tests (`cd agent && python3 -m pytest -q`) and check that the backend starts cleanly.
4. Open a pull request explaining what changed and why.

Please don't commit `.env` files or API keys. For bugs or feature ideas, open an issue with steps to reproduce or a short description of the use case.

## Citation

```bibtex
@software{sarkar_acutrader_2026,
  author  = {Sarkar, Koustav},
  title   = {AcuTrader: A Grounded Multi-Agent Equity Research System},
  year    = {2026},
  url     = {https://github.com/koistav1212/AcuTrader-backend},
  license = {MIT}
}
```

## License

Released under the [MIT License](LICENSE).

This software is for research and education only. It is not financial advice and makes no guarantee about the accuracy of any data, explanation or forecast. Market data is subject to each provider's terms of use.
