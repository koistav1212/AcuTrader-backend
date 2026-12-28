"""Tools for the research-desk analysts. All maths happens in these functions, never in a
prompt, and every tool's evidence_id is assigned here (sequential per tool-set instance),
never left to the model to invent. symbol and any ranked/scored state are bound in a
closure by the make_*_tools factories below — the model never supplies them as arguments,
so it cannot ask about a different symbol or substitute its own event list.

Reuses acutrader_agent.tools.backend_client (the same HTTP client fetch_market.py already
uses) rather than a new data path — NOT ml_service/indicators.py, which pulls its own
yfinance history (a different, divergent source from what the rest of this agent talks to,
and needs `ta`/`yfinance`, which this package doesn't depend on)."""
from typing import Optional

import numpy as np
from langchain_core.tools import tool

from acutrader_agent.tools import backend_client, fundamental_calc


def _pct_return(closes: list, n: int) -> Optional[float]:
    """% change from n bars ago to the latest close. None if there isn't enough history."""
    if len(closes) <= n:
        return None
    base = closes[-1 - n]
    if not base:
        return None
    return round((closes[-1] - base) / base * 100, 2)


def _sma(values: list, n: int) -> Optional[float]:
    if len(values) < n:
        return None
    return round(float(np.mean(values[-n:])), 2)


def _rsi(closes: list, n: int = 14) -> Optional[float]:
    """Standard Wilder-style RSI over the last n changes. None if there isn't enough history."""
    if len(closes) < n + 1:
        return None
    diffs = np.diff(np.asarray(closes[-(n + 1):], dtype=float))
    gains = diffs[diffs > 0].sum() / n
    losses = -diffs[diffs < 0].sum() / n
    if losses == 0:
        return 100.0
    rs = gains / losses
    return round(100 - (100 / (1 + rs)), 2)


def make_technical_tools(symbol: str) -> list:
    counter = {"n": 0}

    def _next_id() -> str:
        counter["n"] += 1
        return f"T{counter['n']}"

    @tool
    def get_price_indicators() -> dict:
        """Establish what the price actually did: returns over several windows, trend (SMAs)
        and momentum (RSI), plus whether volume was unusual. Call this first, before
        get_price_bars. Returns {"ok": true, "evidence_id": "T1", ...} or
        {"ok": false, "error": "..."} on failure — never invent values on failure."""
        try:
            bars = backend_client.get_history(symbol, range_="1y", interval="1d")
        except backend_client.BackendClientError as e:
            return {"ok": False, "error": str(e)}
        if not bars:
            return {"ok": False, "error": "no price history returned"}

        closes = [b.get("close") for b in bars if b.get("close") is not None]
        volumes = [b.get("volume") or 0 for b in bars]
        last = bars[-1]

        avg_vol_20 = _sma(volumes, 20)
        vol_ratio = round(volumes[-1] / avg_vol_20, 2) if avg_vol_20 else None

        return {
            "ok": True,
            "evidence_id": _next_id(),
            "as_of_date": last.get("date") or last.get("datetime"),
            "sessions": len(bars),
            "close": last.get("close"),
            "return_1d_pct": _pct_return(closes, 1),
            "return_5d_pct": _pct_return(closes, 5),
            "return_21d_pct": _pct_return(closes, 21),
            "sma_5": _sma(closes, 5),
            "sma_20": _sma(closes, 20),
            "sma_50": _sma(closes, 50),
            "rsi_14": _rsi(closes, 14),
            "volume": volumes[-1] if volumes else None,
            "volume_vs_20d_avg_ratio": vol_ratio,
        }

    @tool
    def get_price_bars(last_n: int = 10) -> dict:
        """Use when the move changed direction mid-window or get_price_indicators isn't
        enough detail. Returns up to 30 of the most recent daily bars, oldest first, each
        with its own day-over-day % change. Returns {"ok": true, "evidence_id": "T2", ...}."""
        n = max(1, min(last_n, 30))
        try:
            bars = backend_client.get_history(symbol, range_="1y", interval="1d")
        except backend_client.BackendClientError as e:
            return {"ok": False, "error": str(e)}
        if not bars:
            return {"ok": False, "error": "no price history returned"}

        recent = bars[-n:]
        out = []
        prev_close = None
        for b in recent:
            close = b.get("close")
            change_pct = None
            if prev_close and close is not None:
                change_pct = round((close - prev_close) / prev_close * 100, 2)
            out.append({
                "date": b.get("date") or b.get("datetime"),
                "open": b.get("open"), "high": b.get("high"), "low": b.get("low"),
                "close": close, "volume": b.get("volume"), "change_pct": change_pct,
            })
            prev_close = close if close is not None else prev_close

        return {"ok": True, "evidence_id": _next_id(), "bars": out}

    return [get_price_indicators, get_price_bars]


def _data_quality(quote: dict) -> dict:
    """The backend's dataQuality report as a dict ({} when absent or not a dict)."""
    dq = quote.get("dataQuality")
    return dq if isinstance(dq, dict) else {}


# Which raw get_fundamentals fields each validation gate vouches for. When the gate fails, the
# raw value is blanked so the LLM can't cite it (observed live: Yahoo's profitMargin = 0 for a
# company losing 343% of revenue), and the reason goes under "unreliable".
_FIELDS_BY_GATE = {
    "market_cap_matches_price_times_shares": ["market_cap"],
    "price_to_sales_matches_cap_over_revenue": ["price_to_sales"],
    "profit_margin_matches_net_income_over_revenue": ["profit_margin"],
    "eps_sign_matches_net_income": ["eps_ttm"],
    "analyst_targets_ordered": ["analyst_target_mean", "analyst_target_low", "analyst_target_high"],
    "float_at_most_shares_outstanding": ["float_shares"],
    "recommendation_counts_sum_to_opinions": ["analyst_opinions", "analyst_recommendation_counts"],
    "debt_to_equity_providers_agree": ["debt_to_equity"],
}


def _blank_fields_that_failed_checks(fields: dict, quote: dict) -> dict:
    unreliable = {}
    for gate in fundamental_calc.run_gates(quote):
        if gate["status"] != fundamental_calc.FAIL:
            continue
        for field in _FIELDS_BY_GATE.get(gate["name"], []):
            if fields.get(field) is not None:
                fields[field] = None
                unreliable[field] = f"{gate['name']} failed: {gate['detail']}"
    fields["unreliable"] = unreliable
    return fields


def make_fundamental_tools(symbol: str) -> list:
    counter = {"n": 0}

    def _next_id() -> str:
        counter["n"] += 1
        return f"F{counter['n']}"

    @tool
    def get_fundamentals() -> dict:
        """Financial position and valuation: revenue, net income, margins, growth, cash,
        liquidity, price/sales, price/book, share count and float, analyst targets, rating and
        recommendation counts, and which fields are not applicable to this company and why. Returns
        {"ok": true, "evidence_id": "F1", ...} or {"ok": false, "error": "..."} — never
        invent a figure the quote doesn't actually provide; missing fields come through as
        null, not a guess."""
        try:
            quote = backend_client.get_quote(symbol)
        except backend_client.BackendClientError as e:
            return {"ok": False, "error": str(e)}
        if not quote:
            return {"ok": False, "error": "no quote data returned"}

        fields = {
            "ok": True,
            "evidence_id": _next_id(),
            "price": quote.get("price"),
            "previous_close": quote.get("previousClose"),
            "market_cap": quote.get("marketCap"),
            "revenue": quote.get("revenue"),
            "net_income": quote.get("netIncome"),
            "profit_margin": quote.get("profitMargin"),
            "price_to_sales": quote.get("priceToSales"),
            "total_cash": quote.get("totalCash"),
            "total_debt": quote.get("totalDebt"),
            "debt_to_equity": quote.get("debtToEquity"),
            "analyst_target_mean": quote.get("targetMeanPrice"),
            "analyst_target_low": quote.get("targetLowPrice"),
            "analyst_target_high": quote.get("targetHighPrice"),
            "analyst_rating": quote.get("analystRating"),
            "analyst_opinions": quote.get("numberOfAnalystOpinions"),
            "analyst_recommendation_counts": quote.get("analystRecommendation"),
            "eps_ttm": quote.get("eps"),
            "gross_margin_pct": quote.get("grossMargin"),
            "operating_margin": quote.get("operatingMargin"),
            "revenue_growth_yoy_pct": quote.get("revenueGrowthYoY"),
            "current_ratio": quote.get("currentRatio"),
            "cash_per_share": quote.get("cashPerShare"),
            "price_to_book": quote.get("priceToBook"),
            "enterprise_value": quote.get("enterpriseValue"),
            "shares_outstanding": quote.get("sharesOutstanding"),
            "float_shares": quote.get("floatShares"),
            "ipo_date": quote.get("ipoDate"),
            "sector": quote.get("sector"),
            "next_earnings_date": quote.get("earningsDate"),
            # Fields that cannot exist for this company (e.g. P/E with negative earnings), with
            # the reason — distinct from data the providers simply failed to return.
            "not_applicable": _data_quality(quote).get("notApplicable") or {},
        }
        return _blank_fields_that_failed_checks(fields, quote)

    @tool
    def get_data_conflicts() -> dict:
        """Where this symbol's data providers disagree, or a fundamental field is simply
        missing. Call before stating a figure with high confidence. Returns
        {"ok": true, "evidence_id": "F2", "conflicts": {...}, "missing_fields": [...]}."""
        try:
            quote = backend_client.get_quote(symbol)
        except backend_client.BackendClientError as e:
            return {"ok": False, "error": str(e)}
        if not quote:
            return {"ok": False, "error": "no quote data returned"}

        fundamental_fields = [
            "marketCap", "revenue", "netIncome", "profitMargin", "priceToSales",
            "totalCash", "totalDebt", "debtToEquity", "targetMeanPrice",
        ]
        missing = [f for f in fundamental_fields if quote.get(f) is None]
        # The backend nests discrepancies inside dataQuality; top level is kept as a fallback.
        conflicts = _data_quality(quote).get("sourceDiscrepancies") or quote.get("sourceDiscrepancies") or {}

        return {
            "ok": True,
            "evidence_id": _next_id(),
            "conflicts": conflicts,
            "missing_fields": missing,
            "data_quality": quote.get("dataQuality"),
        }

    @tool
    def get_calculated_metrics() -> dict:
        """Metrics computed in Python from the quote (net margin, price/sales, cash runway,
        float %, target upside, enterprise value when debt is known, ...), each with its value,
        unit, formula and inputs, plus the validation checks run on the provider data first.
        Prefer these values over raw provider fields. A metric under "withheld" must not be
        stated: say why it is unavailable instead. A failed check means the provider data
        behind it is unreliable. Returns {"ok": true, "evidence_id": "F3", "metrics": {...},
        "checks": [...], "withheld": {...}}."""
        try:
            quote = backend_client.get_quote(symbol)
        except backend_client.BackendClientError as e:
            return {"ok": False, "error": str(e)}
        if not quote:
            return {"ok": False, "error": "no quote data returned"}

        result = fundamental_calc.compute_metrics(quote)
        return {
            "ok": True,
            "evidence_id": _next_id(),
            "metrics": result["metrics"],
            "checks": result["gates"],
            "withheld": result["withheld"],
        }

    return [get_fundamentals, get_data_conflicts, get_calculated_metrics]


def make_news_tools(ranked_events: list, scored_events: list) -> list:
    """Reuses the evidence pipeline already built by rank_and_filter — no new fetch, no new
    IDs: these tools surface the existing short_id ("e1", "e2", ...) events already carry."""
    ranked_by_id = {e["short_id"]: e for e in (ranked_events or []) if e.get("short_id")}
    scored_by_id = {
        e.get("short_id") or e.get("article_id"): e for e in (scored_events or [])
    }

    @tool
    def list_events() -> dict:
        """List the ranked news evidence available for this question: ID, date, title and
        impact score for each. Call this first, then get_event for the ones worth reading in
        full. Returns {"ok": true, "events": [...]}."""
        events = [
            {
                "evidence_id": short_id,
                "date": e.get("date"),
                "title": e.get("title"),
                "impact_score": e.get("impact_score"),
            }
            for short_id, e in ranked_by_id.items()
        ]
        return {"ok": True, "events": events}

    @tool
    def get_event(evidence_id: str) -> dict:
        """Full detail for one event by its ID (as returned by list_events): summary, source,
        URL, sentiment and category. Returns {"ok": false, "error": "..."} if the ID doesn't
        exist — never invent details for an unknown ID."""
        e = ranked_by_id.get(evidence_id) or scored_by_id.get(evidence_id)
        if not e:
            return {"ok": False, "error": f"unknown evidence_id '{evidence_id}'"}
        return {
            "ok": True,
            "evidence_id": evidence_id,
            "date": e.get("date"),
            "title": e.get("title"),
            "summary": e.get("summary") or e.get("clean_text"),
            "publisher": e.get("publisher") or e.get("source"),
            "url": e.get("url"),
            "sentiment": e.get("sentiment") if "sentiment" in e else e.get("finbert_sentiment_score"),
            "event_category": e.get("event_category"),
        }

    return [list_events, get_event]
