from jarvis.config import HudCfg, load_config
from jarvis.ui.hud_controller import HudController


def st(s):
    return {"kind": "state", "state": s}


COMP = {"kind": "computer", "action": "Clicking at 10,20"}
DONE = {"kind": "reply_done", "text": "ok"}


def run(c, events):
    return [c.on_event(e) for e in events]


def test_full_on_wake_strip_while_working_back_to_full_then_hidden():
    c = HudController(HudCfg())
    assert run(c, [st("listening"), st("thinking"), COMP, COMP, st("speaking"), DONE, st("followup"), st("idle")]) == \
        ["full", None, "strip", None, None, "full", None, "hidden"]


def test_dismiss_hides_until_next_wake_but_strip_still_shows_work():
    c = HudController(HudCfg())
    c.on_event(st("listening"))
    assert c.dismiss() == "hidden"
    assert run(c, [st("thinking"), COMP, st("speaking"), DONE]) == [None, "strip", None, "hidden"]
    assert c.on_event(st("idle")) is None
    assert c.on_event(st("listening")) == "full"


def test_muted_hides():
    c = HudController(HudCfg())
    c.on_event(st("listening"))
    assert c.on_event(st("muted")) == "hidden"


def test_fullscreen_off_only_strip_while_working():
    c = HudController(HudCfg(fullscreen_on_wake=False))
    assert run(c, [st("listening"), COMP, DONE, st("idle")]) == [None, "strip", "hidden", None]


def test_strip_off_keeps_full():
    c = HudController(HudCfg(strip_while_working=False))
    assert run(c, [st("listening"), COMP, DONE]) == ["full", None, None]


def test_config_has_hud_section():
    h = load_config().hud
    assert h.fullscreen_on_wake is True and h.strip_while_working is True and h.monitor == 0
