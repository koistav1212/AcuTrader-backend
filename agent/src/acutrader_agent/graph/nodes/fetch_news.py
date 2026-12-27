from acutrader_agent.config import settings
from acutrader_agent.graph.state import AgentState
from acutrader_agent.tools import backend_client


def fetch_news(state: AgentState) -> dict:
    days = state.get("days") or settings.default_window_days
    result = backend_client.get_news(state["symbol"], days)
    return {
        "articles": result.get("articles", []),
        "news_metadata": result.get("metadata", {}),
        "days": days,
    }


def widen_news_window(state: AgentState) -> dict:
    """Threshold retry: too few articles at the default window — try a wider one, once."""
    attempts = state.get("widen_attempts", 0) + 1
    result = backend_client.get_news(state["symbol"], settings.widened_window_days)
    return {
        "articles": result.get("articles", []),
        "news_metadata": result.get("metadata", {}),
        "days": settings.widened_window_days,
        "widen_attempts": attempts,
    }
