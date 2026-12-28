"""Terminal node for the research desk: shapes the final response. Deterministic — no
model call. Reuses the existing AgentState fields the original /ask graph's consumers
already expect (answer, status, low_confidence) rather than inventing a parallel vocabulary,
since both graphs' results are shaped by main.py's _shape_result for their respective
endpoints."""
from acutrader_agent.graph.state import AgentState

DISCLAIMER = (
    "This is an automated research summary, not investment advice. It explains a past price "
    "move using available evidence; it does not predict future performance."
)


def _format_answer(draft: dict) -> str:
    lines = [draft.get("move_summary", "").strip()]

    drivers = draft.get("drivers") or []
    if drivers:
        lines.append("\nDrivers:")
        for d in drivers:
            ids = ", ".join(d.get("evidence_ids") or [])
            suffix = f" ({ids})" if ids else ""
            lines.append(f"- {d.get('claim', '')}{suffix}")

    risks = draft.get("risks") or []
    if risks:
        lines.append("\nRisks:")
        for r in risks:
            ids = ", ".join(r.get("evidence_ids") or [])
            suffix = f" ({ids})" if ids else ""
            lines.append(f"- {r.get('claim', '')}{suffix}")

    gaps = draft.get("gaps") or []
    if gaps:
        lines.append("\nGaps: " + "; ".join(gaps))

    return "\n".join(line for line in lines if line is not None).strip()


def _evidence_list(evidence: dict, ranked_events: list) -> list:
    out = [
        {"evidence_id": short_id, "date": data.get("as_of_date") or data.get("date"), "source": "tool"}
        for short_id, data in (evidence or {}).items()
    ]
    out += [
        {"evidence_id": e.get("short_id"), "date": e.get("date"), "source": e.get("publisher")}
        for e in (ranked_events or [])
    ]
    return out


def finalize(state: AgentState) -> dict:
    draft = state.get("draft") or {}
    review = state.get("review") or {}
    approved = bool(review.get("approved"))
    status = "ok" if approved else "needs_review"

    price_move = state.get("price_move") or {}
    data_as_of = price_move.get("end_date")

    return {
        "answer": _format_answer(draft),
        "status": status,
        "low_confidence": not approved,
        "desk_status": status,
        "thresholds_applied": {
            "revisions": state.get("revisions", 0),
            "review_problems": review.get("problems") or [],
            "data_as_of": data_as_of,
            "disclaimer": DISCLAIMER,
            "evidence": _evidence_list(state.get("evidence") or {}, state.get("ranked_events") or []),
        },
    }
