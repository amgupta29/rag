from typing import TypedDict
from langgraph.graph import StateGraph, END

from app.nodes import resolve_scope, request_clarification, retrieve_documents, generate_answer


class RAGState(TypedDict):
    query: str
    session_id: str
    source_id: str                    # empty = no scope, search all documents
    available_documents: list[dict]   # populated by resolve_scope when source_id is absent
    needs_clarification: bool         # True when multiple docs exist and no source_id given
    documents: list[dict]
    answer: str
    sources: list[dict]
    grounded: bool


def build_graph() -> StateGraph:
    g = StateGraph(RAGState)

    g.add_node("resolve_scope",        resolve_scope)
    g.add_node("request_clarification", request_clarification)
    g.add_node("retrieve",             retrieve_documents)
    g.add_node("generate",             generate_answer)

    g.set_entry_point("resolve_scope")

    # Branch BEFORE retrieval — never let the LLM see context it could use to bypass the check
    g.add_conditional_edges(
        "resolve_scope",
        lambda s: "request_clarification" if s["needs_clarification"] else "retrieve",
    )

    g.add_edge("request_clarification", END)
    g.add_edge("retrieve",              "generate")
    g.add_edge("generate",              END)

    return g.compile()
