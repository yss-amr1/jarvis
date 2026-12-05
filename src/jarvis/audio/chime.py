"""Short generated UI sounds (no asset files)."""
from __future__ import annotations

from typing import Literal

import numpy as np

SR = 22_050
Kind = Literal["wake", "done", "error"]


def _sweep(f0: float, f1: float, seconds: float, volume: float = 0.35) -> np.ndarray:
    n = int(seconds * SR)
    t = np.arange(n) / SR
    freq = np.linspace(f0, f1, n)
    phase = 2 * np.pi * np.cumsum(freq) / SR
    env = np.minimum(1.0, np.minimum(t / 0.01, (seconds - t) / 0.04))
    return (np.sin(phase) * env * volume).astype(np.float32)


def make_chime(kind: Kind) -> tuple[np.ndarray, int]:
    if kind == "wake":
        return _sweep(880, 1320, 0.12), SR
    if kind == "done":
        return _sweep(1320, 880, 0.12, 0.25), SR
    gap = np.zeros(int(0.05 * SR), dtype=np.float32)
    beep = _sweep(440, 440, 0.1)
    return np.concatenate([beep, gap, beep]), SR


def play_chime(kind: Kind, device: int | None = None) -> None:
    """Non-blocking."""
    import sounddevice as sd
    wav, sr = make_chime(kind)
    try:
        sd.play(wav, sr, device=device)
    except Exception:
        pass
