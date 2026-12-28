"""Full build_desk_graph() run, end to end through finalize, with every external call
(backend HTTP + LLM) replaced by fixed fakes. Covers both the happy path (skeptic approves
first time) and the retry path (skeptic rejects once, approves on the researcher's second
attempt) — the one LangGraph mechanism not covered by test_fan_in_join_mechanism.py."""
from langchain_core.messages import AIMessage

from acutrader_agent.graph.builder import build_desk_graph
from acutrader_agent.graph.schemas import AnalystReport, DeskAnswer, Finding, Review
from acutrader_agent.llm import chat_model
from acutrader_agent.tools import backend_client

_FIXED_BARS = [
    {"date": f"2026-11-{(i % 28) + 1:02d}", "open": 100 + i, "high": 101 + i, "low": 99 + i,
     "close": 100 + i * 0.5, "volume": 1_000_000 + i * 10_000}
    for i in range(25)
]

_FIXED_ARTICLES = {
    "metadata": {"window_days": 7},
    "articles": [
        {"article_id": "a1", "title": "ANT rallies on index news", "date": "2026-12-20",
         "publisher": "Reuters", "clean_text": "ANT rallies.", "url": "https://example.com/1"},
    ],
}

_FIXED_QUOTE = {"revenue": 1_000_000_000, "netIncome": 100_000_000, "targetMeanPrice": 150.0}


class _FakeChatNoTools:
    """Every analyst's tool-calling model stops immediately with no tool calls."""
    def invoke(self, messages):
        return AIMessage(content="no tools needed")


def _patch_backend(monkeypatch):
    monkeypatch.setattr(backend_client, "get_news", lambda symbol, days: _FIXED_ARTICLES)
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: _FIXED_QUOTE)
    monkeypatch.setattr(chat_model, "with_tools", lambda tools, **kw: _FakeChatNoTools())


class _DispatchingStructuredFake:
    """with_structured_output is called by three different node types (analysts, researcher,
    skeptic) against the same real chat_model function — this fake tells them apart by the
    `schema` class passed in, so the test doesn't have to assume call order across a
    parallel superstep."""
    def __init__(self, review_sequence):
        self._review_sequence = list(review_sequence)  # one Review per skeptic call, in order

    def for_schema(self, schema):
        if schema is AnalystReport:
            return _AnalystFake()
        if schema is DeskAnswer:
            return _ResearcherFake()
        if schema is Review:
            return _SkepticFake(self._review_sequence.pop(0))
        raise AssertionError(f"unexpected schema {schema}")


class _AnalystFake:
    def invoke(self, messages):
        system_text = messages[0].content.lower()
        if "technical analyst" in system_text:
            role = "technical"
        elif "fundamental analyst" in system_text:
            role = "fundamental"
        else:
            role = "news"
        return AnalystReport(findings=[Finding(claim=f"{role} finding", evidence_ids=[])], gaps=[])


class _ResearcherFake:
    def invoke(self, messages):
        # Cites "e1" (the one article the fixed fixture produces, via rank_and_filter's
        # "e{idx+1}" short_id assignment) so verify_draft's deterministic checks pass and
        # skeptic actually calls its model instead of short-circuiting on check_errors —
        # that short-circuit path has its own dedicated unit test already.
        return DeskAnswer(
            move_summary="ANT rose on index inclusion.",
            drivers=[Finding(claim="joined an index", evidence_ids=["e1"])],
            risks=[], confidence="medium", gaps=[],
        )


class _SkepticFake:
    def __init__(self, review: Review):
        self._review = review

    def invoke(self, messages):
        return self._review


def test_desk_graph_happy_path_runs_to_finalize_without_a_retry(monkeypatch):
    _patch_backend(monkeypatch)
    dispatcher = _DispatchingStructuredFake(review_sequence=[Review(approved=True, problems=[])])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: dispatcher.for_schema(schema))

    graph = build_desk_graph()
    result = graph.invoke({"symbol": "ANT", "question": "Why did ANT move?", "days": 7, "widen_attempts": 0})

    assert set(result["reports"].keys()) == {"technical", "fundamental", "news"}
    assert result["status"] == "ok"
    assert result["low_confidence"] is False
    assert result["revisions"] == 1
    assert "ANT rose on index inclusion." in result["answer"]


def test_desk_graph_retries_once_on_rejection_then_finalizes_ok(monkeypatch):
    _patch_backend(monkeypatch)
    dispatcher = _DispatchingStructuredFake(review_sequence=[
        Review(approved=False, problems=["unsupported claim"]),
        Review(approved=True, problems=[]),
    ])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: dispatcher.for_schema(schema))

    graph = build_desk_graph()
    result = graph.invoke({"symbol": "ANT", "question": "Why did ANT move?", "days": 7, "widen_attempts": 0})

    assert result["revisions"] == 2  # researcher ran twice: initial + one retry
    assert result["status"] == "ok"


def test_desk_graph_gives_up_after_one_retry_and_reports_needs_review(monkeypatch):
    _patch_backend(monkeypatch)
    dispatcher = _DispatchingStructuredFake(review_sequence=[
        Review(approved=False, problems=["bad"]),
        Review(approved=False, problems=["still bad"]),
    ])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: dispatcher.for_schema(schema))

    graph = build_desk_graph()
    result = graph.invoke({"symbol": "ANT", "question": "Why did ANT move?", "days": 7, "widen_attempts": 0})

    assert result["revisions"] == 2  # retry budget (max_skeptic_retries=1) exhausted, no infinite loop
    assert result["status"] == "needs_review"
    assert result["low_confidence"] is True
