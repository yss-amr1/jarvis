"""Turn Claude's streamed text into speakable sentences."""
from __future__ import annotations

import re

_SUBS = [
    (re.compile(r"```.*?(```|$)", re.S), " "),                 # fenced code blocks (also unterminated)
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.M), ""),              # headings
    (re.compile(r"^\s*(?:[-*+•]|\d+[.)])\s+", re.M), ""),       # list bullets / numbers
    (re.compile(r"!?\[([^\]]*)\]\([^)]*\)"), r"\1"),             # links/images -> text
    (re.compile(r"\*\*(.+?)\*\*|__(.+?)__", re.S), lambda m: m.group(1) or m.group(2)),
    (re.compile(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])"), r"\1"),
    (re.compile(r"(?<!\w)_(?!\s)(.+?)(?<!\s)_(?!\w)"), r"\1"),
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"^\s*[|>]+", re.M), ""),                       # quotes / table edges
]


def sanitize_for_speech(text: str) -> str:
    for pattern, repl in _SUBS:
        text = pattern.sub(repl, text)
    return re.sub(r"\s+", " ", text).strip()


class CodeFenceFilter:
    """Drop ```fenced code``` from a stream of text deltas (fences may be split across deltas)."""

    def __init__(self) -> None:
        self._in_fence = False
        self._hold = ""

    def feed(self, delta: str) -> str:
        text, self._hold = self._hold + delta, ""
        out, i = [], 0
        while True:
            j = text.find("```", i)
            if j == -1:
                tail = min(2, len(text) - len(text.rstrip("`")))
                end = len(text) - tail
                if not self._in_fence:
                    out.append(text[i:end])
                self._hold = text[end:]
                return "".join(out)
            if not self._in_fence:
                out.append(text[i:j])
            self._in_fence = not self._in_fence
            i = j + 3

    def flush(self) -> str:
        rest, self._hold = ("" if self._in_fence else self._hold), ""
        return rest


_BOUNDARY = re.compile(r"(?<=[.!?])\s+|\n\s*\n")
_ABBREV = {"e.g", "i.e", "mr", "mrs", "ms", "dr", "st", "vs", "jr", "sr", "approx", "fig"}


def _is_abbreviation(candidate: str) -> bool:
    if not candidate.endswith("."):
        return False
    token = candidate.split()[-1][:-1]
    return (token.lower() in _ABBREV or "." in token
            or (len(token) == 1 and token.isalpha() and token.isupper()))


class SentenceSplitter:
    """Feed streamed text deltas; get back complete sentences (min 2 words, short ones merge forward)."""

    def __init__(self) -> None:
        self._buf = ""
        self._pending = ""

    def _emit(self, sentence: str) -> str | None:
        if self._pending:
            sentence = f"{self._pending} {sentence}"
            self._pending = ""
        if len(sentence.split()) < 2:
            self._pending = sentence
            return None
        return sentence

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        out, pos = [], 0
        for m in _BOUNDARY.finditer(self._buf):
            candidate = self._buf[pos:m.start()].strip()
            if not candidate:
                pos = m.end()
                continue
            if m.group().count("\n") < 2 and _is_abbreviation(candidate):
                continue
            pos = m.end()
            if (s := self._emit(candidate)) is not None:
                out.append(s)
        self._buf = self._buf[pos:]
        return out

    def flush(self) -> list[str]:
        rest = " ".join(x for x in (self._pending, self._buf.strip()) if x)
        self._buf = self._pending = ""
        return [rest] if rest else []
