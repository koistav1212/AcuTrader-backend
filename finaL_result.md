Everything below is a hypothetical target, not a result. The ranges are realistic for a 25-stock, 30-day project, so use them to know what you're aiming for, then replace each bracket with what you measure.

## Hypothetical final outputs

| Metric | Baseline | Final system | Change |
|---|---|---|---|
| Recall@5 (news retrieval) | 58% (dense only) | 81% (hybrid + rerank + ticker/date filter) | +23 pts |
| Directional accuracy (3-day) | 51.8% (price-only XGBoost) | 56.4% (FinBERT + LSTM + XGBoost) | +4.6 pts |
| Brier score | 0.268 (uncalibrated) | 0.241 (isotonic calibration) | -10% |
| Source-grounded agent claims | 71% (single agent) | 93% (dual agent + verifier) | +22 pts |

Filled-in impact statement:

> **Impact:** Hybrid retrieval with reranking improved Recall@5 from **58% to 81%**; the ensemble reached **56.4%** directional accuracy vs. **51.8%** for the price-only baseline (walk-forward validated); calibration cut Brier score by **10%** (0.268 to 0.241); and **93%** of agent claims were source-grounded, up from 71%.

Directional accuracy of 52-57% is credible in finance. Anything above 60% will make an interviewer suspect leakage.

## Problems in your current outputs

These affect whether you can honestly report the numbers above.

1. **The ensemble isn't running yet.** In the NVDA output, `xgboost` and `newsLstm` are both `null`, and `model_agreement` is "unavailable". The forecast comes only from the LLM, so you can't claim an ensemble result until those models produce outputs.
2. **The confidence values are miscalibrated.** Confidence rises with the horizon (0.80, 0.85, 0.90) and the bull probability rises too (0.55, 0.60, 0.65). Uncertainty should grow over a longer horizon. This is the strongest argument for the calibration work, and it gives you a before/after story.
3. **Sentiment is effectively empty.** NVDA shows `weighted_sentiment: 0` and `news_summary.material_events: []` despite 99 articles. AAPL shows `news_confidence: 0` and a constant `daily_impact: 0.5`, which looks like a placeholder.
4. **The FinBERT probabilities don't sum to 1.** For AAPL they add up to about 0.835 (0.112 + 0.430 + 0.293). This suggests a bug in the averaging or weighting. Check it first, since the sentiment features are built on it.
5. **Deduplication isn't working on NVDA.** `deduplicated_count` is 0 on 100 articles, even though Google News syndicates the same story many times. Use embedding or MinHash dedup.
6. **Only 4 of 99 articles became evidence.** Add reranking so the best articles reach the agents.
7. **The price targets look invented.** A flat 0.15 bear probability, a +4% expected return in 3 days, and a "base" scenario with empty `evidence_ids` all suggest the LLM is making up numbers. Compute price targets from ATR or volatility and let the LLM supply only the probabilities.

## How to produce each number

- **Recall@5:** Write 100 (ticker, date) queries and label which retrieved articles are relevant (about 2 hours). Compare dense-only against hybrid + rerank.
- **Directional accuracy:** Use expanding-window walk-forward evaluation over 25 stocks and about 500 predictions. Compare price-only, price + sentiment, and the full model.
- **Brier score:** Compute it on the same predictions before and after isotonic calibration, using binary up/down probabilities.
- **Groundedness:** Manually audit 50 forecasts and count how many claims are supported by the cited `evidence_ids`.

I haven't opened your `chroma.sqlite3`. If you want, I can inspect it for collection size, embedding dimension and duplicate documents, which would help you pick the retrieval experiments.