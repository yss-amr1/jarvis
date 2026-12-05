import json
import time

import pytest

from jarvis.assistant import Conversation
from jarvis.memory.conversations import ConversationIndex
from jarvis.memory.recall import parse_recall
from jarvis.memory.summarize import make_conversation_end, summarize_conversation
from jarvis.memory.vault import Vault


def conv(turns=(("plan the Q3 slides", "Sure, here's an outline."),), session="s-1"):
    c = Conversation(session_id=session)
    c.turns = list(turns)
    c.models = ["claude-sonnet-5-5"]
    return c


def test_vault_ensure_creates_structure(tmp_path):
    v = Vault(tmp_path / "Vault")
    v.ensure()
    for d in ("Conversations", "Media", "Daily", "ClaudeCode"):
        assert (tmp_path / "Vault" / d).is_dir()
    assert (tmp_path / "Vault" / "About Me.md").exists()


def test_write_conversation_frontmatter_and_safe_filename(tmp_path):
    v = Vault(tmp_path)
    v.ensure()
    p = v.write_conversation(conv(), 'Q3: slides/plan? "final"', "We outlined the Q3 deck.")
    assert p.parent.name == "Conversations" and not set(':?/"') & set(p.name)
    text = p.read_text(encoding="utf-8")
    assert text.startswith("---\n") and "session_id: s-1" in text and "jarvis/conversation" in text
    assert "We outlined the Q3 deck." in text and "plan the Q3 slides" in text


def test_append_fact_dedups_and_about_me_truncates(tmp_path):
    v = Vault(tmp_path)
    v.ensure()
    assert v.append_fact("Prefers metric units") is True
    assert v.append_fact("prefers metric units") is False
    for i in range(100):
        v.append_fact(f"fact number {i} " + "x" * 30)
    about = v.about_me(max_chars=300)
    assert len(about) <= 300 and "fact number 99" in about


def test_daily_link(tmp_path):
    v = Vault(tmp_path)
    v.ensure()
    p = v.write_conversation(conv(), "Slides", "s")
    v.daily_link(p)
    daily = (tmp_path / "Daily" / f"{time.strftime('%Y-%m-%d')}.md").read_text(encoding="utf-8")
    assert f"[[{p.stem}]]" in daily


def test_index_search_ranks_by_relevance(tmp_path):
    ix = ConversationIndex(tmp_path / "c.db")
    ix.add("a", "s-a", "Q3 slides outline", "We planned the Q3 slides for the board.", 1.0, "a.md")
    ix.add("b", "s-b", "Holiday in Spain", "Flights and hotels for Seville.", 2.0, "b.md")
    ix.add("c", "s-c", "Slides font choice", "Picked a font.", 3.0, "c.md")
    hits = ix.search("the Q3 slides")
    assert hits[0].conversation_id == "a" and {h.conversation_id for h in hits} >= {"a", "c"}
    assert ix.search("quantum chromodynamics") == []


def test_index_recent_and_replace(tmp_path):
    ix = ConversationIndex(tmp_path / "c.db")
    ix.add("a", "s1", "One", "x", 1.0, "a.md")
    ix.add("b", "s2", "Two", "y", 2.0, "b.md")
    ix.add("a", "s1", "One (updated)", "x", 1.0, "a.md")
    assert [m.title for m in ix.recent(5)] == ["Two", "One (updated)"]


@pytest.mark.parametrize("text,topic", [
    ("let's go back to the conversation about the slides", "the slides"),
    ("Continue the conversation about my trip to Spain.", "my trip to Spain"),
    ("resume our chat about the budget", "the budget"),
    ("recall the discussion on solar panels", "solar panels"),
    ("pick up the conversation regarding the API design", "the API design"),
    ("what were we saying about the garden?", "the garden"),
    ("let's continue where we left off", "__last__"),
    ("continue our last conversation", "__last__"),
])
def test_parse_recall_variants(text, topic):
    assert parse_recall(text) == topic


@pytest.mark.parametrize("text", ["what's the weather", "continue playing music", "recall that I like tea"])
def test_parse_recall_negative(text):
    assert parse_recall(text) is None


async def test_summarize_parses_json_and_falls_back():
    async def good(prompt):
        return '{"title": "Q3 slides", "summary": "Outlined the deck."}'

    async def bad(prompt):
        raise RuntimeError("down")
    assert await summarize_conversation(conv().turns, good) == ("Q3 slides", "Outlined the deck.")
    title, summary = await summarize_conversation(conv().turns, bad)
    assert title == "plan the Q3 slides" and summary.startswith("Sure")


async def test_conversation_end_writes_note_and_index(tmp_path):
    v = Vault(tmp_path / "V")
    v.ensure()
    ix = ConversationIndex(tmp_path / "c.db")
    ended = []

    async def responder_end(c):
        ended.append(c.id)

    async def ask(prompt):
        return json.dumps({"title": "Q3 slides", "summary": "Outlined the deck."})
    from jarvis.events import EventBus
    bus = EventBus()
    q = bus.subscribe()
    handler = make_conversation_end(v, ix, ask, responder_end, bus.publish)
    c = conv()
    await handler(c)
    assert ended == [c.id]
    hit = ix.search("slides")[0]
    assert q.get_nowait()["kind"] == "memory"
    assert hit.session_id == "s-1" and (tmp_path / "V" / "Conversations").glob("*Q3 slides.md")


def test_memory_tool_functions(tmp_path):
    from jarvis.memory.tools import remember_fact, search_memory
    v = Vault(tmp_path / "V")
    v.ensure()
    ix = ConversationIndex(tmp_path / "c.db")
    ix.add("a", "s-a", "Q3 slides outline", "We planned the Q3 slides.", time.time(), "a.md")
    assert "remember" in remember_fact(v, "Has a cat named Miso").lower()
    assert "already" in remember_fact(v, "has a cat named miso").lower()
    out = search_memory(ix, "slides")
    assert "Q3 slides outline" in out and "We planned" in out
    assert "nothing" in search_memory(ix, "volcano").lower()
    out = search_memory(ix, "slides", rag=lambda q, k: [{"title": "deck.pdf", "text": "Q3 revenue slide", "source": "C:/x/deck.pdf"}])
    assert "deck.pdf" in out
