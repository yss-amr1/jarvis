"""Redact obvious secrets before anything is summarized or indexed."""
from __future__ import annotations

import re

R = "[REDACTED]"
_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
    re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"),
]
_ASSIGN = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|client[_-]?secret)(\s*[:=]\s*)"
    r"(['\"]?)([^\s'\"]+)\3")


def scrub_secrets(text: str) -> tuple[str, int]:
    count = 0
    for rx in _PATTERNS:
        text, n = rx.subn(R, text)
        count += n

    def assign(m: re.Match) -> str:
        nonlocal count
        if m.group(4) == R:
            return m.group(0)
        count += 1
        return f"{m.group(1)}{m.group(2)}{m.group(3)}{R}{m.group(3)}"
    text = _ASSIGN.sub(assign, text)
    return text, count
