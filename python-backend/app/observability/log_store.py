"""
Lightweight SQLite-backed store for RAG query logs and faithfulness eval scores.

Endpoints / callers that use this:
  /invoke              — logs every query as a background task
  GET  /eval-queue     — the faithfulness evaluator fetches unevaluated rows
  PATCH /eval-result/{id} — the evaluator writes scores back
  GET  /eval-results   — diagnostic: all rows with scores
"""

import os
import sqlite3
import uuid
from pathlib import Path

_DB_PATH = os.getenv("LOG_DB_PATH", "/app/data/query_log.db")


def _connect() -> sqlite3.Connection:
    Path(_DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS query_log (
                id            TEXT PRIMARY KEY,
                query         TEXT NOT NULL,
                answer        TEXT DEFAULT '',
                documents_json TEXT DEFAULT '[]',
                source_id     TEXT DEFAULT '',
                session_id    TEXT DEFAULT '',
                run_id        TEXT DEFAULT '',
                queried_at    TEXT DEFAULT '',
                eval_score    REAL,
                eval_verdict  TEXT DEFAULT '',
                eval_issues   TEXT DEFAULT '',
                eval_at       TEXT DEFAULT ''
            )
        """)
        # Migration: per-metric eval scores (faithfulness/relevance/context/attribution) as JSON.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(query_log)").fetchall()}
        if "eval_metrics" not in cols:
            conn.execute("ALTER TABLE query_log ADD COLUMN eval_metrics TEXT DEFAULT ''")
        conn.commit()


def insert_query(data: dict) -> str:
    row_id = str(uuid.uuid4())
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO query_log
              (id, query, answer, documents_json, source_id, session_id, run_id, queried_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_id,
                data.get("query", ""),
                data.get("answer", ""),
                data.get("documents_json", "[]"),
                data.get("source_id", ""),
                data.get("session_id", ""),
                data.get("run_id", ""),
                data.get("queried_at", ""),
            ),
        )
        conn.commit()
    return row_id


def fetch_eval_queue(limit: int = 50) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM query_log
            WHERE eval_verdict IS NULL OR eval_verdict = ''
            ORDER BY queried_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def write_eval_result(
    row_id: str,
    eval_score: float | None,
    eval_verdict: str,
    eval_issues: str,
    eval_at: str,
    eval_metrics: str = "",
) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE query_log
            SET eval_score = ?, eval_verdict = ?, eval_issues = ?, eval_at = ?, eval_metrics = ?
            WHERE id = ?
            """,
            (eval_score, eval_verdict, eval_issues, eval_at, eval_metrics, row_id),
        )
        conn.commit()
    return cur.rowcount > 0


def fetch_all_results(limit: int = 200) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM query_log ORDER BY queried_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def count_queries_after(ts: str) -> int:
    with _connect() as conn:
        (n,) = conn.execute(
            "SELECT COUNT(*) FROM query_log WHERE queried_at > ?", (ts,)
        ).fetchone()
    return n


def delete_queries_after(ts: str) -> int:
    with _connect() as conn:
        cur = conn.execute("DELETE FROM query_log WHERE queried_at > ?", (ts,))
        conn.commit()
    return cur.rowcount
