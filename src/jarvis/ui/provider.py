"""Collects everything the dashboard shows and handles its buttons."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import deque
from pathlib import Path
from typing import Callable

from jarvis.reqlog import read_requests
from jarvis.ui.data import request_stats

log = logging.getLogger(__name__)
LOGGED = {"state", "transcript", "reply_done", "request", "confirm", "tool", "memory", "error", "computer"}


def _short(e: dict) -> str:
    k = e["kind"]
    if k == "state":
        return e.get("state", "")
    if k in ("transcript", "reply_done"):
        return e.get("text", "")
    if k == "request":
        return f"{e.get('tier')} · {e.get('model')} · {e.get('first_audio_ms') or '-'} ms"
    if k == "tool":
        return f"{e.get('tool')} → {e.get('action')}"
    if k == "confirm":
        return e.get("question", "") + ("" if "answer" not in e else f" → {'yes' if e['answer'] else 'no'}")
    if k == "memory":
        return f"saved: {e.get('title')}"
    if k == "computer":
        return str(e.get("action", ""))
    return str(e.get("message", ""))


CHAT_MAX_CHARS = 4000


class DashboardProvider:
    def __init__(self, *, bus, assistant, requests_path: Path, nightly_path: Path, usage: Callable[[], dict],
                 memory: Callable[[], dict], weather, mic_level: Callable[[], float], palette: str,
                 vitals=None, on_window: Callable[[str], None] | None = None, time_offset_minutes: float = 0) -> None:
        self.time_offset_minutes = time_offset_minutes
        self.bus, self.assistant = bus, assistant
        self.requests_path, self.nightly_path = requests_path, nightly_path
        self.usage, self.memory, self.weather, self.mic_level = usage, memory, weather, mic_level
        self.palette, self.vitals, self.on_window = palette, vitals, on_window
        self._q = bus.subscribe()
        self._log: deque = deque(maxlen=80)
        self._transcript = self._reply = ""
        self._vitals_last: dict | None = None
        self._weather_last: dict | None = None

    def _drain(self) -> None:
        while not self._q.empty():
            e = self._q.get_nowait()
            if e["kind"] == "transcript":
                self._transcript = e.get("text", "")
            elif e["kind"] == "reply_done":
                self._reply = e.get("text", "")
            if e["kind"] in LOGGED and not (e["kind"] == "state" and e.get("state") in ("idle",)):
                self._log.append({"ts": e.get("ts", time.time()), "kind": e["kind"], "text": _short(e)})

    def snapshot(self) -> dict:
        self._drain()
        stats = request_stats(read_requests(self.requests_path, 300))
        try:
            nightly = json.loads(self.nightly_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            nightly = {"state": "not run yet"}
        state = getattr(self.assistant, "state", None)
        return {"state": str(state.value if hasattr(state, "value") else state or "starting"),
                "muted": getattr(self.assistant, "muted", False), "mic_level": self.mic_level(),
                "transcript": self._transcript, "reply": self._reply, **stats, "usage": self.usage(),
                "vitals": self._vitals_last, "weather": self._weather_last, "memory": self.memory(),
                "nightly": nightly, "palette": self.palette, "log": list(self._log), "ts": time.time(),
                "time_offset_minutes": self.time_offset_minutes,
                # pages show UTC + this, so the browser engine's own time-zone idea doesn't matter
                "clock_offset_minutes": time.localtime().tm_gmtoff / 60 + self.time_offset_minutes}

    async def action(self, name: str, value=None) -> bool:
        if name == "chat":
            text = value.strip() if isinstance(value, str) else ""
            if not text or len(text) > CHAT_MAX_CHARS:
                return False
            self.assistant.submit_text(text)
            return True
        if name == "new_chat":
            self.assistant.new_chat()
            return True
        if name in ("mute", "unmute"):
            self.assistant.set_muted(name == "mute")
        elif name == "interrupt" and hasattr(self.assistant, "interrupt"):
            self.assistant.interrupt()
        elif name == "palette" and value in ("cyan", "blue", "ember", "ice"):
            self.palette = value
        elif name in ("show_dashboard", "hide_dashboard") and self.on_window:
            self.on_window(name)
        else:
            return False
        self.bus.publish("ui", action=name, value=value)
        return True

    def subscribe(self):
        return self.bus.subscribe()

    def unsubscribe(self, q) -> None:
        self.bus.unsubscribe(q)

    async def run(self) -> None:
        """Background: vitals every 2 s, mic level 10x/s, weather every 15 min."""
        tick = 0
        while True:
            try:
                if self.vitals and tick % 20 == 0:
                    self._vitals_last = await asyncio.to_thread(self.vitals.sample)
                    self.bus.publish("vitals", vitals=self._vitals_last)
                if self.weather and tick % 600 == 0:
                    self._weather_last = await self.weather.get()
                    self.bus.publish("weather", weather=self._weather_last)
                self.bus.publish("mic_level", level=round(self.mic_level(), 3))
            except Exception as e:
                log.debug("dashboard tick failed: %s", e)
            tick += 1
            await asyncio.sleep(0.1)
