import asyncio
import contextlib
from pathlib import Path

import pytest

from fakes import FakeBus, FakeMic, FakeRecorder, FakeSpeaker, FakeTranscriber, FakeWake, wait_until
from jarvis.assistant import Assistant, EchoResponder
from jarvis.config import load_config

CFG = load_config(Path(__file__).resolve().parents[1] / "config.toml")


class RecordingResponder(EchoResponder):
    def __init__(self):
        self.calls = []

    async def respond(self, text, conversation):
        self.calls.append((text, conversation.id))
        async for d in super().respond(text, conversation):
            yield d


def make(wake_script, recordings, texts, speaker=None, frames=40):
    mic = FakeMic(frames=frames)
    bus = FakeBus()
    responder = RecordingResponder()
    ended = []
    a = Assistant(CFG, mic=mic, wake=FakeWake(wake_script), recorder=FakeRecorder(recordings),
                  transcriber=FakeTranscriber(texts), speaker=speaker or FakeSpeaker(),
                  responder=responder, bus=bus, chime=lambda kind: None)

    async def on_end(conv):
        ended.append(conv)
    a.on_conversation_end = on_end
    return a, mic, bus, responder, ended


@contextlib.asynccontextmanager
async def running(a):
    task = asyncio.create_task(a.run())
    try:
        yield task
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def test_wake_record_transcribe_echo():
    a, mic, bus, resp, ended = make(["wake"], [16000, None], ["What time is it?"])
    async with running(a):
        await wait_until(lambda: ended)
    assert a.speaker.spoken == ["You said: What time is it?"]
    assert bus.states() == ["idle", "listening", "thinking", "speaking", "followup", "idle"]
    assert a.recorder.timeouts == [CFG.vad.start_timeout_seconds, CFG.followup_seconds]


async def test_followup_within_window_reuses_conversation():
    a, mic, bus, resp, ended = make(["wake"], [16000, 16000, None], ["first question", "second question"])
    async with running(a):
        await wait_until(lambda: ended)
    assert [t for t, _ in resp.calls] == ["first question", "second question"]
    assert resp.calls[0][1] == resp.calls[1][1]
    assert len(ended) == 1 and len(ended[0].turns) == 2


async def test_followup_timeout_ends_conversation_and_next_wake_is_new():
    a, mic, bus, resp, ended = make(["wake"] + [None] * 5 + ["wake"], [16000, None, 16000, None],
                                    ["one", "two"])
    async with running(a):
        await wait_until(lambda: len(ended) == 2)
    assert resp.calls[0][1] != resp.calls[1][1]


async def test_wake_during_speaking_interrupts():
    speaker = FakeSpeaker(block=True)
    a, mic, bus, resp, ended = make(["wake", None, "wake"], [16000, 16000, None],
                                    ["tell me a long story", "stop, what time is it"],
                                    speaker=speaker, frames=1)
    async with running(a):
        await wait_until(lambda: speaker.spoken)
        speaker.block = False
        mic.push(3)
        await wait_until(lambda: ended)
    assert speaker.stopped >= 1
    assert [t for t, _ in resp.calls] == ["tell me a long story", "stop, what time is it"]
    states = bus.states()
    assert states.index("speaking") < states.index("listening", states.index("speaking"))


async def test_wake_detector_runs_in_speaking_mode_during_reply():
    speaker = FakeSpeaker(block=True)
    a, mic, bus, resp, ended = make(["wake"], [16000, None], ["hello there"], speaker=speaker, frames=1)
    async with running(a):
        await wait_until(lambda: speaker.spoken)
        mic.push(2)
        await wait_until(lambda: len(a.wake.speaking_seen) >= 3)
        assert a.wake.speaking_seen[-1] is True
        speaker.block = False
        speaker.stop()
        await wait_until(lambda: ended)
    assert a.wake.speaking is False


async def test_candidate_without_prefix_is_ignored():
    a, mic, bus, resp, ended = make(["candidate"], [16000], ["what a nice day"])
    async with running(a):
        await wait_until(lambda: a.transcriber.lengths)
        await asyncio.sleep(0.05)
    assert resp.calls == []
    assert bus.states()[-1] == "idle"


async def test_candidate_with_prefix_strips_it_and_uses_preroll():
    a, mic, bus, resp, ended = make([None] * 5 + ["candidate"], [16000, None], ["Jarvis, open notepad"])
    async with running(a):
        await wait_until(lambda: ended)
    assert resp.calls[0][0] == "open notepad"
    assert a.transcriber.lengths[0] > 16000  # pre-roll frames were prepended


@pytest.mark.parametrize("text", ["", "you", "Thank you."])
async def test_blank_or_hallucinated_transcript_returns_idle(text):
    a, mic, bus, resp, ended = make(["wake"], [16000], [text])
    async with running(a):
        await wait_until(lambda: a.transcriber.lengths)
        await asyncio.sleep(0.05)
    assert resp.calls == []
    assert bus.states()[-1] == "idle"


async def test_muted_ignores_wake():
    a, mic, bus, resp, ended = make(["wake"], [16000], ["hello"])
    a.set_muted(True)
    async with running(a):
        await asyncio.sleep(0.05)
    assert resp.calls == []
    assert "muted" in bus.states()


async def test_assistant_calls_on_turn_end_after_speaking():
    a, mic, bus, resp, ended = make(["wake"], [16000, None], ["hello"])
    calls = []
    resp.on_turn_end = lambda: calls.append(len(a.speaker.spoken))
    async with running(a):
        await wait_until(lambda: ended)
    assert calls == [1]


class DrainSpeaker(FakeSpeaker):
    def __init__(self):
        super().__init__()
        self.log = []

    async def drain(self):
        self.log.append("drain")

    async def say_now(self, text):
        self.log.append(f"say:{text}")


@pytest.mark.parametrize("texts,recordings,expected", [
    (["Yes, go ahead."], [16000], True),
    (["no thanks"], [16000], False),
    (["hmm maybe"], [16000], False),
    ([], [None], False),
])
async def test_confirm_drains_asks_and_listens(texts, recordings, expected):
    sp = DrainSpeaker()
    a, mic, bus, resp, ended = make([], recordings, texts, speaker=sp)
    a._q = mic.subscribe()
    assert await a.confirm("Shall I delete a.txt?") is expected
    assert sp.log[:2] == ["drain", "say:Shall I delete a.txt?"]
    assert a.recorder.timeouts == [CFG.confirm_timeout_seconds]
    assert any(k == "confirm" for k, _ in bus.events)


from jarvis.memory.conversations import ConvMatch  # noqa: E402


def match(cid, title, score, session=None):
    return ConvMatch(cid, session or f"s-{cid}", title, f"summary of {title}", 1.0, f"{cid}.md", score)


async def test_recall_single_match_picks_up_session():
    a, mic, bus, resp, ended = make(["wake"], [16000, 16000, None],
                                    ["continue the conversation about the slides", "add a conclusion"])
    async def lookup(topic):
        assert topic == "the slides"
        return [match("a", "Q3 slides", 5.0)]
    a.recall_lookup = lookup
    async with running(a):
        await wait_until(lambda: ended)
    assert "Picking up our conversation about Q3 slides." in " ".join(a.speaker.spoken)
    assert resp.calls[0][0] == "add a conclusion"
    assert ended[0].session_id == "s-a" and ended[0].seed_summary == "summary of Q3 slides"


async def test_recall_no_match_says_so():
    a, mic, bus, resp, ended = make(["wake"], [16000], ["resume our chat about volcanoes"])
    async def lookup(topic):
        return []
    a.recall_lookup = lookup
    async with running(a):
        await wait_until(lambda: a.speaker.spoken)
        await asyncio.sleep(0.02)
    assert "don't remember" in a.speaker.spoken[0] and resp.calls == []


async def test_recall_ambiguous_asks_and_uses_answer():
    a, mic, bus, resp, ended = make(["wake"], [16000, 16000, 16000, None],
                                    ["continue the conversation about the trip", "the Spain one", "book hotels"])
    async def lookup(topic):
        return [match("a", "Trip to Italy", 5.0), match("b", "Trip to Spain", 4.5)]
    a.recall_lookup = lookup
    async with running(a):
        await wait_until(lambda: ended)
    assert any("Did you mean" in s for s in a.speaker.spoken)
    assert ended[0].session_id == "s-b" and resp.calls[0][0] == "book hotels"


async def test_recall_last_conversation():
    a, mic, bus, resp, ended = make(["wake"], [16000, 16000, None], ["let's continue where we left off", "go on"])
    seen = []
    async def lookup(topic):
        seen.append(topic)
        return [match("z", "Garden plans", 0.0)]
    a.recall_lookup = lookup
    async with running(a):
        await wait_until(lambda: ended)
    assert seen == ["__last__"] and ended[0].session_id == "s-z"


async def test_local_command_show_dashboard_no_claude_call():
    a, mic, bus, resp, ended = make(["wake"], [16000], ["show dashboard"])
    got = []

    async def on_cmd(cmd):
        got.append(cmd)
        return "Dashboard's up."
    a.on_local_command = on_cmd
    async with running(a):
        await wait_until(lambda: a.speaker.spoken)
        await asyncio.sleep(0.02)
    assert got == ["show_dashboard"] and resp.calls == [] and a.speaker.spoken == ["Dashboard's up."]


async def test_local_command_mute():
    a, mic, bus, resp, ended = make(["wake"], [16000], ["go to sleep"])
    async with running(a):
        await wait_until(lambda: a.muted)
        await asyncio.sleep(0.02)
    assert resp.calls == [] and bus.states()[-1] == "muted"
