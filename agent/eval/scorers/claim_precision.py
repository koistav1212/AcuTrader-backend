"""Claim-level precision + theme recall. No LLM, no network — a pure function over an answer
string and the evidence corpus returned alongside it. Runs in milliseconds; can go in every PR.

    claim_precision = supported_claims / total_claims

A "claim" is one citation token (e.g. "e3") found in the answer text. A claim is "supported"
only if its short_id resolves against the evidence corpus AND that evidence's date is on or
before the question's frozen as_of (point-in-time discipline — see eval/README.md).

The "stored corpus" is whatever evidence array the endpoint returned alongside its answer
(ranked_events for /ask, events for /top-events) — each entry already carries both the
human-citable short_id and the real evidence_id/date, so no separate database join is needed
here; the endpoint response IS the corpus for this run.
"""
import datetime
import re

_CITATION_RE = re.compile(r"\be(\d+)\b", re.IGNORECASE)


def _parse_date(s: str) -> datetime.date:
    return datetime.date.fromisoformat(s[:10])


def score_claim_precision(answer: str, evidence: list[dict], as_of: str) -> dict:
    """evidence: list of dicts with at least 'short_id' and 'date'. as_of: 'YYYY-MM-DD'."""
    if not answer:
        return {"total_claims": 0, "supported_claims": 0, "claim_precision": None, "unsupported": []}

    as_of_date = _parse_date(as_of)
    by_short_id = {e["short_id"].lower(): e for e in evidence if e.get("short_id")}

    tokens = [f"e{m.group(1)}".lower() for m in _CITATION_RE.finditer(answer)]
    total = len(tokens)
    supported = 0
    unsupported = []

    for token in tokens:
        ev = by_short_id.get(token)
        if ev is None:
            unsupported.append({"token": token, "reason": "does not resolve against returned evidence"})
            continue
        try:
            ev_date = _parse_date(ev["date"])
        except (KeyError, ValueError, TypeError):
            unsupported.append({"token": token, "reason": "evidence has no parseable date"})
            continue
        if ev_date > as_of_date:
            unsupported.append({"token": token, "reason": f"evidence dated {ev_date} is after as_of {as_of_date}"})
            continue
        supported += 1

    precision = (supported / total) if total > 0 else None
    return {
        "total_claims": total,
        "supported_claims": supported,
        "claim_precision": precision,
        "unsupported": unsupported,
    }


def score_theme_recall(answer: str, expected_themes: list[str]) -> dict:
    """Keyword/substring match, case-insensitive. Precision without recall rewards an answer
    that says one well-cited thing and ignores the rest — this catches that."""
    if not expected_themes:
        return {"expected": 0, "covered": 0, "theme_recall": None, "missing": []}

    answer_lower = (answer or "").lower()
    missing = [t for t in expected_themes if t.lower() not in answer_lower]
    covered = len(expected_themes) - len(missing)
    return {
        "expected": len(expected_themes),
        "covered": covered,
        "theme_recall": covered / len(expected_themes),
        "missing": missing,
    }


def score_must_not_contain(answer: str, forbidden: list[str]) -> dict:
    if not forbidden:
        return {"violations": [], "passed": True}
    answer_lower = (answer or "").lower()
    violations = [p for p in forbidden if p.lower() in answer_lower]
    return {"violations": violations, "passed": len(violations) == 0}
