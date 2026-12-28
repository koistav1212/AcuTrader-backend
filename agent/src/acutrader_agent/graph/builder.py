from langgraph.graph import END, START, StateGraph

from acutrader_agent.graph import edges
from acutrader_agent.graph.nodes.analysts import fundamental_analyst, news_analyst, technical_analyst
from acutrader_agent.graph.nodes.fetch_market import fetch_market
from acutrader_agent.graph.nodes.fetch_news import fetch_news, widen_news_window
from acutrader_agent.graph.nodes.finalize import finalize
from acutrader_agent.graph.nodes.rank_and_filter import rank_and_filter
from acutrader_agent.graph.nodes.researcher import researcher
from acutrader_agent.graph.nodes.score_events import score_events
from acutrader_agent.graph.nodes.skeptic import skeptic
from acutrader_agent.graph.nodes.synthesize_answer import synthesize_answer
from acutrader_agent.graph.nodes.verify_answer import verify_answer
from acutrader_agent.graph.nodes.verify_draft import verify_draft
from acutrader_agent.graph.state import AgentState


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("fetch_news", fetch_news)
    graph.add_node("widen_news_window", widen_news_window)
    graph.add_node("fetch_market", fetch_market)
    graph.add_node("score_events", score_events)
    graph.add_node("rank_and_filter", rank_and_filter)
    graph.add_node("synthesize_answer", synthesize_answer)
    graph.add_node("verify_answer", verify_answer)

    graph.add_edge(START, "fetch_news")
    graph.add_conditional_edges(
        "fetch_news", edges.route_after_fetch_news, {"widen": "widen_news_window", "continue": "fetch_market"}
    )
    graph.add_edge("widen_news_window", "fetch_market")
    graph.add_edge("fetch_market", "score_events")
    graph.add_edge("score_events", "rank_and_filter")
    graph.add_edge("rank_and_filter", "synthesize_answer")
    graph.add_edge("synthesize_answer", "verify_answer")
    graph.add_conditional_edges(
        "verify_answer", edges.route_after_verify, {"retry": "synthesize_answer", "done": END}
    )

    return graph.compile()


def build_desk_graph():
    """Research-desk graph (POST /ask/desk, wired to an endpoint in phase 5). fetch_news..
    rank_and_filter are the SAME nodes as build_graph() above (unchanged), fanned out into
    the three analysts, joined into researcher -> verify_draft (deterministic) -> skeptic ->
    route (retry researcher once on rejection, else finalize)."""
    graph = StateGraph(AgentState)

    graph.add_node("fetch_news", fetch_news)
    graph.add_node("widen_news_window", widen_news_window)
    graph.add_node("fetch_market", fetch_market)
    graph.add_node("score_events", score_events)
    graph.add_node("rank_and_filter", rank_and_filter)

    graph.add_node("technical_analyst", technical_analyst)
    graph.add_node("fundamental_analyst", fundamental_analyst)
    graph.add_node("news_analyst", news_analyst)

    graph.add_node("researcher", researcher)
    graph.add_node("verify_draft", verify_draft)
    graph.add_node("skeptic", skeptic)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "fetch_news")
    graph.add_conditional_edges(
        "fetch_news", edges.route_after_fetch_news, {"widen": "widen_news_window", "continue": "fetch_market"}
    )
    graph.add_edge("widen_news_window", "fetch_market")
    graph.add_edge("fetch_market", "score_events")
    graph.add_edge("score_events", "rank_and_filter")

    # Fan-out: all three analysts run off rank_and_filter in the same superstep.
    graph.add_edge("rank_and_filter", "technical_analyst")
    graph.add_edge("rank_and_filter", "fundamental_analyst")
    graph.add_edge("rank_and_filter", "news_analyst")

    # Fan-in barrier: confirmed against the installed langgraph==1.3.3 (not assumed) that a
    # list source fires its destination exactly once, after every listed predecessor has
    # finished in that superstep, with their writes already merged via AgentState's
    # Annotated[dict, merge_dicts] reducer on `reports`/`evidence`.
    graph.add_edge(["technical_analyst", "fundamental_analyst", "news_analyst"], "researcher")

    graph.add_edge("researcher", "verify_draft")
    graph.add_edge("verify_draft", "skeptic")
    graph.add_conditional_edges(
        "skeptic", edges.route_after_skeptic, {"retry": "researcher", "finalize": "finalize"}
    )
    graph.add_edge("finalize", END)

    return graph.compile()
