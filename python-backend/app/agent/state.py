from typing import TypedDict


class RAGState(TypedDict):
    query: str
    session_id: str
    source_id: str
    available_documents: list[dict]
    needs_clarification: bool
    documents: list[dict]
    answer: str
    sources: list[dict]
    grounded: bool
