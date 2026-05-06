"""SQLite storage for walks, jobs, and rolling history."""
from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA = """
CREATE TABLE IF NOT EXISTS walks (
    walk_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    label TEXT
);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    walk_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL,           -- pending | running | done | error | cancelled
    prompt TEXT NOT NULL,
    python_execution INTEGER NOT NULL DEFAULT 0,
    summary TEXT,                   -- intent-level summary returned to user
    raw_result TEXT,                -- full JSON from claude -p (for debugging)
    error TEXT,
    FOREIGN KEY(walk_id) REFERENCES walks(walk_id)
);

CREATE INDEX IF NOT EXISTS idx_jobs_walk ON jobs(walk_id, created_at);
"""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, db_path: Path) -> None:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = db_path
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
        finally:
            conn.close()

    # --- walks ---

    def create_walk(self, label: str | None = None) -> str:
        walk_id = uuid.uuid4().hex
        with self._conn() as c:
            c.execute(
                "INSERT INTO walks(walk_id, created_at, label) VALUES(?,?,?)",
                (walk_id, _utcnow(), label),
            )
        return walk_id

    def walk_exists(self, walk_id: str) -> bool:
        with self._conn() as c:
            row = c.execute("SELECT 1 FROM walks WHERE walk_id=?", (walk_id,)).fetchone()
        return row is not None

    # --- jobs ---

    def create_job(self, walk_id: str, prompt: str, python_execution: bool) -> str:
        job_id = uuid.uuid4().hex
        with self._conn() as c:
            c.execute(
                """INSERT INTO jobs(job_id, walk_id, created_at, status, prompt, python_execution)
                   VALUES(?,?,?,?,?,?)""",
                (job_id, walk_id, _utcnow(), "pending", prompt, int(python_execution)),
            )
        return job_id

    def mark_running(self, job_id: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE jobs SET status='running' WHERE job_id=?", (job_id,))

    def mark_done(self, job_id: str, summary: str, raw_result: dict[str, Any]) -> None:
        with self._conn() as c:
            c.execute(
                """UPDATE jobs SET status='done', completed_at=?, summary=?, raw_result=?
                   WHERE job_id=?""",
                (_utcnow(), summary, json.dumps(raw_result), job_id),
            )

    def mark_error(self, job_id: str, error: str) -> None:
        with self._conn() as c:
            c.execute(
                "UPDATE jobs SET status='error', completed_at=?, error=? WHERE job_id=?",
                (_utcnow(), error, job_id),
            )

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        return dict(row) if row else None

    def get_walk_history(self, walk_id: str) -> list[dict[str, Any]]:
        """Returns prior jobs in this walk, oldest first, for context-passing."""
        with self._conn() as c:
            rows = c.execute(
                """SELECT job_id, created_at, status, prompt, summary, error
                   FROM jobs WHERE walk_id=? ORDER BY created_at ASC""",
                (walk_id,),
            ).fetchall()
        return [dict(r) for r in rows]
