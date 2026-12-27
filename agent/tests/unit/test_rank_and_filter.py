from acutrader_agent.graph.nodes.rank_and_filter import rank_and_filter


def _article(impact, article_id, title="t"):
    return {"article_id": article_id, "impact_score": impact, "title": title, "date": "2026-12-15",
            "publisher": "p", "finbert_sentiment_score": 0.1, "event_category": "earnings"}


def test_keeps_only_above_threshold_up_to_top_k():
    events = [_article(0.9, "a"), _article(0.8, "b"), _article(0.1, "c")]
    out = rank_and_filter({"scored_events": events})
    ids = [e["evidence_id"] for e in out["ranked_events"]]
    assert ids == ["a", "b"]
    assert out["thresholds_applied"]["fallback_used"] is False
    assert out["low_confidence"] is False


def test_falls_back_to_top_n_when_nothing_clears_threshold():
    events = [_article(0.05, "a"), _article(0.02, "b"), _article(0.01, "c"), _article(0.0, "d")]
    out = rank_and_filter({"scored_events": events})
    assert len(out["ranked_events"]) > 0
    assert out["thresholds_applied"]["fallback_used"] is True
    assert out["low_confidence"] is True, "a silent fallback must not read as a confident answer"


def test_empty_input_returns_empty_without_error():
    out = rank_and_filter({"scored_events": []})
    assert out["ranked_events"] == []
    assert out["low_confidence"] is True


def test_thresholds_applied_shape_identical_on_every_branch():
    expected_keys = {"min_impact_score", "top_k_events", "fallback_used",
                      "candidates_above_threshold", "total_candidates"}
    empty = rank_and_filter({"scored_events": []})
    fallback = rank_and_filter({"scored_events": [_article(0.01, "a")]})
    clean = rank_and_filter({"scored_events": [_article(0.9, "a")]})
    for out in (empty, fallback, clean):
        assert set(out["thresholds_applied"].keys()) == expected_keys
