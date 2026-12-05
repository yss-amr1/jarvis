import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATUSLINE = ROOT / "scripts" / "statusline.py"
CHECK = ROOT / "scripts" / "usage_check.py"


def run(script, *args, stdin=""):
    return subprocess.run([sys.executable, str(script), *args], input=stdin,
                          capture_output=True, text=True, encoding="utf-8")


def payload(**rate_limits):
    p = {"model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
         "workspace": {"current_dir": "C:/x"}, "session_id": "abc"}
    if rate_limits:
        p["rate_limits"] = rate_limits
    return json.dumps(p)


def test_statusline_writes_usage_json(tmp_path):
    out = tmp_path / "usage.json"
    r = run(STATUSLINE, "--out", str(out), stdin=payload(
        five_hour={"used_percentage": 23.5, "resets_at": 1738425600},
        seven_day={"used_percentage": 41.2, "resets_at": 1738857600}))
    assert r.returncode == 0, r.stderr
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["five_hour"]["used_percentage"] == 23.5
    assert data["seven_day"]["resets_at"] == 1738857600
    assert "5h 2" in r.stdout and "7d 41%" in r.stdout and "Opus 5.5" in r.stdout


def test_statusline_without_rate_limits_still_prints_model(tmp_path):
    out = tmp_path / "usage.json"
    r = run(STATUSLINE, "--out", str(out), stdin=payload())
    assert r.returncode == 0, r.stderr
    assert "Opus 5.5" in r.stdout
    assert "5h" not in r.stdout


def test_statusline_keeps_previous_windows_when_absent(tmp_path):
    out = tmp_path / "usage.json"
    run(STATUSLINE, "--out", str(out), stdin=payload(
        five_hour={"used_percentage": 50, "resets_at": 1}))
    run(STATUSLINE, "--out", str(out), stdin=payload())
    assert json.loads(out.read_text(encoding="utf-8"))["five_hour"]["used_percentage"] == 50


def write_usage(path, five=None, seven=None, age=0):
    path.write_text(json.dumps({
        "five_hour": None if five is None else {"used_percentage": five, "resets_at": int(time.time()) + 3600},
        "seven_day": None if seven is None else {"used_percentage": seven, "resets_at": int(time.time()) + 86400},
        "updated_at": time.time() - age}), encoding="utf-8")


def test_usage_check_exit_codes(tmp_path):
    f = tmp_path / "usage.json"
    write_usage(f, five=50, seven=10)
    assert run(CHECK, "--file", str(f)).returncode == 0
    write_usage(f, five=10, seven=96.0)
    r = run(CHECK, "--file", str(f))
    assert r.returncode == 3 and "seven_day" in r.stdout
    assert run(CHECK, "--file", str(tmp_path / "missing.json")).returncode == 2


def test_usage_check_stale_file_warns(tmp_path):
    f = tmp_path / "usage.json"
    write_usage(f, five=99, age=3600)
    assert run(CHECK, "--file", str(f)).returncode == 2
