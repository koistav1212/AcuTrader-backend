from acutrader_agent.graph.edges import route_after_verify
from acutrader_agent.graph.nodes.verify_answer import verify_answer


def test_citation_failure_sets_low_confidence_and_citation_ok_false():
    out = verify_answer({"answer": "no citations here", "ranked_events": [{"short_id": "e1"}]})
    assert out["citation_ok"] is False
    assert out["low_confidence"] is True


def test_citation_with_full_evidence_id_hash_is_not_mistaken_for_a_match():
    """Regression: models truncate long hex evidence_ids when writing prose (e.g. "0c3b8cbd...").
    Citation must be checked against the short label, not the full hash, or a good answer
    reads as a failed one."""
    out = verify_answer({"answer": "driven by (evidence e1)", "ranked_events": [
        {"short_id": "e1", "evidence_id": "0c3b8cbd0e1c850e94551a4969868e23a945beb5be2e24081655a26dca65dbf3"}
    ]})
    assert out["citation_ok"] is True


def test_citation_success_is_not_low_confidence_by_itself():
    out = verify_answer({"answer": "driven by (evidence e1)", "ranked_events": [{"short_id": "e1"}]})
    assert out["citation_ok"] is True
    assert out["low_confidence"] is False


def test_preexisting_fallback_low_confidence_survives_a_passing_citation_check():
    out = verify_answer({
        "answer": "driven by (evidence e1)",
        "ranked_events": [{"short_id": "e1"}],
        "low_confidence": True,  # set upstream by rank_and_filter's fallback path
    })
    assert out["citation_ok"] is True
    assert out["low_confidence"] is True, "fallback-caused low_confidence must not be cleared by a passing citation check"
    assert out["status"] == "low_confidence"


def test_route_after_verify_retries_only_on_citation_failure_not_on_fallback_low_confidence():
    # citation failed -> retry
    assert route_after_verify({"citation_ok": False, "synth_attempts": 1}) == "retry"
    # citation passed, but upstream fallback set low_confidence -> must NOT retry (retrying can't fix evidence quality)
    assert route_after_verify({"citation_ok": True, "low_confidence": True, "synth_attempts": 1}) == "done"
    # retries exhausted -> stop even if citation failed
    assert route_after_verify({"citation_ok": False, "synth_attempts": 5}) == "done"
