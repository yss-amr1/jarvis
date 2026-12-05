"""Installer helper: write this user's own settings to %APPDATA%\\Jarvis\\config.toml.

    python -m jarvis.setup_user --mode claude-account --city "Lyon"

Keys are never written here (the installer stores them as user environment variables).
"""
from __future__ import annotations

import argparse
import json
import tomllib
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from jarvis.claude.auth import MODES
from jarvis.config import user_config_path

GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"


def _fetch_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=10) as r:
        return json.load(r)


def geocode(city: str, fetch: Callable[[str], dict] = _fetch_json) -> dict | None:
    url = f"{GEOCODE_URL}?{urllib.parse.urlencode({'name': city, 'count': 1, 'language': 'en'})}"
    res = (fetch(url) or {}).get("results") or []
    if not res:
        return None
    r = res[0]
    label = ", ".join(x for x in (r.get("name"), r.get("country")) if x)
    return {"label": label, "lat": float(r["latitude"]), "lon": float(r["longitude"])}


def _value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)  # a JSON string is a valid TOML basic string
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    raise TypeError(f"unsupported TOML value: {type(v).__name__}")


def _dump(raw: dict) -> str:
    lines = ["# Your own Jarvis settings (layered over the shipped config.toml). Not part of the app's files.", ""]
    top = [f"{k} = {_value(v)}" for k, v in raw.items() if not isinstance(v, dict)]
    if top:
        lines += top + [""]

    def table(name: str, values: dict) -> None:
        scalars = [f"{k} = {_value(v)}" for k, v in values.items() if not isinstance(v, dict)]
        if scalars:
            lines.extend([f"[{name}]", *scalars, ""])
        for k, v in values.items():
            if isinstance(v, dict):
                table(f"{name}.{k}", v)

    for section, values in raw.items():
        if isinstance(values, dict):
            table(section, values)
    return "\n".join(lines)


def update_user_config(path: Path, mode: str | None = None, weather: dict | None = None) -> None:
    if mode is not None and mode not in MODES:
        raise ValueError(f"unknown sign-in mode {mode!r}")
    raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if mode is not None:
        raw.setdefault("auth", {})["mode"] = mode
    if weather is not None:
        raw["weather"] = dict(weather)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_dump(raw), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=MODES)
    ap.add_argument("--city")
    args = ap.parse_args()
    weather = None
    if args.city:
        try:
            weather = geocode(args.city)
        except OSError as e:
            print(f"Couldn't look up the city ({e}); weather stays off. Re-run setup later.")
        if args.city and weather is None:
            print(f"City '{args.city}' not found; weather stays off.")
        elif weather:
            print(f"Weather: {weather['label']}")
    update_user_config(user_config_path(), mode=args.mode, weather=weather)
    print(f"Saved your settings to {user_config_path()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
