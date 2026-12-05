import asyncio
import dataclasses
import json
from datetime import datetime
from pathlib import Path

import pytest

from jarvis.config import load_config
from jarvis.memory.rag import RagStore, chunk_text
from jarvis.memory.vault import Vault
from jarvis.nightly.extract import Extracted, extract_document_text, parse_transcript
from jarvis.nightly.runner import Gate, NightDeps, run_night
from jarvis.nightly.sources import SourceItem
from jarvis.nightly.state import NightState

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "config.toml")


# ------------------------------------------------------------------ gate
def gate(hour=2, minute=0, plugged=True, idle=600, battery=True):
    clock = lambda: datetime(2026, 12, 1, hour, minute)  # noqa: E731
    power = (lambda: type("B", (), {"power_plugged": plugged, "percent": 80})()) if battery else (lambda: None)
    return Gate(CFG.nightly, clock=clock, power=power, idle_seconds=lambda: idle)


def test_gate_ok_inside_window():
    assert gate().ok() == (True, "ok")


def test_gate_outside_window():
    assert gate(hour=8).ok() == (False, "outside window")


def test_gate_on_battery_blocks():
    assert gate(plugged=False).ok() == (False, "on battery")


def test_gate_desktop_without_battery_is_fine():
    assert gate(battery=False).ok()[0] is True


def test_gate_user_active_blocks():
    assert gate(idle=5).ok() == (False, "user active")


# ------------------------------------------------------------------ rag
def test_chunking_overlap():
    text = "".join(chr(65 + i % 26) for i in range(2000))
    chunks = chunk_text(text, size=800, overlap=100)
    assert len(chunks) == 3 and chunks[1][:100] == chunks[0][-100:]
    assert chunk_text("short") == ["short"] and chunk_text("   ") == []


def test_rag_add_and_search_roundtrip(tmp_path):
    store = RagStore(tmp_path / "rag")
    store.add(source="C:/a/deck.pdf", kind="document", title="deck.pdf", item_hash="h1", mtime=1.0,
              chunks=["Q3 revenue grew", "Hiring plan"], vectors=[[1, 0, 0, 0], [0, 1, 0, 0]])
    store.add(source="C:/a/cat.jpg", kind="image", title="cat.jpg", item_hash="h2", mtime=1.0,
              chunks=["A grey cat on a sofa"], vectors=[[0, 0, 1, 0]])
    hits = store.search([0.9, 0.1, 0, 0], k=2)
    assert hits[0]["text"] == "Q3 revenue grew" and hits[0]["title"] == "deck.pdf"
    assert store.stats()["chunks"] == 3 and store.stats()["items"] == 2


# ------------------------------------------------------------------ extract
def test_extract_transcript_skips_tool_blocks_and_scrubs(tmp_path):
    lines = [
        {"type": "user", "message": {"role": "user", "content": "deploy with key " + "sk-ant-" + "api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ"}},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "thinking", "thinking": "secret thoughts"},
            {"type": "text", "text": "Deploying now."},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
        {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "file list"}]}},
        {"type": "summary", "summary": "x"}, "not json",
    ]
    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps(x) if isinstance(x, dict) else x for x in lines), encoding="utf-8")
    text = parse_transcript(f)
    assert "User: deploy with key [REDACTED]" in text and "Assistant: Deploying now." in text
    assert "file list" not in text and "secret thoughts" not in text and "sk-ant" not in text


def test_extract_docx_and_txt(tmp_path):
    import docx
    d = docx.Document()
    d.add_paragraph("Quarterly report for Acme.")
    d.save(tmp_path / "r.docx")
    (tmp_path / "n.md").write_text("# Notes\nBuy paint.", encoding="utf-8")
    assert "Acme" in extract_document_text(tmp_path / "r.docx")
    assert "Buy paint" in extract_document_text(tmp_path / "n.md")


# ------------------------------------------------------------------ runner
class FakeOllama:
    def __init__(self, up=True):
        self.up = up

    async def available(self):
        return self.up

    async def has_model(self, name):
        return True

    async def embed(self, model, texts):
        return [[float(len(t) % 7), 1.0, 0.0, 0.0] for t in texts]


def items(tmp_path, kinds):
    out = []
    for i, k in enumerate(kinds):
        p = tmp_path / f"f{i}.{ {'image': 'png', 'document': 'txt', 'audio': 'mp3', 'transcript': 'jsonl'}[k] }"
        p.write_text(f"content {i}", encoding="utf-8")
        out.append(SourceItem(p, k, p.stat().st_size, p.stat().st_mtime))
    return out


def deps(tmp_path, srcs, extract=None, gate_seq=None, ollama=None):
    order = []

    async def default_extract(item):
        order.append(item.kind)
        return Extracted(title=item.path.name, text=f"text of {item.path.name}", summary="summary", tags=[item.kind])
    seq = list(gate_seq or [])

    class G:
        def ok(self):
            return seq.pop(0) if seq else (True, "ok")
    slept = []

    async def sleep(s):
        slept.append(s)
    vault = Vault(tmp_path / "V")
    vault.ensure()
    d = NightDeps(ollama=ollama or FakeOllama(), store=RagStore(tmp_path / "rag"), state=NightState(tmp_path / "s.db"),
                  vault=vault, extract=extract or default_extract, gate=G(), sleep=sleep,
                  sources=lambda: srcs, status_path=tmp_path / "status.json")
    return d, order, slept


approved = dataclasses.replace(CFG, nightly=dataclasses.replace(CFG.nightly, approved=True))


async def test_runner_refuses_until_approved(tmp_path):
    d, order, _ = deps(tmp_path, items(tmp_path, ["image"]))
    rep = await run_night(CFG, d)
    assert rep.stopped == "not approved" and order == []


async def test_runner_processes_in_priority_order(tmp_path):
    d, order, _ = deps(tmp_path, items(tmp_path, ["document", "audio", "transcript", "image"]))
    rep = await run_night(approved, d)
    assert order == ["image", "transcript", "document", "audio"] and rep.done == 4
    assert d.store.stats()["items"] == 4
    assert list((tmp_path / "V" / "Media").glob("*.md")) and list((tmp_path / "V" / "ClaudeCode").glob("*.md"))


async def test_runner_skips_already_done(tmp_path):
    srcs = items(tmp_path, ["image", "document"])
    d, order, _ = deps(tmp_path, srcs)
    await run_night(approved, d)
    d2, order2, _ = deps(tmp_path, srcs)
    d2 = dataclasses.replace(d2, state=d.state, store=d.store)
    rep = await run_night(approved, d2)
    assert order2 == [] and rep.done == 0


async def test_runner_marks_failures_and_continues(tmp_path):
    async def flaky(item):
        if item.kind == "image":
            raise ValueError("corrupt image")
        return Extracted(item.path.name, "t", "s", [])
    d, _, _ = deps(tmp_path, items(tmp_path, ["image", "document"]), extract=flaky)
    rep = await run_night(approved, d)
    assert rep.errors == 1 and rep.done == 1


async def test_runner_stops_after_three_attempts(tmp_path):
    calls = []

    async def always_fail(item):
        calls.append(1)
        raise ValueError("bad")
    srcs = items(tmp_path, ["image"])
    d, _, _ = deps(tmp_path, srcs, extract=always_fail)
    for _ in range(5):
        await run_night(approved, d)
    assert len(calls) == 3


async def test_runner_exits_when_ollama_down(tmp_path):
    d, order, _ = deps(tmp_path, items(tmp_path, ["image"]), ollama=FakeOllama(up=False))
    rep = await run_night(approved, d)
    assert rep.stopped == "ollama unavailable" and order == []


async def test_runner_pauses_when_user_active_then_resumes(tmp_path):
    seq = [(False, "user active"), (False, "user active"), (True, "ok"), (True, "ok")]
    d, order, slept = deps(tmp_path, items(tmp_path, ["image", "document"]), gate_seq=seq)
    rep = await run_night(approved, d)
    assert slept == [60, 60] and rep.done == 2


async def test_runner_stops_outside_window(tmp_path):
    d, order, _ = deps(tmp_path, items(tmp_path, ["image", "document"]), gate_seq=[(True, "ok"), (False, "outside window")])
    rep = await run_night(approved, d)
    assert rep.done == 1 and rep.stopped == "outside window"


async def test_runner_writes_status_json(tmp_path):
    d, _, _ = deps(tmp_path, items(tmp_path, ["image"]))
    await run_night(approved, d)
    st = json.loads((tmp_path / "status.json").read_text(encoding="utf-8"))
    assert st["done"] == 1 and st["state"] == "finished" and "updated_at" in st


def test_rag_search_fn_returns_empty_when_ollama_down(tmp_path):
    from jarvis.memory.rag import make_rag_search
    search = make_rag_search(tmp_path / "rag", "qwen3-embedding:0.6b", base="http://127.0.0.1:9")
    assert search("anything", 3) == []
