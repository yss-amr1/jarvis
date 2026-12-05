"""One JSON line per request in logs/requests.jsonl."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path


def log_request(path: Path, **fields) -> dict:
    record = {"ts": datetime.now().isoformat(timespec="seconds"), **fields}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def read_requests(path: Path, limit: int = 200) -> list[dict]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-limit:]
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass
    return out


def make_turn_logger(path: Path, router, publish):
    """Returns on_turn_done(state, text): writes the request log line and publishes a 'request' event."""
    def on_turn_done(state, text: str) -> None:
        d = getattr(router, "last_decision", None)
        rnd = lambda v: None if v is None else round(v, 1)  # noqa: E731
        record = log_request(
            path, transcript=text, override=getattr(d, "override", None), tier=state.tier,
            reason=getattr(d, "reason", None), source=getattr(d, "source", None), model=state.model,
            effort=state.effort, router_ms=rnd(getattr(d, "router_ms", None)), first_text_ms=rnd(state.first_text_ms),
            first_audio_ms=rnd(state.first_audio_ms), total_ms=rnd(state.duration_ms), ok=state.ok,
            error=state.error, capped=state.capped)
        publish("request", **record)
    return on_turn_done
