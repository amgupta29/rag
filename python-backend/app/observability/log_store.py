"""
Lightweight SQLite-backed store for RAG query logs and faithfulness eval scores.

Endpoints that use this:
  POST /log-query      — called by n8n proxy after every live query
  GET  /eval-queue     — called by n8n eval workflow to fetch unevaluated rows
  PATCH /eval-result/{id} — called by n8n eval workflow to write scores back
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
) -> bool:
    with _connect() as conn:
        cur = conn.execute(
            """
            UPDATE query_log
            SET eval_score = ?, eval_verdict = ?, eval_issues = ?, eval_at = ?
            WHERE id = ?
            """,
            (eval_score, eval_verdict, eval_issues, eval_at, row_id),
        )
        conn.commit()
    return cur.rowcount > 0


def fetch_all_results(limit: int = 200) -> list[dict]:
    with _connect() as conn:
        rows = conn.execute(
            "SELECT * FROM query_log ORDER BY queried_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]
