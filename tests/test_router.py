import asyncio
from pathlib import Path

import pytest

from jarvis.claude.router import Router, detect_override, parse_router_output
from jarvis.config import load_config

CFG = load_config(Path(__file__).resolve().parents[1] / "config.toml")
VALID = set(CFG.claude.tiers)
OV = CFG.claude.overrides


@pytest.mark.parametrize("raw,tier", [
    ('{"tier": "hard", "reason": "code"}', "hard"),
    ('```json\n{"tier": "simple", "reason": "chit-chat"}\n```', "simple"),
    ('Sure! Here is the JSON: {"tier": "heavy", "reason": "architecture"} hope it helps', "heavy"),
    ('{"tier": "MAX", "reason": "asked"}', "max"),
])
def test_parse_valid(raw, tier):
    d = parse_router_output(raw, VALID)
    assert d.tier == tier and d.source == "router" and d.reason


@pytest.mark.parametrize("raw", ['{"tier": "ultra"}', "no json here", "", '{"tier": 3}', '{"reason": "x"}',
                                 "{broken json", '["simple"]'])
def test_parse_falls_back_to_default(raw):
    d = parse_router_output(raw, VALID)
    assert d.tier == "default" and d.source == "fallback"


def test_override_use_opus_is_heavy_and_stripped():
    assert detect_override("Use opus, design my db schema", OV) == ("heavy", "design my db schema")


def test_override_think_hard_is_max():
    assert detect_override("think hard about this proof", OV)[0] == "max"
    assert detect_override("Use the best model. What is consciousness?", OV) == ("max", "What is consciousness?")


def test_override_at_end():
    assert detect_override("explain monads, think harder", OV) == ("hard", "explain monads")


def test_override_quick_answer_is_simple():
    assert detect_override("Quick answer: how tall is Everest?", OV) == ("simple", "how tall is Everest?")


def test_override_absent_or_mid_sentence():
    assert detect_override("how do I make eggs quickly boil faster", OV) == (None, "how do I make eggs quickly boil faster")
    assert detect_override("what's the weather", OV) == (None, "what's the weather")


class StubAsk:
    def __init__(self, reply=None, exc=None, delay=0.0):
        self.reply, self.exc, self.delay, self.calls = reply, exc, delay, []

    async def __call__(self, text):
        self.calls.append(text)
        await asyncio.sleep(self.delay)
        if self.exc:
            raise self.exc
        return self.reply


async def test_route_skips_router_on_override():
    ask = StubAsk('{"tier":"simple","reason":"x"}')
    r = Router(CFG, ask=ask)
    assert await r.route("use opus, plan my week") == ("heavy", "plan my week")
    assert ask.calls == [] and r.last_decision.source == "override"


async def test_route_uses_router_reply():
    r = Router(CFG, ask=StubAsk('{"tier":"hard","reason":"code"}'))
    assert await r.route("write a parser") == ("hard", "write a parser")
    assert r.last_decision.reason == "code" and r.last_decision.router_ms is not None


async def test_route_timeout_falls_back_default():
    r = Router(CFG, ask=StubAsk('{"tier":"hard"}', delay=1.0), timeout=0.05)
    assert await r.route("x y z") == ("default", "x y z")
    assert r.last_decision.source == "fallback"


async def test_route_exception_falls_back_default():
    r = Router(CFG, ask=StubAsk(exc=RuntimeError("cli died")))
    assert (await r.route("hello"))[0] == "default"
