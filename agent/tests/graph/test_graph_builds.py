from acutrader_agent.graph.builder import build_graph


def test_graph_compiles_and_has_all_expected_nodes():
    graph = build_graph()
    nodes = set(graph.get_graph().nodes.keys())
    expected = {
        "fetch_news", "widen_news_window", "fetch_market", "score_events",
        "rank_and_filter", "synthesize_answer", "verify_answer",
    }
    assert expected.issubset(nodes)
