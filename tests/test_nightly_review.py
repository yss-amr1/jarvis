"""Final-review regressions I5: missing models / Ollama dying must not burn retry attempts; hangs and hard
crashes must count as attempts; audio transcription must not run on the event loop thread."""
import asyncio
import dataclasses
import threading

import aiohttp
import pytest

from jarvis.nightly.extract import Extracted, make_extractor
from jarvis.nightly.sources import SourceItem
from test_nightly import CFG, FakeOllama, approved, deps, items


class PartialOllama(FakeOllama):
    def __init__(self, missing):
        super().__init__()
        self.missing = set(missing)

    async def has_model(self, name):
        return name not in self.missing


async def test_missing_vision_model_skips_images_without_errors(tmp_path):
    srcs = items(tmp_path, ["image", "document"])
    d, order, _ = deps(tmp_path, srcs, ollama=PartialOllama({CFG.nightly.vision_model}))
    rep = await run(d)
    assert order == ["document"] and rep.errors == 0 and rep.done == 1
    d2, order2, _ = deps(tmp_path, srcs)              # model pulled later: image is still pending
    d2 = dataclasses.replace(d2, state=d.state, store=d.store)
    await run(d2)
    assert order2 == ["image"]


async def test_missing_embed_model_stops_without_marking(tmp_path):
    srcs = items(tmp_path, ["document"])
    d, order, _ = deps(tmp_path, srcs, ollama=PartialOllama({CFG.nightly.embed_model}))
    rep = await run(d)
    assert rep.stopped == "embedding model missing" and order == [] and d.state.counts() == {}


async def test_ollama_dying_mid_run_stops_without_burning_attempts(tmp_path):
    async def dead(item):
        raise aiohttp.ClientConnectionError("connection refused")
    srcs = items(tmp_path, ["image", "document"])
    d, _, _ = deps(tmp_path, srcs, extract=dead)
    rep = await run(d)
    assert rep.stopped == "ollama unavailable" and rep.errors == 0
    assert all(d.state.should_process(h) for h in hashes(srcs))
    for _ in range(4):
        await run(d)
    assert all(d.state.should_process(h) for h in hashes(srcs))


async def test_hanging_extractor_times_out_and_counts_as_attempt(tmp_path):
    async def hang(item):
        await asyncio.sleep(3600)
    d, _, _ = deps(tmp_path, items(tmp_path, ["image", "document"]), extract=hang)
    d = dataclasses.replace(d, item_timeout=0.05)
    rep = await run(d)
    assert rep.errors == 2


class NativeCrash(BaseException):
    """Stand-in for a process-killing crash inside a parser (not an Exception, so nothing catches it)."""


async def test_hard_crash_still_counts_as_attempt(tmp_path):
    async def crash(item):
        raise NativeCrash()
    srcs = items(tmp_path, ["image"])
    d, _, _ = deps(tmp_path, srcs, extract=crash)
    for _ in range(3):
        with pytest.raises(NativeCrash):
            await run(d)
    assert not d.state.should_process(hashes(srcs)[0])


async def test_audio_transcription_runs_off_the_event_loop(tmp_path):
    seen = []

    class Model:
        def transcribe(self, path, **kw):
            def segments():
                seen.append(threading.current_thread() is threading.main_thread())
                yield type("S", (), {"text": "hello there"})()
            return segments(), None

    class Tr:
        model = Model()

    class Oll(FakeOllama):
        async def generate(self, model, prompt, images=None, think=False, num_ctx=8192):
            return "summary"
    p = tmp_path / "a.mp3"
    p.write_bytes(b"x")
    extract = make_extractor(CFG, Oll(), lambda: Tr())
    ex = await extract(SourceItem(p, "audio", 1, 0.0))
    assert ex.text == "hello there" and seen == [False]


def hashes(srcs):
    from jarvis.nightly.sources import content_hash
    return [content_hash(s.path) for s in srcs]


async def run(d):
    from jarvis.nightly.runner import run_night
    return await run_night(approved, d)
