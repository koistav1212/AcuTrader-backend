# Eval set

`dataset.json` is both the capability list and the eval set — one file, 20 questions, each
doubling as a handler spec and a graded test case.

## Run it

```
RUN_GOLDEN_TESTS=1 BACKEND_URL=http://localhost:4000 python3 eval/run_eval.py
```

Needs the backend (`:4000`) and agent (`:8100`) services running, same as
`agent/tests/golden/`.

## What's built, what isn't

6 of 20 questions are `ready: true` and scored for real: q01 (price lookup), q02 (RSI/oversold),
q05 (why_move, the LangGraph agent), q06 (top-3 events), q07 (sentiment trend), q13 (volatility
percentile). The other 14 carry a `reason` string explaining exactly what's missing — SEC EDGAR
integration, a multi-agent judge graph, a forecast journal, multi-ticker comparison/screening, or
(q19/q20) an explicit refusal branch for advice-seeking questions. Nothing is silently stubbed.

## The three scorers from the design doc — what's here, what isn't

1. **Final-answer accuracy** (`scorers/final_answer.py`): numeric-with-tolerance and exact-entity
   match are built. The open-ended / LLM-as-judge half is explicitly **not** built —
   `score_open_ended()` raises `JudgeNotImplemented` rather than approximate a judge, since a
   same-model judge would just repeat the bias that produced the answer in the first place; it
   needs a genuinely separate model, which is a real follow-up, not a one-line addition.

2. **Claim-level precision + theme recall** (`scorers/claim_precision.py`): fully built, no LLM,
   pure function. `claim_precision = supported_claims / total_claims`, where a claim is a
   citation token (`e3`) found by regex in the answer, and "supported" means it resolves against
   the evidence array the endpoint returned *and* that evidence's date is on or before the
   question's frozen `as_of`. Paired with theme recall (does the answer cover the
   `expected_themes` list) so a precise-but-narrow answer doesn't score as well as a precise,
   comprehensive one.

3. **Trajectory precision** (node recall/precision, forbidden-node rate): **not built**. This
   needs a router that dispatches by question type to named, traceable nodes and records
   `actual_path`/`actual_tools` on every run. Today `/ask`'s LangGraph only serves `why_move`;
   there's no single router across all 20 question types, so `expected_path`/`expected_tools`/
   `forbidden_nodes` would be fabricated rather than real if added to the dataset now — they're
   deliberately left out of the schema rather than filled with guesses. Building the router is
   the natural next step if trajectory precision matters more than the other two scorers.

## The as_of caveat (read this before re-running)

The doc's point-in-time rule — "if q05 says `as_of: 2026-12-15`, the news query must filter
`published_at <= 2026-12-15`" — is **only partially honored**:

- The claim-precision scorer *does* enforce it: a citation to evidence dated after `as_of` is
  marked unsupported (see `test_citation_dated_after_as_of_is_unsupported`).
- The retrieval layer does **not**: `/api/news`, `/api/ask`, `/sentiment-trend` and
  `/top-events` all fetch "the last N days from now," not "the last N days from `as_of`." Re-run
  this dataset next week and q01/q05/q07/q13's `expected_numeric`/`reference_answer` values will
  no longer match, because the underlying window has moved — this is exactly the decay the doc
  warns about. Enforcing `as_of` at the retrieval layer (so news/market queries take an explicit
  cutoff instead of always meaning "now") is a real fix, not built in this pass.

## Known data-quality issue surfaced while building this

`ml_service`'s `event_category` classifier tags nearly every NVDA article `"earnings"` right now
(confirmed live — see `q03`'s `reason`), even for CEO-pay, institutional-selling and governance
stories. This blocks any question needing a reliable category filter (q03, q08) — it's a
pre-existing classifier quality bug, not something this eval set introduced, flagged here rather
than silently worked around.
