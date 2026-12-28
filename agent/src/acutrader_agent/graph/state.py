from typing import Annotated, Optional, TypedDict


def merge_dicts(a: dict, b: dict) -> dict:
    """Reducer for state keys more than one node can write to in the same superstep
    (reports, evidence — the research desk's three analysts run in parallel). LangGraph
    needs an explicit merge function for such a field, or a concurrent write to the same
    key raises InvalidUpdateError; a shallow update is correct here since each analyst
    writes to its own distinct sub-key ("technical"/"fundamental"/"news", or its own
    evidence_id prefix "T"/"F"/"e")."""
    merged = dict(a or {})
    merged.update(b or {})
    return merged


class AgentState(TypedDict, total=False):
    # Input
    question: str
    symbol: str
    days: int

    # fetch_news
    articles: list
    news_metadata: dict
    widen_attempts: int

    # fetch_market
    price_move: dict

    # score_events / rank_and_filter
    scored_events: list
    ranked_events: list

    # synthesize_answer / verify_answer
    answer: Optional[str]
    llm_provider: Optional[str]
    synth_attempts: int
    low_confidence: bool

    # overall
    status: str  # "ok" | "low_confidence" | "failed"
    error: Optional[str]
    thresholds_applied: dict

    # research desk (/ask/desk graph only; unused by the original /ask graph above)
    reports: Annotated[dict, merge_dicts]   # "technical"/"fundamental"/"news" -> AnalystReport dict
    evidence: Annotated[dict, merge_dicts]  # evidence_id ("T1", "F1", "e1", ...) -> raw tool result
    draft: Optional[dict]                   # DeskAnswer dict
    check_errors: list                      # verify_draft's deterministic findings
    review: Optional[dict]                  # Review dict (skeptic's verdict)
    revisions: int
    desk_status: str                        # "ok" | "needs_review"
