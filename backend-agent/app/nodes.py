import os
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_core.prompts import ChatPromptTemplate

from app.tools import vector_search, web_search

_llm = ChatGoogleGenerativeAI(
    model=os.getenv("GEMINI_MODEL", "gemini-2.0-flash"),
    temperature=0,
    google_api_key=os.getenv("GEMINI_API_KEY"),
)


async def rewrite_query(state: dict) -> dict:
    prompt = ChatPromptTemplate.from_messages([
        ("system", "Rewrite the user question to be more precise for a vector similarity search. Return only the rewritten question, nothing else."),
        ("human", "{query}"),
    ])
    result = await (prompt | _llm).ainvoke({"query": state["query"]})
    return {"rewritten_query": result.content.strip()}


async def retrieve_documents(state: dict) -> dict:
    docs = await vector_search(state["rewritten_query"], top_k=5)
    return {"documents": docs}


async def grade_documents(state: dict) -> dict:
    if not state["documents"]:
        return {"documents_relevant": False}

    prompt = ChatPromptTemplate.from_messages([
        ("system", (
            "You are a relevance grader. Given a question and a list of retrieved document snippets, "
            "respond with exactly 'yes' if at least one document is relevant to answering the question, "
            "or 'no' if none are relevant."
        )),
        ("human", "Question: {query}\n\nDocuments:\n{docs}"),
    ])
    docs_text = "\n---\n".join(d["chunk_text"] for d in state["documents"])
    result = await (prompt | _llm).ainvoke({"query": state["query"], "docs": docs_text})
    return {"documents_relevant": result.content.strip().lower() == "yes"}


async def web_search_fallback(state: dict) -> dict:
    results = await web_search(state["rewritten_query"])
    return {"documents": results}


async def generate_answer(state: dict) -> dict:
    context = "\n\n".join(
        f"[{i+1}] {d['chunk_text']}" for i, d in enumerate(state["documents"])
    )
    prompt = ChatPromptTemplate.from_messages([
        ("system", (
            "You are a helpful assistant. Answer the question using ONLY the provided context. "
            "If the context does not contain enough information, say so clearly. "
            "Cite sources by their [number] in your answer."
        )),
        ("human", "Context:\n{context}\n\nQuestion: {query}"),
    ])
    result = await (prompt | _llm).ainvoke({"context": context, "query": state["query"]})

    sources = [
        {"index": i + 1, "source_name": d.get("source_name", ""), "source_id": d.get("source_id", "")}
        for i, d in enumerate(state["documents"])
    ]
    return {"answer": result.content.strip(), "sources": sources}


async def grade_hallucination(state: dict) -> dict:
    context = "\n\n".join(d["chunk_text"] for d in state["documents"])
    prompt = ChatPromptTemplate.from_messages([
        ("system", (
            "You are a factuality grader. Given context and a generated answer, "
            "respond with exactly 'yes' if every claim in the answer is supported by the context, "
            "or 'no' if the answer contains unsupported claims."
        )),
        ("human", "Context:\n{context}\n\nAnswer:\n{answer}"),
    ])
    result = await (prompt | _llm).ainvoke({"context": context, "answer": state["answer"]})
    return {"grounded": result.content.strip().lower() == "yes"}
