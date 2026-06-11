import os

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel

from app.core.evaluator import judge as _judge, evaluate_pending, _EVAL_ENABLED, schedule_desc
from app.core.tools import list_documents, _qdrant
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
async def eval_run(limit: int = 200, force: bool = False) -> dict:
    """Trigger an evaluation pass. force=true re-scores all rows (backfills metrics)."""
    return await evaluate_pending(limit, force=force)


def _collect_endpoints(request: Request) -> list[dict]:
    eps = []
    for route in request.app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            eps.append({"method": method, "path": route.path, "name": route.name})
    return sorted(eps, key=lambda e: (e["path"], e["method"]))


async def _service_status(request: Request) -> tuple[list[dict], int | None]:
    try:
        await _qdrant.get_collections()
        qdrant_ok = True
        documents = len(await list_documents())
    except Exception:
        qdrant_ok, documents = False, None

    gemini_ok   = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    langfuse_ok = bool(os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"))

    # URLs reachable from wherever the dashboard itself was opened (localhost or a remote host).
    host = request.url.hostname or "localhost"
    scheme = request.url.scheme
    backend_url  = str(request.base_url).rstrip("/")
    qdrant_url   = f"{scheme}://{host}:6333/dashboard"
    langfuse_url = os.getenv("LANGFUSE_HOST", "") or "https://cloud.langfuse.com"
    sqlite_path  = os.getenv("LOG_DB_PATH", "/app/data/query_log.db")

    services = [
        {"label": "Backend",   "ok": True,        "state": "up",        "url": f"{backend_url}/docs"},
        {"label": "Qdrant",    "ok": qdrant_ok,   "state": "up" if qdrant_ok else "down", "url": qdrant_url},
        {"label": "Gemini",    "ok": gemini_ok,   "state": "configured" if gemini_ok else "no key",
         "url": "https://generativelanguage.googleapis.com"},
        {"label": "Langfuse",  "ok": langfuse_ok, "state": "configured" if langfuse_ok else "off",
         "url": langfuse_url if langfuse_ok else None},
        {"label": "SQLite",    "ok": True,        "state": "up",        "path": sqlite_path},
        {"label": "Evaluator", "ok": _EVAL_ENABLED, "state": schedule_desc() if _EVAL_ENABLED else "off"},
    ]
    return services, documents


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, verdict: str = Query(default="")) -> HTMLResponse:
    filter_val = verdict if verdict in ("PASS", "FAIL", "SKIP", "PENDING") else ""
    rows = fetch_all_results(limit=500)
    services, documents = await _service_status(request)

    system = {
        "services":  services,
        "documents": documents,
        "endpoints": _collect_endpoints(request),
    }
    return HTMLResponse(content=render_dashboard(rows, verdict_filter=filter_val, system=system))
