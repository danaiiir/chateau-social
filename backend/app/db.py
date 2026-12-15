"""Postgres + pgvector access.

Step 3 only needs: connect, enable the `vector` extension, create the `runs` table.
Knowledge-base chunks (embeddings) are added in Step 5.
"""
from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Any, Iterator

from .config import settings

log = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS runs (
    id          TEXT PRIMARY KEY,
    status      TEXT NOT NULL,
    month       TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    result      JSONB
);
-- run ids are 12-character codes, not UUIDs (fixes tables created by the first version)
ALTER TABLE runs ALTER COLUMN id TYPE TEXT;

CREATE TABLE IF NOT EXISTS kb_chunks (
    id            SERIAL PRIMARY KEY,
    source_id     TEXT NOT NULL,
    section       TEXT NOT NULL,
    content       TEXT NOT NULL,
    content_hash  TEXT NOT NULL UNIQUE,
    embedding     vector(768) NOT NULL
);
"""


@contextmanager
def get_conn() -> Iterator[Any]:
    import psycopg  # imported here so the rest of the app works without a DB driver

    conn = psycopg.connect(settings.database_url, connect_timeout=3)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(SCHEMA_SQL)
    log.info("Database schema ready")


def check_db() -> dict:
    """Used by /api/health. Never raises."""
    try:
        with get_conn() as conn:
            pg = conn.execute("SELECT version()").fetchone()[0].split(",")[0]
            vec = conn.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'").fetchone()
        return {"ok": True, "postgres": pg, "pgvector": vec[0] if vec else None}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc).splitlines()[0]}


def save_run(run_id: str, status: str, result: dict, month: str | None = None) -> bool:
    """Store a run result. Returns False (and logs) if the DB is not reachable."""
    try:
        with get_conn() as conn:
            conn.execute(
                """INSERT INTO runs (id, status, month, result) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (id) DO UPDATE SET status = EXCLUDED.status, result = EXCLUDED.result""",
                (run_id, status, month, json.dumps(result)),
            )
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not save run %s: %s", run_id, exc)
        return False


def get_run(run_id: str) -> dict | None:
    with get_conn() as conn:
        row = conn.execute("SELECT result FROM runs WHERE id = %s", (run_id,)).fetchone()
    return row[0] if row else None


def list_runs(limit: int = 20) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, status, month, created_at FROM runs ORDER BY created_at DESC LIMIT %s", (limit,)
        ).fetchall()
    return [{"run_id": r[0], "status": r[1], "month": r[2],
             "created_at": r[3].isoformat()} for r in rows]


def approved_photos(exclude_run_id: str | None = None) -> dict[str, str]:
    """sha256 of every photo used in an APPROVED post of another run -> where it was used."""
    with get_conn() as conn:
        rows = conn.execute("SELECT id, month, result FROM runs WHERE status <> 'processing'").fetchall()
    used: dict[str, str] = {}
    for run_id, month, result in rows:
        if run_id == exclude_run_id or not result:
            continue
        photos = {p["photo_id"]: p for p in (result.get("analysis") or {}).get("photos", [])}
        for post in (result.get("plan") or {}).get("posts", []):
            sha = ((photos.get(post.get("photo_id")) or {}).get("quality") or {}).get("sha256")
            if post.get("approved") and sha:
                used[sha] = f"{month} plan, post {post.get('order')}"
    return used
