"""Combines the three analyst reports into one DeskAnswer. No tools — a single structured-
output call over data already gathered, same pattern as the existing synthesize_answer but
with a Pydantic schema instead of free text."""
from acutrader_agent.graph.schemas import DeskAnswer
from acutrader_agent.graph.state import AgentState
from acutrader_agent.llm import chat_model, desk_prompts


def researcher(state: AgentState) -> dict:
    reports = state.get("reports") or {}
    review = state.get("review") or {}
    user_prompt = desk_prompts.build_researcher_user_prompt(
        symbol=state["symbol"],
        question=state["question"],
        price_move=state.get("price_move", {}),
        reports=reports,
        review_problems=review.get("problems"),
    )
    revisions = state.get("revisions", 0) + 1

    try:
        model = chat_model.with_structured_output(DeskAnswer)
        draft = model.invoke([
            {"role": "system", "content": desk_prompts.RESEARCHER_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ])
        if not isinstance(draft, DeskAnswer):
            raise ValueError(f"expected DeskAnswer, got {type(draft)}")
        return {"draft": draft.model_dump(), "revisions": revisions}
    except Exception as e:
        return {
            "draft": {
                "move_summary": "The researcher could not produce an answer.",
                "drivers": [], "risks": [], "confidence": "low",
                "gaps": [f"researcher failed: {e}"],
            },
            "revisions": revisions,
        }
