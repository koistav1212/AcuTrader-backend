from acutrader_agent.graph.nodes.researcher import researcher
from acutrader_agent.graph.schemas import DeskAnswer, Finding
from acutrader_agent.llm import chat_model


class _Fake:
    def __init__(self, value):
        self._value = value

    def invoke(self, messages):
        return self._value


def test_researcher_returns_draft_and_increments_revisions(monkeypatch):
    expected = DeskAnswer(
        move_summary="ANT rose on index inclusion.",
        drivers=[Finding(claim="joined Nasdaq-100", evidence_ids=["e1"])],
        risks=[], confidence="medium", gaps=[],
    )
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(expected))

    out = researcher({"symbol": "ANT", "question": "Why did it rise?", "reports": {}, "revisions": 0})

    assert out["draft"] == expected.model_dump()
    assert out["revisions"] == 1


def test_researcher_second_call_increments_again(monkeypatch):
    fake = DeskAnswer(move_summary="x", drivers=[], risks=[], confidence="low", gaps=[])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(fake))

    out = researcher({"symbol": "ANT", "question": "q", "reports": {}, "revisions": 1})
    assert out["revisions"] == 2


def test_researcher_degrades_to_low_confidence_draft_on_model_failure(monkeypatch):
    def _boom(schema, **kw):
        raise RuntimeError("provider down")

    monkeypatch.setattr(chat_model, "with_structured_output", _boom)

    out = researcher({"symbol": "ANT", "question": "q", "reports": {}, "revisions": 0})

    assert out["draft"]["confidence"] == "low"
    assert "researcher failed" in out["draft"]["gaps"][0]
    assert out["revisions"] == 1
