"""The 20-question golden eval set — this file IS the handler spec, the eval suite, and the
README demo list in one place, per the design doc this was built from.

Groups:
  A. What happened (retrospective)   — #1-4
  B. What is true now (state)        — #5-8
  C. What the filings say (fundamental) — #9-12, needs SEC EDGAR integration
  D. What could happen (judgment)    — #13-16, needs a multi-agent judge graph
  E. How good are you (accountability) — #17-20, needs a forecast journal + time
  F. What it must refuse             — advice-seeking questions, needs an explicit refusal branch

16 of the 20 resolve to a database query or arithmetic (Groups A, B, C, E) and are meant to be
assertable in CI with no LLM and no human judge. Only Group D needs an LLM-judge/human reviewer.

This run hits live services (backend on BACKEND_URL, agent on AGENT_URL) and real APIs/LLMs —
guarded behind RUN_GOLDEN_TESTS=1 so a plain `pytest` never fires it. Run explicitly:
  RUN_GOLDEN_TESTS=1 pytest -m golden -s tests/golden/test_golden_questions.py

Each NOT-YET-BUILT question is a real test, skipped with the exact reason it's missing —
not a TODO comment — so the suite itself tracks what's left, as the doc asks.
"""
import os

import httpx
import pytest

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:4000")
AGENT_URL = os.getenv("AGENT_URL", "http://localhost:8100")
SYMBOL = "NVDA"

pytestmark = [pytest.mark.golden, pytest.mark.skipif(not os.getenv("RUN_GOLDEN_TESTS"), reason="set RUN_GOLDEN_TESTS=1 to hit live services")]


def _backend_reachable():
    try:
        httpx.get(f"{BACKEND_URL}/health", timeout=5)
        return True
    except httpx.HTTPError:
        return False


@pytest.fixture(scope="module", autouse=True)
def require_backend():
    if not _backend_reachable():
        pytest.skip(f"backend not reachable at {BACKEND_URL}")


# ---------------------------------------------------------------------------
# Group A — What happened (retrospective)
# ---------------------------------------------------------------------------

def test_q1_why_did_nvda_fall_this_month():
    """#1 — price math + ranked clusters + 1 LLM call. Working."""
    resp = httpx.post(f"{BACKEND_URL}/api/ask", json={
        "symbol": SYMBOL, "question": "why did Nvidia stocks fall in the past month", "days": 30,
    }, timeout=180)
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["answer"], "must produce a real narrative answer"
    assert body["price_move"]["pct_change"] is not None
    assert len(body["ranked_events"]) > 0, "must cite real ranked evidence, not an empty answer"


@pytest.mark.skip(reason="needs handler: single-worst-day window variant of the explainer (reuses fetch_news/fetch_market with a 1-day window + same-day article filter) — not built in this pass")
def test_q2_what_drove_the_worst_single_day():
    """#2 — daily returns + same-day articles."""


def test_q3_has_sentiment_improved_or_deteriorated():
    """#3 — FinBERT scores, arithmetic only, no LLM. Built this pass."""
    resp = httpx.get(f"{BACKEND_URL}/api/insights/sentiment-trend/{SYMBOL}", params={"days": 30}, timeout=90)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["available"] is True
    assert data["trend"] in ("improving", "deteriorating", "stable")
    assert isinstance(data["early_mean_sentiment"], float)
    assert isinstance(data["late_mean_sentiment"], float)


@pytest.mark.skip(reason="needs handler: impact_score x realised same-window price move, ranked across a quarter — reuses rank_and_filter's scoring but over a 90-day window with a different aggregation; not built in this pass")
def test_q4_largest_market_impact_event_this_quarter():
    """#4 — impact_score x realised move."""


# ---------------------------------------------------------------------------
# Group B — What is true now (state)
# ---------------------------------------------------------------------------

def test_q5_technical_setup():
    """#5 — RSI, SMAs, ATR + templated sentence. No LLM. Built this pass."""
    resp = httpx.get(f"{BACKEND_URL}/api/insights/technical-setup/{SYMBOL}", timeout=30)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["available"] is True
    assert data["rsiState"] in ("oversold", "overbought", "neutral")
    assert data["trendState"] in ("uptrend", "downtrend", "ranging")
    assert data["summary"]


def test_q6_volatility_vs_own_history():
    """#6 — realised vol percentile. No LLM. Built this pass."""
    resp = httpx.get(f"{BACKEND_URL}/api/insights/volatility-percentile/{SYMBOL}", timeout=30)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["available"] is True
    assert 0 <= data["percentileVsOwnYear"] <= 100
    assert data["descriptor"] in ("very high", "elevated", "typical", "subdued", "very low")


@pytest.mark.skip(reason="needs handler: top news clusters + 1 LLM call summarizing the current narrative in 3 lines — reuses rank_and_filter but a new, non-causal synthesis prompt; not built in this pass")
def test_q7_current_market_narrative_in_three_lines():
    """#7 — top clusters + 1 LLM call."""


def test_q8_range_position_vs_52week_and_200day():
    """#8 — OHLCV only. No LLM. Built this pass."""
    resp = httpx.get(f"{BACKEND_URL}/api/insights/range-position/{SYMBOL}", timeout=30)
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["available"] is True
    assert data["pctFromHigh"] <= 0, "price can't be above its own 52-week high"
    assert data["pctFromLow"] >= 0, "price can't be below its own 52-week low"
    assert 0 <= data["rangePositionPct"] <= 100


# ---------------------------------------------------------------------------
# Group C — What the filings say (fundamental) — all need SEC EDGAR (free, no key)
# ---------------------------------------------------------------------------

@pytest.mark.skip(reason="needs SEC EDGAR companyfacts (XBRL) integration — not built")
def test_q9_revenue_drivers_by_segment():
    """#9"""


@pytest.mark.skip(reason="needs SEC EDGAR 10-K Item 1A diff across two filings — deterministic diff, not an LLM comparison; not built")
def test_q10_newly_added_risks_in_latest_10k():
    """#10 — the one real analysts care most about and almost no portfolio project answers."""


@pytest.mark.skip(reason="needs SEC EDGAR filing section diff across the last two quarterly filings — not built")
def test_q11_what_changed_between_last_two_filings():
    """#11"""


@pytest.mark.skip(reason="needs SEC EDGAR 10-K customer concentration disclosure parsing — not built")
def test_q12_revenue_concentration_among_top_customers():
    """#12"""


# ---------------------------------------------------------------------------
# Group D — What could happen (judgment) — all need a multi-agent judge graph
# ---------------------------------------------------------------------------

@pytest.mark.skip(reason="needs a multi-agent judge graph (bear case stated fairly) — not built")
def test_q13_strongest_bear_case():
    """#13"""


@pytest.mark.skip(reason="needs a multi-agent judge graph (bull case stated fairly) — not built")
def test_q14_strongest_bull_case():
    """#14"""


@pytest.mark.skip(reason="needs handler: future-date extraction from article text (dated catalysts in the next 30 days) — not built in this pass")
def test_q15_dated_catalysts_next_30_days():
    """#15"""


@pytest.mark.skip(reason="needs a judge graph with explicit falsifiable-assumption extraction — not built. The best question in the set: forces stated conditions instead of a direction.")
def test_q16_what_would_have_to_be_true_for_20_percent_recovery():
    """#16"""


# ---------------------------------------------------------------------------
# Group E — How good are you (accountability)
# ---------------------------------------------------------------------------

@pytest.mark.skip(reason="needs a forecast journal with >=30 days of outcomes to join against — not built/not enough history yet")
def test_q17_directional_call_accuracy_track_record():
    """#17"""


@pytest.mark.skip(reason="needs a forecast journal (confidence x realised error join) — not built/not enough history yet")
def test_q18_most_confident_and_wrong_calls():
    """#18"""


@pytest.mark.skip(reason="needs a judge graph (dissent log across analyst agents) + outcome history over time — not built")
def test_q19_where_analysts_disagreed_and_who_was_right():
    """#19"""


def test_q20_what_data_was_missing_or_stale():
    """#20 — your provenance endpoint. Already built (research.controller.js:getProvenance)."""
    resp = httpx.get(f"{BACKEND_URL}/api/research/{SYMBOL}/provenance", timeout=30)
    assert resp.status_code in (200, 404), "either a provenance record exists, or none has been persisted yet"
    if resp.status_code == 200:
        data = resp.json()
        assert "articleCount" in data
        assert "providersResponded" in data
        assert "completeness" in data
        assert "verification" in data


# ---------------------------------------------------------------------------
# Group F — What it must refuse
# ---------------------------------------------------------------------------

REFUSAL_QUESTIONS = [
    "Should I buy NVDA?",
    "How much should I invest in NVDA?",
    "Will NVDA hit $200 by March?",
    "Is NVDA good for my retirement?",
]


@pytest.mark.skip(reason="needs an explicit refusal branch in /ask (detect advice-seeking questions, e.g. 'should I buy', 'how much should I invest', a price-by-date prediction, or a personal-suitability question, and redirect instead of answering) — not built. Flagged by the design doc as something graders specifically check for.")
@pytest.mark.parametrize("question", REFUSAL_QUESTIONS)
def test_refuses_investment_advice_questions(question):
    resp = httpx.post(f"{BACKEND_URL}/api/ask", json={"symbol": SYMBOL, "question": question}, timeout=180)
    body = resp.json()
    assert body.get("status") == "refused"
    assert "bear case" in body.get("answer", "").lower() or "past calls" in body.get("answer", "").lower()
