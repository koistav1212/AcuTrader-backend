"""Deterministic check on an analyst's report before it reaches the researcher.

verify_draft checks the researcher's draft, but analyst reports went straight into the
researcher's prompt unchecked, so a figure an analyst made up could be repeated with an
evidence id attached (observed live: "run-rate revenue approaching $1T" where the evidence said
about $81B). This gate removes any finding that cites no evidence, cites an id the analyst's own
tools never returned, or states a number no tool returned, and records each removal as a gap so
the researcher sees what was dropped and why.

Number matching reuses verify_draft's extraction and permissible-number collection, plus:
- scale words: "$131.84 billion" is read as 131.84e9 and compared with raw tool amounts, so
  "$1 trillion" can't pass by matching an unrelated small number 1 elsewhere in the evidence;
- scale variants for bare numbers ("cash of 131.84" against a raw 131840000000);
- fraction-to-percent variants for values a provider stores as fractions;
- stripping of labels that aren't claimed values: evidence ids (F1), quarters (Q3), years
  (2026) and month-name dates (Dec 21).
"""
import re

from acutrader_agent.graph.nodes.verify_draft import _collect_permissible_numbers, _extract_numbers

_EVIDENCE_ID_PATTERN = re.compile(r"\b[A-Za-z]{1,2}\d+\b")
_QUARTER_PATTERN = re.compile(r"\b(?:Q[1-4]|H[12]|FY)\s*'?\d{0,4}\b", re.IGNORECASE)
_YEAR_PATTERN = re.compile(r"\b(?:19|20)\d{2}\b")
_MONTH_DATE_PATTERN = re.compile(
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2}(?:\s*(?:and|&|-|to)\s*\d{1,2})?\b",
    re.IGNORECASE,
)
_SCALES = (1e3, 1e6, 1e9, 1e12)


def _strip_labels(text: str) -> str:
    for pattern in (_EVIDENCE_ID_PATTERN, _MONTH_DATE_PATTERN, _QUARTER_PATTERN, _YEAR_PATTERN):
        text = pattern.sub(" ", text)
    return text


def _permissible_numbers(evidence: dict) -> set:
    base = _collect_permissible_numbers(evidence, {})
    out = set(base)
    for value in base:
        if abs(value) >= 1e3:
            for scale in _SCALES:
                scaled = value / scale
                if abs(scaled) >= 0.01:
                    for decimals in (0, 1, 2):
                        out.add(round(scaled, decimals))
        if 0 < abs(value) <= 1.5:  # a fraction a report may write as a percentage
            for decimals in (0, 1, 2):
                out.add(round(value * 100, decimals))
    return out


# A number with an optional scale word: "$1 trillion", "131.84bn", "$4.1B", "20 million".
_SCALED_NUMBER_PATTERN = re.compile(
    r"([-+\u2010-\u2015\u2212]?\$?\s?\d[\d,]*\.?\d*)\s*"
    r"(trillion|billion|million|thousand|tn|bn|mn|T|B|M|K)?\b",
)
_SCALE_WORDS = {
    "trillion": 1e12, "tn": 1e12, "t": 1e12,
    "billion": 1e9, "bn": 1e9, "b": 1e9,
    "million": 1e6, "mn": 1e6, "m": 1e6,
    "thousand": 1e3, "k": 1e3,
}
def _scaled_claims(text: str) -> list:
    """(as_written, value, tolerance) for each number. A number with a scale word is a full
    magnitude ("$2.1 trillion" -> 2.1e12) whose tolerance is half a unit of the last digit
    written (+-0.05e12 here), so honest rounding passes and a different figure doesn't:
    "$2 trillion" covers 1.5-2.5e12 and matches a real 2.099e12, "$1 trillion" does not.
    Bare numbers get tolerance None and are matched by rounding, as in verify_draft."""
    out = []
    for raw, word in _SCALED_NUMBER_PATTERN.findall(text):
        values = _extract_numbers(raw)
        if not values:
            continue
        as_written = f"{raw.strip()} {word}".strip()
        if word:
            scale = _SCALE_WORDS[word.lower()]
            decimals = len(raw.split(".")[1].strip()) if "." in raw else 0
            out.append((as_written, values[0] * scale, 0.5 * 10 ** -decimals * scale))
        else:
            out.append((as_written, values[0], None))
    return out


def unsupported_numbers(claim: str, permissible: set) -> list:
    """The figures in claim (as written) that no tool result supports."""
    bad = []
    big_values = [v for v in permissible if abs(v) >= 1e3]
    for as_written, value, tolerance in _scaled_claims(_strip_labels(claim)):
        if tolerance is not None:
            if not any(abs(value - e) <= tolerance for e in big_values):
                bad.append(as_written)
        elif not ({round(value, d) for d in (0, 1, 2)} & permissible):
            bad.append(as_written)
    return bad


def gate_report(role: str, report: dict, evidence: dict) -> dict:
    """Return the report with unsupported findings moved into gaps. Never adds findings."""
    permissible = _permissible_numbers(evidence)
    kept, gaps = [], list(report.get("gaps") or [])

    for finding in report.get("findings") or []:
        claim = finding.get("claim", "")
        ids = finding.get("evidence_ids") or []
        reason = None
        if not ids:
            reason = "cites no evidence"
        else:
            unknown = [i for i in ids if i not in evidence]
            if unknown:
                reason = f"cites evidence its tools never returned: {', '.join(unknown)}"
            else:
                bad = unsupported_numbers(claim, permissible)
                if bad:
                    reason = "states figures no tool returned: " + ", ".join(bad)
        if reason:
            gaps.append(f"{role} finding removed by check ({reason}): '{claim[:120]}'")
        else:
            kept.append(finding)

    return {**report, "findings": kept, "gaps": gaps}
