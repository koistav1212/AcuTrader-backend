"""Deterministic check node — no model call. Mirrors the existing verify_answer's role in
the original /ask graph (a citation check that never hard-fails to empty), extended to also
catch an invented evidence_id and a stated number the tools never actually produced.

Four checks, each appending to check_errors (never raises — a failed check routes to a
revision or to needs_review, it never crashes the graph):
 0. the researcher node itself didn't fail (its degraded placeholder draft, tagged by a
    "researcher failed: ..." gap, has no real content for the skeptic to review — without
    this check it sails through checks 1-3 with zero findings and the LLM skeptic has been
    observed to approve it anyway, since there's nothing in it to contradict)
 1. every driver/risk finding cites at least one evidence_id
 2. every cited evidence_id actually exists (in state["evidence"] or ranked_events' short_ids)
 3. every percentage/price figure written in the draft's text matches a real tool value,
    after rounding — numbers are matched loosely (0/1/2 decimal places) since the model may
    round differently than the source value; this is why point 3 is a weaker heuristic than
    1 and 2 and relies on the skeptic (an LLM) to catch what this can't. Dates and period/
    window labels ("2026-12-24", "20-day SMA", "RSI 14") are stripped first (see
    _strip_structural_numbers) — without that, this check rejected nearly every real draft,
    since ordinary technical-analysis language is full of exactly these shapes."""
import re

from acutrader_agent.graph.state import AgentState

# The model often writes a negative number with a Unicode dash/minus (en dash \u2013, minus
# sign \u2212, non-breaking hyphen \u2011 — "\u2013342.66%"), never a plain ASCII '-'. An
# ASCII-only sign class silently drops the sign and reads a negative figure as positive,
# which then can never match the (negative) real value — observed live: a correctly-cited
# "profit margin of \u2013342.66%" was flagged as fabricated for exactly this reason.
_NUMBER_PATTERN = re.compile(r"[-+\u2010-\u2015\u2212]?\$?\s?\d[\d,]*\.?\d*\s?%?")

# Hyphen-like characters an LLM commonly writes instead of ASCII '-' (non-breaking hyphen, en
# dash, etc.) — "2026\u201112\u201124" and "20\u2011day" use these, and the plain '-' pattern
# below would silently fail to match them.
_DASH = r"[-\u2010-\u2015]"

# An ISO-ish date (2026-12-24) is torn by _NUMBER_PATTERN into three fake "figures": 2026, -12,
# -24 (the dash reads as a minus sign). Observed live: every draft that states a date range
# produced several bogus "figure does not match any tool-reported value" errors.
_DATE_PATTERN = re.compile(rf"\b\d{{4}}{_DASH}\d{{1,2}}{_DASH}\d{{1,2}}\b")

# A day/week/session/month/year count ("20-day SMA", "50 day moving average") names a window
# length, not a claimed data value — it will never appear in the tool-reported numbers this
# check compares against, regardless of which number it is. Observed live: "5-day", "20-day",
# "50-day" period references were flagged as fabricated figures on every run.
_PERIOD_DURATION_PATTERN = re.compile(
    rf"\b\d+(?:\.\d+)?\s*{_DASH}?\s*(?:day|days|session|sessions|week|weeks|month|months|year|years)\b",
    re.IGNORECASE,
)

# Canonical SMA/EMA/RSI/MACD window lengths written next to the indicator's name ("RSI 14",
# "SMA-20", "20 SMA") name a period, not a reading — a genuine reading ("RSI at 70.5") uses a
# number outside this whitelist and is left untouched by this pattern.
_CANONICAL_PERIODS = ("5", "9", "10", "12", "14", "20", "21", "26", "50", "100", "200")
_PERIODS_ALT = "|".join(_CANONICAL_PERIODS)
_INDICATOR_PERIOD_PATTERN = re.compile(
    rf"\b(?:SMA|EMA|RSI|MACD)\s*{_DASH}?\s*(?:{_PERIODS_ALT})\b"
    rf"|\b(?:{_PERIODS_ALT})\s*{_DASH}?\s*(?:SMA|EMA|RSI|MACD)\b",
    re.IGNORECASE,
)


def _strip_structural_numbers(text: str) -> str:
    """Remove number-shaped substrings that are structural labels, not claimed data values,
    before the fabrication check below ever sees them. Without this, ordinary technical-
    analysis language (a date, a "20-day SMA") made nearly every real draft fail verification."""
    text = _DATE_PATTERN.sub(" ", text or "")
    text = _PERIOD_DURATION_PATTERN.sub(" ", text)
    text = _INDICATOR_PERIOD_PATTERN.sub(" ", text)
    return text


def _valid_evidence_ids(evidence: dict, ranked_events: list) -> set:
    ids = set(evidence.keys())
    ids |= {e["short_id"] for e in (ranked_events or []) if e.get("short_id")}
    return ids


def _collect_permissible_numbers(evidence: dict, price_move: dict) -> set:
    """Every numeric value any tool call or the market-move fetch actually produced, at any
    nesting depth, rounded to 0/1/2 decimals so a draft's own rounding still matches.

    Must recurse into arbitrarily nested dicts/lists, not just one level — a tool result can
    nest a value (e.g. get_data_conflicts' data_quality.fundamentalCompleteness). A shallow
    walk made that number invisible here, so a draft correctly citing it ("37.5% complete")
    was flagged as fabricated purely because of where the real value happened to live in the
    tool's response shape, not because it was actually wrong."""
    numbers = set()

    def _add(value):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            for decimals in (0, 1, 2):
                numbers.add(round(float(value), decimals))
        elif isinstance(value, dict):
            for v in value.values():
                _add(v)
        elif isinstance(value, (list, tuple)):
            for v in value:
                _add(v)

    _add(evidence)
    _add(price_move)

    return numbers


def _extract_numbers(text: str) -> list:
    out = []
    for raw in _NUMBER_PATTERN.findall(_strip_structural_numbers(text)):
        cleaned = raw.replace("$", "").replace("%", "").replace(",", "").strip()
        # Normalize any Unicode dash/minus the model used for a negative sign to ASCII '-' —
        # float() itself doesn't understand "\u2013342.66".
        for dash_char in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212":
            cleaned = cleaned.replace(dash_char, "-")
        if not cleaned or cleaned in ("-", "+", "."):
            continue
        try:
            out.append(float(cleaned))
        except ValueError:
            continue
    return out


def verify_draft(state: AgentState) -> dict:
    draft = state.get("draft") or {}
    evidence = state.get("evidence") or {}
    ranked_events = state.get("ranked_events") or []
    valid_ids = _valid_evidence_ids(evidence, ranked_events)
    permissible_numbers = _collect_permissible_numbers(evidence, state.get("price_move") or {})

    errors = []

    for gap in draft.get("gaps") or []:
        if isinstance(gap, str) and gap.startswith("researcher failed:"):
            errors.append(f"researcher produced no real draft: {gap}")

    findings = (draft.get("drivers") or []) + (draft.get("risks") or [])

    for f in findings:
        claim = f.get("claim", "")
        ids = f.get("evidence_ids") or []
        if not ids:
            errors.append(f"finding has no evidence_ids: '{claim[:80]}'")
            continue
        for eid in ids:
            if eid not in valid_ids:
                errors.append(f"finding cites unknown evidence_id '{eid}': '{claim[:80]}'")

    all_text = draft.get("move_summary", "") + " " + " ".join(f.get("claim", "") for f in findings)
    if permissible_numbers:  # only enforced when there's actually something to check against
        for n in _extract_numbers(all_text):
            rounded_variants = {round(n, d) for d in (0, 1, 2)}
            if not (rounded_variants & permissible_numbers):
                errors.append(f"figure '{n}' in draft text does not match any tool-reported value")

    return {"check_errors": errors}
