"""Which files the nightly indexer has processed (resumable across nights)."""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

MAX_ATTEMPTS = 3


class NightState:
    def __init__(self, db: Path) -> None:
        db.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db))
        self.db.execute("CREATE TABLE IF NOT EXISTS items(hash TEXT PRIMARY KEY, path TEXT, status TEXT, "
                        "attempts INTEGER DEFAULT 0, error TEXT, processed_at REAL)")

    def should_process(self, h: str) -> bool:
        row = self.db.execute("SELECT status, attempts FROM items WHERE hash = ?", (h,)).fetchone()
        return row is None or (row[0] != "done" and row[1] < MAX_ATTEMPTS)

    def mark_done(self, h: str, path: Path) -> None:
        with self.db:
            self.db.execute("INSERT INTO items(hash, path, status, attempts, processed_at) VALUES (?,?,?,0,?) "
                            "ON CONFLICT(hash) DO UPDATE SET status='done', path=excluded.path, error=NULL, "
                            "processed_at=excluded.processed_at", (h, str(path), "done", time.time()))

    def mark_started(self, h: str, path: Path) -> None:
        """Count the attempt *before* working on it, so a hard crash or hang still uses up an attempt."""
        with self.db:
            self.db.execute("INSERT INTO items(hash, path, status, attempts, processed_at) VALUES (?,?,'started',1,?) "
                            "ON CONFLICT(hash) DO UPDATE SET status='started', attempts=attempts+1, "
                            "processed_at=excluded.processed_at", (h, str(path), time.time()))

    def unmark_started(self, h: str) -> None:
        """Give the attempt back (the failure wasn't the file's fault, e.g. Ollama went away)."""
        with self.db:
            self.db.execute("UPDATE items SET status='pending', attempts=MAX(attempts-1, 0) WHERE hash = ?", (h,))

    def mark_error(self, h: str, path: Path, error: str) -> None:
        with self.db:
            self.db.execute("INSERT INTO items(hash, path, status, attempts, error, processed_at) "
                            "VALUES (?,?,'error',1,?,?) ON CONFLICT(hash) DO UPDATE SET status='error', "
                            "error=excluded.error, processed_at=excluded.processed_at",
                            (h, str(path), error[:500], time.time()))

    def counts(self) -> dict:
        return dict(self.db.execute("SELECT status, COUNT(*) FROM items GROUP BY status").fetchall())
