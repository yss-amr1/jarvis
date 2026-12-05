import asyncio
import time
from pathlib import Path

import pytest
from claude_agent_sdk import (AssistantMessage, RateLimitEvent, RateLimitInfo, ResultMessage, StreamEvent,
                              TextBlock)

from jarvis.assistant import Conversation
from jarvis.claude.runner import ClaudeResponder, ClaudeRunner, ClientPool, make_options
from jarvis.config import Tier, load_config

CFG = load_config(Path(__file__).resolve().parents[1] / "config.toml")


def delta(text):
    return StreamEvent(uuid="u", session_id="s1", parent_tool_use_id=None,
                       event={"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}})


def result(session="s1", is_error=False, result_text="", subtype="success"):
    return ResultMessage(subtype=subtype, duration_ms=10, duration_api_ms=5, is_error=is_error, num_turns=1,
                         session_id=session, result=result_text)


class FakeClient:
    instances: list["FakeClient"] = []

    def __init__(self, options=None, script=None):
        self.options = options
        # shared queue of turns (each turn = list of messages), consumed by whichever client answers
        self.script = script if script is not None else [[delta("Hello there. "), delta("How are you?"), result()]]
        self.queries, self.models, self.connected, self.interrupted = [], [], False, 0
        FakeClient.instances.append(self)

    async def connect(self, prompt=None):
        if getattr(self.options, "resume", None) == "gone":
            raise RuntimeError("No conversation found with session ID: gone")
        self.connected = True

    async def query(self, prompt, session_id="default"):
        self.queries.append(prompt)

    async def receive_response(self):
        items = self.script.pop(0) if self.script else [delta("ok"), result()]
        for m in items:
            if isinstance(m, Exception):
                raise m
            await asyncio.sleep(0)
            yield m

    async def interrupt(self):
        self.interrupted += 1

    async def set_model(self, model=None):
        self.models.append(model)

    async def disconnect(self):
        self.connected = False


@pytest.fixture(autouse=True)
def reset_fakes():
    FakeClient.instances = []


def factory(scripts=None):
    shared = list(scripts) if scripts else None

    def make(options):
        return FakeClient(options, shared)
    return make


async def collect(agen):
    return [x async for x in agen]


def responder(scripts=None, warm=(), tiers=None):
    pool = ClientPool(lambda tier, resume=None: make_options(CFG, tier, resume=resume, system_prompt="sys"),
                      client_factory=factory(scripts), warm=warm)
    tiers = list(tiers or [])

    async def route(text):
        return (tiers.pop(0) if tiers else "default"), text
    return ClaudeResponder(CFG, ClaudeRunner(), pool, route=route), pool


async def test_stream_yields_text_deltas_from_stream_events():
    r, _ = responder()
    out = await collect(r.respond("hi", Conversation()))
    assert "".join(out) == "Hello there. How are you?"
    assert r.last_result.ok and r.last_result.session_id == "s1"


async def test_stream_falls_back_to_assistant_text_blocks():
    msgs = [AssistantMessage(content=[TextBlock(text="Only blocks here.")], model="claude-sonnet"), result()]
    r, _ = responder([[*msgs]])
    assert "".join(await collect(r.respond("hi", Conversation()))) == "Only blocks here."


def test_options_use_tier_and_scrubbed_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret")
    o = make_options(CFG, Tier("opus", "high"), resume="abc", system_prompt="sys")
    assert (o.model, o.effort, o.resume, o.setting_sources) == ("opus", "high", "abc", [])
    assert "ANTHROPIC_API_KEY" not in o.env
    assert o.include_partial_messages is True
    assert Path(o.cwd) == CFG.paths.workspace


def test_effort_omitted_when_none():
    assert make_options(CFG, Tier("haiku", None), system_prompt="s").effort is None


async def test_prompt_carries_local_time_context():
    r, _ = responder()
    await collect(r.respond("what time is it", Conversation()))
    q = FakeClient.instances[0].queries[0]
    assert q.endswith("what time is it") and time.strftime("%Y") in q


async def test_followup_higher_effort_reconnects_with_resume():
    r, _ = responder([[delta("One."), result()], [delta("Two."), result()]], tiers=["simple", "default"])
    conv = Conversation()
    await collect(r.respond("first", conv))
    await collect(r.respond("second", conv))   # haiku/low -> sonnet/medium: higher effort -> reconnect
    assert len(FakeClient.instances) == 2
    assert FakeClient.instances[1].options.resume == "s1"


async def test_followup_same_or_lower_effort_keeps_client():
    r, _ = responder([[delta("One."), result()], [delta("Two."), result()]], tiers=["hard", "simple"])
    conv = Conversation()
    await collect(r.respond("first", conv))    # sonnet/high
    await collect(r.respond("second", conv))   # haiku/low: reuse, set_model
    assert len(FakeClient.instances) == 1
    assert FakeClient.instances[0].models == ["haiku"]
    assert FakeClient.instances[0].queries[1].endswith("second")


async def test_runner_error_becomes_spoken_message():
    resets = int(time.time()) + 3600
    rl = RateLimitEvent(rate_limit_info=RateLimitInfo(status="rejected", resets_at=resets,
                                                      rate_limit_type="five_hour", utilization=1.0),
                        uuid="u", session_id="s1")
    r, _ = responder([[rl, RuntimeError("usage limit reached")]])
    out = "".join(await collect(r.respond("hi", Conversation())))
    assert "usage limit" in out and time.strftime("%H:%M", time.localtime(resets)) in out
    assert not r.last_result.ok and r.last_result.rate_limit.status == "rejected"


async def test_generic_error_is_spoken():
    r, _ = responder([[RuntimeError("boom")]])
    out = "".join(await collect(r.respond("hi", Conversation())))
    assert "couldn't reach Claude" in out


async def test_resume_missing_session_falls_back_to_summary_seed():
    r, _ = responder()
    conv = Conversation(session_id="gone", seed_summary="We discussed the Q3 slides.")
    out = "".join(await collect(r.respond("continue please", conv)))
    assert out
    fresh = [c for c in FakeClient.instances if c.queries]
    assert "We discussed the Q3 slides." in fresh[0].queries[0]
    assert conv.session_id == "s1"


async def test_pool_reuses_warm_client_and_replenishes():
    r, pool = responder(warm=[Tier("sonnet", "medium")])
    await pool.warm_up()
    warm = FakeClient.instances[0]
    assert warm.connected
    await collect(r.respond("hi", Conversation()))   # default tier = sonnet/medium
    assert warm.queries
    await asyncio.sleep(0.01)
    assert len(FakeClient.instances) == 2 and FakeClient.instances[1].connected   # replenished


async def test_end_conversation_disconnects_client():
    r, _ = responder()
    conv = Conversation()
    await collect(r.respond("hi", conv))
    await r.end(conv)
    assert not FakeClient.instances[0].connected


async def test_cancelled_turn_interrupts_and_drains():
    r, _ = responder([[delta("a"), delta("b"), delta("c"), result()]])
    conv = Conversation()
    agen = r.respond("long story", conv)
    assert await agen.__anext__() == "a"
    await agen.aclose()
    await asyncio.sleep(0.01)
    assert FakeClient.instances[0].interrupted == 1


def test_context_line_applies_time_offset():
    import dataclasses
    cfg = dataclasses.replace(CFG, time_offset_minutes=-60)
    r = ClaudeResponder(cfg, ClaudeRunner(), ClientPool(lambda t, resume=None: None))
    expected = time.strftime("%H:%M", time.localtime(time.time() - 3600))
    assert expected in r.context_line()


async def test_cap_notice_spoken_once_and_tier_capped():
    r, _ = responder([[delta("Fine."), result()], [delta("Again."), result()]], tiers=["max", "heavy"])
    r.cap = lambda tier: ("hard", True) if tier in ("max", "heavy") else (tier, False)
    conv = Conversation()
    first = "".join(await collect(r.respond("think hard about x", conv)))
    second = "".join(await collect(r.respond("and y", conv)))
    assert "usage limit" in first and "usage limit" not in second
    assert r.last_result.tier == "hard" and r.last_result.capped


async def test_first_audio_recorded():
    r, _ = responder()
    agen = r.respond("hi", Conversation())
    await agen.__anext__()
    r.on_first_audio()
    async for _ in agen:
        pass
    assert r.last_result.first_audio_ms is not None


async def test_turn_logged_on_turn_end_after_first_audio():
    r, _ = responder([[delta("Fifty-six."), result()]])
    logged = []
    r.on_turn_done = lambda st, text: logged.append((st.first_audio_ms, text))
    out = await collect(r.respond("seven times eight", Conversation()))
    assert out and logged == []          # not yet: the last sentence is spoken after the stream ends
    r.on_first_audio()
    r.on_turn_end()
    assert logged and logged[0][0] is not None and logged[0][1] == "seven times eight"
    r.on_turn_end()
    assert len(logged) == 1


async def test_pool_close_waits_for_pending_disconnects():
    class SlowClient(FakeClient):
        async def disconnect(self):
            await asyncio.sleep(0.05)
            self.connected = False
    pool = ClientPool(lambda tier, resume=None: None, client_factory=lambda o: SlowClient(o))
    c = await pool.take(Tier("haiku", "low"))
    pool.release(c)
    await pool.close()
    assert c.connected is False
