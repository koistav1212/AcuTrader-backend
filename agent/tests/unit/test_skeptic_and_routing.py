from acutrader_agent.graph.edges import route_after_skeptic
from acutrader_agent.graph.nodes.skeptic import skeptic
from acutrader_agent.graph.schemas import Review
from acutrader_agent.llm import chat_model


class _Fake:
    def __init__(self, value):
        self._value = value

    def invoke(self, messages):
        return self._value


def test_skeptic_short_circuits_on_deterministic_check_errors_without_calling_model(monkeypatch):
    def _should_not_be_called(schema, **kw):
        raise AssertionError("skeptic must not call the model when check_errors is non-empty")

    monkeypatch.setattr(chat_model, "with_structured_output", _should_not_be_called)

    out = skeptic({"draft": {}, "check_errors": ["finding has no evidence_ids: 'x'"], "evidence": {}})
    assert out["review"]["approved"] is False
    assert out["review"]["problems"] == ["finding has no evidence_ids: 'x'"]


def test_skeptic_approves_a_clean_draft(monkeypatch):
    fake_review = Review(approved=True, problems=[])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(fake_review))

    out = skeptic({"draft": {"move_summary": "ok"}, "check_errors": [], "evidence": {}})
    assert out["review"] == {"approved": True, "problems": []}


def test_skeptic_rejects_when_model_finds_problems(monkeypatch):
    fake_review = Review(approved=False, problems=["cause predates the move by 3 weeks"])
    monkeypatch.setattr(chat_model, "with_structured_output", lambda schema, **kw: _Fake(fake_review))

    out = skeptic({"draft": {"move_summary": "ok"}, "check_errors": [], "evidence": {}})
    assert out["review"]["approved"] is False


def test_skeptic_model_failure_does_not_silently_approve(monkeypatch):
    def _boom(schema, **kw):
        raise RuntimeError("down")

    monkeypatch.setattr(chat_model, "with_structured_output", _boom)

    out = skeptic({"draft": {}, "check_errors": [], "evidence": {}})
    assert out["review"]["approved"] is False
    assert "skeptic failed" in out["review"]["problems"][0]


def test_route_after_skeptic_retries_once_then_finalizes():
    # revision 1 so far, rejected -> allowed one retry (max_skeptic_retries defaults to 1)
    assert route_after_skeptic({"review": {"approved": False}, "revisions": 1}) == "retry"
    # revisions already used up the retry budget -> stop even though still rejected
    assert route_after_skeptic({"review": {"approved": False}, "revisions": 2}) == "finalize"
    # approved -> always finalize regardless of revisions
    assert route_after_skeptic({"review": {"approved": True}, "revisions": 1}) == "finalize"
