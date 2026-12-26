"""Job storage in SQLite."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id          TEXT PRIMARY KEY,
    url         TEXT NOT NULL,
    quality     TEXT NOT NULL,
    status      TEXT NOT NULL,
    title       TEXT,
    thumbnail   TEXT,
    duration    INTEGER,
    percent     REAL NOT NULL DEFAULT 0,
    downloaded  INTEGER NOT NULL DEFAULT 0,
    total       INTEGER,
    filename    TEXT,
    size        INTEGER,
    error       TEXT,
    created_at  REAL NOT NULL,
    finished_at REAL
);
CREATE INDEX IF NOT EXISTS jobs_created ON jobs (created_at DESC);
"""

COLUMNS = (
    "id",
    "url",
    "quality",
    "status",
    "title",
    "thumbnail",
    "duration",
    "percent",
    "downloaded",
    "total",
    "filename",
    "size",
    "error",
    "created_at",
    "finished_at",
)


class Database:
    """All calls are short and come from the event loop thread, so one connection is enough."""

    def __init__(self, path: Path) -> None:
        # The connection is opened in one thread and used in another under some test runners.
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        self._db.close()

    def insert(self, job: dict[str, Any]) -> None:
        marks = ", ".join("?" for _ in COLUMNS)
        self._db.execute(
            f"INSERT INTO jobs ({', '.join(COLUMNS)}) VALUES ({marks})",  # noqa: S608
            [job[column] for column in COLUMNS],
        )

    def update(self, job_id: str, **changes: Any) -> None:
        if unknown := set(changes) - set(COLUMNS):
            raise ValueError(f"unknown columns: {unknown}")
        assignments = ", ".join(f"{column} = ?" for column in changes)
        self._db.execute(
            f"UPDATE jobs SET {assignments} WHERE id = ?",  # noqa: S608
            [*changes.values(), job_id],
        )

    def get(self, job_id: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return dict(row) if row else None

    def all(self) -> list[dict[str, Any]]:
        """Every job, newest first."""
        rows = self._db.execute("SELECT * FROM jobs ORDER BY created_at DESC, rowid DESC")
        return [dict(row) for row in rows]

    def delete(self, job_id: str) -> None:
        self._db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
