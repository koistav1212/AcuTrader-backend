import json
import logging
import time

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from acutrader_agent.config import settings
from acutrader_agent.graph.builder import build_desk_graph, build_graph
from acutrader_agent.handlers.sentiment_trend import get_sentiment_trend
from acutrader_agent.handlers.top_events import get_top_events
from ml_service.news.sentiment import get_finbert

logger = logging.getLogger("acutrader_agent")

app = FastAPI(title="AcuTrader Agent")
_graph = build_graph()
_desk_graph = build_desk_graph()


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


def _shape_result(result: dict) -> dict:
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


def _initial_state(req: "AskRequest") -> dict:
    return {
        "symbol": req.symbol.upper(),
        "question": req.question,
        "days": req.days or settings.default_window_days,
        "widen_attempts": 0,
        "synth_attempts": 0,
    }


@app.post("/ask")
def ask(req: AskRequest):
    try:
        result = _graph.invoke(_initial_state(req))
    except Exception:
        # Log the full exception server-side; never return internal details (file paths,
        # connection strings, key fragments) to the caller.
        logger.exception("Agent graph run failed for symbol=%s", req.symbol)
        raise HTTPException(status_code=502, detail="agent run failed — see server logs")

    return _shape_result(result)


@app.post("/ask/stream")
async def ask_stream(req: AskRequest):
    """Same computation as POST /ask, but emits one Server-Sent Event per graph node as it
    finishes, so a client can show live progress. Additive: POST /ask is untouched."""
    initial_state = _initial_state(req)

    async def event_gen():
        merged: dict = dict(initial_state)
        try:
            for mode, chunk in _graph.stream(initial_state, stream_mode=["updates", "values"]):
                if mode == "updates":
                    # chunk is {node_name: node_output_dict} for the node(s) that just finished.
                    for node_name, node_output in chunk.items():
                        if node_output:
                            merged.update(node_output)
                        payload = {"type": "node", "node": node_name, "output": node_output}
                        yield f"data: {json.dumps(payload, default=str)}\n\n"
                elif mode == "values":
                    # chunk is the full merged state after this step — keep the latest one
                    # so the final "done" event has everything, even keys no single node
                    # update exposed (e.g. values carried through unchanged).
                    if isinstance(chunk, dict):
                        merged.update(chunk)
        except Exception as e:
            logger.exception("stream failed for symbol=%s", req.symbol)
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
            return

        yield f"data: {json.dumps({'type': 'done', 'result': _shape_result(merged)}, default=str)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _shape_desk_result(result: dict) -> dict:
    """Mirrors _shape_result's contract (success/answer/status/low_confidence/price_move/
    ranked_events/thresholds_applied all mean the same thing here) plus the desk-specific
    fields a client needs to render the multi-agent trace: per-analyst reports, the raw
    evidence each tool call produced, the researcher's structured draft, the deterministic
    check_errors, and the skeptic's review."""
    base = _shape_result(result)
    base.update({
        "reports": result.get("reports") or {},
        "evidence": result.get("evidence") or {},
        "draft": result.get("draft"),
        "check_errors": result.get("check_errors") or [],
        "review": result.get("review"),
        "revisions": result.get("revisions", 0),
        "desk_status": result.get("desk_status"),
    })
    return base


@app.post("/ask/desk")
def ask_desk(req: AskRequest):
    """Research-desk variant of /ask: three parallel analysts (technical/fundamental/news),
    a researcher that combines them, a deterministic check, and a skeptic that can send it
    back for one revision. Additive — /ask is unchanged and still the cheaper, faster path."""
    try:
        result = _desk_graph.invoke(_initial_state(req))
    except Exception:
        logger.exception("Desk graph run failed for symbol=%s", req.symbol)
        raise HTTPException(status_code=502, detail="desk agent run failed — see server logs")

    return _shape_desk_result(result)


@app.post("/ask/desk/stream")
async def ask_desk_stream(req: AskRequest):
    """Same computation as POST /ask/desk, streamed one SSE event per node as it finishes —
    same event shape as /ask/stream ({"type": "node"/"done"/"error", ...}), so a client
    written against /ask/stream needs no new parsing logic, just a longer node list and a
    richer final "done" payload (reports/evidence/draft/review)."""
    initial_state = _initial_state(req)

    async def event_gen():
        merged: dict = dict(initial_state)
        started = time.monotonic()
        try:
            for mode, chunk in _desk_graph.stream(initial_state, stream_mode=["updates", "values"]):
                if mode == "updates":
                    for node_name, node_output in chunk.items():
                        logger.info("desk node %s finished at +%.1fs (symbol=%s)", node_name,
                                    time.monotonic() - started, req.symbol)
                        if node_output:
                            merged.update(node_output)
                        payload = {"type": "node", "node": node_name, "output": node_output}
                        yield f"data: {json.dumps(payload, default=str)}\n\n"
                elif mode == "values":
                    if isinstance(chunk, dict):
                        merged.update(chunk)
        except Exception as e:
            logger.exception("desk stream failed for symbol=%s", req.symbol)
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
            return

        yield f"data: {json.dumps({'type': 'done', 'result': _shape_desk_result(merged)}, default=str)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
