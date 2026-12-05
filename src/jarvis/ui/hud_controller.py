"""Decides what the full-screen HUD window shows (pure): hidden, full screen, or the slim working strip."""
from __future__ import annotations

from typing import Literal

Mode = Literal["hidden", "full", "strip"]


class HudController:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.mode: Mode = "hidden"
        self.dismissed = False

    def _set(self, mode: Mode) -> Mode | None:
        if mode == self.mode:
            return None
        self.mode = mode
        return mode

    def _full_or_hidden(self) -> Mode:
        return "full" if self.cfg.fullscreen_on_wake and not self.dismissed else "hidden"

    def on_event(self, e: dict) -> Mode | None:
        """New mode if this event changes it, else None."""
        kind = e.get("kind")
        if kind == "computer":
            return self._set("strip") if self.cfg.strip_while_working else None
        if kind == "reply_done" and e.get("typed"):
            return self._set("hidden")  # typed chat: the user is in the dashboard, never cover it
        if kind == "reply_done" and self.mode == "strip":
            # only once the whole answer is in: Claude may still be clicking between spoken sentences
            return self._set(self._full_or_hidden())
        if kind != "state":
            return None
        state = e.get("state")
        if state in ("idle", "muted"):
            self.dismissed = False
            return self._set("hidden")
        if state == "listening" and self.mode != "strip":
            self.dismissed = False
            return self._set(self._full_or_hidden())
        return None

    def dismiss(self) -> Mode | None:
        self.dismissed = True
        return self._set("hidden")
