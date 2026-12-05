"""Interpret a spoken yes/no answer. Anything unclear is None (callers treat None as NO)."""
from __future__ import annotations

import re

_YES = re.compile(r"\b(yes|yeah|yep|yup|sure|do it|go ahead|confirm(ed)?|affirmative|please do|ok(ay)? do it)\b")
_NO = re.compile(r"\b(no|nope|cancel|stop|don't|do not|abort|negative|never mind)\b")
_UNSURE = re.compile(r"\b(maybe|not sure|don't know|do not know|later)\b")


def parse_yes_no(text: str) -> bool | None:
    t = re.sub(r"[^\w\s']", " ", text.lower())
    if not t.strip() or _UNSURE.search(t):
        return None
    yes, no = bool(_YES.search(t)), bool(_NO.search(t))
    if yes == no:
        return None
    return yes
