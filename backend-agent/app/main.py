from fastapi import FastAPI, HTTPException, Depends
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
import os

from app.agent import build_graph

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
    user_id: str = "anonymous"


class QueryResponse(BaseModel):
    answer: str
    sources: list[dict]
    grounded: bool
    session_id: str


@app.post("/invoke", response_model=QueryResponse, dependencies=[Depends(_verify_key)])
async def invoke(req: QueryRequest) -> QueryResponse:
    result = await graph.ainvoke({"query": req.query, "session_id": req.session_id})
    return QueryResponse(
        answer=result["answer"],
        sources=result.get("sources", []),
        grounded=result.get("grounded", False),
        session_id=req.session_id,
    )


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}
