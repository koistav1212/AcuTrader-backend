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


def route_after_skeptic(state: AgentState) -> str:
    """Research desk only. Reject if the skeptic didn't approve (which already covers a
    failed deterministic verify_draft — skeptic() short-circuits to approved=False without
    calling a model when check_errors is non-empty, so this one routing fn covers both).
    Revise once; if still rejected after that, finalize anyway with status=needs_review —
    never loop forever and never drop the answer entirely."""
    review = state.get("review") or {}
    if review.get("approved") is False and state.get("revisions", 0) < (
        settings.max_skeptic_retries + 1
    ):
        return "retry"
    return "finalize"
