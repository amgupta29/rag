"""Native faithfulness evaluator — replaces the n8n hourly workflow.

Scores logged queries for hallucination by comparing the answer against the
retrieved chunks. All the pieces (queue, judge, write-back) already existed as
backend functions; this adds the prompt, the skip logic, and the schedule.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from langchain_core.messages import HumanMessage

from app.core.llm import llm as _llm
from app.observability.log_store import fetch_eval_queue, write_eval_result

_log = logging.getLogger("rag.evaluator")

_EVAL_INTERVAL_MIN = int(os.getenv("EVAL_INTERVAL_MINUTES", "60"))
_EVAL_DAILY_HOUR   = os.getenv("EVAL_DAILY_HOUR", "")  # e.g. "3" → daily at 03:00 UTC; overrides the interval
_EVAL_ENABLED      = os.getenv("EVAL_ENABLED", "true").lower() in ("1", "true", "yes")
_EVAL_BATCH        = int(os.getenv("EVAL_BATCH", "50"))

_scheduler: AsyncIOScheduler | None = None


def schedule_desc() -> str:
    if _EVAL_DAILY_HOUR.strip():
        return f"daily at {int(_EVAL_DAILY_HOUR):02d}:00 UTC"
    return f"every {_EVAL_INTERVAL_MIN}m"


def build_faithfulness_prompt(query: str, answer: str, documents: list[dict]) -> str:
    context = "\n\n".join(
        f"[{i + 1}] {d.get('chunk_text', '')}" for i, d in enumerate(documents)
    )
    return f"""You are a strict faithfulness judge for a RAG system. Decide whether the ANSWER is fully supported by the retrieved CONTEXT. Penalise any claim not grounded in the context, even if it is true in general.

QUESTION:
{query}

CONTEXT:
{context}

ANSWER:
{answer}

Respond with ONLY a JSON object, no prose:
{{"score": <0-10 integer, 10 = fully grounded>, "verdict": "PASS" or "FAIL", "issues": [<short strings naming any ungrounded or contradicted claims>]}}"""


async def judge(prompt: str) -> dict:
    """Run the LLM judge and parse its JSON verdict. Shared with the /judge endpoint."""
    result = await _llm.ainvoke([HumanMessage(content=prompt)])
    raw = result.content if hasattr(result, "content") else str(result)
    try:
        match = re.search(r"\{[\s\S]*\}", raw)
        parsed = json.loads(match.group()) if match else {}
        return {
            "score":   float(parsed.get("score", 5)),
            "verdict": str(parsed.get("verdict", "FAIL")),
            "issues":  list(parsed.get("issues", [])),
        }
    except Exception:
        return {"score": 5.0, "verdict": "FAIL", "issues": ["Judge response parse failed"]}


async def evaluate_pending(limit: int = _EVAL_BATCH) -> dict:
    """Score every unevaluated row. Rows with no answer or no retrieved docs are SKIPped."""
    rows = fetch_eval_queue(limit)
    scored = skipped = 0
    for row in rows:
        now = datetime.now(timezone.utc).isoformat()
        answer = (row.get("answer") or "").strip()
        try:
            documents = json.loads(row.get("documents_json") or "[]")
        except json.JSONDecodeError:
            documents = []

        if not answer or not documents:
            write_eval_result(row["id"], None, "SKIP", "no answer or no retrieved context", now)
            skipped += 1
            continue

        verdict = await judge(build_faithfulness_prompt(row.get("query", ""), answer, documents))
        write_eval_result(
            row["id"], verdict["score"], verdict["verdict"], "; ".join(verdict["issues"]), now
        )
        scored += 1

    summary = {"evaluated": scored, "skipped": skipped, "total": len(rows)}
    if rows:
        _log.info("faithfulness eval pass: %s", summary)
    return summary


def start_scheduler() -> None:
    global _scheduler
    if not _EVAL_ENABLED:
        _log.info("faithfulness evaluator disabled (EVAL_ENABLED=false)")
        return
    if _scheduler is not None:
        return
    _scheduler = AsyncIOScheduler(timezone="UTC")
    if _EVAL_DAILY_HOUR.strip():
        trigger_args = {"trigger": "cron", "hour": int(_EVAL_DAILY_HOUR), "minute": 0}
    else:
        trigger_args = {"trigger": "interval", "minutes": _EVAL_INTERVAL_MIN}
    _scheduler.add_job(
        evaluate_pending,
        id="faithfulness_eval",
        max_instances=1,
        coalesce=True,
        **trigger_args,
    )
    _scheduler.start()
    _log.info("faithfulness evaluator scheduled %s", schedule_desc())


def stop_scheduler() -> None:
    global _scheduler
    if _scheduler is not None:
        _scheduler.shutdown(wait=False)
        _scheduler = None
