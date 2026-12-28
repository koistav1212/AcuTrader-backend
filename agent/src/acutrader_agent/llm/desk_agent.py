"""Generic ReAct-style tool loop shared by all three analyst nodes. All maths happens in
the tools themselves (acutrader_agent.tools.desk_tools) — this loop only decides which tool
to call and when to stop, then asks the same conversation for one final structured
AnalystReport. chat_runnable/structured_runnable are injectable so tests can run this
against a fake model with zero network calls; by default they're built fresh per call from
llm.chat_model (so each analyst gets its own fresh fallback-wrapped model)."""
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from acutrader_agent.config import settings
from acutrader_agent.graph.schemas import AnalystReport
from acutrader_agent.llm import chat_model


class DeskAgentError(Exception):
    pass


def run_tool_loop(
    system_prompt: str,
    user_prompt: str,
    tools: list,
    chat_runnable=None,
    structured_runnable=None,
    max_rounds: int = None,
) -> tuple:
    """Returns (AnalystReport, evidence: dict). evidence holds every *successful* tool
    result actually returned during the loop, keyed by the evidence_id the tool itself
    assigned (ids are never invented or reassigned here)."""
    max_rounds = settings.max_analyst_tool_rounds if max_rounds is None else max_rounds
    tools_by_name = {t.name: t for t in tools}
    chat = chat_runnable if chat_runnable is not None else chat_model.with_tools(tools)

    messages = [SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)]
    evidence: dict = {}

    for _ in range(max_rounds):
        ai_msg = chat.invoke(messages)
        if not isinstance(ai_msg, AIMessage):
            raise DeskAgentError(f"expected AIMessage from tool-calling model, got {type(ai_msg)}")
        messages.append(ai_msg)

        tool_calls = getattr(ai_msg, "tool_calls", None) or []
        if not tool_calls:
            break

        for call in tool_calls:
            tool_fn = tools_by_name.get(call["name"])
            if tool_fn is None:
                result = {"ok": False, "error": f"unknown tool '{call['name']}'"}
            else:
                try:
                    result = tool_fn.invoke(call["args"])
                except Exception as e:  # tool itself must never crash the whole run
                    result = {"ok": False, "error": str(e)}

            if isinstance(result, dict) and result.get("ok") and result.get("evidence_id"):
                evidence[result["evidence_id"]] = result

            messages.append(ToolMessage(content=str(result), tool_call_id=call["id"]))

    structured = (
        structured_runnable if structured_runnable is not None
        else chat_model.with_structured_output(AnalystReport)
    )
    messages.append(HumanMessage(
        content="Write your final report now as the structured AnalystReport shape — "
                "findings (at most 5, each with evidence_ids) and gaps."
    ))
    report = structured.invoke(messages)
    if not isinstance(report, AnalystReport):
        raise DeskAgentError(f"expected AnalystReport from structured output, got {type(report)}")

    return report, evidence
