from acutrader_agent.graph.nodes.verify_draft import verify_draft


def _draft(drivers=None, risks=None, move_summary="ANT rose 12% this week."):
    return {"move_summary": move_summary, "drivers": drivers or [], "risks": risks or [],
            "confidence": "medium", "gaps": []}


def test_finding_with_no_evidence_ids_is_an_error():
    draft = _draft(drivers=[{"claim": "index inclusion drove it", "evidence_ids": []}])
    out = verify_draft({"draft": draft, "evidence": {}, "ranked_events": [], "price_move": {}})
    assert any("no evidence_ids" in e for e in out["check_errors"])


def test_unknown_evidence_id_is_an_error():
    draft = _draft(drivers=[{"claim": "index inclusion drove it", "evidence_ids": ["e99"]}])
    out = verify_draft({"draft": draft, "evidence": {}, "ranked_events": [], "price_move": {}})
    assert any("unknown evidence_id 'e99'" in e for e in out["check_errors"])


def test_known_evidence_id_from_ranked_events_passes():
    draft = _draft(drivers=[{"claim": "index inclusion drove it", "evidence_ids": ["e1"]}],
                    move_summary="ANT rose.")
    out = verify_draft({
        "draft": draft, "evidence": {}, "price_move": {},
        "ranked_events": [{"short_id": "e1", "date": "2026-12-20"}],
    })
    assert out["check_errors"] == []


def test_known_evidence_id_from_tool_evidence_passes():
    draft = _draft(drivers=[{"claim": "RSI confirmed momentum", "evidence_ids": ["T1"]}],
                    move_summary="ANT rose.")
    out = verify_draft({
        "draft": draft, "ranked_events": [], "price_move": {},
        "evidence": {"T1": {"ok": True, "rsi_14": 65.2}},
    })
    assert out["check_errors"] == []


def test_fabricated_percentage_not_backed_by_any_tool_value_is_flagged():
    draft = _draft(move_summary="ANT rose 47.3% this week.",
                    drivers=[{"claim": "rose 47.3%", "evidence_ids": ["e1"]}])
    out = verify_draft({
        "draft": draft, "ranked_events": [{"short_id": "e1", "date": "x"}],
        "price_move": {"pct_change": 5.1}, "evidence": {},
    })
    assert any("47.3" in e for e in out["check_errors"])


def test_percentage_matching_price_move_after_rounding_passes():
    draft = _draft(move_summary="ANT rose 5.1% this week.",
                    drivers=[{"claim": "rose 5.1%", "evidence_ids": ["e1"]}])
    out = verify_draft({
        "draft": draft, "ranked_events": [{"short_id": "e1", "date": "x"}],
        "price_move": {"pct_change": 5.12}, "evidence": {},
    })
    assert out["check_errors"] == []


def test_iso_date_in_draft_text_is_not_flagged_as_a_fabricated_figure():
    # Observed live: "2026-12-24" was torn by the number regex into 2026 / -12 / -24, each
    # flagged as an unmatched figure, on every single draft that stated a date.
    draft = _draft(
        move_summary="ANT rose from $126 to $157.05 between 2026-12-04 and 2026-12-24.",
        drivers=[{"claim": "Price rose from $126 to $157.05 over that period", "evidence_ids": ["e1"]}],
    )
    out = verify_draft({
        "draft": draft, "ranked_events": [{"short_id": "e1", "date": "x"}],
        "price_move": {"current_price": 157.05, "prior_price": 126}, "evidence": {},
    })
    assert out["check_errors"] == []


def test_day_count_period_label_is_not_flagged_as_a_fabricated_figure():
    # Observed live: "20-day SMA", "5-day return" etc. were flagged as unmatched figures on
    # every single draft that described a technical indicator by its usual name.
    draft = _draft(
        move_summary="The price is above its 20-day SMA, after a strong 5-day return.",
        drivers=[{"claim": "Trading above the 20-day SMA with RSI 14 near overbought", "evidence_ids": ["e1"]}],
    )
    out = verify_draft({
        "draft": draft, "ranked_events": [{"short_id": "e1", "date": "x"}],
        "price_move": {}, "evidence": {},
    })
    assert out["check_errors"] == []


def test_a_genuinely_fabricated_figure_is_still_caught_alongside_real_period_labels():
    # The structural-number stripping must not swallow a real fabrication sitting right next
    # to a date or a period label in the same sentence.
    draft = _draft(
        move_summary="On 2026-12-24 the 20-day SMA confirmed the stock rose 99.9% that day.",
        drivers=[{"claim": "Rose 99.9% on strong volume", "evidence_ids": ["e1"]}],
    )
    out = verify_draft({
        "draft": draft, "ranked_events": [{"short_id": "e1", "date": "x"}],
        "price_move": {"pct_change": 2.71}, "evidence": {},
    })
    assert any("99.9" in e for e in out["check_errors"])


def test_negative_number_written_with_unicode_en_dash_is_matched_correctly():
    # Observed live: the model wrote "\u2013342.66%" (Unicode en dash, not ASCII '-'). The old
    # sign-only-matches-ASCII pattern silently dropped the sign, read it as +342.66, and
    # flagged a real, correctly-cited negative evidence value as fabricated.
    draft = _draft(
        move_summary="Fundamentals are weak.",
        risks=[{"claim": "Profit margin of \u2013342.66% signals serious issues", "evidence_ids": ["F1"]}],
    )
    out = verify_draft({
        "draft": draft, "ranked_events": [], "price_move": {},
        "evidence": {"F1": {"ok": True, "profit_margin": -342.66}},
    })
    assert out["check_errors"] == []


def test_number_nested_inside_a_tool_evidence_dict_is_still_permissible():
    # Observed live: get_data_conflicts nests its completeness figure under
    # evidence["F2"]["data_quality"]["fundamentalCompleteness"]. A shallow (one-level) walk of
    # evidence never saw it, so a draft correctly citing "37.5% complete" was flagged as
    # fabricated purely because of the tool's response shape, not an actual inaccuracy.
    draft = _draft(
        move_summary="Data is incomplete.",
        risks=[{"claim": "The fundamental data set is only 37.5% complete", "evidence_ids": ["F2"]}],
    )
    out = verify_draft({
        "draft": draft, "ranked_events": [], "price_move": {},
        "evidence": {"F2": {"ok": True, "data_quality": {"fundamentalCompleteness": 37.5}}},
    })
    assert out["check_errors"] == []


def test_researcher_failure_placeholder_is_flagged_even_with_no_findings_to_check():
    # The degraded draft researcher() returns on an exception: empty drivers/risks (so checks
    # 1-3 have nothing to object to) but a "researcher failed: ..." gap. Without an explicit
    # check for this, the draft would pass verify_draft cleanly and reach the LLM skeptic with
    # nothing to contradict — which was observed live to approve it.
    draft = {
        "move_summary": "The researcher could not produce an answer.",
        "drivers": [], "risks": [], "confidence": "low",
        "gaps": ["researcher failed: Error code: 429 - rate_limit_exceeded"],
    }
    out = verify_draft({"draft": draft, "evidence": {}, "ranked_events": [], "price_move": {}})
    assert any("researcher produced no real draft" in e for e in out["check_errors"])
