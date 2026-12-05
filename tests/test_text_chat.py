"""Typed chat from the dashboard: same Claude turn, text reply only (no voice), one ongoing conversation."""
from fakes import wait_until
from jarvis.config import HudCfg
from jarvis.ui.hud_controller import HudController
from test_assistant import make, running


async def test_typed_message_gets_text_reply_without_speaking_or_listening():
    a, mic, bus, resp, ended = make([], [], [], frames=10_000)
    async with running(a):
        a.submit_text("What time is it?")
        await wait_until(lambda: any(k == "reply_done" for k, _ in bus.events))
    assert resp.calls[0][0] == "What time is it?"
    assert a.speaker.spoken == []
    done = [d for k, d in bus.events if k == "reply_done"][0]
    assert done["typed"] is True and done["text"] == "You said: What time is it?"
    assert [d for k, d in bus.events if k == "transcript"][0]["typed"] is True
    assert "listening" not in bus.states() and "followup" not in bus.states()
    assert bus.states()[-1] == "idle"


async def test_typed_messages_continue_one_conversation():
    a, mic, bus, resp, ended = make([], [], [], frames=10_000)
    async with running(a):
        a.submit_text("one")
        await wait_until(lambda: len(resp.calls) == 1 and bus.states()[-1] == "idle")
        a.submit_text("two")
        await wait_until(lambda: len(resp.calls) == 2)
    assert resp.calls[0][1] == resp.calls[1][1]


async def test_new_chat_starts_a_new_conversation():
    a, mic, bus, resp, ended = make([], [], [], frames=10_000)
    async with running(a):
        a.submit_text("one")
        await wait_until(lambda: len(resp.calls) == 1 and bus.states()[-1] == "idle")
        a.new_chat()
        a.submit_text("two")
        await wait_until(lambda: len(resp.calls) == 2)
        await wait_until(lambda: ended)
    assert resp.calls[0][1] != resp.calls[1][1]


def test_typed_reply_never_pops_the_full_screen_hud():
    c = HudController(HudCfg())
    assert c.on_event({"kind": "computer", "action": "x"}) == "strip"
    assert c.on_event({"kind": "reply_done", "text": "ok", "typed": True}) == "hidden"


async def test_chat_action_validated_and_forwarded():
    from jarvis.ui.provider import DashboardProvider as UiProvider
    got = []

    class A:
        muted = False
        def submit_text(self, t): got.append(t)
        def new_chat(self): got.append("<new>")
    p = UiProvider.__new__(UiProvider)
    p.assistant, p.on_window = A(), None
    assert await p.action("chat", "  hello  ") is True
    assert await p.action("chat", "   ") is False
    assert await p.action("chat", "x" * 5000) is False
    assert await p.action("new_chat") is True
    assert got == ["hello", "<new>"]


def test_server_accepts_chat_actions():
    from jarvis.ui.server import ACTIONS
    assert {"chat", "new_chat"} <= ACTIONS


def test_second_launch_asks_running_jarvis_to_show_dashboard():
    from jarvis.__main__ import show_running_dashboard
    sent = []
    assert show_running_dashboard(8765, post=lambda url, body: sent.append((url, body)) or True) is True
    assert sent == [("http://127.0.0.1:8765/api/action", {"action": "show_dashboard"})]
