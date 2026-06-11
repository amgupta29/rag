"""Native faithfulness evaluator — replaces the n8n hourly workflow.

Scores logged queries for hallucination by comparing the answer against the
retrieved chunks. All the pieces (queue, judge, write-back) already existed as
backend functions; this adds the prompt, the skip logic, and the schedule.
"""

import asyncio
import json
import logging
import os
import re
from datetime import datetime, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from langchain_core.messages import HumanMessage

from app.core.llm import llm as _llm
from app.observability.log_store import fetch_eval_queue, fetch_all_results, write_eval_result

_log = logging.getLogger("rag.evaluator")

_EVAL_INTERVAL_MIN = int(os.getenv("EVAL_INTERVAL_MINUTES", "60"))
_EVAL_DAILY_HOUR   = os.getenv("EVAL_DAILY_HOUR", "")  # e.g. "3" → daily at 03:00 UTC; overrides the interval
_EVAL_ENABLED      = os.getenv("EVAL_ENABLED", "true").lower() in ("1", "true", "yes")
_EVAL_BATCH        = int(os.getenv("EVAL_BATCH", "50"))
_EVAL_PASS         = float(os.getenv("EVAL_PASS_THRESHOLD", "7"))

# Metrics scored per query, beyond faithfulness. "attribution" is the
# product-spec-critical one: is each spec tied to the correct product?
_METRICS = ("faithfulness", "relevance", "context", "attribution")

_scheduler: AsyncIOScheduler | None = None


def _ctx(documents: list[dict], with_product: bool = False) -> str:
    lines = []
    for i, d in enumerate(documents):
        prod = d.get("product_name") or d.get("source_name") or ""
        tag = f" (product: {prod})" if with_product and prod else ""
        lines.append(f"[{i + 1}]{tag} {d.get('chunk_text', '')}")
    return "\n\n".join(lines)


_JSON_TAIL = ('Respond with ONLY a JSON object, no prose:\n'
              '{"score": <0-10 integer>, "verdict": "PASS" or "FAIL", "issues": [<short strings>]}')


def schedule_desc() -> str:
    if _EVAL_DAILY_HOUR.strip():
        return f"daily at {int(_EVAL_DAILY_HOUR):02d}:00 UTC"
    return f"every {_EVAL_INTERVAL_MIN}m"


def build_faithfulness_prompt(query: str, answer: str, documents: list[dict]) -> str:
    return f"""You are a FAITHFULNESS judge for a product-knowledge assistant. Judge whether the ANSWER's claims are trustworthy given the CONTEXT:
- PRODUCT-SPECIFIC claims — what a NAMED product does, its specs, model names, numbers, features — MUST be supported by the context. Penalise heavily any that are unsupported or that contradict the context (this is the hallucination risk that matters).
- General/category background — e.g. explaining what a class of system is, or expanding a well-known acronym, to answer a general question — is acceptable even if absent from the context, provided it is correct and not contradicted by it. Do NOT penalise correct general knowledge.

QUESTION:
{query}

CONTEXT:
{_ctx(documents)}

ANSWER:
{answer}

{_JSON_TAIL.replace('<0-10 integer>', '<0-10, 10 = product claims grounded, no contradictions>')}"""


def build_relevance_prompt(query: str, answer: str, documents: list[dict]) -> str:
    return f"""You judge ANSWER RELEVANCE only — does the ANSWER directly and completely address the QUESTION? Ignore factual correctness and grounding here; penalise evasive, partial, or off-topic answers.

QUESTION:
{query}

ANSWER:
{answer}

{_JSON_TAIL.replace('<0-10 integer>', '<0-10, 10 = fully answers the question>')}"""


def build_context_prompt(query: str, answer: str, documents: list[dict]) -> str:
    return f"""You judge CONTEXT RELEVANCE (retrieval quality). Of the retrieved CONTEXT chunks, how many are actually useful for answering the QUESTION? Penalise noise and unrelated chunks.

QUESTION:
{query}

CONTEXT:
{_ctx(documents)}

{_JSON_TAIL.replace('<0-10 integer>', '<0-10, 10 = every chunk is relevant>')}"""


def build_attribution_prompt(query: str, answer: str, documents: list[dict]) -> str:
    return f"""You judge ATTRIBUTION CORRECTNESS for a product-specification assistant. Each CONTEXT chunk is labelled with the product it describes. Check that every product or specification claim in the ANSWER is attributed to the CORRECT product per the context. Penalise heavily any spec assigned to the wrong product, or an answer that blends specs from different products.

QUESTION:
{query}

CONTEXT (each chunk labelled with its product):
{_ctx(documents, with_product=True)}

ANSWER:
{answer}

{_JSON_TAIL.replace('<0-10 integer>', '<0-10, 10 = every claim correctly attributed>')}"""


_PROMPT_BUILDERS = {
    "faithfulness": build_faithfulness_prompt,
    "relevance":    build_relevance_prompt,
    "context":      build_context_prompt,
    "attribution":  build_attribution_prompt,
}


async def evaluate_row(query: str, answer: str, documents: list[dict]) -> dict:
    """Run every metric judge over one answer and combine into an overall verdict."""
    results = await asyncio.gather(
        *(judge(_PROMPT_BUILDERS[m](query, answer, documents)) for m in _METRICS)
    )
    metrics = dict(zip(_METRICS, results))
    overall_pass = all(r["verdict"] == "PASS" for r in metrics.values())
    issues = [f"{m}: {i}" for m, r in metrics.items() for i in r["issues"]]
    return {
        "metrics": metrics,
        "overall": "PASS" if overall_pass else "FAIL",
        "faithfulness_score": metrics["faithfulness"]["score"],
        "issues": "; ".join(issues),
    }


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


async def evaluate_pending(limit: int = _EVAL_BATCH, force: bool = False) -> dict:
    """Score unevaluated rows on every metric. With force=True, re-score all rows
    (e.g. to backfill metrics on rows scored before the multi-metric upgrade).
    Rows with no answer or no retrieved docs are SKIPped."""
    rows = fetch_all_results(limit) if force else fetch_eval_queue(limit)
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

        result = await evaluate_row(row.get("query", ""), answer, documents)
        write_eval_result(
            row["id"],
            result["faithfulness_score"],
            result["overall"],
            result["issues"],
            now,
            eval_metrics=json.dumps(result["metrics"]),
        )
        scored += 1

    summary = {"evaluated": scored, "skipped": skipped, "total": len(rows)}
    if rows:
        _log.info("eval pass (%s): %s", "+".join(_METRICS), summary)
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
