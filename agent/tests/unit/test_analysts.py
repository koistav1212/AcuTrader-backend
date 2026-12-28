"""technical_analyst node, end to end against a fake model (chat_model.with_tools /
with_structured_output monkeypatched) and fixed ANT backend data — no network."""
from langchain_core.messages import AIMessage

from acutrader_agent.graph.nodes.analysts import technical_analyst
from acutrader_agent.graph.schemas import AnalystReport, Finding
from acutrader_agent.llm import chat_model
from acutrader_agent.tools import backend_client

_FIXED_BARS = [
    {"date": f"2026-11-{(i % 28) + 1:02d}", "open": 100 + i, "high": 101 + i, "low": 99 + i,
     "close": 100 + i * 0.5, "volume": 1_000_000 + i * 10_000}
    for i in range(25)
]


class _FakeChatStopsImmediately:
    def invoke(self, messages):
        return AIMessage(content="no tool calls needed")


def test_technical_analyst_returns_report_and_evidence(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    expected = AnalystReport(findings=[Finding(claim="steady uptrend", evidence_ids=["T1"])], gaps=[])

    monkeypatch.setattr(chat_model, "with_tools", lambda tools, **kw: _FakeChatStopsImmediately())
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(expected))

    out = technical_analyst({"symbol": "ANT", "question": "Why did ANT move?"})

    assert out["reports"]["technical"] == expected.model_dump()
    assert out["evidence"] == {}  # the fake model never called a tool this time


class _Fake:
    def __init__(self, value):
        self._value = value

    def invoke(self, messages):
        return self._value


def test_technical_analyst_degrades_to_empty_report_with_gap_on_model_failure(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)

    def _boom(tools, **kw):
        raise RuntimeError("provider unreachable")

    monkeypatch.setattr(chat_model, "with_tools", _boom)

    out = technical_analyst({"symbol": "ANT", "question": "Why did ANT move?"})

    assert out["reports"]["technical"]["findings"] == []
    assert "technical analysis failed" in out["reports"]["technical"]["gaps"][0]
    assert out["evidence"] == {}


class _FakeChatCallsAllFundamentalToolsOnce:
    """Round 1: call all three fundamental tools. Round 2: stop."""
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            return AIMessage(content="", tool_calls=[
                {"name": "get_fundamentals", "args": {}, "id": "c1"},
                {"name": "get_data_conflicts", "args": {}, "id": "c2"},
                {"name": "get_calculated_metrics", "args": {}, "id": "c3"},
            ])
        return AIMessage(content="done")


def test_fundamental_analyst_runs_tools_and_drops_findings_that_fail_the_evidence_check(monkeypatch):
    from acutrader_agent.graph.nodes.analysts import fundamental_analyst
    from tests.unit.test_fundamental_calc import ANT_QUOTE

    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: ANT_QUOTE)
    report = AnalystReport(findings=[
        Finding(claim="Cash is $131.84 billion.", evidence_ids=["F1"]),
        Finding(claim="Net margin is -342.69%.", evidence_ids=["F3"]),
        Finding(claim="Run-rate revenue is approaching $1 trillion.", evidence_ids=["F1"]),
        Finding(claim="Debt is manageable.", evidence_ids=["F7"]),
    ], gaps=[])
    monkeypatch.setattr(chat_model, "with_tools", lambda tools, **kw: _FakeChatCallsAllFundamentalToolsOnce())
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(report))

    out = fundamental_analyst({"symbol": "ANT", "question": "Is ANT overvalued?"})

    assert set(out["evidence"]) == {"F1", "F2", "F3"}
    kept = [f["claim"] for f in out["reports"]["fundamental"]["findings"]]
    assert kept == ["Cash is $131.84 billion.", "Net margin is -342.69%."]
    gaps = out["reports"]["fundamental"]["gaps"]
    assert any("approaching $1 trillion" in g for g in gaps)
    assert any("never returned: F7" in g for g in gaps)


def test_fundamental_analyst_degrades_to_empty_report_with_gap_on_model_failure(monkeypatch):
    from acutrader_agent.graph.nodes.analysts import fundamental_analyst

    def _boom(tools, **kw):
        raise RuntimeError("provider unreachable")

    monkeypatch.setattr(chat_model, "with_tools", _boom)
    out = fundamental_analyst({"symbol": "ANT", "question": "Is ANT overvalued?"})
    assert out["reports"]["fundamental"]["findings"] == []
    assert "fundamental analysis failed" in out["reports"]["fundamental"]["gaps"][0]
