"""Text-side wake word handling (bare "jarvis" fallback) and Whisper noise filtering."""
from __future__ import annotations

import re

_FILLER = r"(?:uh|um|so|oh|ah|well)"
_HEY = r"(?:hey|hay|hei|ey|hi|ok|okay|yo|a)"
_NAME = r"(?:jarvis|jervis|javis|jarvas|jarves|jarvi|jarvish|jarviss|charvis|travis|jarbis|garvis|jaavis)"
# accented "Hey Jarvis" variants, optionally after one filler word ("Uh, hey Jarvis, ...")
_WAKE = re.compile(rf"^\W*(?:{_FILLER}\W+)?(?:{_HEY}\W+)?{_NAME}\b\W*(.*)$", re.I | re.S)

_NOISE = {
    "you", "you.", "thank you", "thank you.", "thanks.", "thanks for watching", "thanks for watching!",
    "thanks for watching.", "bye", "bye.", ".", "...", "okay.", "hmm", "hmm.", "uh", "um",
}


def strip_wake_prefix(text: str) -> tuple[bool, str]:
    m = _WAKE.match(text)
    if not m:
        return False, text
    return True, m.group(1).strip()


def is_noise_transcript(text: str) -> bool:
    t = text.strip().lower()
    return len(t) <= 1 or t in _NOISE
