"""Which on-screen windows are off-limits, hit-testing, and screenshot redaction (pure, no Win32 calls)."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from PIL import Image, ImageDraw

from jarvis.config import PROJECT_ROOT
from jarvis.tools.policy import (_ancestor_of_protected, _in_protected, _is_secret, _is_system, _under,
                                 mentions_keyword)


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    title: str
    exe: str
    rect: tuple[int, int, int, int]  # left, top, right, bottom (physical pixels)
    folder: str | None = None        # File Explorer location, when known; "?" = Explorer window, lookup failed
    cls: str = ""                    # window class (CabinetWClass = Explorer folder window, #32770 = dialog)
    extra_folders: tuple[str, ...] = ()  # other Explorer tabs of the same window


def _folder_reason(folder: str, protect, home: Path) -> str | None:
    p = Path(folder)
    if _in_protected(p, protect):
        return "enterprise/tax folder"
    if _is_system(p):
        return "system folder"
    if _is_secret(p, home):
        return "secrets folder"
    if _under(p, PROJECT_ROOT):
        return "Jarvis's own folder"
    return None


def protected_reason(w: WindowInfo, protect, home: Path) -> str | None:
    """Why this window is off-limits, or None if Jarvis may look at and use it."""
    exe = PureWindowsPath(w.exe or "").name.lower()
    if exe in protect.programs:
        return f"system tool ({exe})"
    kw = mentions_keyword(w.title, protect.keywords)
    if kw:
        return f"protected material ({kw})"
    if w.folder == "?" and w.cls == "CabinetWClass":
        return "File Explorer window whose folder couldn't be checked"
    for folder in (w.folder, *w.extra_folders):
        if folder and folder != "?":
            r = _folder_reason(folder, protect, home)
            if r:
                return r
    if exe == "explorer.exe" and w.title:
        # "System32 - File Explorer" / "System32 : Explorateur de fichiers" -> "System32"
        title = re.split(r" (?:-|:|—) ", w.title)[0].strip() if not re.match(r"^[A-Za-z]:\\?$", w.title) else w.title
        if re.match(r"^[A-Za-z]:\\", title):  # "show full path in title bar"
            r = _folder_reason(title, protect, home)
            if r:
                return r
        last = PureWindowsPath(title).name or title
        names = {n.lower() for n in protect.system_folder_names}
        if title.lower() in names or last.lower() in names:
            return "system folder"
    return None


TERMINALS = {"cmd.exe", "powershell.exe", "pwsh.exe", "windowsterminal.exe", "openconsole.exe", "conhost.exe",
             "wsl.exe", "bash.exe", "mintty.exe", "wt.exe", "powershell_ise.exe"}


def no_typing_reason(w: WindowInfo | None) -> str | None:
    """Windows that turn typed text into commands: those go through the checked shell tool instead."""
    if w is None:
        return None
    exe = PureWindowsPath(w.exe or "").name.lower()
    if exe in TERMINALS:
        return "typing into a terminal; use the shell tool instead, it goes through the safety rules"
    if exe == "explorer.exe" and w.cls == "#32770":
        return "typing into the Run dialog; use the shell tool instead"
    return None


def shows_parent_of_protected(w: WindowInfo | None, protect) -> bool:
    """An Explorer window/tab showing a folder that contains a protected folder (e.g. Downloads)."""
    if w is None:
        return False
    return any(f and f != "?" and _ancestor_of_protected(Path(f), protect) for f in (w.folder, *w.extra_folders))


def window_at(x: int, y: int, windows: list[WindowInfo]) -> WindowInfo | None:
    """Top-most window containing the point (windows are listed top-most first)."""
    for w in windows:
        left, top, right, bottom = w.rect
        if left <= x < right and top <= y < bottom:
            return w
    return None


def redact(img: Image.Image, windows: list[WindowInfo], protect, home: Path) -> tuple[Image.Image, int]:
    """Copy of img with every protected window's whole rectangle blacked out (even parts covered by others)."""
    out = img.copy()
    draw = ImageDraw.Draw(out)
    n = 0
    for w in windows:
        if protected_reason(w, protect, home):
            left, top, right, bottom = w.rect
            draw.rectangle([left, top, right - 1, bottom - 1], fill=(0, 0, 0))
            n += 1
    return out, n
