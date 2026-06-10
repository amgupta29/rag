from fastapi import APIRouter, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.core.evaluator import judge as _judge, evaluate_pending
from app.observability.log_store import insert_query, fetch_eval_queue, write_eval_result, fetch_all_results
from app.observability.dashboard import render_dashboard

router = APIRouter()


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


class JudgeRequest(BaseModel):
    prompt: str


class JudgeResponse(BaseModel):
    score: float
    verdict: str
    issues: list[str]


@router.post("/log-query")
async def log_query_endpoint(req: LogQueryRequest) -> dict:
    row_id = insert_query(req.model_dump())
    return {"ok": True, "id": row_id}


@router.get("/eval-queue")
async def eval_queue(limit: int = 50) -> list[dict]:
    return fetch_eval_queue(limit)


@router.patch("/eval-result/{row_id}")
async def update_eval(row_id: str, req: UpdateEvalRequest) -> dict:
    ok = write_eval_result(row_id, req.eval_score, req.eval_verdict, req.eval_issues, req.eval_at)
    return {"ok": ok}


@router.get("/eval-results")
async def eval_results(limit: int = 200) -> list[dict]:
    return fetch_all_results(limit)


@router.post("/judge", response_model=JudgeResponse)
async def judge(req: JudgeRequest) -> JudgeResponse:
    return JudgeResponse(**await _judge(req.prompt))


@router.post("/eval-run")
async def eval_run(limit: int = 50) -> dict:
    """Manually trigger a faithfulness-evaluation pass over pending rows."""
    return await evaluate_pending(limit)


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(verdict: str = Query(default="")) -> HTMLResponse:
    filter_val = verdict if verdict in ("PASS", "FAIL", "SKIP", "PENDING") else ""
    rows = fetch_all_results(limit=500)
    if filter_val == "PENDING":
        rows_to_show = [r for r in rows if not r.get("eval_verdict") or r.get("eval_verdict") == ""]
    else:
        rows_to_show = rows
    return HTMLResponse(content=render_dashboard(rows_to_show, verdict_filter=filter_val))
