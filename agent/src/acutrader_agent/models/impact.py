"""Thin wrapper around the real ml_service impact scorer — no duplicated logic."""
from ml_service.news.impact import extract_event_impact as _extract_event_impact


def score_impact(articles: list) -> list:
    """Sets impact_score (and component scores) on each article (in place).
    Requires score_relevance_and_category() and score_sentiment() to have run first
    (impact.py reads semantic_relevance_score, event_category, finbert_sentiment_score)."""
    return _extract_event_impact(articles)
