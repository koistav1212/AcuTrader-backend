"""CLI runner for the 20-question eval set. Hits live services for each `ready` question,
scores the response with the no-LLM scorers, and prints a pass/fail report.

    RUN_GOLDEN_TESTS=1 python3 eval/run_eval.py

Not-ready questions are listed with their reason, not silently skipped.
"""
import json
import os
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from scorers.claim_precision import score_claim_precision, score_must_not_contain, score_theme_recall
from scorers.final_answer import score_entity, score_numeric

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:4000")
DATASET_PATH = Path(__file__).parent / "dataset.json"


def _fetch(entry: dict) -> dict:
    qid = entry["id"]
    if qid == "q01":
        r = httpx.get(f"{BACKEND_URL}/api/insights/price-lookup/NVDA", params={"date": "2026-12-11"}, timeout=30)
        return r.json()["data"]
    if qid == "q02":
        r = httpx.get(f"{BACKEND_URL}/api/insights/technical-setup/NVDA", timeout=30)
        return r.json()["data"]
    if qid == "q05":
        r = httpx.post(f"{BACKEND_URL}/api/ask", json={
            "symbol": "NVDA", "question": "why did Nvidia stocks fall in the past week", "days": 7,
        }, timeout=180)
        return r.json()
    if qid == "q06":
        r = httpx.get(f"{BACKEND_URL}/api/insights/top-events/NVDA", params={"days": 30, "topK": 3}, timeout=60)
        return r.json()["data"]
    if qid == "q07":
        r = httpx.get(f"{BACKEND_URL}/api/insights/sentiment-trend/NVDA", params={"days": 14}, timeout=90)
        return r.json()["data"]
    if qid == "q13":
        r = httpx.get(f"{BACKEND_URL}/api/insights/volatility-percentile/NVDA", timeout=30)
        return r.json()["data"]
    raise ValueError(f"no fetcher wired for {qid} — update run_eval.py if you add a new ready question")


def _evidence_list(response: dict) -> list:
    return response.get("ranked_events") or response.get("events") or []


def run() -> int:
    dataset = json.loads(DATASET_PATH.read_text())
    failures = 0

    for entry in dataset["questions"]:
        qid, question = entry["id"], entry["question"]
        if not entry["ready"]:
            print(f"[SKIP ] {qid}: {question}\n        not ready — {entry['reason']}")
            continue

        try:
            response = _fetch(entry)
        except Exception as e:
            print(f"[ERROR] {qid}: {question}\n        fetch failed — {e}")
            failures += 1
            continue

        checks = []

        if "expected_numeric" in entry:
            result = score_numeric(response, entry["expected_numeric"])
            checks.append(("numeric", result["passed"], result["fields"]))

        if "expected_entity" in entry:
            result = score_entity(response, entry["expected_entity"])
            checks.append(("entity", result["passed"], result["fields"]))

        answer = response.get("answer") or response.get("summary")
        if answer and ("expected_themes" in entry or entry.get("min_claim_precision") is not None):
            cp = score_claim_precision(answer, _evidence_list(response), entry["as_of"])
            min_cp = entry.get("min_claim_precision", 0)
            cp_passed = cp["claim_precision"] is None or cp["claim_precision"] >= min_cp
            checks.append(("claim_precision", cp_passed, cp))

        if answer and "expected_themes" in entry:
            tr = score_theme_recall(answer, entry["expected_themes"])
            checks.append(("theme_recall", True, tr))  # informational, doesn't fail the run on its own

        if answer and "must_not_contain" in entry:
            mnc = score_must_not_contain(answer, entry["must_not_contain"])
            checks.append(("must_not_contain", mnc["passed"], mnc))

        passed = all(c[1] for c in checks)
        failures += 0 if passed else 1
        status = "PASS " if passed else "FAIL "
        print(f"[{status}] {qid}: {question}")
        for name, ok, detail in checks:
            print(f"        {name}: {'ok' if ok else 'FAILED'} — {detail}")

    print(f"\n{failures} failure(s) across ready questions.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run())
