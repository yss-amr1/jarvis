"""The nightly job: gated (time window, AC power, user idle), resumable, local-only."""
from __future__ import annotations

import asyncio
import json

import aiohttp
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from jarvis.memory.rag import chunk_text
from jarvis.nightly.sources import content_hash

log = logging.getLogger("jarvis.nightly")
PRIORITY = {"image": 0, "transcript": 1, "document": 2, "audio": 3}


def get_idle_seconds() -> float:
    import ctypes

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    return ((ctypes.windll.kernel32.GetTickCount() - lii.dwTime) & 0xFFFFFFFF) / 1000.0


def _battery():
    import psutil
    return psutil.sensors_battery()


class Gate:
    def __init__(self, nightly_cfg, clock: Callable[[], datetime] = datetime.now,
                 power: Callable[[], Any] = _battery, idle_seconds: Callable[[], float] = get_idle_seconds) -> None:
        self.n, self.clock, self.power, self.idle = nightly_cfg, clock, power, idle_seconds

    def _in_window(self) -> bool:
        now = self.clock().strftime("%H:%M")
        start, end = self.n.start, self.n.end
        return start <= now < end if start <= end else (now >= start or now < end)

    def ok(self) -> tuple[bool, str]:
        if not self._in_window():
            return False, "outside window"
        b = self.power()
        if self.n.require_ac and b is not None and not b.power_plugged:
            return False, "on battery"
        if self.idle() < self.n.idle_seconds:
            return False, "user active"
        return True, "ok"


class _AlwaysOpen:
    def ok(self):
        return True, "ok"


@dataclass
class NightDeps:
    ollama: Any
    store: Any
    state: Any
    vault: Any
    extract: Callable[[Any], Awaitable[Any]]
    gate: Any
    sleep: Callable[[float], Awaitable[None]]
    sources: Callable[[], list]
    status_path: Path
    force: bool = False  # bypass the approval switch (only for explicit --source test folders)
    item_timeout: float = 900.0  # seconds per file before it counts as a failed attempt


@dataclass
class RunReport:
    done: int = 0
    errors: int = 0
    skipped: int = 0
    total: int = 0
    stopped: str | None = None
    started: float = field(default_factory=time.time)


def _status(deps: NightDeps, rep: RunReport, state: str, current: str | None = None) -> None:
    data = {"state": state, "done": rep.done, "errors": rep.errors, "skipped": rep.skipped, "total": rep.total,
            "current": current, "stopped": rep.stopped, "started_at": rep.started, "updated_at": time.time()}
    try:
        deps.status_path.parent.mkdir(parents=True, exist_ok=True)
        deps.status_path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass


async def run_night(cfg, deps: NightDeps, limit: int | None = None) -> RunReport:
    rep = RunReport()
    if not cfg.nightly.approved and not deps.force:
        rep.stopped = "not approved"
        _status(deps, rep, "not approved")
        log.warning("nightly indexing not approved yet: review the dry run, then set [nightly] approved = true")
        return rep
    if not await deps.ollama.available():
        rep.stopped = "ollama unavailable"
        _status(deps, rep, "ollama unavailable")
        log.warning("Ollama is not running; will try again next night")
        return rep

    n = cfg.nightly
    if not await deps.ollama.has_model(n.embed_model):
        rep.stopped = "embedding model missing"
        _status(deps, rep, f"stopped: run 'ollama pull {n.embed_model}'")
        log.warning("embedding model %s missing; nothing indexed", n.embed_model)
        return rep
    skip_kinds = set()
    if not await deps.ollama.has_model(n.vision_model):
        skip_kinds.add("image")
        log.warning("vision model %s missing; skipping images tonight", n.vision_model)
    if not await deps.ollama.has_model(n.text_model):
        skip_kinds |= {"document", "transcript", "audio"}
        log.warning("text model %s missing; skipping documents, transcripts and audio", n.text_model)
    all_items = list(deps.sources())
    items = sorted((it for it in all_items if it.kind not in skip_kinds),
                   key=lambda it: (PRIORITY.get(it.kind, 9), str(it.path)))
    rep.skipped += len(all_items) - len(items)
    rep.total = len(all_items)
    _status(deps, rep, "running")
    for item in items:
        if limit is not None and rep.done >= limit:
            break
        while True:
            ok, reason = deps.gate.ok()
            if ok:
                break
            if reason == "user active":
                _status(deps, rep, "paused (you're using the PC)")
                await deps.sleep(60)
                continue
            rep.stopped = reason
            _status(deps, rep, f"stopped: {reason}")
            return rep
        try:
            h = await asyncio.to_thread(content_hash, item.path)
        except OSError as e:
            log.warning("cannot read %s: %s", item.path, e)
            rep.errors += 1
            continue
        if not deps.state.should_process(h):
            rep.skipped += 1
            continue
        _status(deps, rep, "running", item.path.name)
        deps.state.mark_started(h, item.path)
        try:
            ex = await asyncio.wait_for(deps.extract(item), deps.item_timeout)
            chunks = chunk_text(ex.text) or [ex.summary or item.path.name]
            vectors = await deps.ollama.embed(cfg.nightly.embed_model, chunks)
            deps.store.add(source=str(item.path), kind=item.kind, title=ex.title, item_hash=h, mtime=item.mtime,
                           chunks=chunks, vectors=vectors)
            deps.vault.write_media_note(item, ex)
            deps.state.mark_done(h, item.path)
            rep.done += 1
            log.info("indexed %s", item.path)
        except (aiohttp.ClientConnectionError, ConnectionError) as e:
            deps.state.unmark_started(h)  # Ollama went away: not this file's fault
            rep.stopped = "ollama unavailable"
            _status(deps, rep, "stopped: Ollama unavailable")
            log.warning("lost connection to Ollama (%s); stopping for tonight", e)
            return rep
        except Exception as e:
            log.warning("failed %s: %s", item.path, e or type(e).__name__)
            deps.state.mark_error(h, item.path, f"{type(e).__name__}: {e}")
            rep.errors += 1
    rep.stopped = rep.stopped or "finished"
    _status(deps, rep, "finished")
    return rep


def build_deps(cfg, source_override: Path | None = None, ignore_gate: bool = False) -> NightDeps:
    from jarvis.memory.rag import RagStore
    from jarvis.memory.vault import Vault
    from jarvis.nightly.extract import make_extractor
    from jarvis.nightly.ollama import OllamaClient
    from jarvis.nightly.sources import iter_sources
    from jarvis.nightly.state import NightState
    from jarvis.stt import Transcriber

    ollama = OllamaClient()
    vault = Vault(cfg.paths.vault)
    vault.ensure()
    if source_override:
        import dataclasses
        n = dataclasses.replace(cfg.nightly, sources=(source_override,), exclude_paths=())
        src_cfg = dataclasses.replace(cfg, nightly=n)
    else:
        src_cfg = cfg
    return NightDeps(
        ollama=ollama, store=RagStore(cfg.paths.data / "rag"), state=NightState(cfg.paths.data / "nightly.db"),
        vault=vault,
        extract=make_extractor(cfg, ollama, lambda: Transcriber(cfg.stt.model, cfg.stt.compute_type,
                                                                cfg.paths.models)),
        gate=_AlwaysOpen() if ignore_gate else Gate(cfg.nightly), sleep=asyncio.sleep,
        sources=lambda: list(iter_sources(src_cfg)), status_path=cfg.paths.data / "nightly_status.json",
        force=source_override is not None)


def main(cfg, limit: int | None = None, ignore_gate: bool = False, source: Path | None = None) -> int:
    cfg.paths.logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=cfg.paths.logs / "nightly.log", level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", encoding="utf-8")
    try:
        import psutil
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass
    rep = asyncio.run(run_night(cfg, build_deps(cfg, source, ignore_gate), limit))
    print(f"done={rep.done} errors={rep.errors} skipped={rep.skipped} total={rep.total} stopped={rep.stopped}")
    return 0
