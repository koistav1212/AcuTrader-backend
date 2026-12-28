"""Adversarial review of the researcher's draft: did NOT write it, only reads the draft,
the deterministic check_errors, and the cited evidence — same pattern as the existing
verify_answer/synthesize_answer split, but with a real second LLM pass instead of a
string-citation check, since drivers/risks here can be wrong in ways a citation check alone
can't catch (cause vs. outcome, stale numbers, overstated confidence)."""
from acutrader_agent.graph.schemas import Review
from acutrader_agent.graph.state import AgentState
from acutrader_agent.llm import chat_model, desk_prompts


def skeptic(state: AgentState) -> dict:
    draft = state.get("draft") or {}
    check_errors = state.get("check_errors") or []
    evidence = state.get("evidence") or {}

    # A deterministic failure is itself grounds for rejection — don't bother asking the
    # skeptic to bless a draft that already failed the mechanical citation/number check.
    if check_errors:
        return {"review": {"approved": False, "problems": list(check_errors)}}

    user_prompt = desk_prompts.build_skeptic_user_prompt(draft, check_errors, evidence)
    try:
        model = chat_model.with_structured_output(Review)
        review = model.invoke([
            {"role": "system", "content": desk_prompts.SKEPTIC_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ])
        if not isinstance(review, Review):
            raise ValueError(f"expected Review, got {type(review)}")
        return {"review": review.model_dump()}
    except Exception as e:
        # A broken skeptic must not silently approve a draft it couldn't actually check.
        return {"review": {"approved": False, "problems": [f"skeptic failed: {e}"]}}
