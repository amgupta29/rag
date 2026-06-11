"""Data lifecycle endpoints — capture a checkpoint, roll back to it.

Workflow: ingest a baseline, GET /data/checkpoint to record the moment,
experiment, then POST /data/purge-after to strip everything ingested/queried
after that moment back to the baseline. Reusable foundation you can build on.
"""

from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import APIKeyHeader
from pydantic import BaseModel
import os

from app.core.tools import purge_points_after, list_documents
from app.observability.log_buffer import tail as tail_logs
from app.observability.log_store import (
    count_queries_after, delete_queries_after, fetch_all_results,
)

router = APIRouter()

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def _verify_key(key: str = Depends(_api_key_header)) -> None:
    expected = os.getenv("LANGGRAPH_API_KEY", "")
    if expected and key != expected:
        raise HTTPException(status_code=401, detail="Invalid API key")


class PurgeRequest(BaseModel):
    after: str            # ISO-8601 timestamp; delete records created strictly after this
    dry_run: bool = True  # default safe: report counts without deleting
    scope: str = "both"   # "both" | "vectors" | "queries" — guard against nuking vectors when you meant queries


@router.get("/logs")
async def logs(after: int = 0) -> dict:
    """Tail of the backend log buffer since sequence `after` (for the dashboard)."""
    return tail_logs(after)


_DOCS = {"roadmap": "ROADMAP.md", "changelog": "CHANGELOG.md", "architecture": "architecture.md"}
_DOCS_DIR = Path(os.getenv("DOCS_DIR", "/app/docs"))


@router.get("/doc/{name}")
async def doc(name: str) -> dict:
    """Serve a whitelisted repo doc as markdown for the dashboard to render."""
    filename = _DOCS.get(name)
    if not filename:
        raise HTTPException(status_code=404, detail=f"unknown doc: {name}")
    path = _DOCS_DIR / filename
    if not path.exists():
        return {"name": name, "markdown": f"_{filename} not found — is `docs/` mounted into the container?_"}
    return {"name": name, "markdown": path.read_text(encoding="utf-8")}


@router.get("/data/checkpoint", dependencies=[Depends(_verify_key)])
async def checkpoint() -> dict:
    """Current server time + how much data exists now — your restore point."""
    return {
        "now": datetime.now(timezone.utc).isoformat(),
        "documents": len(await list_documents()),
        "queries": len(fetch_all_results(limit=100000)),
    }


@router.post("/data/purge-after", dependencies=[Depends(_verify_key)])
async def purge_after(req: PurgeRequest) -> dict:
    try:
        datetime.fromisoformat(req.after)
    except (ValueError, TypeError):
        raise HTTPException(status_code=422, detail="`after` must be an ISO-8601 timestamp")
    if req.scope not in ("both", "vectors", "queries"):
        raise HTTPException(status_code=422, detail="scope must be both|vectors|queries")

    do_vectors = req.scope in ("both", "vectors")
    do_queries = req.scope in ("both", "queries")

    vectors = await purge_points_after(req.after, dry_run=req.dry_run) if do_vectors else None
    queries = None
    if do_queries:
        queries = count_queries_after(req.after) if req.dry_run else delete_queries_after(req.after)

    return {
        "after": req.after,
        "scope": req.scope,
        "dry_run": req.dry_run,
        "vectors": vectors,
        "queries": queries,
        "note": "dry run — nothing deleted; resend with dry_run=false to apply" if req.dry_run
                else "deleted",
    }
