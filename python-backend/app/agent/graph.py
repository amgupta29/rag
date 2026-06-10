from langgraph.graph import StateGraph, END

from app.agent.state import RAGState
from app.agent.nodes import resolve_scope, request_clarification, retrieve_documents, generate_answer


def build_graph() -> StateGraph:
    g = StateGraph(RAGState)

    g.add_node("resolve_scope",         resolve_scope)
    g.add_node("request_clarification", request_clarification)
    g.add_node("retrieve",              retrieve_documents)
    g.add_node("generate",              generate_answer)

    g.set_entry_point("resolve_scope")

    g.add_conditional_edges(
        "resolve_scope",
        lambda s: "request_clarification" if s["needs_clarification"] else "retrieve",
    )

    g.add_edge("request_clarification", END)
    g.add_edge("retrieve",              "generate")
    g.add_edge("generate",              END)

    return g.compile()


graph = build_graph()
