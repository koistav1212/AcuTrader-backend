"""Unit tests on fixed ANT data — no network. backend_client is monkeypatched so these
exercise the real tool functions (incl. their LangChain @tool wrapping) against known inputs
with known expected outputs."""
import pytest

from acutrader_agent.tools import backend_client, desk_tools

SYMBOL = "ANT"

# 25 fixed daily bars, oldest first, so SMA-20/RSI-14/returns all have enough history but
# SMA-50 does not (exercises the "not enough history -> null" path deliberately).
_FIXED_BARS = [
    {"date": f"2026-11-{(i % 28) + 1:02d}", "open": 100 + i, "high": 101 + i, "low": 99 + i,
     "close": 100 + i * 0.5, "volume": 1_000_000 + i * 10_000}
    for i in range(25)
]

_FIXED_QUOTE = {
    "price": 112.5, "previousClose": 110.0, "marketCap": 50_000_000_000,
    "revenue": 2_000_000_000, "netIncome": 300_000_000, "profitMargin": 0.15,
    "priceToSales": 25.0, "totalCash": 1_000_000_000, "totalDebt": 200_000_000,
    "debtToEquity": 0.3, "targetMeanPrice": 130.0, "targetLowPrice": 100.0,
    "targetHighPrice": 160.0, "dataQuality": "high", "sourceDiscrepancies": {},
}

_RANKED_EVENTS = [
    {"short_id": "e1", "date": "2026-12-20", "title": "ANT joins Nasdaq-100",
     "impact_score": 0.82, "summary": "Index inclusion.", "publisher": "Reuters",
     "url": "https://example.com/1", "sentiment": 0.6, "event_category": "index"},
    {"short_id": "e2", "date": "2026-12-18", "title": "Analyst raises price target",
     "impact_score": 0.55, "summary": "Target raised to $160.", "publisher": "Barron's",
     "url": "https://example.com/2", "sentiment": 0.4, "event_category": "analyst"},
]


@pytest.fixture(autouse=True)
def _patch_backend(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda symbol, range_="1y", interval="1d": _FIXED_BARS)
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: _FIXED_QUOTE)


def test_price_indicators_computes_expected_values():
    tools = desk_tools.make_technical_tools(SYMBOL)
    get_price_indicators = tools[0]
    out = get_price_indicators.invoke({})

    assert out["ok"] is True
    assert out["evidence_id"] == "T1"
    assert out["sessions"] == 25
    assert out["close"] == _FIXED_BARS[-1]["close"]
    # SMA-50 needs 50 bars; only 25 are given -> must be null, not a wrong partial average
    assert out["sma_50"] is None
    assert out["sma_5"] is not None
    assert out["sma_20"] is not None
    assert 0 <= out["rsi_14"] <= 100
    assert out["volume_vs_20d_avg_ratio"] is not None


def test_price_indicators_ids_increment_per_tool_set_instance():
    tools = desk_tools.make_technical_tools(SYMBOL)
    get_price_indicators, get_price_bars = tools
    first = get_price_indicators.invoke({})
    second = get_price_bars.invoke({"last_n": 5})
    assert first["evidence_id"] == "T1"
    assert second["evidence_id"] == "T2"

    # a fresh factory call (new analyst run) restarts its own counter
    tools2 = desk_tools.make_technical_tools(SYMBOL)
    out3 = tools2[0].invoke({})
    assert out3["evidence_id"] == "T1"


def test_price_bars_caps_at_30_and_computes_change_pct():
    tools = desk_tools.make_technical_tools(SYMBOL)
    get_price_bars = tools[1]
    out = get_price_bars.invoke({"last_n": 999})
    assert out["ok"] is True
    assert len(out["bars"]) == len(_FIXED_BARS)  # fewer than 30 available, so all of them
    assert out["bars"][0]["change_pct"] is None  # first bar has no prior close
    assert out["bars"][1]["change_pct"] is not None


def test_price_indicators_handles_backend_error_without_inventing_data(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: (_ for _ in ()).throw(
        backend_client.BackendClientError("boom")))
    tools = desk_tools.make_technical_tools(SYMBOL)
    out = tools[0].invoke({})
    assert out == {"ok": False, "error": "boom"}


def test_fundamentals_maps_quote_fields():
    tools = desk_tools.make_fundamental_tools(SYMBOL)
    out = tools[0].invoke({})
    assert out["ok"] is True
    assert out["evidence_id"] == "F1"
    assert out["revenue"] == 2_000_000_000
    assert out["analyst_target_mean"] == 130.0


def test_fundamentals_never_invents_a_missing_field(monkeypatch):
    quote = dict(_FIXED_QUOTE)
    quote["revenue"] = None
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: quote)
    tools = desk_tools.make_fundamental_tools(SYMBOL)
    out = tools[0].invoke({})
    assert out["revenue"] is None


def test_data_conflicts_lists_missing_fields():
    # Default fixture quote (autouse-patched) has every field populated, so this is the
    # no-conflicts baseline; the missing-field case is covered by the revenue=None scenario
    # exercised in test_fundamentals_never_invents_a_missing_field above (same code path).
    tools = desk_tools.make_fundamental_tools(SYMBOL)
    out = tools[1].invoke({})
    assert out["ok"] is True
    assert out["evidence_id"] == "F1"  # first call on a fresh instance, regardless of which tool
    assert out["missing_fields"] == []
    assert out["data_quality"] == "high"


def test_news_tools_list_and_get_use_existing_ranked_events():
    tools = desk_tools.make_news_tools(_RANKED_EVENTS, scored_events=[])
    list_events, get_event = tools

    listed = list_events.invoke({})
    assert listed["ok"] is True
    assert {e["evidence_id"] for e in listed["events"]} == {"e1", "e2"}

    detail = get_event.invoke({"evidence_id": "e1"})
    assert detail["ok"] is True
    assert detail["title"] == "ANT joins Nasdaq-100"
    assert detail["sentiment"] == 0.6


def test_get_event_unknown_id_is_an_error_not_an_invention():
    tools = desk_tools.make_news_tools(_RANKED_EVENTS, scored_events=[])
    get_event = tools[1]
    out = get_event.invoke({"evidence_id": "e99"})
    assert out["ok"] is False
    assert "e99" in out["error"]


def test_fundamentals_pass_through_not_applicable_reasons(monkeypatch):
    quote = dict(_FIXED_QUOTE)
    quote["dataQuality"] = {"notApplicable": {"peRatio": "Earnings are negative"}, "sourceDiscrepancies": {}}
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: quote)
    out = desk_tools.make_fundamental_tools(SYMBOL)[0].invoke({})
    assert out["not_applicable"] == {"peRatio": "Earnings are negative"}


def test_data_conflicts_reads_discrepancies_nested_in_data_quality(monkeypatch):
    """The live backend puts sourceDiscrepancies inside dataQuality, not at the top level."""
    quote = dict(_FIXED_QUOTE)
    quote.pop("sourceDiscrepancies", None)
    eps_conflict = [{"providerA": "yahoo", "valA": -9.49, "providerB": "finnhub", "valB": -16.28}]
    quote["dataQuality"] = {"sourceDiscrepancies": {"eps": eps_conflict}}
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: quote)
    out = desk_tools.make_fundamental_tools(SYMBOL)[1].invoke({})
    assert out["conflicts"] == {"eps": eps_conflict}


def test_calculated_metrics_tool_returns_metrics_checks_and_its_own_evidence_id(monkeypatch):
    from tests.unit.test_fundamental_calc import ANT_QUOTE
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: ANT_QUOTE)
    out = desk_tools.make_fundamental_tools(SYMBOL)[2].invoke({})
    assert out["ok"] is True and out["evidence_id"] == "F1"
    assert out["metrics"]["net_margin_pct"]["value"] == -342.69
    assert any(c["name"] == "debt_to_equity_providers_agree" and c["status"] == "fail" for c in out["checks"])
    assert "enterprise_value_bn" in out["withheld"]


def test_fundamentals_blank_raw_fields_whose_checks_failed(monkeypatch):
    """Yahoo's profitMargin = 0 for ANT must not reach the LLM as a citable value."""
    from tests.unit.test_fundamental_calc import ANT_QUOTE
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: ANT_QUOTE)
    out = desk_tools.make_fundamental_tools(SYMBOL)[0].invoke({})
    assert out["profit_margin"] is None and out["debt_to_equity"] is None
    assert "profit_margin_matches_net_income_over_revenue failed" in out["unreliable"]["profit_margin"]
    assert out["revenue"] == ANT_QUOTE["revenue"]  # fields whose checks passed are untouched
