"""Q3: "Has sentiment improved or deteriorated over N days?" — FinBERT scoring + arithmetic
only, no LLM call. Not part of the /ask LangGraph (that graph is for causal "why" questions);
this is a standalone, linear handler."""
import datetime

from acutrader_agent.models import sentiment
from acutrader_agent.tools import backend_client


def _mean(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def get_sentiment_trend(symbol: str, days: int = 30) -> dict:
    result = backend_client.get_news(symbol, days)
    articles = result.get("articles", [])

    if not articles:
        return {
            "symbol": symbol, "days": days, "available": False,
            "reason": "no articles in window", "article_count": 0,
        }

    # FinBERT sentiment only — no relevance/category/impact needed for this question.
    articles = sentiment.score_sentiment(articles)

    now = datetime.datetime.utcnow()
    cutoff = now - datetime.timedelta(days=days / 2)

    early, late = [], []
    for a in articles:
        try:
            pub = datetime.datetime.fromisoformat((a.get("published_at") or "").replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            continue
        (late if pub >= cutoff else early).append(a.get("finbert_sentiment_score"))

    early_mean = _mean(early)
    late_mean = _mean(late)

    if early_mean is None or late_mean is None:
        return {
            "symbol": symbol, "days": days, "available": False,
            "reason": "not enough articles on both sides of the window midpoint to compare",
            "article_count": len(articles),
        }

    delta = round(late_mean - early_mean, 4)
    epsilon = 0.05
    trend = "improving" if delta > epsilon else ("deteriorating" if delta < -epsilon else "stable")

    return {
        "symbol": symbol,
        "days": days,
        "available": True,
        "article_count": len(articles),
        "early_window_article_count": len(early),
        "late_window_article_count": len(late),
        "early_mean_sentiment": round(early_mean, 4),
        "late_mean_sentiment": round(late_mean, 4),
        "delta": delta,
        "trend": trend,
        "summary": (
            f"{symbol}'s news sentiment has been {trend} over the last {days} days "
            f"(mean FinBERT score moved from {early_mean:.2f} to {late_mean:.2f})."
        ),
    }
