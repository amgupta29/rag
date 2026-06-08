from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from uuid import UUID
import os

from langchain_core.runnables import RunnableConfig

from app.agent import build_graph
from app.tools import list_documents

app = FastAPI(title="LangGraph RAG Agent", version="0.1.0")

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

def _verify_key(key: str = Depends(_api_key_header)) -> None:
    expected = os.getenv("LANGGRAPH_API_KEY", "")
    if expected and key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")

graph = build_graph()


class QueryRequest(BaseModel):
    query: str
    session_id: str = ""
    source_id: str = ""       # optional — scopes retrieval to a single document
    user_id: str = "anonymous"
    run_id: str = ""          # optional — if provided, used as LangSmith trace ID


class QueryResponse(BaseModel):
    answer: str
    sources: list[dict]
    grounded: bool
    session_id: str
    documents: list[dict] = []   # retrieved chunks — used by eval pipeline for faithfulness scoring
    run_id: str = ""             # echoed back so callers can link to the LangSmith trace


@app.post("/invoke", response_model=QueryResponse, dependencies=[Depends(_verify_key)])
async def invoke(req: QueryRequest) -> QueryResponse:
    config = RunnableConfig(run_id=UUID(req.run_id)) if req.run_id else None
    result = await graph.ainvoke(
        {
            "query":      req.query,
            "session_id": req.session_id,
            "source_id":  req.source_id,
        },
        config=config,
    )
    return QueryResponse(
        answer=result["answer"],
        sources=result.get("sources", []),
        grounded=result.get("grounded", False),
        session_id=req.session_id,
        documents=result.get("documents", []),
        run_id=req.run_id,
    )


@app.get("/documents", dependencies=[Depends(_verify_key)])
async def documents() -> list[dict]:
    """List all distinct documents currently stored in the vector database."""
    return await list_documents()


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
