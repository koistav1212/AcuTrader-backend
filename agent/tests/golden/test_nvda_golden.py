"""Live, network-hitting golden test. Requires:
- backend running at BACKEND_URL (default http://localhost:4000) with Mongo connected
- LLM keys (OPENROUTER_API_KEY/GROQ_API_KEY) set

Skips (does not fail) if the backend is unreachable, so this never breaks a plain `pytest` run
in an environment without the full stack up. Run explicitly: `pytest -m golden -s`.
"""
import json
import os
from pathlib import Path

import httpx
import pytest

from acutrader_agent.config import settings
from acutrader_agent.graph.builder import build_graph

FIXTURE = json.loads((Path(__file__).parent.parent.parent / "fixtures" / "nvda_why_fall.json").read_text())

pytestmark = pytest.mark.golden


def _backend_reachable():
    try:
        httpx.get(f"{settings.backend_url}/api/news/NVDA", params={"days": 1}, timeout=5)
        return True
    except httpx.HTTPError:
        return False


@pytest.mark.skipif(not os.getenv("RUN_GOLDEN_TESTS"), reason="set RUN_GOLDEN_TESTS=1 to hit live services")
def test_nvda_why_did_it_fall():
    if not _backend_reachable():
        pytest.skip(f"backend not reachable at {settings.backend_url}")

    graph = build_graph()
    result = graph.invoke({
        "symbol": FIXTURE["symbol"],
        "question": FIXTURE["question"],
        "days": FIXTURE["days"],
        "widen_attempts": 0,
        "synth_attempts": 0,
    })

    assert result["status"] in ("ok", "low_confidence")
    assert result.get("answer")
    assert isinstance(result.get("ranked_events"), list)
    print("\n--- NVDA golden test answer ---\n", result["answer"])
