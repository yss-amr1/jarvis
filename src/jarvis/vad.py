"""Record one utterance from a frame queue using Silero VAD (bundled with openWakeWord)."""
from __future__ import annotations

import asyncio
from collections import deque
from typing import Protocol

import numpy as np

FRAME_SECONDS = 1280 / 16_000
ONSET_FRAMES = 4  # keep ~320 ms before speech onset


class Vad(Protocol):
    def predict(self, frame: np.ndarray) -> float: ...


class SileroVad:
    """Feeds openWakeWord's Silero model exact 512-sample windows (1280-sample frames don't divide evenly)
    and returns the highest window score in each frame."""
    WINDOW = 512

    def __init__(self, inner=None) -> None:
        if inner is None:
            from openwakeword.vad import VAD
            inner = VAD()
        self.inner = inner
        self._rest = np.zeros(0, dtype=np.int16)

    def predict(self, frame: np.ndarray) -> float:
        buf = np.concatenate([self._rest, frame])
        n = len(buf) // self.WINDOW * self.WINDOW
        self._rest = buf[n:]
        scores = [self.inner.predict(buf[i:i + self.WINDOW], frame_size=self.WINDOW)
                  for i in range(0, n, self.WINDOW)]
        return max(scores, default=0.0)


def load_vad() -> Vad:
    return SileroVad()


async def record_utterance(frames: asyncio.Queue, vad: Vad, *, start_timeout: float,
                           end_silence: float = 0.8, max_seconds: float = 20.0,
                           speech_threshold: float = 0.5, frame_timeout: float = 1.0) -> np.ndarray | None:
    """None if no speech starts within start_timeout; otherwise audio until end_silence of quiet."""
    onset: deque[np.ndarray] = deque(maxlen=ONSET_FRAMES)
    chunks: list[np.ndarray] = []
    waited = spoken = silence = 0.0
    while True:
        try:
            frame = await asyncio.wait_for(frames.get(), timeout=frame_timeout)
        except asyncio.TimeoutError:  # microphone stalled
            return np.concatenate(chunks) if chunks else None
        p = vad.predict(frame)
        # hysteresis: full threshold to start, half of it to keep going
        speech = p >= (speech_threshold if not chunks else speech_threshold / 2)
        if not chunks:
            onset.append(frame)
            waited += FRAME_SECONDS
            if speech:
                chunks.extend(onset)
            elif waited >= start_timeout:
                return None
            continue
        chunks.append(frame)
        spoken += FRAME_SECONDS
        silence = 0.0 if speech else silence + FRAME_SECONDS
        if silence >= end_silence - 1e-9 or spoken >= max_seconds - 1e-9:
            return np.concatenate(chunks)
