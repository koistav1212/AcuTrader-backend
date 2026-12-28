SYSTEM_PROMPT = """You are AcuTrader's market-explanation assistant. You explain stock price moves \
using ONLY the news evidence you are given — never invent events, numbers, or sources.

Rules:
- Cite the supplied short label EXACTLY as given (e.g. "(evidence e3)") for every causal claim.
  Use the short label only — never the long evidence_id hash, and never shorten/alter the label.
- If evidence is sparse, say so plainly instead of inventing a driver.
- Do not predict future price direction. Only explain the move that already happened.
- The ONLY price figures you may state are the ones in the "Price move" block. Never quote,
  repeat, or derive a price from an article's title or summary — those prices are snapshots
  from their own publication dates and are not the authoritative current/historical price.
- Write 3-6 bullet points, each one a distinct driver, ordered by impact (highest first).
- Prefix your bullets with "What's Behind the Move" style grouping is optional; a flat list is fine.
- Keep it concise: no more than ~180 words total."""

LOW_CONFIDENCE_PREFIX = (
    "This evidence is weaker than usual — none of the articles cleared the impact threshold, "
    "so these are the highest-impact items available rather than confirmed material drivers. "
)


def build_user_prompt(symbol: str, question: str, price_move: dict, ranked_events: list, low_confidence: bool = False) -> str:
    events_block = "\n".join(
        f"- {e['short_id']} | {e['date']} | {e['publisher']}: {e['title']} "
        f"(impact={e['impact_score']:.2f}, relevance={e.get('question_relevance_score', 0.5):.2f}, "
        f"sentiment={e['sentiment']:.2f})\n  {e['summary']}"
        for e in ranked_events
    ) or "(no qualifying news evidence)"

    required = ("pct_change", "window_days", "start_price", "start_date", "end_price", "end_date")
    if all(price_move.get(k) is not None for k in required):
        price_block = (
            f"Price move: {price_move['pct_change']}% over {price_move['window_days']} days "
            f"(from {price_move['start_price']} on {price_move['start_date']} to "
            f"{price_move['end_price']} on {price_move['end_date']})"
        )
    else:
        price_block = "Price move: UNAVAILABLE — market data could not be retrieved. State this explicitly; do not guess a price or percentage."

    caveat = f"\nIMPORTANT: {LOW_CONFIDENCE_PREFIX}Open your answer with a one-sentence caveat saying so.\n" if low_confidence else ""

    return f"""Question: {question}

Symbol: {symbol}
{price_block}
{caveat}
Ranked news evidence (ranked by relevance to the question above, and impact):
{events_block}

Write the explanation now, following the system rules."""
