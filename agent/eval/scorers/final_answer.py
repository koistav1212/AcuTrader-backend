"""Final-answer accuracy, split by question type — the numeric/entity half only. Open-ended
questions (Tier 4) need an LLM-as-judge against reference_answer, run on a DIFFERENT model from
the one being tested (same-model grading shares the bias that produced the answer) — that half
is NOT built here; dataset entries needing it are marked ready=false and this scorer raises on
them rather than silently approximating a judge score.
"""


class JudgeNotImplemented(Exception):
    pass


def _get_path(data: dict, path: str):
    """Resolve a dotted path like 'price_move.pct_change' against a nested dict."""
    node = data
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def score_numeric(response: dict, expected_numeric: dict) -> dict:
    """expected_numeric: {"<dotted.path.or.bare_key>": value, "tolerance": value}."""
    tolerance = expected_numeric.get("tolerance", 0)
    results = {}
    passed = True
    for key, expected_value in expected_numeric.items():
        if key == "tolerance":
            continue
        actual_value = _get_path(response, key)
        ok = actual_value is not None and abs(actual_value - expected_value) <= tolerance
        results[key] = {"expected": expected_value, "actual": actual_value, "within_tolerance": ok}
        passed = passed and ok
    return {"passed": passed, "fields": results}


def score_entity(response: dict, expected_entity: dict) -> dict:
    """Exact-match categorical fields, e.g. {"rsiState": "oversold"}."""
    results = {}
    passed = True
    for key, expected_value in expected_entity.items():
        actual_value = _get_path(response, key)
        ok = actual_value == expected_value
        results[key] = {"expected": expected_value, "actual": actual_value, "match": ok}
        passed = passed and ok
    return {"passed": passed, "fields": results}


def score_open_ended(*_args, **_kwargs):
    raise JudgeNotImplemented(
        "LLM-as-judge grading against reference_answer is not built. Grading an open-ended "
        "answer with the same model that produced it would just repeat its bias — this needs "
        "a second, different model as judge, which is a deliberate follow-up, not a stub."
    )
