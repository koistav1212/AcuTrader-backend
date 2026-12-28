"""Thin wrapper around the real ml_service FinBERT sentiment scorer — no duplicated logic."""
from ml_service.news.sentiment import analyze_sentiment as _analyze_sentiment
from ml_service.news.embeddings import generate_embeddings as _generate_embeddings
from ml_service.news.embeddings import compute_question_relevance as _compute_question_relevance


def score_relevance_and_category(articles: list, symbol: str) -> list:
    """Sets semantic_relevance_score and event_category on each article (in place)."""
    return _generate_embeddings(articles, symbol=symbol)


def score_question_relevance(articles: list, question: str) -> list:
    """Sets question_relevance_score on each article (in place) — similarity to the user's
    specific question, not just the symbol. Must run after score_relevance_and_category(),
    which is what actually computes the 'embedding' field this reuses."""
    return _compute_question_relevance(question, articles)


def score_sentiment(articles: list) -> list:
    """Sets finbert_* fields on each article (in place). Must run after score_relevance_and_category
    is not required, but extract_event_impact (models.impact) needs this to have run first."""
    return _analyze_sentiment(articles)
