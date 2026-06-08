from fastapi import FastAPI, HTTPException, Depends, Query
from fastapi.responses import HTMLResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
from uuid import UUID
import os

from langchain_core.runnables import RunnableConfig

from app.agent import build_graph
from app.tools import list_documents
from app.log_store import init_db, insert_query, fetch_eval_queue, write_eval_result, fetch_all_results
from app.dashboard import render_dashboard

app = FastAPI(title="LangGraph RAG Agent", version="0.1.0")


@app.on_event("startup")
async def startup() -> None:
    init_db()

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


# ── Eval logging endpoints (used by n8n workflows) ───────────────────────────

class LogQueryRequest(BaseModel):
    query: str
    answer: str = ""
    documents_json: str = "[]"
    source_id: str = ""
    session_id: str = ""
    run_id: str = ""
    queried_at: str = ""


class UpdateEvalRequest(BaseModel):
    eval_score: float | None = None
    eval_verdict: str = ""
    eval_issues: str = ""
    eval_at: str = ""


@app.post("/log-query")
async def log_query_endpoint(req: LogQueryRequest) -> dict:
    """Called by n8n proxy sidecar after every live query. No auth required."""
    row_id = insert_query(req.model_dump())
    return {"ok": True, "id": row_id}


@app.get("/eval-queue")
async def eval_queue(limit: int = 50) -> list[dict]:
    """Returns unevaluated query rows for the n8n hourly eval workflow."""
    return fetch_eval_queue(limit)


@app.patch("/eval-result/{row_id}")
async def update_eval(row_id: str, req: UpdateEvalRequest) -> dict:
    """Called by n8n eval workflow to write faithfulness score back."""
    ok = write_eval_result(
        row_id, req.eval_score, req.eval_verdict, req.eval_issues, req.eval_at
    )
    return {"ok": ok}


@app.get("/eval-results")
async def eval_results(limit: int = 200) -> list[dict]:
    """All query logs with scores — diagnostic endpoint."""
    return fetch_all_results(limit)


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(verdict: str = Query(default="")) -> HTMLResponse:
    """Human-readable query log viewer with faithfulness scores."""
    # Normalize the PENDING pseudo-filter (rows with empty verdict)
    filter_val = verdict if verdict in ("PASS", "FAIL", "SKIP", "PENDING") else ""
    rows = fetch_all_results(limit=500)
    if filter_val == "PENDING":
        rows_to_show = [r for r in rows if not r.get("eval_verdict") or r.get("eval_verdict") == ""]
    else:
        rows_to_show = rows
    return HTMLResponse(content=render_dashboard(rows_to_show, verdict_filter=filter_val))
