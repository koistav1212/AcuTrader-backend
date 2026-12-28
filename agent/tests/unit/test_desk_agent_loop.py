"""Tests the generic tool loop against a fake model — no network, no real LLM. Uses the
real desk_tools (with backend_client monkeypatched to fixed ANT data) so the evidence
capture is exercised against a real tool_fn.invoke(), not a mock."""
from langchain_core.messages import AIMessage

from acutrader_agent.graph.schemas import AnalystReport, Finding
from acutrader_agent.llm import desk_agent
from acutrader_agent.tools import backend_client, desk_tools

SYMBOL = "ANT"
_FIXED_BARS = [
    {"date": f"2026-11-{(i % 28) + 1:02d}", "open": 100 + i, "high": 101 + i, "low": 99 + i,
     "close": 100 + i * 0.5, "volume": 1_000_000 + i * 10_000}
    for i in range(25)
]


class _FakeChatOneToolCallThenStop:
    """Round 1: calls get_price_indicators. Round 2: no tool calls -> loop stops."""
    def __init__(self):
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        if self.calls == 1:
            return AIMessage(content="", tool_calls=[
                {"name": "get_price_indicators", "args": {}, "id": "call_1", "type": "tool_call"}
            ])
        return AIMessage(content="done")


class _FakeChatAlwaysCallsTool:
    """Never stops on its own — used to prove max_rounds actually bounds the loop."""
    def invoke(self, messages):
        return AIMessage(content="", tool_calls=[
            {"name": "get_price_indicators", "args": {}, "id": f"call_{len(messages)}", "type": "tool_call"}
        ])


class _FakeChatUnknownTool:
    def invoke(self, messages):
        return AIMessage(content="", tool_calls=[
            {"name": "not_a_real_tool", "args": {}, "id": "call_x", "type": "tool_call"}
        ])


def _fake_structured(report: AnalystReport):
    class _Fake:
        def invoke(self, messages):
            return report
    return _Fake()


def test_loop_calls_tool_captures_evidence_then_stops(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    tools = desk_tools.make_technical_tools(SYMBOL)
    expected_report = AnalystReport(findings=[Finding(claim="rose steadily", evidence_ids=["T1"])], gaps=[])

    report, evidence = desk_agent.run_tool_loop(
        system_prompt="sys", user_prompt="user", tools=tools,
        chat_runnable=_FakeChatOneToolCallThenStop(),
        structured_runnable=_fake_structured(expected_report),
    )

    assert report == expected_report
    assert set(evidence.keys()) == {"T1"}
    assert evidence["T1"]["ok"] is True


def test_loop_respects_max_rounds_and_still_returns_a_report(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    tools = desk_tools.make_technical_tools(SYMBOL)
    expected_report = AnalystReport(findings=[], gaps=["ran out of tool rounds"])

    report, evidence = desk_agent.run_tool_loop(
        system_prompt="sys", user_prompt="user", tools=tools,
        chat_runnable=_FakeChatAlwaysCallsTool(),
        structured_runnable=_fake_structured(expected_report),
        max_rounds=3,
    )

    assert report == expected_report
    assert len(evidence) == 3  # exactly max_rounds tool calls captured, loop didn't run forever


def test_loop_handles_unknown_tool_name_without_crashing(monkeypatch):
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    tools = desk_tools.make_technical_tools(SYMBOL)
    expected_report = AnalystReport(findings=[], gaps=["tool unavailable"])

    report, evidence = desk_agent.run_tool_loop(
        system_prompt="sys", user_prompt="user", tools=tools,
        chat_runnable=_FakeChatUnknownTool(),
        structured_runnable=_fake_structured(expected_report),
        max_rounds=1,
    )

    assert report == expected_report
    assert evidence == {}  # an unknown-tool error result is never recorded as evidence
