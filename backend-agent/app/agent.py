from typing import TypedDict
from langgraph.graph import StateGraph, END

from app.nodes import (
    rewrite_query,
    retrieve_documents,
    grade_documents,
    generate_answer,
    grade_hallucination,
    web_search_fallback,
)


class RAGState(TypedDict):
    query: str
    session_id: str
    rewritten_query: str
    documents: list[dict]
    documents_relevant: bool
    answer: str
    sources: list[dict]
    grounded: bool


def build_graph() -> StateGraph:
    g = StateGraph(RAGState)

    g.add_node("rewrite_query",       rewrite_query)
    g.add_node("retrieve",            retrieve_documents)
    g.add_node("grade_documents",     grade_documents)
    g.add_node("web_search_fallback", web_search_fallback)
    g.add_node("generate",            generate_answer)
    g.add_node("grade_hallucination", grade_hallucination)

    g.set_entry_point("rewrite_query")
    g.add_edge("rewrite_query", "retrieve")
    g.add_edge("retrieve",      "grade_documents")

    g.add_conditional_edges(
        "grade_documents",
        lambda s: "generate" if s["documents_relevant"] else "web_search_fallback",
    )

    g.add_edge("web_search_fallback", "generate")
    g.add_edge("generate",            "grade_hallucination")
    g.add_edge("grade_hallucination", END)

    return g.compile()
