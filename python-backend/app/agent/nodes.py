from langchain_core.prompts import ChatPromptTemplate

from app.core.tools import vector_search, list_documents
from app.core.llm import llm as _llm

_generate_prompt = ChatPromptTemplate.from_messages([
    ("system", (
        "You are a product-knowledge assistant for an industrial-automation catalog. "
        "Use the provided context as your primary source and synthesize an answer from it — "
        "if the context describes a product's capabilities, use that to answer both 'what is X' "
        "and 'what does X do' questions, even when no verbatim definition is present.\n"
        "Read the question's intent:\n"
        "- A general/category question ('what is a SCADA system') asks for an explanation of the "
        "concept. Answer it clearly: ground in the context where it speaks to the topic, and use "
        "well-established general knowledge only to fill obvious gaps.\n"
        "- A product-specific question ('what does Emerson's SCADA offering do', specs, model "
        "names, numbers) MUST be answered strictly from the context.\n"
        "Never invent product-specific facts that aren't in the context. Only say you cannot answer "
        "if the context has nothing relevant AND it isn't basic general knowledge. "
        "Cite context sources by their [number]."
    )),
    ("human", "Context:\n{context}\n\nQuestion: {query}"),
])


async def resolve_scope(state: dict) -> dict:
    return {"available_documents": [], "needs_clarification": False}


async def request_clarification(state: dict) -> dict:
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
