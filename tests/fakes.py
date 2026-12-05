"""Test doubles for the voice pipeline (no audio hardware)."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import numpy as np

FRAME = 1280


def frame(value: int = 0) -> np.ndarray:
    return np.full(FRAME, value, dtype=np.int16)


class FakeMic:
    def __init__(self, frames: int = 0):
        self.level = 0.1
        self.status = "ok"
        self.queues: list[asyncio.Queue] = []
        self._initial = frames

    def subscribe(self, maxsize: int = 0) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        for _ in range(self._initial):
            q.put_nowait(frame())
        self.queues.append(q)
        return q

    def unsubscribe(self, q):
        if q in self.queues:
            self.queues.remove(q)

    def push(self, n: int = 1):
        for q in self.queues:
            for _ in range(n):
                q.put_nowait(frame())


class FakeWake:
    """Returns scripted results for successive frames, then None."""

    def __init__(self, script: list[str | None]):
        self.script = list(script)
        self.speaking = False
        self.speaking_seen: list[bool] = []

    def process(self, _frame):
        self.speaking_seen.append(self.speaking)
        return self.script.pop(0) if self.script else None

    def reset(self):
        pass


class FakeRecorder:
    """Scripted recordings: an int -> that many samples of audio, None -> start timeout."""

    def __init__(self, script: list[int | None]):
        self.script = list(script)
        self.timeouts: list[float] = []

    async def __call__(self, frames: asyncio.Queue, start_timeout: float):
        self.timeouts.append(start_timeout)
        await asyncio.sleep(0)
        item = self.script.pop(0) if self.script else None
        return None if item is None else np.zeros(item, dtype=np.int16)


class FakeTranscriber:
    def __init__(self, texts: list[str]):
        self.texts = list(texts)
        self.lengths: list[int] = []

    async def transcribe(self, audio) -> str:
        self.lengths.append(len(audio))
        return self.texts.pop(0) if self.texts else ""


class FakeSpeaker:
    def __init__(self, block: bool = False):
        self.spoken: list[str] = []
        self.speaking = False
        self.stopped = 0
        self.block = block
        self._stop = asyncio.Event()

    async def speak(self, sentences) -> bool:
        self.speaking = True
        self._stop.clear()
        try:
            async for s in sentences:
                self.spoken.append(s)
                if self.block:
                    await self._stop.wait()
                    return False
                await asyncio.sleep(0)
            return True
        finally:
            self.speaking = False

    def stop(self):
        self.stopped += 1
        self._stop.set()


@dataclass
class FakeBus:
    events: list[tuple[str, dict]] = field(default_factory=list)

    def publish(self, kind: str, **data):
        self.events.append((kind, data))

    def states(self) -> list[str]:
        return [str(d["state"]) for k, d in self.events if k == "state"]


async def wait_until(cond, timeout: float = 2.0):
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not cond():
        if loop.time() > end:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)
