"""Memory tools for Claude: remember a fact, search past conversations (+ the nightly RAG index)."""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Callable

RagSearch = Callable[[str, int], list[dict]]


def remember_fact(vault, fact: str) -> str:
    return "Got it, I'll remember that." if vault.append_fact(fact) else "I already remember that."


def search_memory(index, query: str, rag: RagSearch | None = None, k: int = 5) -> str:
    parts = []
    for m in index.search(query, limit=3):
        when = datetime.fromtimestamp(m.started_at).strftime("%d %b %Y")
        parts.append(f"Conversation '{m.title}' ({when}): {m.summary}")
    if rag:
        try:
            for hit in rag(query, k):
                parts.append(f"File '{hit.get('title')}' ({hit.get('source')}): {hit.get('text', '')[:500]}")
        except Exception as e:
            parts.append(f"(file index unavailable: {type(e).__name__})")
    return "\n".join(parts) if parts else "Nothing relevant found in memory."


def make_memory_tools(vault, index, rag: RagSearch | None = None) -> list:
    from claude_agent_sdk import tool

    def text(s: str) -> dict:
        return {"content": [{"type": "text", "text": s}]}

    @tool("remember", "Save a durable fact about the user (preferences, people, projects, routines) to long-term "
          "memory. Use when the user says 'remember that...' or shares something worth keeping.", {"fact": str})
    async def _remember(args):
        return text(remember_fact(vault, args["fact"]))

    @tool("memory_search", "Search long-term memory: summaries of past conversations and the user's indexed "
          "files, images and transcripts. Use before saying you don't know something personal.", {"query": str})
    async def _search(args):
        return text(await asyncio.to_thread(search_memory, index, args["query"], rag))

    return [_remember, _search]
