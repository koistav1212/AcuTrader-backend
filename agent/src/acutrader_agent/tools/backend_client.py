"""HTTP client for the Node backend's existing data APIs.

Reuses backend/src/modules/news (Finnhub + Tavily) and backend/src/modules/market
(quote/history) instead of reimplementing those fetches in Python.
"""
import httpx

from acutrader_agent.config import settings


class BackendClientError(Exception):
    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


def get_news(symbol: str, days: int) -> dict:
    """GET /api/news/:symbol?days= -> {metadata, articles}. See backend/src/modules/news/news.service.js."""
    url = f"{settings.backend_url}/api/news/{symbol}"
    try:
        resp = httpx.get(url, params={"days": days}, timeout=settings.http_timeout_seconds)
    except httpx.HTTPError as e:
        raise BackendClientError(f"news fetch failed for {symbol}: {e}") from e
    if resp.status_code != 200:
        raise BackendClientError(f"news fetch returned {resp.status_code} for {symbol}", resp.status_code)
    body = resp.json()
    return body.get("data", {"metadata": {}, "articles": []})


def get_quote(symbol: str) -> dict:
    """GET /api/market/quote/:symbol -> {success, data, error}. See market.controller.js."""
    url = f"{settings.backend_url}/api/market/quote/{symbol}"
    try:
        resp = httpx.get(url, timeout=settings.http_timeout_seconds)
    except httpx.HTTPError as e:
        raise BackendClientError(f"quote fetch failed for {symbol}: {e}") from e
    if resp.status_code != 200:
        raise BackendClientError(f"quote fetch returned {resp.status_code} for {symbol}", resp.status_code)
    return resp.json().get("data", {})


def get_history(symbol: str, range_: str = "1mo", interval: str = "1d") -> list:
    """GET /api/market/history/:symbol?range=&interval= -> list of OHLCV bars, oldest first."""
    url = f"{settings.backend_url}/api/market/history/{symbol}"
    try:
        resp = httpx.get(
            url, params={"range": range_, "interval": interval}, timeout=settings.http_timeout_seconds
        )
    except httpx.HTTPError as e:
        raise BackendClientError(f"history fetch failed for {symbol}: {e}") from e
    if resp.status_code != 200:
        raise BackendClientError(f"history fetch returned {resp.status_code} for {symbol}", resp.status_code)
    return resp.json().get("data", [])
