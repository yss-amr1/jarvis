"""Jarvis's own tools for Claude (in-process MCP server "jarvis"): apps, URLs, media, volume, lock,
screenshot, clipboard, and save_output for code / long text."""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import time
import webbrowser
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2,
      "volume_up": 0xAF, "volume_down": 0xAE, "mute": 0xAD}


def _slug(text: str, limit: int = 50) -> str:
    s = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return s[:limit] or "output"


def _copy(text: str) -> None:
    import pyperclip
    pyperclip.copy(text)


def save_output(workspace: Path, title: str, content: str, kind: str, ext: str | None = None,
                clipboard: Callable[[str], None] = _copy) -> dict:
    out_dir = workspace / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = re.sub(r"[^A-Za-z0-9]", "", ext or "")[:8] or ("txt" if kind == "code" else "md")
    path = out_dir / f"{time.strftime('%Y%m%d-%H%M%S')}_{_slug(title)}.{ext}"
    path.write_text(content, encoding="utf-8")
    copied = False
    if kind != "code":
        try:
            clipboard(content)
            copied = True
        except Exception as e:
            log.warning("clipboard copy failed: %s", e)
    return {"file": path.name, "path": str(path), "copied": copied}


def open_url(url: str, opener: Callable[[str], object] = webbrowser.open) -> bool:
    if not re.match(r"^https?://", url.strip(), re.I):
        return False
    opener(url.strip())
    return True


def _start_menu_dirs() -> list[Path]:
    return [Path(os.environ.get("ProgramData", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs"]


_APP_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._+-]{0,59}")


def open_app(name: str) -> str:
    """Start-menu shortcut whose name matches, else a plain .exe found on PATH. Never a path, never a shell."""
    name = name.strip()
    if not _APP_NAME.fullmatch(name) or ".." in name:
        return f"I couldn't open that: give me just an app name."
    needle = name.lower()
    best = None
    for d in _start_menu_dirs():
        if d.exists():
            for lnk in d.rglob("*.lnk"):
                stem = lnk.stem.lower()
                if needle == stem:
                    best = lnk
                    break
                if needle in stem and (best is None or len(stem) < len(best.stem)):
                    best = lnk
        if best is not None and best.stem.lower() == needle:
            break
    if best:
        os.startfile(str(best))
        return f"Opened {best.stem}."
    exe = shutil.which(name) or shutil.which(name + ".exe")
    if exe and exe.lower().endswith(".exe"):
        subprocess.Popen([exe])
        return f"Opened {name}."
    return f"I couldn't find an app called {name}."


def _press(vk: int, times: int = 1) -> None:
    import ctypes
    for _ in range(times):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def media_key(action: str) -> str:
    if action not in ("play_pause", "next", "previous", "stop"):
        return "Unknown media action."
    _press(VK[action])
    return "Done."


def set_volume(action: str, level: int | None = None) -> str:
    if action == "set" and level is not None:
        from ctypes import POINTER, cast
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        dev = AudioUtilities.GetSpeakers()
        vol = cast(dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None), POINTER(IAudioEndpointVolume))
        vol.SetMasterVolumeLevelScalar(max(0, min(100, int(level))) / 100, None)
        return f"Volume set to {level} percent."
    if action in ("up", "down"):
        _press(VK[f"volume_{action}"], 5)  # ~10%
        return f"Volume {action}."
    if action == "mute":
        _press(VK["mute"])
        return "Toggled mute."
    return "Unknown volume action."


def lock_screen() -> str:
    import ctypes
    ctypes.windll.user32.LockWorkStation()
    return "Locked."


def screenshot(workspace: Path) -> str:
    from PIL import ImageGrab
    out = workspace / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{time.strftime('%Y%m%d-%H%M%S')}.png"
    ImageGrab.grab(all_screens=True).save(path)
    return str(path)


def create_jarvis_server(cfg, extra_tools: list | None = None):
    """In-process MCP server; tools appear to Claude as mcp__jarvis__<name>."""
    from claude_agent_sdk import create_sdk_mcp_server, tool

    def text(s: str) -> dict:
        return {"content": [{"type": "text", "text": s}]}

    ws = cfg.paths.workspace

    @tool("save_output", "Save code or long text to a file for the user. kind='code' (file only) or 'text' "
          "(file + clipboard). Returns where it went; then tell the user in one sentence.",
          {"title": str, "content": str, "kind": str, "ext": str})
    async def _save(args):
        r = save_output(ws, args.get("title", "output"), args.get("content", ""), args.get("kind", "text"),
                        args.get("ext"))
        where = f"saved as {r['file']} in the Jarvis workspace outputs folder"
        return text(where + (" and copied to the clipboard" if r["copied"] else ""))

    @tool("open_app", "Open an application by name (e.g. 'notepad', 'spotify', 'chrome').", {"name": str})
    async def _open_app(args):
        return text(open_app(args["name"]))

    @tool("open_url", "Open an http(s) URL in the default browser.", {"url": str})
    async def _open_url(args):
        return text("Opened." if open_url(args["url"]) else "Only http and https links can be opened.")

    @tool("media_key", "Control media playback: action = play_pause | next | previous | stop.", {"action": str})
    async def _media(args):
        return text(media_key(args["action"]))

    @tool("volume", "Change system volume: action = up | down | mute | set (with level 0-100).",
          {"action": str, "level": int})
    async def _volume(args):
        return text(set_volume(args["action"], args.get("level")))

    @tool("lock_screen", "Lock the Windows session.", {})
    async def _lock(args):
        return text(lock_screen())

    @tool("screenshot", "Take a screenshot of all screens; returns the saved PNG path.", {})
    async def _shot(args):
        return text(screenshot(ws))

    @tool("clipboard_copy", "Copy text to the clipboard.", {"text": str})
    async def _clip(args):
        _copy(args["text"])
        return text("Copied.")

    # No raw "screenshot" tool: it would hand Claude unredacted screens. screen_look (computer tools) redacts.
    del _shot
    tools = [_save, _open_app, _open_url, _media, _volume, _lock, _clip, *(extra_tools or [])]
    return create_sdk_mcp_server(name="jarvis", version="1.0.0", tools=tools), \
        [f"mcp__jarvis__{t.name}" for t in tools]
