"""Tier 2 Q6: "What were the three biggest news events for NVDA this month?" Reuses the same
scoring pipeline as the /ask graph (score_events + rank_and_filter's evidence shape), but with
no LLM call — just fetch, score, sort, truncate."""
from acutrader_agent.graph.nodes.rank_and_filter import _to_evidence
from acutrader_agent.graph.nodes.score_events import score_events
from acutrader_agent.tools import backend_client


def get_top_events(symbol: str, days: int = 30, top_k: int = 3) -> dict:
    news = backend_client.get_news(symbol, days)
    articles = news.get("articles", [])
    if not articles:
        return {"symbol": symbol, "days": days, "available": False, "reason": "no articles in window", "events": []}

    scored = score_events({"articles": articles, "symbol": symbol})["scored_events"]
    ranked = sorted(scored, key=lambda a: a.get("impact_score", 0.0), reverse=True)[:top_k]
    events = [_to_evidence(a, i) for i, a in enumerate(ranked)]

    return {
        "symbol": symbol,
        "days": days,
        "available": True,
        "article_count": len(articles),
        "events": events,
    }
