from langgraph.graph import END, START, StateGraph

from acutrader_agent.graph import edges
from acutrader_agent.graph.nodes.fetch_market import fetch_market
from acutrader_agent.graph.nodes.fetch_news import fetch_news, widen_news_window
from acutrader_agent.graph.nodes.rank_and_filter import rank_and_filter
from acutrader_agent.graph.nodes.score_events import score_events
from acutrader_agent.graph.nodes.synthesize_answer import synthesize_answer
from acutrader_agent.graph.nodes.verify_answer import verify_answer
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
