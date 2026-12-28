"""Deterministic fundamentals: calculated metrics and validation gates.

The fundamental analyst used to receive raw provider fields and do any arithmetic in the LLM.
Everything here is plain Python over the merged quote, so every figure the analyst can cite
from this module has a formula and named inputs, and is reproducible.

Gates check the provider data before anything is computed from it. A metric that depends on a
failed gate is withheld (with the reason) rather than computed from data known to be
inconsistent. Observed live on ANT: Yahoo reported profitMargin = 0 while net income / revenue
is about -343%, and two providers' debt/equity figures differ 17x — neither should reach a
report as fact.

Units: provider fields mix conventions (Yahoo margins are fractions, Finnhub margins are
percentages). This module computes from raw amounts wherever it can and states the unit of
every output; money is reported in billions of the quote currency (suffix _bn).
"""
from typing import Optional

PASS, FAIL, SKIP = "pass", "fail", "skip"

# Tolerances for cross-checks between a reported figure and the same figure recomputed from
# its parts. Providers snapshot price, share count and revenue at slightly different times.
_MARKET_CAP_TOLERANCE = 0.05   # 5% relative
_PRICE_TO_SALES_TOLERANCE = 0.10  # 10% relative
_MARGIN_TOLERANCE_PP = 2.0     # 2 percentage points absolute
_PROVIDER_DISAGREEMENT_FACTOR = 5.0  # values this many times apart are not the same measure


def _num(value) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _bn(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(value / 1e9, 2)


def _rel_diff(a: float, b: float) -> float:
    return abs(a - b) / abs(b) if b else float("inf")


def _gate(name: str, status: str, detail: str) -> dict:
    return {"name": name, "status": status, "detail": detail}


def _margin_as_percent(reported: float, computed_pct: float) -> float:
    """Providers report margins either as a fraction (-3.43) or a percentage (-342.7). Pick the
    reading closer to the recomputed value so a unit convention alone can't fail the gate."""
    as_fraction = reported * 100
    return as_fraction if abs(as_fraction - computed_pct) <= abs(reported - computed_pct) else reported


def run_gates(quote: dict) -> list:
    """Hard checks on the merged quote. Each returns pass / fail / skip (inputs missing)."""
    q = quote or {}
    price = _num(q.get("price"))
    market_cap = _num(q.get("marketCap"))
    shares = _num(q.get("sharesOutstanding"))
    float_shares = _num(q.get("floatShares"))
    revenue = _num(q.get("revenue"))
    net_income = _num(q.get("netIncome"))
    eps = _num(q.get("eps"))
    gates = []

    # 1. Market cap = price x shares outstanding.
    if price and market_cap and shares:
        implied = price * shares
        diff = _rel_diff(implied, market_cap)
        gates.append(_gate(
            "market_cap_matches_price_times_shares",
            PASS if diff <= _MARKET_CAP_TOLERANCE else FAIL,
            f"reported {_bn(market_cap)}bn vs price x shares {_bn(implied)}bn ({diff:.1%} apart)",
        ))
    else:
        gates.append(_gate("market_cap_matches_price_times_shares", SKIP, "price, market cap or share count missing"))

    # 2. Price/sales = market cap / revenue.
    ps = _num(q.get("priceToSales"))
    if ps and market_cap and revenue and revenue > 0:
        implied = market_cap / revenue
        diff = _rel_diff(implied, ps)
        gates.append(_gate(
            "price_to_sales_matches_cap_over_revenue",
            PASS if diff <= _PRICE_TO_SALES_TOLERANCE else FAIL,
            f"reported {ps:.2f}x vs market cap / revenue {implied:.2f}x ({diff:.1%} apart)",
        ))
    else:
        gates.append(_gate("price_to_sales_matches_cap_over_revenue", SKIP, "price/sales, market cap or revenue missing"))

    # 3. Reported profit margin = net income / revenue.
    reported_margin = _num(q.get("profitMargin"))
    if reported_margin is not None and net_income is not None and revenue and revenue > 0:
        computed_pct = net_income / revenue * 100
        reported_pct = _margin_as_percent(reported_margin, computed_pct)
        ok = abs(reported_pct - computed_pct) <= _MARGIN_TOLERANCE_PP
        gates.append(_gate(
            "profit_margin_matches_net_income_over_revenue",
            PASS if ok else FAIL,
            f"reported {reported_pct:.2f}% vs net income / revenue {computed_pct:.2f}%"
            + ("" if ok else "; the reported margin is wrong, use the computed one"),
        ))
    else:
        gates.append(_gate("profit_margin_matches_net_income_over_revenue", SKIP, "margin, net income or revenue missing"))

    # 4. EPS and net income have the same sign.
    if eps is not None and net_income is not None and eps != 0 and net_income != 0:
        same = (eps > 0) == (net_income > 0)
        gates.append(_gate(
            "eps_sign_matches_net_income",
            PASS if same else FAIL,
            f"EPS {eps} and net income {_bn(net_income)}bn " + ("agree in sign" if same else "disagree in sign"),
        ))
    else:
        gates.append(_gate("eps_sign_matches_net_income", SKIP, "EPS or net income missing or zero"))

    # 5. A P/E ratio only exists for positive earnings.
    pe = _num(q.get("peRatio")) if q.get("peRatio") is not None else _num(q.get("trailingPE"))
    if pe is not None and eps is not None:
        gates.append(_gate(
            "pe_only_with_positive_earnings",
            FAIL if eps <= 0 else PASS,
            f"P/E {pe} reported with EPS {eps}" + ("; P/E is undefined for non-positive earnings" if eps <= 0 else ""),
        ))
    else:
        gates.append(_gate("pe_only_with_positive_earnings", SKIP, "no P/E reported"))

    # 6. Margins can't exceed 100% of revenue.
    bad_margins = []
    for field in ("grossMargin", "operatingMargin"):
        v = _num(q.get(field))
        if v is not None and v > 100:
            bad_margins.append(f"{field} {v}")
    present = [f for f in ("grossMargin", "operatingMargin") if q.get(f) is not None]
    if present:
        gates.append(_gate(
            "margins_at_most_100_percent",
            FAIL if bad_margins else PASS,
            ("above 100%: " + ", ".join(bad_margins)) if bad_margins else f"{', '.join(present)} within bounds",
        ))
    else:
        gates.append(_gate("margins_at_most_100_percent", SKIP, "no margins reported"))

    # 7. Analyst targets are ordered low <= mean <= high.
    low, mean, high = (_num(q.get(k)) for k in ("targetLowPrice", "targetMeanPrice", "targetHighPrice"))
    if mean is not None and (low is not None or high is not None):
        ordered = (low is None or low <= mean) and (high is None or mean <= high)
        gates.append(_gate("analyst_targets_ordered", PASS if ordered else FAIL, f"low {low}, mean {mean}, high {high}"))
    else:
        gates.append(_gate("analyst_targets_ordered", SKIP, "target range missing"))

    # 8. Float can't exceed shares outstanding.
    if float_shares and shares:
        gates.append(_gate(
            "float_at_most_shares_outstanding",
            PASS if float_shares <= shares else FAIL,
            f"float {_bn(float_shares)}bn of {_bn(shares)}bn shares",
        ))
    else:
        gates.append(_gate("float_at_most_shares_outstanding", SKIP, "float or share count missing"))

    # 9. Recommendation counts add up to the number of opinions.
    rec = q.get("analystRecommendation")
    opinions = _num(q.get("numberOfAnalystOpinions"))
    if isinstance(rec, dict) and opinions is not None:
        total = sum(int(rec.get(k) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell"))
        gates.append(_gate(
            "recommendation_counts_sum_to_opinions",
            PASS if total == int(opinions) else FAIL,
            f"counts sum to {total}, opinions {int(opinions)}",
        ))
    else:
        gates.append(_gate("recommendation_counts_sum_to_opinions", SKIP, "recommendation breakdown missing"))

    # 10. Balances that can't be negative.
    negatives = [f"{k} {q.get(k)}" for k in ("totalCash", "revenue", "sharesOutstanding")
                 if _num(q.get(k)) is not None and _num(q.get(k)) < 0]
    gates.append(_gate(
        "balances_not_negative",
        FAIL if negatives else PASS,
        ("negative: " + ", ".join(negatives)) if negatives else "cash, revenue and share count are not negative",
    ))

    # 11. Providers agree on debt/equity to within a factor of 5 (beyond that, it's a units or
    # definition mismatch, e.g. a ratio vs a percentage, not a disagreement about the company).
    dq = q.get("dataQuality") if isinstance(q.get("dataQuality"), dict) else {}
    de_conflicts = (dq.get("sourceDiscrepancies") or {}).get("debtToEquity") or []
    if de_conflicts:
        worst = None
        for c in de_conflicts:
            a, b = _num(c.get("valA")), _num(c.get("valB"))
            if a and b:
                factor = max(abs(a), abs(b)) / min(abs(a), abs(b))
                if worst is None or factor > worst[0]:
                    worst = (factor, c)
        if worst and worst[0] >= _PROVIDER_DISAGREEMENT_FACTOR:
            c = worst[1]
            gates.append(_gate(
                "debt_to_equity_providers_agree", FAIL,
                f"{c.get('providerA')} {c.get('valA')} vs {c.get('providerB')} {c.get('valB')} "
                f"({worst[0]:.1f}x apart): likely different units or definitions",
            ))
        else:
            gates.append(_gate("debt_to_equity_providers_agree", PASS, "provider values within a factor of 5"))
    elif q.get("debtToEquity") is not None:
        gates.append(_gate("debt_to_equity_providers_agree", PASS, "only one provider reports it"))
    else:
        gates.append(_gate("debt_to_equity_providers_agree", SKIP, "debt/equity missing"))

    # 12. Enterprise value needs a reported total debt; treating missing debt as zero would
    # understate EV and make the company look cheaper than it is.
    gates.append(_gate(
        "enterprise_value_has_reported_debt",
        PASS if _num(q.get("totalDebt")) is not None else SKIP,
        "total debt reported" if _num(q.get("totalDebt")) is not None else "total debt not reported",
    ))

    return gates


def _metric(value, unit: str, formula: str, inputs: dict) -> dict:
    return {"value": value, "unit": unit, "formula": formula, "inputs": inputs}


def compute_metrics(quote: dict) -> dict:
    """Run the gates, then compute every metric whose inputs exist and whose gates passed.

    Returns {"metrics": {name: {value, unit, formula, inputs}}, "gates": [...],
             "withheld": {name: reason}}."""
    q = quote or {}
    gates = run_gates(q)
    status = {g["name"]: g["status"] for g in gates}
    failed = {name for name, s in status.items() if s == FAIL}
    gate_detail = {g["name"]: g["detail"] for g in gates}

    price = _num(q.get("price"))
    market_cap = _num(q.get("marketCap"))
    shares = _num(q.get("sharesOutstanding"))
    float_shares = _num(q.get("floatShares"))
    revenue = _num(q.get("revenue"))
    net_income = _num(q.get("netIncome"))
    cash = _num(q.get("totalCash"))
    debt = _num(q.get("totalDebt"))
    operating_margin = _num(q.get("operatingMargin"))
    pb = _num(q.get("priceToBook"))
    target_mean = _num(q.get("targetMeanPrice"))
    rec = q.get("analystRecommendation") if isinstance(q.get("analystRecommendation"), dict) else None

    candidates = {}   # name -> (requires_gates, metric dict or None when inputs missing)

    def add(name, requires, value_fn, unit, formula, inputs):
        if any(v is None for v in inputs.values()):
            return
        try:
            value = value_fn()
        except ZeroDivisionError:
            return
        candidates[name] = (requires, _metric(value, unit, formula, inputs))

    add("market_cap_bn", ["market_cap_matches_price_times_shares"],
        lambda: _bn(market_cap), "USD bn", "marketCap / 1e9", {"marketCap": market_cap})
    add("net_margin_pct", [],
        lambda: round(net_income / revenue * 100, 2), "%", "netIncome / revenue x 100",
        {"netIncome": net_income, "revenue": revenue})
    add("price_to_sales_calc", ["market_cap_matches_price_times_shares"],
        lambda: round(market_cap / revenue, 2), "x", "marketCap / revenue",
        {"marketCap": market_cap, "revenue": revenue})
    add("operating_income_approx_bn", [],
        lambda: round(revenue * operating_margin / 100 / 1e9, 2), "USD bn",
        "revenue x operatingMargin% (approximate: inputs can come from different providers)",
        {"revenue": revenue, "operatingMargin": operating_margin})
    if revenue is not None and operating_margin is not None and cash is not None and operating_margin < 0:
        operating_loss = revenue * operating_margin / 100
        add("operating_cash_runway_years_approx", [],
            lambda: round(cash / abs(operating_loss), 1), "years",
            "totalCash / |revenue x operatingMargin%| (approximate: ignores capex, working capital and growth)",
            {"totalCash": cash, "revenue": revenue, "operatingMargin": operating_margin})
    add("cash_bn", [], lambda: _bn(cash), "USD bn", "totalCash / 1e9", {"totalCash": cash})
    add("cash_to_market_cap_pct", ["market_cap_matches_price_times_shares"],
        lambda: round(cash / market_cap * 100, 2), "%", "totalCash / marketCap x 100",
        {"totalCash": cash, "marketCap": market_cap})
    add("implied_book_equity_bn", ["market_cap_matches_price_times_shares"],
        lambda: round(market_cap / pb / 1e9, 2), "USD bn", "marketCap / priceToBook / 1e9",
        {"marketCap": market_cap, "priceToBook": pb})
    add("target_upside_pct", ["analyst_targets_ordered"],
        lambda: round((target_mean / price - 1) * 100, 2), "%", "(targetMeanPrice / price - 1) x 100",
        {"targetMeanPrice": target_mean, "price": price})
    add("float_pct", ["float_at_most_shares_outstanding"],
        lambda: round(float_shares / shares * 100, 2), "%", "floatShares / sharesOutstanding x 100",
        {"floatShares": float_shares, "sharesOutstanding": shares})
    add("non_float_shares_bn", ["float_at_most_shares_outstanding"],
        lambda: round((shares - float_shares) / 1e9, 2), "bn shares",
        "(sharesOutstanding - floatShares) / 1e9 (held by insiders and locked-up holders)",
        {"floatShares": float_shares, "sharesOutstanding": shares})
    add("enterprise_value_bn", ["market_cap_matches_price_times_shares", "enterprise_value_has_reported_debt",
                                "debt_to_equity_providers_agree"],
        lambda: round((market_cap + debt - cash) / 1e9, 2), "USD bn", "(marketCap + totalDebt - totalCash) / 1e9",
        {"marketCap": market_cap, "totalDebt": debt, "totalCash": cash})
    add("net_cash_bn", ["enterprise_value_has_reported_debt", "debt_to_equity_providers_agree"],
        lambda: round((cash - debt) / 1e9, 2), "USD bn", "(totalCash - totalDebt) / 1e9",
        {"totalCash": cash, "totalDebt": debt})
    if rec:
        total = sum(int(rec.get(k) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell"))
        if total > 0:
            buys = int(rec.get("strongBuy") or 0) + int(rec.get("buy") or 0)
            add("analyst_buy_share_pct", ["recommendation_counts_sum_to_opinions"],
                lambda: round(buys / total * 100, 1), "%", "(strongBuy + buy) / total x 100",
                {"strongBuy": rec.get("strongBuy"), "buy": rec.get("buy"), "total": total})

    metrics, withheld = {}, {}
    for name, (requires, metric) in candidates.items():
        failing = [g for g in requires if g in failed]
        if failing:
            withheld[name] = "failed check: " + "; ".join(f"{g} ({gate_detail[g]})" for g in failing)
        else:
            metrics[name] = metric

    # Metrics that need inputs this quote doesn't have, said explicitly so the analyst can list
    # them as gaps instead of estimating them.
    if "enterprise_value_bn" not in candidates and "enterprise_value_bn" not in withheld:
        withheld["enterprise_value_bn"] = "total debt not reported by any provider"
    if "net_cash_bn" not in candidates and "net_cash_bn" not in withheld:
        withheld["net_cash_bn"] = "total debt not reported by any provider"

    return {"metrics": metrics, "gates": gates, "withheld": withheld}
