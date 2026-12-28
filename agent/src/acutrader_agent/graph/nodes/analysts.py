"""Parallel analyst nodes for the research desk, fanned out from rank_and_filter. Each is a
small, tool-calling LLM loop over data this codebase already exposes — no new fetch for
technical/news; fundamental is the one new I/O call (backend_client.get_quote, already
implemented and used elsewhere, just not previously wired into this graph)."""
from acutrader_agent.graph.nodes import analyst_gate
from acutrader_agent.graph.state import AgentState
from acutrader_agent.llm import desk_agent, desk_prompts
from acutrader_agent.tools import desk_tools


def _failed_report(role: str, error: Exception) -> dict:
    """A failed analyst must produce an empty report with a gap, never crash the graph or
    silently invent a cause — applied uniformly to every analyst, not just news (the spec's
    own example)."""
    return {"findings": [], "gaps": [f"{role} analysis failed: {error}"]}


def technical_analyst(state: AgentState) -> dict:
    symbol = state["symbol"]
    tools = desk_tools.make_technical_tools(symbol)
    user_prompt = desk_prompts.build_analyst_user_prompt("technical", symbol, state["question"])
    try:
        report, evidence = desk_agent.run_tool_loop(
            system_prompt=desk_prompts.TECHNICAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tools=tools,
        )
        return {"reports": {"technical": report.model_dump()}, "evidence": evidence}
    except Exception as e:
        return {"reports": {"technical": _failed_report("technical", e)}, "evidence": {}}


def fundamental_analyst(state: AgentState) -> dict:
    symbol = state["symbol"]
    tools = desk_tools.make_fundamental_tools(symbol)
    user_prompt = desk_prompts.build_analyst_user_prompt("fundamental", symbol, state["question"])
    try:
        report, evidence = desk_agent.run_tool_loop(
            system_prompt=desk_prompts.FUNDAMENTAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tools=tools,
        )
        # Fundamental findings are numeric claims, so each one must trace to a tool result
        # before the researcher sees it (see analyst_gate). Not applied to the news analyst:
        # its figures sit inside article text, which the gate's number matching doesn't read,
        # so it would drop correct findings.
        checked = analyst_gate.gate_report("fundamental", report.model_dump(), evidence)
        return {"reports": {"fundamental": checked}, "evidence": evidence}
    except Exception as e:
        return {"reports": {"fundamental": _failed_report("fundamental", e)}, "evidence": {}}


def news_analyst(state: AgentState) -> dict:
    """Input: ranked_events — already evidence-filtered and short_id-labeled by
    rank_and_filter. This is the only analyst that can legitimately cite eN ids, since it's
    the only one working from that evidence pipeline; technical/fundamental cite their own
    T.../F... ids instead."""
    symbol = state["symbol"]
    ranked_events = state.get("ranked_events") or []
    scored_events = state.get("scored_events") or []
    tools = desk_tools.make_news_tools(ranked_events, scored_events)
    user_prompt = desk_prompts.build_analyst_user_prompt("news", symbol, state["question"])
    try:
        report, evidence = desk_agent.run_tool_loop(
            system_prompt=desk_prompts.NEWS_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tools=tools,
        )
        return {"reports": {"news": report.model_dump()}, "evidence": evidence}
    except Exception as e:
        return {"reports": {"news": _failed_report("news", e)}, "evidence": {}}
