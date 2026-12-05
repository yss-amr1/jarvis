"""Pick a tier for each request: spoken overrides first, else a fast Haiku call returning strict JSON."""
from __future__ import annotations

import asyncio
import json
import re
import time
from dataclasses import dataclass
from typing import Awaitable, Callable, Literal

from jarvis.config import Tier

Ask = Callable[[str], Awaitable[str]]
_SEP = r"[\s,.:;!?-]*"


@dataclass
class RouteDecision:
    tier: str
    reason: str
    source: Literal["override", "router", "fallback"]
    router_ms: float | None = None
    override: str | None = None


def detect_override(text: str, overrides: dict[str, str]) -> tuple[str | None, str]:
    """Phrases (config order = priority) matched at the start or end of the request, then removed."""
    for phrase, tier in overrides.items():
        p = re.escape(phrase)
        for pattern in (rf"^\W*{p}\b{_SEP}", rf"{_SEP}\b{p}\W*$"):
            m = re.search(pattern, text, re.I)
            if m:
                cleaned = (text[:m.start()] + " " + text[m.end():]).strip()
                return tier, cleaned
    return None, text


def parse_router_output(raw: str, valid: set[str]) -> RouteDecision:
    m = re.search(r"\{.*?\}", raw or "", re.S)
    if not m:
        return RouteDecision("default", "router reply had no JSON", "fallback")
    try:
        data = json.loads(m.group())
    except json.JSONDecodeError:
        return RouteDecision("default", "router reply was not valid JSON", "fallback")
    tier = data.get("tier") if isinstance(data, dict) else None
    if not isinstance(tier, str) or tier.strip().lower() not in valid:
        return RouteDecision("default", f"router returned unknown tier {tier!r}", "fallback")
    return RouteDecision(tier.strip().lower(), str(data.get("reason", ""))[:200] or "-", "router")


def router_system_prompt(cfg) -> str:
    lines = [f'- "{n}": {cfg.claude.tier_descriptions.get(n, "")}' for n in cfg.claude.tiers]
    return (
        "You route requests for a voice assistant to a model tier. Read the user's request and reply with "
        'ONLY a JSON object, no prose, no code fences: {"tier": "<name>", "reason": "<max 8 words>"}.\n'
        "Tiers:\n" + "\n".join(lines) +
        '\nWhen unsure, choose "default". Use "max" only if the user explicitly asks for maximum effort '
        "or the task is clearly extremely hard. Never answer the request itself."
    )


class Router:
    def __init__(self, cfg, ask: Ask | None, timeout: float | None = None) -> None:
        self.cfg = cfg
        self.ask = ask
        self.timeout = cfg.claude.router.timeout_seconds if timeout is None else timeout
        self.valid = set(cfg.claude.tiers)
        self.last_decision: RouteDecision | None = None

    async def route(self, text: str) -> tuple[str, str]:
        t0 = time.perf_counter()
        tier, cleaned = detect_override(text, self.cfg.claude.overrides)
        if tier:
            d = RouteDecision(tier, "voice override", "override", 0.0, override=tier)
        elif self.ask is None:
            d = RouteDecision("default", "router disabled", "fallback")
        else:
            try:
                d = parse_router_output(await asyncio.wait_for(self.ask(cleaned), self.timeout), self.valid)
            except Exception as e:  # timeout, CLI failure, ...
                d = RouteDecision("default", f"router failed: {type(e).__name__}", "fallback")
            d.router_ms = (time.perf_counter() - t0) * 1000
        self.last_decision = d
        return d.tier, cleaned


def make_router_ask(cfg, runner_cls=None, pool_cls=None, make_options=None) -> tuple[Ask, object]:
    """Returns (ask, pool). The pool keeps one warm router client; each call uses a fresh one (stateless)."""
    from jarvis.claude.runner import make_ask
    tier = Tier(cfg.claude.router.model, cfg.claude.router.effort)
    return make_ask(cfg, tier, router_system_prompt(cfg), warm=True, pool_cls=pool_cls, runner_cls=runner_cls)
