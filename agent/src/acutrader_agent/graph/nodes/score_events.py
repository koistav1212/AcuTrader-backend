from acutrader_agent.graph.state import AgentState
from acutrader_agent.models import impact, sentiment


def score_events(state: AgentState) -> dict:
    """Order matters: relevance/category -> sentiment -> impact (impact.py reads the first two)."""
    articles = list(state.get("articles") or [])
    if not articles:
        return {"scored_events": []}

    articles = sentiment.score_relevance_and_category(articles, state["symbol"])
    articles = sentiment.score_sentiment(articles)
    articles = impact.score_impact(articles)
    return {"scored_events": articles}
