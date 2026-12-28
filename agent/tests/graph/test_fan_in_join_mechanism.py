"""Isolated proof that langgraph==1.3.3's add_edge(list_of_sources, dest) is a real barrier
(fires exactly once, after every listed source has finished, with their state writes
already merged) rather than firing once per completed predecessor. This was flagged as an
unverified assumption in the research-desk design before building build_desk_graph() on top
of it — confirmed here with a minimal graph, independent of any real node/tool/LLM code."""
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from acutrader_agent.graph.state import merge_dicts


class _S(TypedDict, total=False):
    reports: Annotated[dict, merge_dicts]


def test_list_source_edge_is_a_single_barrier_not_fire_per_predecessor():
    join_calls = []

    def a(state):
        return {"reports": {"technical": 1}}

    def b(state):
        return {"reports": {"fundamental": 2}}

    def c(state):
        return {"reports": {"news": 3}}

    def join(state):
        join_calls.append(dict(state.get("reports", {})))
        return {}

    graph = StateGraph(_S)
    graph.add_node("a", a)
    graph.add_node("b", b)
    graph.add_node("c", c)
    graph.add_node("join", join)
    graph.add_edge(START, "a")
    graph.add_edge(START, "b")
    graph.add_edge(START, "c")
    graph.add_edge(["a", "b", "c"], "join")
    graph.add_edge("join", END)

    result = graph.compile().invoke({})

    assert len(join_calls) == 1, "join must fire exactly once (a barrier), not once per predecessor"
    assert join_calls[0] == {"technical": 1, "fundamental": 2, "news": 3}
    assert result["reports"] == {"technical": 1, "fundamental": 2, "news": 3}
