from acutrader_agent.graph.state import AgentState


def verify_answer(state: AgentState) -> dict:
    """Threshold node: the answer must cite at least one real evidence_id, unless there was
    genuinely no evidence to cite. Never hard-fails to empty — worst case, low_confidence=true.

    Two separate concerns, kept separate on purpose:
    - `citation_ok`: did THIS attempt cite real evidence? Drives retry routing in edges.py —
      a failed citation check is worth retrying; a pre-existing evidence-quality fallback is not.
    - `low_confidence`: the user-facing degraded flag. Preserves (never clears) a flag already
      set upstream by rank_and_filter's fallback path — a passing citation check doesn't make
      degraded evidence trustworthy again."""
    already_low_confidence = state.get("low_confidence", False)
    answer = state.get("answer")
    ranked_events = state.get("ranked_events") or []

    if not answer:
        return {"status": "failed", "citation_ok": False, "low_confidence": True}

    valid_ids = {e["short_id"] for e in ranked_events}
    citation_ok = any(eid in answer for eid in valid_ids) if valid_ids else True

    low_confidence = already_low_confidence or not citation_ok
    status = "ok" if (citation_ok and not already_low_confidence) else "low_confidence"
    return {"status": status, "citation_ok": citation_ok, "low_confidence": low_confidence}
