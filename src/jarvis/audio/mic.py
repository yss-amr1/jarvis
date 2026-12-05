"""Shared 16 kHz mono microphone stream, fanned out to asyncio queues. Reopens itself if the device drops."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Callable, Literal

import numpy as np

SAMPLE_RATE = 16_000
FRAME = 1280  # 80 ms — openWakeWord's native frame size

log = logging.getLogger(__name__)


def _default_factory(**kw):
    import sounddevice as sd
    return sd.InputStream(**kw)


class MicStream:
    def __init__(self, device: int | None, loop: asyncio.AbstractEventLoop,
                 stream_factory: Callable | None = None, retry_seconds: float = 2.0,
                 stall_seconds: float = 3.0, diagnose: Callable[[], str | None] | None = None) -> None:
        self.device = device
        self._diagnose = diagnose
        self._last_error: str | None = None
        self.loop = loop
        self._factory = stream_factory or _default_factory
        self.retry_seconds = retry_seconds
        self.stall_seconds = stall_seconds
        self._subs: list[asyncio.Queue] = []
        self._stream = None
        self._running = False
        self._last_frame = 0.0
        self.level = 0.0
        self.status: Literal["ok", "lost"] = "lost"
        self.on_status: Callable[[str], None] | None = None

    # -- subscribers -------------------------------------------------
    def subscribe(self, maxsize: int = 250) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._subs.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subs:
            self._subs.remove(q)

    # -- lifecycle -----------------------------------------------------
    def start(self) -> None:
        self._running = True
        self._open()
        self.loop.call_later(self.stall_seconds, self._watchdog)

    def stop(self) -> None:
        self._running = False
        self._close()

    def _set_status(self, status: Literal["ok", "lost"]) -> None:
        if status != self.status:
            self.status = status
            log.info("microphone %s", status)
            if self.on_status:
                self.on_status(status)

    def _open(self) -> None:
        if not self._running:
            return
        self._close()
        try:
            self._stream = self._factory(samplerate=SAMPLE_RATE, channels=1, dtype="int16",
                                         blocksize=FRAME, device=self.device, callback=self._callback)
            self._last_frame = time.monotonic()
            self._stream.start()
            self._last_error = None
            self._set_status("ok")
        except Exception as e:  # PortAudioError, OSError, ...
            hint = None
            if self._diagnose:
                try:
                    hint = self._diagnose()
                except Exception:
                    pass
            msg = hint or f"cannot open microphone: {e}"
            if msg != self._last_error:  # say it once, not every retry
                log.warning("%s", msg)
                self._last_error = msg
            self._stream = None
            self._set_status("lost")
            self.loop.call_later(self.retry_seconds, self._open)

    def _close(self) -> None:
        s, self._stream = self._stream, None
        if s is not None:
            for fn in (s.stop, s.close):
                try:
                    fn()
                except Exception:
                    pass

    def _watchdog(self) -> None:
        if not self._running:
            return
        stalled = time.monotonic() - self._last_frame > self.stall_seconds
        inactive = self._stream is not None and not getattr(self._stream, "active", True)
        if self._stream is not None and (stalled or inactive):
            log.warning("microphone stalled; reopening")
            self._set_status("lost")
            self._open()
        self.loop.call_later(self.stall_seconds, self._watchdog)

    # -- audio thread ----------------------------------------------------
    def _callback(self, indata, frames, time_info, status) -> None:
        frame = np.asarray(indata[:, 0], dtype=np.int16).copy()
        self._last_frame = time.monotonic()
        self.level = float(min(1.0, np.sqrt(np.mean((frame.astype(np.float32) / 32768) ** 2)) * 4))
        self.loop.call_soon_threadsafe(self._dispatch, frame)

    def _dispatch(self, frame: np.ndarray) -> None:
        for q in self._subs:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(frame)
