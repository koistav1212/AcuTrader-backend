from acutrader_agent.graph.state import AgentState
from acutrader_agent.tools import backend_client


def _range_for_days(days: int) -> str:
    if days <= 30:
        return "1mo"
    if days <= 90:
        return "3mo"
    if days <= 180:
        return "6mo"
    return "1y"


def fetch_market(state: AgentState) -> dict:
    symbol = state["symbol"]
    days = state.get("days") or 7
    bars = backend_client.get_history(symbol, range_=_range_for_days(days))

    if not bars:
        return {"price_move": {"error": "no historical data"}}

    end_bar = bars[-1]
    # Bars are oldest-first; approximate "N calendar days back" by walking back N bars
    # (close enough for a weekly/monthly explanation window; trading-day-exact isn't needed here).
    start_idx = max(0, len(bars) - 1 - days)
    start_bar = bars[start_idx]

    def _price(bar):
        return bar.get("close")

    def _date(bar):
        return bar.get("date") or bar.get("datetime")

    start_price = _price(start_bar)
    end_price = _price(end_bar)
    pct_change = None
    if start_price not in (None, 0) and end_price is not None:
        pct_change = round(((end_price - start_price) / start_price) * 100, 2)

    return {
        "price_move": {
            "start_date": _date(start_bar),
            "end_date": _date(end_bar),
            "start_price": start_price,
            "end_price": end_price,
            "pct_change": pct_change,
            "window_days": days,
        }
    }
