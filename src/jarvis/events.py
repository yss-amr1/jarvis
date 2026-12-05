"""In-process event bus (asyncio). Publish from the event-loop thread."""
from __future__ import annotations

import asyncio
import time


class EventBus:
    """Event kinds: state, transcript, reply_delta, reply_done, request, usage, error, mic_level,
    first_audio, confirm, conversation_end."""

    def __init__(self) -> None:
        self._subs: list[asyncio.Queue] = []

    def subscribe(self, maxsize: int = 1000) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._subs.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._subs:
            self._subs.remove(q)

    def publish(self, kind: str, **data) -> None:
        event = {"kind": kind, "ts": time.time(), **data}
        for q in self._subs:
            if q.full():
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(event)
