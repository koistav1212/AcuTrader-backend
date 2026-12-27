from acutrader_agent.config import settings
from acutrader_agent.graph.state import AgentState


def route_after_fetch_news(state: AgentState) -> str:
    """Threshold: too few articles at the current window -> widen once, else move on."""
    articles = state.get("articles") or []
    attempts = state.get("widen_attempts", 0)
    if len(articles) < settings.min_articles_before_widen and attempts < settings.max_widen_retries:
        return "widen"
    return "continue"


def route_after_verify(state: AgentState) -> str:
    """Threshold: retry synthesis once if THIS attempt failed its citation check and retries
    remain. Deliberately keyed on citation_ok, not the user-facing low_confidence flag — a
    low_confidence caused by rank_and_filter's evidence fallback is not something a synthesis
    retry can fix (the evidence itself didn't change), so it must not trigger a retry loop."""
    if state.get("citation_ok") is False and state.get("synth_attempts", 0) < (
        settings.max_synth_retries + 1
    ):
        return "retry"
    return "done"
