"""Final-review regressions for the Claude runner: I3 (errors as messages), I4 (missing session via stderr)."""
from claude_agent_sdk import AssistantMessage, TextBlock

from jarvis.assistant import Conversation
import pytest

from test_runner import FakeClient, collect, delta, responder, result


@pytest.fixture(autouse=True)
def reset_fakes():
    FakeClient.instances = []


async def test_error_result_without_text_is_spoken():
    r, _ = responder([[result(is_error=True, subtype="error_during_execution")]])
    out = "".join(await collect(r.respond("hi", Conversation())))
    assert "couldn't reach Claude" in out and not r.last_result.ok


async def test_synthetic_error_message_is_not_read_aloud():
    err = AssistantMessage(content=[TextBlock(text='API Error: 529 {"type":"error","error":{"type":"overloaded"}}')],
                           model="<synthetic>", error="rate_limit")
    r, _ = responder([[err, result(is_error=True, result_text="API Error: 529")]])
    out = "".join(await collect(r.respond("hi", Conversation())))
    assert "API Error" not in out and "{" not in out and "couldn't reach Claude" in out


class StderrOnlyClient(FakeClient):
    """Like the real SDK: the exception says nothing useful; the reason only reaches options.stderr."""

    async def connect(self, prompt=None):
        if getattr(self.options, "resume", None) == "gone":
            if self.options.stderr:
                self.options.stderr("Error: No conversation found with session ID: gone")
            raise RuntimeError("Command failed with exit code 1")
        self.connected = True


async def test_missing_session_detected_from_stderr(monkeypatch):
    r, pool = responder()
    pool._factory = lambda options: StderrOnlyClient(options, None)
    conv = Conversation(session_id="gone", seed_summary="We discussed the Q3 slides.")
    out = "".join(await collect(r.respond("continue please", conv)))
    assert "couldn't reach" not in out
    fresh = [c for c in FakeClient.instances if c.queries]
    assert "We discussed the Q3 slides." in fresh[0].queries[0] and conv.session_id == "s1"


async def test_missing_session_reported_in_result_errors():
    class ResumeFailsLate(FakeClient):
        def __init__(self, options=None, script=None):
            late = [[result(session="gone", is_error=True, subtype="error_during_execution",
                            result_text="No conversation found with session ID: gone")]]
            super().__init__(options, late if getattr(options, "resume", None) == "gone" else None)

        async def connect(self, prompt=None):  # resume "succeeds"; the failure only shows in the result
            self.connected = True
    r, pool = responder()
    pool._factory = lambda options: ResumeFailsLate(options)
    conv = Conversation(session_id="gone", seed_summary="Garden plans.")
    out = "".join(await collect(r.respond("go on", conv)))
    assert "couldn't reach" not in out and conv.session_id == "s1"
    assert any("Garden plans." in q for c in FakeClient.instances for q in c.queries)
