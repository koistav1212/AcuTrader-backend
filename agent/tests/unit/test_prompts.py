from acutrader_agent.llm.prompts import build_user_prompt


def test_missing_price_data_does_not_interpolate_none():
    prompt = build_user_prompt("NVDA", "why did it fall", {}, [])
    assert "None" not in prompt
    assert "UNAVAILABLE" in prompt


def test_complete_price_data_renders_normally():
    price_move = {"pct_change": -12.15, "window_days": 7, "start_price": 138.81,
                  "start_date": "2026-12-04", "end_price": 121.95, "end_date": "2026-12-15"}
    prompt = build_user_prompt("NVDA", "why did it fall", price_move, [])
    assert "-12.15%" in prompt
    assert "None" not in prompt


def test_low_confidence_adds_caveat_instruction():
    prompt = build_user_prompt("NVDA", "q", {}, [], low_confidence=True)
    assert "caveat" in prompt.lower()
