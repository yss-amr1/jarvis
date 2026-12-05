"""Summarize a finished conversation and file it in the vault + index."""
from __future__ import annotations

import json
import logging
import re
from typing import Awaitable, Callable

log = logging.getLogger(__name__)
Ask = Callable[[str], Awaitable[str]]

SUMMARY_SYSTEM_PROMPT = (
    'You file conversation notes. Reply ONLY with JSON: {"title": "<max 8 words>", '
    '"summary": "<max 3 sentences: what was asked, what was decided or answered>"}. No prose.'
)


def _transcript(turns, limit: int = 6000) -> str:
    text = "\n".join(f"User: {u}\nAssistant: {a}" for u, a in turns)
    return text[:limit]


async def summarize_conversation(turns, ask: Ask) -> tuple[str, str]:
    try:
        raw = await ask(_transcript(turns))
        m = re.search(r"\{.*\}", raw, re.S)
        data = json.loads(m.group()) if m else {}
        title, summary = str(data.get("title", "")).strip(), str(data.get("summary", "")).strip()
        if title and summary:
            return title, summary
    except Exception as e:
        log.warning("summary failed: %s", e)
    first_user = turns[0][0] if turns else "Conversation"
    first_reply = turns[0][1] if turns else ""
    return " ".join(first_user.split()[:6]), first_reply[:300]


def make_conversation_end(vault, index, ask: Ask, responder_end=None, publish=None):
    async def on_end(conv) -> None:
        if responder_end:
            await responder_end(conv)
        if not conv.turns:
            return
        title, summary = await summarize_conversation(conv.turns, ask)
        note = vault.write_conversation(conv, title, summary)
        index.add(conv.id, conv.session_id, title, summary, conv.started_at, str(note))
        vault.daily_link(note)
        if publish:
            publish("memory", what="conversation", title=title)
    return on_end
