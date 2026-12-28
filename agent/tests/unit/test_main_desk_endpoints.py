"""Wires /ask/desk and /ask/desk/stream through FastAPI's real TestClient — no network, no
real LLM. Confirms the routes exist, call the desk graph (not the original graph), and
shape their response/stream correctly."""
import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from acutrader_agent import main
from acutrader_agent.graph.schemas import AnalystReport, DeskAnswer, Finding, Review
from acutrader_agent.llm import chat_model, provider
from acutrader_agent.tools import backend_client

_FIXED_BARS = [
    {"date": f"2026-11-{(i % 28) + 1:02d}", "open": 100 + i, "high": 101 + i, "low": 99 + i,
     "close": 100 + i * 0.5, "volume": 1_000_000 + i * 10_000}
    for i in range(25)
]
_FIXED_ARTICLES = {
    "metadata": {"window_days": 7},
    "articles": [{"article_id": "a1", "title": "ANT rallies", "date": "2026-12-20",
                  "publisher": "Reuters", "clean_text": "ANT rallies.", "url": "https://example.com/1"}],
}
_FIXED_QUOTE = {"revenue": 1_000_000_000, "netIncome": 100_000_000, "targetMeanPrice": 150.0}


class _FakeChatNoTools:
    def invoke(self, messages):
        return AIMessage(content="no tools needed")


class _StructuredFake:
    def invoke(self, messages):
        return self._value


def _dispatch(schema, **kw):
    fake = _StructuredFake()
    if schema is AnalystReport:
        fake._value = AnalystReport(findings=[Finding(claim="x", evidence_ids=[])], gaps=[])
    elif schema is DeskAnswer:
        fake._value = DeskAnswer(
            move_summary="ANT rose.", drivers=[Finding(claim="joined an index", evidence_ids=["e1"])],
            risks=[], confidence="medium", gaps=[],
        )
    elif schema is Review:
        fake._value = Review(approved=True, problems=[])
    return fake


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(backend_client, "get_news", lambda symbol, days: _FIXED_ARTICLES)
    monkeypatch.setattr(backend_client, "get_history", lambda *a, **k: _FIXED_BARS)
    monkeypatch.setattr(backend_client, "get_quote", lambda symbol: _FIXED_QUOTE)
    monkeypatch.setattr(chat_model, "with_tools", lambda tools, **kw: _FakeChatNoTools())
    monkeypatch.setattr(chat_model, "with_structured_output", _dispatch)
    monkeypatch.setattr(provider, "generate", lambda system, user: ("ANT rose (evidence e1).", "GROQ"))
    return TestClient(main.app)


def test_ask_desk_returns_shaped_result(client):
    resp = client.post("/ask/desk", json={"symbol": "ANT", "question": "Why did it move?"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["reports"].keys()) == {"technical", "fundamental", "news"}
    assert "evidence" in body and "draft" in body and "revisions" in body


def test_ask_desk_stream_emits_node_events_then_done(client):
    resp = client.post("/ask/desk/stream", json={"symbol": "ANT", "question": "Why did it move?"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")

    events = []
    for line in resp.text.strip().split("\n\n"):
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: "):]))

    node_events = [e for e in events if e["type"] == "node"]
    done_events = [e for e in events if e["type"] == "done"]
    assert len(done_events) == 1
    assert {e["node"] for e in node_events} >= {"fetch_news", "fetch_market", "rank_and_filter", "finalize"}
    assert done_events[0]["result"]["status"] == "ok"


def test_ask_still_uses_the_original_graph_not_the_desk_graph(client):
    """Regression guard: /ask must never start returning desk-shaped fields."""
    resp = client.post("/ask", json={"symbol": "ANT", "question": "Why did it move?"})
    assert resp.status_code == 200
    assert "reports" not in resp.json()
