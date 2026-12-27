from acutrader_agent.graph.state import AgentState
from acutrader_agent.llm import prompts, provider


def synthesize_answer(state: AgentState) -> dict:
    attempts = state.get("synth_attempts", 0) + 1
    user_prompt = prompts.build_user_prompt(
        symbol=state["symbol"],
        question=state["question"],
        price_move=state.get("price_move", {}),
        ranked_events=state.get("ranked_events", []),
        low_confidence=state.get("low_confidence", False),
    )
    system_prompt = prompts.SYSTEM_PROMPT
    if attempts > 1:
        system_prompt += "\n\nYour previous attempt failed verification (missing evidence citations). Cite evidence_id explicitly this time."

    try:
        text, used_provider = provider.generate(system_prompt, user_prompt)
        return {"answer": text, "llm_provider": used_provider, "synth_attempts": attempts, "error": None}
    except provider.LLMError as e:
        return {"answer": None, "llm_provider": None, "synth_attempts": attempts, "error": str(e)}
