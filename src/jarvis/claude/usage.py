"""Subscription usage windows (5-hour / weekly) from SDK RateLimitEvents and the Claude Code status line file."""
from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

CAPPED_TIERS = {"heavy", "max"}
CAP_TO = "hard"


@dataclass(frozen=True)
class Window:
    used_pct: float
    resets_at: int | None
    source: str
    updated_at: float
    status: str | None = None


class UsageTracker:
    def __init__(self, usage_json: Path, clock: Callable[[], float] = time.time) -> None:
        self.usage_json = usage_json
        self.clock = clock
        self._sdk: dict[str, Window] = {}

    def update_from_event(self, info) -> None:
        kind = getattr(info, "rate_limit_type", None)
        util = getattr(info, "utilization", None)
        if not kind or util is None:
            return
        self._sdk[kind] = Window(float(util) * 100, info.resets_at, "sdk", self.clock(), info.status)

    def _statusline(self) -> dict[str, Window]:
        try:
            data = json.loads(self.usage_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        out = {}
        for kind in ("five_hour", "seven_day"):
            w = data.get(kind)
            if isinstance(w, dict) and "used_percentage" in w:
                out[kind] = Window(float(w["used_percentage"]), w.get("resets_at"), "statusline",
                                   float(data.get("updated_at") or 0))
        return out

    def snapshot(self) -> dict[str, Window]:
        now = self.clock()
        merged: dict[str, Window] = {}
        for source in (self._statusline(), self._sdk):
            for kind, w in source.items():
                if w.resets_at and w.resets_at < now:
                    continue
                if kind not in merged or w.updated_at >= merged[kind].updated_at:
                    merged[kind] = w
        return merged

    def apply_cap(self, tier: str, cap: float) -> tuple[str, bool]:
        five = self.snapshot().get("five_hour")
        if cap > 0 and five and five.used_pct >= cap * 100 and tier in CAPPED_TIERS:
            return CAP_TO, True
        return tier, False
