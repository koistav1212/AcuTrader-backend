import logging

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from acutrader_agent.config import settings
from acutrader_agent.graph.builder import build_graph
from acutrader_agent.handlers.sentiment_trend import get_sentiment_trend
from acutrader_agent.handlers.top_events import get_top_events
from ml_service.news.sentiment import get_finbert

logger = logging.getLogger("acutrader_agent")

app = FastAPI(title="AcuTrader Agent")
_graph = build_graph()


class AskRequest(BaseModel):
    symbol: str
    question: str
    days: int | None = None


@app.get("/health")
def health():
    """Liveness only: is the process up? Does not imply the service can serve a real request —
    use /ready for that. Cloud Run's startup/readiness probe must point at /ready, not this."""
    return {"status": "alive", "service": "acutrader-agent"}


@app.get("/ready")
def ready():
    """Readiness: can this instance actually serve /ask right now? Checks FinBERT is loaded
    (forces the lazy load on first call, which is the desired warm-up behavior) and that the
    backend it depends on for news/market data is reachable."""
    checks = {}

    try:
        get_finbert()
        checks["finbert_loaded"] = True
    except Exception as e:
        logger.exception("FinBERT failed to load")
        checks["finbert_loaded"] = False

    try:
        resp = httpx.get(f"{settings.backend_url}/health", timeout=5)
        checks["backend_reachable"] = resp.status_code == 200
    except httpx.HTTPError:
        checks["backend_reachable"] = False

    is_ready = all(checks.values())
    if not is_ready:
        raise HTTPException(status_code=503, detail=checks)
    return {"status": "ready", "checks": checks}


@app.get("/sentiment-trend")
def sentiment_trend(symbol: str, days: int = 30):
    """Q3: 'Has sentiment improved or deteriorated over N days?' FinBERT + arithmetic, no LLM."""
    try:
        return get_sentiment_trend(symbol.upper(), days)
    except Exception:
        logger.exception("sentiment_trend failed for symbol=%s", symbol)
        raise HTTPException(status_code=502, detail="sentiment trend computation failed — see server logs")


@app.get("/top-events")
def top_events(symbol: str, days: int = 30, top_k: int = 3):
    """Tier 2 Q6: top-K ranked news events for a window. No LLM call."""
    try:
        return get_top_events(symbol.upper(), days, top_k)
    except Exception:
        logger.exception("top_events failed for symbol=%s", symbol)
        raise HTTPException(status_code=502, detail="top events computation failed — see server logs")


@app.post("/ask")
def ask(req: AskRequest):
    initial_state = {
        "symbol": req.symbol.upper(),
        "question": req.question,
        "days": req.days or settings.default_window_days,
        "widen_attempts": 0,
        "synth_attempts": 0,
    }
    try:
        result = _graph.invoke(initial_state)
    except Exception:
        # Log the full exception server-side; never return internal details (file paths,
        # connection strings, key fragments) to the caller.
        logger.exception("Agent graph run failed for symbol=%s", req.symbol)
        raise HTTPException(status_code=502, detail="agent run failed — see server logs")

    return {
        "success": result.get("status") in ("ok", "low_confidence"),
        "symbol": result.get("symbol"),
        "question": result.get("question"),
        "answer": result.get("answer"),
        "status": result.get("status"),
        "low_confidence": result.get("low_confidence", False),
        "price_move": result.get("price_move"),
        "ranked_events": result.get("ranked_events"),
        "article_count": len(result.get("articles") or []),
        "news_window_days": result.get("days"),
        "widen_attempts": result.get("widen_attempts", 0),
        "synth_attempts": result.get("synth_attempts", 0),
        "llm_provider": result.get("llm_provider"),
        "thresholds_applied": result.get("thresholds_applied"),
        "error": result.get("error"),
    }
