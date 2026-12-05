"""Pick audio devices by index or by part of their name (config.toml [audio])."""
from __future__ import annotations

from typing import Literal

Kind = Literal["input", "output"]


class DeviceNotFound(Exception):
    pass


def _query() -> list[dict]:
    import sounddevice as sd
    return [dict(d) for d in sd.query_devices()]


def _key(kind: Kind) -> str:
    return "max_input_channels" if kind == "input" else "max_output_channels"


def resolve_device(spec: str | int | None, kind: Kind) -> int | None:
    """"" / None -> system default (None). int or digit string -> that index. Text -> first name match."""
    if spec is None or (isinstance(spec, str) and not spec.strip()):
        return None
    devs = _query()
    if isinstance(spec, int) or spec.strip().isdigit():
        idx = int(spec)
        if 0 <= idx < len(devs) and devs[idx][_key(kind)] > 0:
            return idx
        raise DeviceNotFound(f"Device #{idx} is not a valid {kind} device. Available: {describe(devs, kind)}")
    needle = spec.strip().lower()
    for i, d in enumerate(devs):
        if needle in d["name"].lower() and d[_key(kind)] > 0:
            return i
    raise DeviceNotFound(f"No {kind} device matching '{spec}'. Available: {describe(devs, kind)}")


def describe(devs: list[dict], kind: Kind) -> str:
    return "; ".join(f"[{i}] {d['name']}" for i, d in enumerate(devs) if d[_key(kind)] > 0)


def list_devices() -> str:
    devs = _query()
    return f"INPUT:\n  {describe(devs, 'input').replace('; ', chr(10) + '  ')}\n" \
           f"OUTPUT:\n  {describe(devs, 'output').replace('; ', chr(10) + '  ')}"
