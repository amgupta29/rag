import os
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import ChatPromptTemplate

from app.tools import vector_search, list_documents

_llm = ChatGoogleGenerativeAI(
    model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash"),
    temperature=0,
    google_api_key=os.getenv("GEMINI_API_KEY"),
)

# Module-level — built once, not recreated on every call
_generate_prompt = ChatPromptTemplate.from_messages([
    ("system", (
        "You are a helpful assistant. Answer the question using ONLY the provided context. "
        "If the context does not contain enough information to answer, say so clearly. "
        "Never include claims not supported by the context. "
        "Cite sources by their [number] in your answer."
    )),
    ("human", "Context:\n{context}\n\nQuestion: {query}"),
])


async def resolve_scope(state: dict) -> dict:
    """
    Fetch available documents and decide whether to ask for clarification.

    Clarification is required when:
      - no source_id was given (caller didn't scope to a document), AND
      - more than one document exists in the store.

    The graph branches on `needs_clarification` BEFORE any retrieval so the
    LLM never sees retrieved context that would let it bypass the check.
    """
    if state.get("source_id"):
        return {"available_documents": [], "needs_clarification": False}
    docs = await list_documents()
    needs = len(docs) > 1
    return {"available_documents": docs, "needs_clarification": needs}


async def request_clarification(state: dict) -> dict:
    """Return a clarification question listing the available documents by name."""
    doc_list = "\n".join(
        f"  • {d['source_name']}" for d in state["available_documents"]
    )
    answer = (
        "I have multiple documents in the knowledge base — could you let me know "
        "which one you're referring to?\n\n"
        f"Available documents:\n{doc_list}"
    )
    return {"answer": answer, "sources": [], "grounded": True}


async def retrieve_documents(state: dict) -> dict:
    source_id = state.get("source_id") or None
    docs = await vector_search(state["query"], top_k=5, source_id=source_id)
    return {"documents": docs}


async def generate_answer(state: dict) -> dict:
    context = "\n\n".join(
        f"[{i+1}] {d['chunk_text']}" for i, d in enumerate(state["documents"])
    )
    result = await (_generate_prompt | _llm).ainvoke({
        "context": context,
        "query": state["query"],
    })

    sources = [
        {
            "index":       i + 1,
            "source_name": d.get("source_name", ""),
            "source_id":   d.get("source_id", ""),
        }
        for i, d in enumerate(state["documents"])
    ]
    return {"answer": result.content.strip(), "sources": sources, "grounded": True}
