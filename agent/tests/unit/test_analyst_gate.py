"""analyst_gate: findings must trace to the analyst's own tool results — no network."""
from acutrader_agent.graph.nodes.analyst_gate import gate_report, unsupported_numbers, _permissible_numbers

EVIDENCE = {
    "F1": {"ok": True, "evidence_id": "F1", "total_cash": 131_840_000_000, "price": 157.05,
           "analyst_target_mean": 149.08, "profit_margin": 0.15},
    "F3": {"ok": True, "evidence_id": "F3", "metrics": {
        "net_margin_pct": {"value": -342.69, "unit": "%"},
        "float_pct": {"value": 45.29, "unit": "%"}}},
}


def _report(*claims):
    return {"findings": [{"claim": c, "evidence_ids": ids} for c, ids in claims], "gaps": []}


def test_keeps_findings_whose_figures_come_from_tools():
    report = _report(
        ("Cash stands at $131.84 billion.", ["F1"]),                  # raw amount, scaled
        ("Net margin is -342.69% of revenue.", ["F3"]),               # computed metric
        ("Price $157.05 is above the $149.08 mean target.", ["F1"]),
        ("Profit margin is 15%.", ["F1"]),                            # fraction written as percent
        ("About 45.3% of shares float.", ["F3"]),                     # rounded
    )
    out = gate_report("fundamental", report, EVIDENCE)
    assert len(out["findings"]) == 5
    assert out["gaps"] == []


def test_removes_a_made_up_figure_and_says_why():
    report = _report(("Run-rate revenue is approaching $1 trillion.", ["F1"]))
    out = gate_report("fundamental", report, EVIDENCE)
    assert out["findings"] == []
    assert "states figures no tool returned: $1 trillion" in out["gaps"][0]
    assert "approaching $1 trillion" in out["gaps"][0]


def test_removes_findings_without_evidence_or_with_unknown_ids():
    report = _report(("Cash is strong.", []), ("Cash is $131.84 billion.", ["F9"]))
    out = gate_report("fundamental", report, EVIDENCE)
    assert out["findings"] == []
    assert "cites no evidence" in out["gaps"][0]
    assert "never returned: F9" in out["gaps"][1]


def test_labels_are_not_treated_as_claimed_figures():
    permissible = _permissible_numbers(EVIDENCE)
    claim = "In Q3 2026, as of Dec 21 and 23, cash was $131.84 billion (F1)."
    assert unsupported_numbers(claim, permissible) == []


def test_existing_gaps_are_kept_and_nothing_is_added_to_findings():
    report = {"findings": [{"claim": "Cash is $131.84 billion.", "evidence_ids": ["F1"]}],
              "gaps": ["Total debt is not reported."]}
    out = gate_report("fundamental", report, EVIDENCE)
    assert out["gaps"] == ["Total debt is not reported."]
    assert out["findings"] == report["findings"]


def test_rounding_matches_the_precision_written():
    permissible = _permissible_numbers({"F1": {"market_cap": 2_099_000_000_000}})
    assert unsupported_numbers("Market cap is about $2 trillion.", permissible) == []
    assert unsupported_numbers("Market cap is $2.1 trillion.", permissible) == []
    assert unsupported_numbers("Market cap is $2.10 trillion.", permissible) == []
    assert unsupported_numbers("Market cap is $1 trillion.", permissible) == ["$1 trillion"]
    assert unsupported_numbers("Market cap is $2.3 trillion.", permissible) == ["$2.3 trillion"]
