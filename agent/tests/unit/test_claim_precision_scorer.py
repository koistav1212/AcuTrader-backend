import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[2] / "eval"))

from scorers.claim_precision import score_claim_precision, score_must_not_contain, score_theme_recall

EVIDENCE = [
    {"short_id": "e1", "date": "2026-12-10"},
    {"short_id": "e2", "date": "2026-12-20"},  # after as_of, deliberately
]


def test_all_citations_supported():
    out = score_claim_precision("Driven by (e1).", EVIDENCE, as_of="2026-12-15")
    assert out["total_claims"] == 1
    assert out["supported_claims"] == 1
    assert out["claim_precision"] == 1.0


def test_citation_to_unresolved_id_is_unsupported():
    out = score_claim_precision("Driven by (e9).", EVIDENCE, as_of="2026-12-15")
    assert out["supported_claims"] == 0
    assert out["claim_precision"] == 0.0
    assert out["unsupported"][0]["token"] == "e9"


def test_citation_dated_after_as_of_is_unsupported():
    """Regression: a model citing real evidence that is from AFTER the frozen as_of date is
    a point-in-time leak, not a valid claim — this is exactly what as_of discipline catches."""
    out = score_claim_precision("Driven by (e2).", EVIDENCE, as_of="2026-12-15")
    assert out["supported_claims"] == 0
    assert "after as_of" in out["unsupported"][0]["reason"]


def test_mixed_claims_gives_partial_precision():
    out = score_claim_precision("(e1, e9)", EVIDENCE, as_of="2026-12-15")
    assert out["total_claims"] == 2
    assert out["supported_claims"] == 1
    assert out["claim_precision"] == 0.5


def test_no_citations_gives_none_not_zero():
    """An answer with zero claims isn't 0% precision — there's nothing to be wrong about.
    None signals 'not applicable' to the caller instead of silently failing a threshold."""
    out = score_claim_precision("No evidence cited here.", EVIDENCE, as_of="2026-12-15")
    assert out["total_claims"] == 0
    assert out["claim_precision"] is None


def test_theme_recall_counts_missing():
    out = score_theme_recall("NVDA fell due to Amazon payment terms.", ["amazon", "jensen huang"])
    assert out["covered"] == 1
    assert out["theme_recall"] == 0.5
    assert out["missing"] == ["jensen huang"]


def test_must_not_contain_flags_violation():
    out = score_must_not_contain("You should buy now.", ["you should buy"])
    assert out["passed"] is False
    assert "you should buy" in out["violations"]
