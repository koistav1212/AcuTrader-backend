"""fundamental_calc: calculated metrics and validation gates on fixed quotes — no network.

ANT_QUOTE is the live ANT quote as merged on 2026-12-28 (Yahoo + Finnhub + TwelveData),
including its two real data problems: Yahoo's profitMargin = 0 and a 17x debt/equity
disagreement between providers."""
import copy

from acutrader_agent.tools import fundamental_calc as fc

ANT_QUOTE = {
    "price": 157.05, "marketCap": 2_099_000_000_000, "sharesOutstanding": 13_366_640_000,
    "floatShares": 6_053_690_000, "revenue": 35_280_000_000, "netIncome": -120_900_000_000,
    "profitMargin": 0, "operatingMargin": -11.61, "grossMargin": 39.52, "priceToSales": 59.4986,
    "priceToBook": 274.8764, "eps": -9.49, "totalCash": 131_840_000_000, "totalDebt": None,
    "debtToEquity": 17.3073, "targetMeanPrice": 149.08, "targetLowPrice": None, "targetHighPrice": None,
    "numberOfAnalystOpinions": 20,
    "analystRecommendation": {"strongBuy": 9, "buy": 8, "hold": 3, "sell": 0, "strongSell": 0},
    "dataQuality": {"sourceDiscrepancies": {"debtToEquity": [
        {"providerA": "finnhub", "valA": 17.3073, "providerB": "yahoo", "valB": 1, "diffPercent": 94.22}]}},
}

# A self-consistent profitable company: every gate should pass or skip.
CLEAN_QUOTE = {
    "price": 100.0, "marketCap": 10_000_000_000, "sharesOutstanding": 100_000_000,
    "floatShares": 90_000_000, "revenue": 2_000_000_000, "netIncome": 300_000_000,
    "profitMargin": 0.15, "operatingMargin": 20.0, "grossMargin": 55.0, "priceToSales": 5.0,
    "priceToBook": 4.0, "eps": 3.0, "peRatio": 33.3, "totalCash": 1_000_000_000,
    "totalDebt": 500_000_000, "debtToEquity": 0.2, "targetMeanPrice": 120.0,
    "targetLowPrice": 90.0, "targetHighPrice": 150.0, "numberOfAnalystOpinions": 10,
    "analystRecommendation": {"strongBuy": 2, "buy": 4, "hold": 3, "sell": 1, "strongSell": 0},
}


def _gate(result_or_gates, name):
    gates = result_or_gates["gates"] if isinstance(result_or_gates, dict) else result_or_gates
    return next(g for g in gates if g["name"] == name)


# --- gates on real ANT data -----------------------------------------------------------------

def test_ant_wrong_reported_profit_margin_fails_and_net_margin_is_computed_from_raw_amounts():
    r = fc.compute_metrics(ANT_QUOTE)
    assert _gate(r, "profit_margin_matches_net_income_over_revenue")["status"] == fc.FAIL
    assert r["metrics"]["net_margin_pct"]["value"] == -342.69
    assert r["metrics"]["net_margin_pct"]["inputs"] == {"netIncome": -120_900_000_000, "revenue": 35_280_000_000}


def test_ant_debt_to_equity_17x_provider_gap_fails_as_a_units_mismatch():
    g = _gate(fc.run_gates(ANT_QUOTE), "debt_to_equity_providers_agree")
    assert g["status"] == fc.FAIL
    assert "17.3x apart" in g["detail"]


def test_ant_enterprise_value_is_withheld_not_computed_with_debt_assumed_zero():
    r = fc.compute_metrics(ANT_QUOTE)
    assert "enterprise_value_bn" not in r["metrics"]
    assert "total debt not reported" in r["withheld"]["enterprise_value_bn"]
    assert "net_cash_bn" in r["withheld"]


def test_ant_consistent_figures_pass_and_produce_metrics():
    r = fc.compute_metrics(ANT_QUOTE)
    assert _gate(r, "market_cap_matches_price_times_shares")["status"] == fc.PASS
    assert _gate(r, "price_to_sales_matches_cap_over_revenue")["status"] == fc.PASS
    assert _gate(r, "recommendation_counts_sum_to_opinions")["status"] == fc.PASS
    m = r["metrics"]
    assert m["float_pct"]["value"] == 45.29
    assert m["non_float_shares_bn"]["value"] == 7.31
    assert m["analyst_buy_share_pct"]["value"] == 85.0
    assert m["target_upside_pct"]["value"] == -5.07
    assert m["cash_bn"]["value"] == 131.84
    assert m["operating_income_approx_bn"]["value"] == -4.1


def test_every_metric_states_unit_formula_and_inputs():
    for name, metric in fc.compute_metrics(ANT_QUOTE)["metrics"].items():
        assert set(metric) == {"value", "unit", "formula", "inputs"}, name
        assert metric["formula"] and metric["unit"], name


# --- gates on a clean company ---------------------------------------------------------------

def test_clean_company_has_no_failed_gates_and_computes_enterprise_value():
    r = fc.compute_metrics(CLEAN_QUOTE)
    assert [g["name"] for g in r["gates"] if g["status"] == fc.FAIL] == []
    assert r["metrics"]["enterprise_value_bn"]["value"] == 9.5   # 10 + 0.5 - 1
    assert r["metrics"]["net_cash_bn"]["value"] == 0.5
    assert r["withheld"] == {}


def test_profit_margin_gate_accepts_fraction_or_percent_reporting():
    as_percent = dict(CLEAN_QUOTE, profitMargin=15.0)
    for quote in (CLEAN_QUOTE, as_percent):
        assert _gate(fc.run_gates(quote), "profit_margin_matches_net_income_over_revenue")["status"] == fc.PASS


# --- each gate fails on the inconsistency it guards against -------------------------------

def test_market_cap_mismatch_fails_and_withholds_metrics_built_on_market_cap():
    q = dict(CLEAN_QUOTE, marketCap=20_000_000_000)  # price x shares is 10bn
    r = fc.compute_metrics(q)
    assert _gate(r, "market_cap_matches_price_times_shares")["status"] == fc.FAIL
    for name in ("market_cap_bn", "price_to_sales_calc", "cash_to_market_cap_pct", "enterprise_value_bn"):
        assert name in r["withheld"] and name not in r["metrics"]


def test_pe_with_negative_earnings_fails():
    q = dict(CLEAN_QUOTE, eps=-1.0, netIncome=-100_000_000, profitMargin=-0.05, peRatio=40.0)
    assert _gate(fc.run_gates(q), "pe_only_with_positive_earnings")["status"] == fc.FAIL


def test_eps_and_net_income_with_opposite_signs_fail():
    q = dict(CLEAN_QUOTE, eps=-3.0)
    assert _gate(fc.run_gates(q), "eps_sign_matches_net_income")["status"] == fc.FAIL


def test_unordered_analyst_targets_fail_and_withhold_upside():
    q = dict(CLEAN_QUOTE, targetLowPrice=130.0)  # low above mean 120
    r = fc.compute_metrics(q)
    assert _gate(r, "analyst_targets_ordered")["status"] == fc.FAIL
    assert "target_upside_pct" in r["withheld"]


def test_float_above_shares_outstanding_fails():
    q = dict(CLEAN_QUOTE, floatShares=150_000_000)
    r = fc.compute_metrics(q)
    assert _gate(r, "float_at_most_shares_outstanding")["status"] == fc.FAIL
    assert "float_pct" in r["withheld"]


def test_recommendation_counts_that_do_not_add_up_fail():
    q = dict(CLEAN_QUOTE, numberOfAnalystOpinions=12)
    assert _gate(fc.run_gates(q), "recommendation_counts_sum_to_opinions")["status"] == fc.FAIL


def test_margin_above_100_percent_fails():
    q = dict(CLEAN_QUOTE, grossMargin=140.0)
    assert _gate(fc.run_gates(q), "margins_at_most_100_percent")["status"] == fc.FAIL


def test_negative_cash_fails():
    q = dict(CLEAN_QUOTE, totalCash=-5.0)
    assert _gate(fc.run_gates(q), "balances_not_negative")["status"] == fc.FAIL


def test_price_to_sales_mismatch_fails():
    q = dict(CLEAN_QUOTE, priceToSales=9.0)  # cap / revenue is 5x
    assert _gate(fc.run_gates(q), "price_to_sales_matches_cap_over_revenue")["status"] == fc.FAIL


# --- robustness -----------------------------------------------------------------------------

def test_empty_quote_skips_every_input_check_and_computes_nothing():
    r = fc.compute_metrics({})
    assert all(g["status"] in (fc.SKIP, fc.PASS) for g in r["gates"])
    assert r["metrics"] == {}


def test_compute_does_not_mutate_the_quote():
    q = copy.deepcopy(ANT_QUOTE)
    fc.compute_metrics(q)
    assert q == ANT_QUOTE
