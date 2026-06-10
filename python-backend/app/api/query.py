from fastapi import APIRouter, HTTPException, Depends, BackgroundTasks
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from datetime import datetime, timezone
from uuid import UUID
import json
import os

from langchain_core.runnables import RunnableConfig

from app.agent.graph import graph
from app.core.tools import list_documents
from app.observability.tracing import get_trace_handler
from app.observability.log_store import insert_query

router = APIRouter()

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _verify_key(key: str = Depends(_api_key_header)) -> None:
    expected = os.getenv("LANGGRAPH_API_KEY", "")
    if expected and key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")


class QueryRequest(BaseModel):
    query: str
    session_id: str = ""
    source_id: str = ""
    user_id: str = "anonymous"
    run_id: str = ""


class QueryResponse(BaseModel):
    answer: str
    sources: list[dict]
    grounded: bool
    session_id: str
    documents: list[dict] = []
    run_id: str = ""


@router.post("/invoke", response_model=QueryResponse, dependencies=[Depends(_verify_key)])
async def invoke(req: QueryRequest, background: BackgroundTasks) -> QueryResponse:
    query = req.query.strip()
    if not query:
        raise HTTPException(status_code=422, detail="query must be a non-empty string")
    session_id = req.session_id or f"sess_{int(datetime.now(timezone.utc).timestamp() * 1000)}"

    handler = get_trace_handler(session_id=session_id, user_id=req.user_id)
    config = RunnableConfig(
        run_id=UUID(req.run_id) if req.run_id else None,
        callbacks=[handler] if handler else [],
    )
    result = await graph.ainvoke(
        {"query": query, "session_id": session_id, "source_id": req.source_id},
        config=config,
    )

    documents = result.get("documents", [])
    background.add_task(
        insert_query,
        {
            "query":          query,
            "answer":         result["answer"],
            "documents_json": json.dumps(documents),
            "source_id":      req.source_id,
            "session_id":     session_id,
            "run_id":         req.run_id,
            "queried_at":     datetime.now(timezone.utc).isoformat(),
        },
    )

    return QueryResponse(
        answer=result["answer"],
        sources=result.get("sources", []),
        grounded=result.get("grounded", False),
        session_id=session_id,
        documents=documents,
        run_id=req.run_id,
    )


@router.get("/documents", dependencies=[Depends(_verify_key)])
async def documents() -> list[dict]:
    return await list_documents()


@router.get("/health")
def health() -> dict:
    return {"status": "ok"}
