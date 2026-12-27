from typing import Optional, TypedDict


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
