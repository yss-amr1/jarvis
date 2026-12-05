"""Build-session usage guard. Exit 0 = OK, 3 = pause (a window >= threshold), 2 = unknown/stale."""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

DEFAULT_FILE = Path(__file__).resolve().parents[1] / "data" / "usage.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", type=Path, default=DEFAULT_FILE)
    ap.add_argument("--threshold", type=float, default=96.0)
    ap.add_argument("--max-age", type=float, default=1800, help="seconds before data counts as stale")
    a = ap.parse_args()
    try:
        data = json.loads(a.file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        print(f"UNKNOWN: no usage data at {a.file}")
        return 2
    age = time.time() - (data.get("updated_at") or 0)
    if age > a.max_age:
        print(f"UNKNOWN: usage data is {age / 60:.0f} min old")
        return 2

    now = time.time()
    worst = None
    for key in ("five_hour", "seven_day"):
        w = data.get(key)
        if not w or (w.get("resets_at") and w["resets_at"] < now):
            continue
        pct, resets = float(w["used_percentage"]), w.get("resets_at")
        when = datetime.fromtimestamp(resets).strftime("%a %H:%M") if resets else "?"
        print(f"{key}: {pct:.1f}% used, resets {when} (epoch {resets})")
        if pct >= a.threshold and (worst is None or (resets or 0) > (worst[1] or 0)):
            worst = (key, resets)
    if worst:
        print(f"PAUSE: {worst[0]} at/above {a.threshold}% -> resume after epoch {worst[1]}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
