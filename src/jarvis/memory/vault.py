"""Obsidian vault as Jarvis's human-readable memory (plain Markdown files)."""
from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import Path

ABOUT_HEADER = "# About Me\n\nThings Jarvis has learned about you. Edit or delete lines freely.\n\n"
FOLDERS = ("Conversations", "Media", "Daily", "ClaudeCode")


def safe_name(text: str, limit: int = 60) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", text)
    s = re.sub(r"\s+", " ", s).strip(" .")
    return s[:limit].strip() or "Untitled"


class Vault:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.about_path = root / "About Me.md"

    def ensure(self) -> None:
        for d in FOLDERS:
            (self.root / d).mkdir(parents=True, exist_ok=True)
        if not self.about_path.exists():
            self.about_path.write_text(ABOUT_HEADER, encoding="utf-8")

    def write_conversation(self, conv, title: str, summary: str) -> Path:
        started = datetime.fromtimestamp(conv.started_at)
        path = self.root / "Conversations" / f"{started:%Y-%m-%d %H%M} - {safe_name(title)}.md"
        models = ", ".join(dict.fromkeys(getattr(conv, "models", []) or []))
        lines = ["---", f"session_id: {conv.session_id or ''}", f"conversation_id: {conv.id}",
                 f"date: {started.isoformat(timespec='minutes')}", f"models: [{models}]",
                 "tags: [jarvis/conversation]", "---", "", f"# {title}", "", summary, "", "## Transcript", ""]
        for user, reply in conv.turns:
            lines += [f"**You:** {user}", "", f"**Jarvis:** {reply}", ""]
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    def _facts(self) -> list[str]:
        try:
            text = self.about_path.read_text(encoding="utf-8")
        except OSError:
            return []
        return [ln for ln in text.splitlines() if ln.startswith("- ")]

    def append_fact(self, fact: str) -> bool:
        fact = re.sub(r"\s+", " ", fact).strip()
        if not fact:
            return False
        known = {re.sub(r"\s*_\(\d{4}-\d{2}-\d{2}\)_$", "", f[2:]).strip().lower() for f in self._facts()}
        if fact.lower() in known:
            return False
        self.ensure()
        with self.about_path.open("a", encoding="utf-8") as f:
            f.write(f"- {fact} _({time.strftime('%Y-%m-%d')})_\n")
        return True

    def about_me(self, max_chars: int = 1500) -> str:
        out: list[str] = []
        size = 0
        for line in reversed(self._facts()):  # newest first, then restore order
            if size + len(line) + 1 > max_chars:
                break
            out.append(line)
            size += len(line) + 1
        return "\n".join(reversed(out))

    def daily_link(self, note: Path) -> None:
        daily = self.root / "Daily" / f"{time.strftime('%Y-%m-%d')}.md"
        daily.parent.mkdir(parents=True, exist_ok=True)
        if not daily.exists():
            daily.write_text(f"# {time.strftime('%A %d %B %Y')}\n\n", encoding="utf-8")
        with daily.open("a", encoding="utf-8") as f:
            f.write(f"- {time.strftime('%H:%M')} [[{note.stem}]]\n")

    def write_media_note(self, item, ex) -> Path:
        folder = "ClaudeCode" if item.kind == "transcript" else "Media"
        path = self.root / folder / f"{safe_name(item.path.stem)} ({item.kind}).md"
        tags = ", ".join(["jarvis/" + item.kind, *[t for t in ex.tags if t != item.kind]])
        uri = item.path.as_uri() if item.path.is_absolute() else str(item.path)
        body = ["---", f"source: {item.path}", f"kind: {item.kind}",
                f"indexed: {datetime.now().isoformat(timespec='minutes')}", f"tags: [{tags}]", "---", "",
                f"# {ex.title}", "", ex.summary, "", f"[Open original]({uri})", ""]
        if item.kind != "image" and ex.text:
            body += ["## Extract", "", ex.text[:4000], ""]
        path.write_text("\n".join(body), encoding="utf-8")
        return path
