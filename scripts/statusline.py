"""Claude Code status line: prints model + usage, and saves rate_limits to data/usage.json.

Claude Code pipes a JSON payload on stdin (documented `rate_limits.five_hour/seven_day`
with `used_percentage` 0-100 and `resets_at` epoch seconds). Stdlib only, must be fast.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "usage.json"
WINDOWS = (("five_hour", "5h"), ("seven_day", "7d"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args()
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}

    model = (payload.get("model") or {}).get("display_name") or "Claude"
    limits = payload.get("rate_limits") or {}

    try:
        previous = json.loads(args.out.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        previous = {}

    record = {"updated_at": time.time() if limits else previous.get("updated_at")}
    parts = [model]
    for key, label in WINDOWS:
        w = limits.get(key)
        if isinstance(w, dict) and "used_percentage" in w:
            record[key] = {"used_percentage": float(w["used_percentage"]), "resets_at": w.get("resets_at")}
            parts.append(f"{label} {round(float(w['used_percentage']))}%")
        else:
            record[key] = previous.get(key)

    try:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=args.out.parent, suffix=".tmp")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(record, f)
        os.replace(tmp, args.out)
    except OSError:
        pass  # never break the status line

    sys.stdout.reconfigure(encoding="utf-8")  # Windows defaults to cp1252
    sys.stdout.write(" · ".join(parts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
