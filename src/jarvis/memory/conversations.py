"""Searchable index of past conversations (sqlite FTS5) for recall."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ConvMatch:
    conversation_id: str
    session_id: str | None
    title: str
    summary: str
    started_at: float
    note_path: str
    score: float = 0.0


class ConversationIndex:
    def __init__(self, db: Path) -> None:
        db.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(db), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS conversations(conversation_id TEXT PRIMARY KEY, session_id TEXT,
                title TEXT, summary TEXT, started_at REAL, note_path TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS conv_fts USING fts5(conversation_id UNINDEXED, title, summary);
        """)

    def add(self, conversation_id: str, session_id: str | None, title: str, summary: str,
            started_at: float, note_path: str) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO conversations VALUES (?,?,?,?,?,?)",
                            (conversation_id, session_id, title, summary, started_at, note_path))
            self.db.execute("DELETE FROM conv_fts WHERE conversation_id = ?", (conversation_id,))
            self.db.execute("INSERT INTO conv_fts VALUES (?,?,?)", (conversation_id, title, summary))

    def search(self, query: str, limit: int = 3) -> list[ConvMatch]:
        words = [w for w in re.findall(r"\w+", query.lower()) if len(w) >= 2 and w not in _STOP]
        if not words:
            return []
        fts = " OR ".join(f'"{w}"' for w in words)
        rows = self.db.execute(
            "SELECT c.conversation_id, c.session_id, c.title, c.summary, c.started_at, c.note_path, "
            "bm25(conv_fts, 0, 3.0, 1.0) AS s FROM conv_fts JOIN conversations c USING(conversation_id) "
            "WHERE conv_fts MATCH ? ORDER BY s LIMIT ?", (fts, limit)).fetchall()
        return [ConvMatch(*r[:6], score=-r[6]) for r in rows]

    def recent(self, n: int = 10) -> list[ConvMatch]:
        rows = self.db.execute("SELECT conversation_id, session_id, title, summary, started_at, note_path "
                               "FROM conversations ORDER BY started_at DESC LIMIT ?", (n,)).fetchall()
        return [ConvMatch(*r) for r in rows]


_STOP = {"the", "a", "an", "my", "our", "about", "on", "of", "to", "and", "for", "we", "it", "that", "this", "is"}
