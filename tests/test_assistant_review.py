"""Final-review regressions for the orchestrator: C1 (echo self-approval), I2 (one error kills Jarvis),
I7 (slow conversation-end handler blocks the wake word)."""
import asyncio

from fakes import FakeRecorder, FakeSpeaker, frame, wait_until
from test_assistant import make, match, running


class SpyRecorder(FakeRecorder):
    def __init__(self, script):
        super().__init__(script)
        self.backlog: list[int] = []

    async def __call__(self, frames, start_timeout):
        self.backlog.append(frames.qsize())
        return await super().__call__(frames, start_timeout)


class EchoSpeaker(FakeSpeaker):
    async def drain(self):
        pass

    async def say_now(self, text):
        self.spoken.append(text)


async def test_confirm_discards_backlog_before_listening():
    sp = EchoSpeaker()
    a, mic, bus, resp, ended = make([], [], ["yes"], speaker=sp)
    a.recorder = SpyRecorder([16000])
    a._q = mic.subscribe()
    for _ in range(50):  # Jarvis's own voice queued while it was talking
        a._q.put_nowait(frame(500))
    assert await a.confirm("Shall I delete a.txt?") is True
    assert a.recorder.backlog == [0]


async def test_confirm_rejects_its_own_question_heard_back():
    q = "This will install or remove software. Shall I go ahead?"
    a, mic, bus, resp, ended = make([], [16000], [q], speaker=EchoSpeaker())
    a._q = mic.subscribe()
    assert await a.confirm(q) is False


async def test_recall_discards_backlog_after_speaking():
    a, mic, bus, resp, ended = make(["wake"], [], ["continue the conversation about the slides", "go on"], frames=1)
    a.recorder = SpyRecorder([16000, 16000, None])

    async def lookup(topic):
        for _ in range(30):
            a._q.put_nowait(frame(500))
        return [match("a", "Q3 slides", 5.0)]
    a.recall_lookup = lookup
    async with running(a):
        await wait_until(lambda: ended)
    assert a.recorder.backlog[1] == 0


class FlakySpeaker(FakeSpeaker):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def speak(self, sentences):
        self.calls += 1
        if self.calls == 1:
            raise OSError("output device unplugged")
        return await super().speak(sentences)


async def test_error_during_a_wake_does_not_kill_the_assistant():
    sp = FlakySpeaker()
    a, mic, bus, resp, ended = make(["wake"] + [None] * 3 + ["wake"], [16000, 16000, None], ["one", "two"],
                                    speaker=sp)
    async with running(a) as task:
        await wait_until(lambda: [t for t, _ in resp.calls] == ["two"] and ended)
        assert not task.done()
    assert any(k == "error" for k, _ in bus.events)
    assert sp.spoken == ["You said: two"]


async def test_slow_conversation_end_does_not_block_next_wake():
    a, mic, bus, resp, ended = make(["wake"] + [None] * 3 + ["wake"], [16000, None, 16000, None], ["one", "two"])
    release = asyncio.Event()

    async def slow_end(conv):
        await release.wait()
    a.on_conversation_end = slow_end
    async with running(a):
        await wait_until(lambda: len(resp.calls) == 2)
        release.set()
