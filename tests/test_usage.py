import json
import time

from claude_agent_sdk import RateLimitInfo

from jarvis.claude.usage import UsageTracker
from jarvis.reqlog import log_request


def test_log_request_appends_jsonl(tmp_path):
    f = tmp_path / "logs" / "requests.jsonl"
    log_request(f, transcript="hi", override=None, tier="simple", reason="chat", source="router", model="haiku",
                effort="low", router_ms=300.0, first_audio_ms=1500.0, total_ms=2100.0, ok=True, error=None)
    log_request(f, transcript="x", override="heavy", tier="heavy", reason="voice override", source="override",
                model="opus", effort="medium", router_ms=0.0, first_audio_ms=None, total_ms=10.0, ok=False,
                error="boom")
    lines = [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2 and lines[0]["tier"] == "simple" and lines[1]["error"] == "boom"
    assert {"ts", "transcript", "model", "effort", "router_ms", "first_audio_ms", "total_ms"} <= set(lines[0])


def info(kind, util, resets_in=3600, status="allowed"):
    return RateLimitInfo(status=status, resets_at=int(time.time()) + resets_in, rate_limit_type=kind,
                         utilization=util)


def test_usage_sdk_event_converts_fraction(tmp_path):
    u = UsageTracker(tmp_path / "usage.json")
    u.update_from_event(info("five_hour", 0.42))
    w = u.snapshot()["five_hour"]
    assert w.used_pct == 42.0 and w.source == "sdk"


def test_usage_newest_source_wins(tmp_path):
    f = tmp_path / "usage.json"
    f.write_text(json.dumps({"five_hour": {"used_percentage": 70, "resets_at": int(time.time()) + 999},
                             "seven_day": {"used_percentage": 50, "resets_at": int(time.time()) + 9999},
                             "updated_at": time.time() - 600}), encoding="utf-8")
    u = UsageTracker(f)
    u.update_from_event(info("five_hour", 0.75))
    snap = u.snapshot()
    assert snap["five_hour"].used_pct == 75.0 and snap["five_hour"].source == "sdk"
    assert snap["seven_day"].used_pct == 50 and snap["seven_day"].source == "statusline"


def test_usage_drops_expired_window(tmp_path):
    u = UsageTracker(tmp_path / "usage.json")
    u.update_from_event(info("five_hour", 0.99, resets_in=-10))
    assert "five_hour" not in u.snapshot()


def test_cap_downgrades_heavy_and_max_only(tmp_path):
    u = UsageTracker(tmp_path / "usage.json")
    u.update_from_event(info("five_hour", 0.93))
    assert u.apply_cap("heavy", 0.9) == ("hard", True)
    assert u.apply_cap("max", 0.9) == ("hard", True)
    assert u.apply_cap("default", 0.9) == ("default", False)
    assert u.apply_cap("simple", 0.9) == ("simple", False)


def test_cap_disabled_when_zero_or_below(tmp_path):
    u = UsageTracker(tmp_path / "usage.json")
    u.update_from_event(info("five_hour", 0.95))
    assert u.apply_cap("max", 0) == ("max", False)
    u.update_from_event(info("five_hour", 0.5))
    assert u.apply_cap("max", 0.9) == ("max", False)


def test_turn_logger_combines_decision_and_result(tmp_path):
    from jarvis.claude.router import RouteDecision
    from jarvis.claude.runner import TurnResult
    from jarvis.reqlog import make_turn_logger

    class R:
        last_decision = RouteDecision("heavy", "voice override", "override", 0.0, override="heavy")
    published = []
    log = make_turn_logger(tmp_path / "r.jsonl", R(), lambda kind, **d: published.append((kind, d)))
    st = TurnResult(tier="heavy", model="claude-opus", effort="medium", first_text_ms=900.0, duration_ms=3000.0)
    st.first_audio_ms = 1200.0
    log(st, "plan my week")
    rec = json.loads((tmp_path / "r.jsonl").read_text(encoding="utf-8"))
    assert rec["override"] == "heavy" and rec["source"] == "override" and rec["model"] == "claude-opus"
    assert rec["first_audio_ms"] == 1200.0 and rec["transcript"] == "plan my week"
    assert published[0][0] == "request"
