"""What the nightly indexer may read: exact allowlisted roots, exclusions, extension allowlist."""
from __future__ import annotations

import hashlib
import math
import os
from jarvis.tools.policy import mentions_keyword
import re
import stat
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Literal

Kind = Literal["image", "document", "audio", "transcript"]
REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
SECONDS_PER = {"image": 60, "transcript": 90}
WINDOW_SECONDS = 6 * 3600


@dataclass(frozen=True)
class SourceItem:
    path: Path
    kind: Kind
    size: int
    mtime: float


@dataclass(frozen=True)
class Inventory:
    counts: dict
    bytes: dict
    est_seconds: float
    est_nights: int
    top_dirs: list


def _is_link(entry: os.DirEntry) -> bool:
    try:
        if entry.is_symlink():
            return True
        st = entry.stat(follow_symlinks=False)
        return bool(getattr(st, "st_file_attributes", 0) & REPARSE)
    except OSError:
        return True


def _walk(root: Path, skip_dir) -> Iterator[os.DirEntry]:
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            if _is_link(e):
                continue
            if e.is_dir(follow_symlinks=False):
                if not skip_dir(Path(e.path), e.name):
                    stack.append(Path(e.path))
            elif e.is_file(follow_symlinks=False):
                yield e


def _encode(p: Path) -> str:
    return re.sub(r"[^A-Za-z0-9]", "-", str(p)).lower()


def _under(p: Path, root: Path) -> bool:
    a, b = str(p).lower().rstrip("\\/"), str(root).lower().rstrip("\\/")
    return a == b or a.startswith(b + os.sep) or a.startswith(b + "/")


def iter_sources(cfg, home: Path | None = None) -> Iterator[SourceItem]:
    home = home or Path.home()
    n = cfg.nightly
    claude = home / ".claude"
    allowed_claude = [claude / "uploads", claude / "projects"]
    excluded_names = {x.lower() for x in n.exclude_dirs}
    ws_code = _encode(cfg.paths.workspace)
    ws_suffix = "-" + cfg.paths.workspace.name.lower()
    kinds = {**{e: "image" for e in n.image_ext}, **{e: "document" for e in n.document_ext},
             **{e: "audio" for e in n.audio_ext}}

    protect = getattr(cfg, "protect", None)
    banned = tuple(n.exclude_paths) + (tuple(protect.paths) if protect else ())
    keywords = protect.keywords if protect else ()

    def skip_dir(p: Path, name: str) -> bool:
        if name.lower() in excluded_names or any(_under(p, x) for x in banned) or mentions_keyword(name, keywords):
            return True
        if _under(p, claude) and not any(_under(p, a) or _under(a, p) for a in allowed_claude):
            return True
        return _under(p, claude / "projects") and (name.lower() == ws_code or name.lower().endswith(ws_suffix))

    seen: set[Path] = set()
    for root in n.sources:
        if not root.exists() or any(_under(root, x) for x in banned):
            continue
        if _under(root, claude) and not any(_under(root, a) for a in allowed_claude):
            continue
        transcripts = _under(root, claude / "projects")
        for e in _walk(root, skip_dir):
            p = Path(e.path)
            if p in seen:
                continue
            ext = p.suffix.lower()
            if transcripts:
                kind = "transcript" if ext == ".jsonl" else None
            else:
                kind = kinds.get(ext)
            if not kind or mentions_keyword(p.name, keywords):
                continue
            seen.add(p)
            st = e.stat(follow_symlinks=False)
            yield SourceItem(p, kind, st.st_size, st.st_mtime)


def content_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        h.update(f.read(4 * 1024 * 1024))
    h.update(str(path.stat().st_size).encode())
    return h.hexdigest()


def estimate_seconds(item: SourceItem) -> float:
    mb = item.size / 1e6
    if item.kind == "document":
        return max(5.0, 5.0 * mb)
    if item.kind == "audio":
        return max(10.0, 30.0 * mb)
    return SECONDS_PER[item.kind]


def inventory(cfg, home: Path | None = None) -> Inventory:
    counts, sizes, dirs = Counter(), Counter(), Counter()
    est = 0.0
    for it in iter_sources(cfg, home):
        counts[it.kind] += 1
        sizes[it.kind] += it.size
        dirs[str(it.path.parent)] += 1
        est += estimate_seconds(it)
    return Inventory(dict(counts), dict(sizes), est, max(1, math.ceil(est / WINDOW_SECONDS)),
                     dirs.most_common(10))
