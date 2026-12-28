from acutrader_agent.config import settings
from acutrader_agent.graph.state import AgentState


def _combined_score(a: dict) -> float:
    """Ranks candidates by a blend of impact_score (is this materially significant at all) and
    question_relevance_score (does it actually address what was asked), weighted toward
    relevance. Without this, ranking by impact_score alone always surfaces the same handful of
    highest-impact articles regardless of the question — e.g. a dominant "stock surged to a
    record high" story cluster crowding out a lower-(but still material-)impact article that
    specifically covers the thing being asked about."""
    relevance = a.get("question_relevance_score", 0.5)
    impact = a.get("impact_score", 0.0)
    w = settings.question_relevance_weight
    return (w * relevance) + ((1 - w) * impact)


def _to_evidence(a: dict, idx: int) -> dict:
    return {
        # Full evidence_id (a 64-char hash) is kept for API traceability back to the source
        # article, but is NOT what the LLM is asked to cite — models reliably truncate long
        # hex strings when writing prose, which made verify_answer's citation check fail on
        # otherwise-good answers. short_id (e1, e2, ...) is what goes in the prompt and what
        # verify_answer checks for instead.
        "evidence_id": a.get("article_id") or f"e{idx}",
        "short_id": f"e{idx + 1}",
        "date": a.get("date") or a.get("published_at"),
        "publisher": a.get("publisher") or a.get("source"),
        "title": a.get("title"),
        "summary": (a.get("clean_text") or a.get("summary") or "")[:400],
        "url": a.get("url"),
        "impact_score": a.get("impact_score", 0.0),
        "question_relevance_score": a.get("question_relevance_score", 0.5),
        "sentiment": a.get("finbert_sentiment_score", 0.0),
        "event_category": a.get("event_category"),
    }


def _empty_result(fallback_used: bool, candidates_above_threshold: int, total_candidates: int) -> dict:
    """Always the same shape, on every branch — downstream code must never see
    candidates_above_threshold/total_candidates present on one path and missing on another."""
    return {
        "min_impact_score": settings.min_impact_score,
        "top_k_events": settings.top_k_events,
        "fallback_used": fallback_used,
        "candidates_above_threshold": candidates_above_threshold,
        "total_candidates": total_candidates,
    }


def rank_and_filter(state: AgentState) -> dict:
    """Threshold node: keep only articles above MIN_IMPACT_SCORE (the materiality floor —
    unchanged), then rank that candidate pool by _combined_score (impact + question relevance)
    rather than impact_score alone, and take top-K. Falls back to top-N of the whole pool,
    same ranking, if nothing clears the bar, so the agent never answers with zero evidence when
    articles do exist (unlike the forecast pipeline, which hard-fails in that situation). Either
    fallback path — no evidence at all, or evidence below threshold — is a real quality
    degradation, so it sets low_confidence=True rather than returning an answer that reads just
    as confident as a clean one."""
    events = state.get("scored_events") or []
    if not events:
        return {
            "ranked_events": [],
            "thresholds_applied": _empty_result(False, 0, 0),
            "low_confidence": True,
        }

    above_threshold = [a for a in events if a.get("impact_score", 0.0) >= settings.min_impact_score]

    fallback_used = False
    if above_threshold:
        ranked_pool = sorted(above_threshold, key=_combined_score, reverse=True)
        chosen = ranked_pool[: settings.top_k_events]
    else:
        fallback_used = True
        ranked_pool = sorted(events, key=_combined_score, reverse=True)
        chosen = ranked_pool[: settings.fallback_top_k_events]

    ranked = [_to_evidence(a, i) for i, a in enumerate(chosen)]
    return {
        "ranked_events": ranked,
        "thresholds_applied": _empty_result(fallback_used, len(above_threshold), len(events)),
        "low_confidence": fallback_used,
    }
