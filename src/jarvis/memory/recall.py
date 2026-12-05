"""Detect "continue the conversation about X" style requests."""
from __future__ import annotations

import re

_VERBS = r"(?:continue|resume|recall|pick up|go back to|get back to|return to|reopen)"
_NOUNS = r"(?:conversation|chat|discussion|talk)"
_TOPIC = re.compile(
    rf"\b{_VERBS}\b(?:\s+(?:with\s+)?(?:the|our|my|that|this))?\s+{_NOUNS}\s+(?:about|on|regarding|re)\s+(?P<t>.+)",
    re.I)
_SAYING = re.compile(r"\bwhat were we (?:saying|talking about|discussing)\s+(?:about|regarding|on)\s+(?P<t>.+)", re.I)
_LAST = re.compile(rf"\b(?:where we left off|{_VERBS}\s+(?:our|the|my)\s+(?:last|previous)\s+{_NOUNS})\b", re.I)


def parse_recall(text: str) -> str | None:
    for rx in (_TOPIC, _SAYING):
        m = rx.search(text)
        if m:
            return m.group("t").strip().rstrip(".?!,").strip() or "__last__"
    if _LAST.search(text):
        return "__last__"
    return None
