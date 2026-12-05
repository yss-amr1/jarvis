"""A microphone that plays a WAV file (for --simulate): same interface as MicStream."""
from __future__ import annotations

import asyncio
import wave
from pathlib import Path

import numpy as np

from jarvis.audio.mic import FRAME, SAMPLE_RATE


def load_wav_16k(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        sr, ch, n = w.getframerate(), w.getnchannels(), w.getnframes()
        data = np.frombuffer(w.readframes(n), dtype=np.int16)
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1).astype(np.int16)
    if sr != SAMPLE_RATE:
        x = np.arange(0, len(data), sr / SAMPLE_RATE)
        data = np.interp(x, np.arange(len(data)), data).astype(np.int16)
    return data


class FileMic:
    def __init__(self, wavs: list[Path], loop: asyncio.AbstractEventLoop, gap_seconds: float = 1.0,
                 tail_seconds: float = 20.0, speed: float = 1.0) -> None:
        silence = lambda s: np.zeros(int(s * SAMPLE_RATE), dtype=np.int16)  # noqa: E731
        parts = [silence(gap_seconds)]
        for w in wavs:
            parts += [load_wav_16k(w), silence(gap_seconds)]
        parts.append(silence(tail_seconds))
        audio = np.concatenate(parts)
        self.frames = [audio[i:i + FRAME] for i in range(0, len(audio) - FRAME + 1, FRAME)]
        self.loop, self.speed = loop, speed
        self._subs: list[asyncio.Queue] = []
        self.level, self.status = 0.0, "ok"
        self.finished = asyncio.Event()
        self.on_status = None
        self._task = None

    def subscribe(self, maxsize: int = 0) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._subs.append(q)
        return q

    def unsubscribe(self, q) -> None:
        if q in self._subs:
            self._subs.remove(q)

    def start(self) -> None:
        self._task = self.loop.create_task(self._pump())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _pump(self) -> None:
        for f in self.frames:
            self.level = float(np.abs(f).mean() / 8000)
            for q in self._subs:
                q.put_nowait(f)
            await asyncio.sleep(FRAME / SAMPLE_RATE / self.speed)
        self.finished.set()
