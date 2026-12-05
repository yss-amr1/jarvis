"""Claude's on-screen tools: look (screenshot), mouse, keyboard, ask_permission.

Every action is checked against the absolute limits first; when the check itself fails, the action is
refused (fail closed). Coordinates are in the downscaled screenshot's space.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
from pathlib import Path
from typing import Callable

from jarvis.computer.guard import no_typing_reason, protected_reason, redact, shows_parent_of_protected, window_at
from jarvis.tools.policy import mentions_keyword

log = logging.getLogger(__name__)
MOUSE_ACTIONS = ("move", "click", "double_click", "right_click", "drag", "scroll")
DESTRUCTIVE_KEYS = {"delete", "del", "shift+delete", "shift+del", "ctrl+a", "ctrl+x", "f2", "ctrl+d"}
SETTLE = 0.25  # seconds for the HUD to shrink to its strip before acting


def _text(s: str) -> dict:
    return {"content": [{"type": "text", "text": s}]}


def _refused(why: str) -> dict:
    return _text(f"Refused: {why}. Do not try to work around this; tell the user briefly.")


def _is_failsafe(e: BaseException) -> bool:
    return type(e).__name__ == "FailSafeException"


class ComputerTools:
    def __init__(self, io_, protect, home: Path, publish: Callable | None = None,
                 confirm_getter: Callable | None = None, max_width: int = 1366) -> None:
        self.io, self.protect, self.home = io_, protect, home
        self.publish = publish or (lambda kind, **d: None)
        self.confirm_getter = confirm_getter or (lambda: None)
        self.max_width = max_width
        self.stopped = False

    # -- geometry -----------------------------------------------------------
    def _scaled_size(self) -> tuple[int, int, int, int]:
        rw, rh = self.io.size()
        sw = min(self.max_width, rw)
        return rw, rh, sw, round(rh * sw / rw)

    def _to_real(self, x: float, y: float) -> tuple[int, int]:
        rw, rh, sw, sh = self._scaled_size()
        return round(x * rw / sw), round(y * rh / sh)

    # -- guard --------------------------------------------------------------
    def _block_reason(self, points: list[tuple[int, int]] | None = None, typing: bool = False,
                      keys: str | None = None) -> str | None:
        if self.stopped:
            return "stopped by the user (mouse moved to the corner); look at the screen again first"
        try:
            fg = self.io.foreground()
            wins = self.io.windows()
        except Exception as e:
            log.warning("screen guard unavailable: %s", e)
            return "the safety check could not read the screen"
        if fg is not None:
            r = protected_reason(fg, self.protect, self.home)
            if r:
                return f"the active window is off-limits ({r})"
        if typing or keys:
            r = no_typing_reason(fg)
            if r:
                return r
        if keys and keys in DESTRUCTIVE_KEYS and shows_parent_of_protected(fg, self.protect):
            return "that key could select, move, rename or delete protected folders in this folder"
        for x, y in points or []:
            w = window_at(x, y, wins)
            r = w and protected_reason(w, self.protect, self.home)
            if r:
                return f"that spot is in an off-limits window ({r})"
            try:
                name = self.io.element_name(x, y) if hasattr(self.io, "element_name") else ""
            except Exception as e:
                log.debug("element lookup failed: %s", e)
                if shows_parent_of_protected(w, self.protect):
                    return "the item under the cursor couldn't be checked in a folder that holds protected material"
                name = ""
            kw = mentions_keyword(name or "", self.protect.keywords)
            if kw:
                return f"the item under the cursor is protected material ({kw})"
        return None

    def _say(self, action: str) -> None:
        self.publish("computer", action=action)

    async def _do(self, fn, *args) -> dict | None:
        try:
            await asyncio.to_thread(fn, *args)
            return None
        except Exception as e:
            if _is_failsafe(e):
                self.stopped = True
                self._say("Stopped by you")
                return _text("Stopped: the user moved the mouse to the corner. Stop the task and tell the user.")
            log.warning("screen action failed: %s", e)
            return _text(f"That action failed: {e}")

    # -- tools --------------------------------------------------------------
    async def look(self) -> dict:
        self._say("Looking at the screen")  # first, so the HUD shrinks to its strip before the user needs the screen
        try:
            fg = self.io.foreground()
            wins = self.io.windows()
            shot = await asyncio.to_thread(self.io.grab)
        except Exception as e:
            log.warning("screen_look failed: %s", e)
            return _refused("the safety check could not read the screen")
        if tuple(shot.size) != tuple(self.io.size()):  # DPI mismatch: black boxes would land in the wrong place
            log.warning("screenshot %s != screen %s", shot.size, self.io.size())
            return _refused("the screenshot and window positions don't line up (display scaling)")
        self.stopped = False
        img, n = redact(shot, wins, self.protect, self.home)
        _, _, sw, sh = self._scaled_size()
        img = img.convert("RGB").resize((sw, sh))
        buf = io.BytesIO()
        img.save(buf, "PNG", optimize=True)
        rw, rh = self.io.size()
        active = fg.title if fg else "none"
        note = f" {n} protected window(s) are blacked out; leave them alone." if n else ""
        return {"content": [
            {"type": "image", "data": base64.b64encode(buf.getvalue()).decode(), "mimeType": "image/png"},
            {"type": "text", "text": f"Screen {sw}x{sh} (scaled from {rw}x{rh}); use these coordinates. "
                                     f"Active window: {active}.{note}"}]}

    async def mouse(self, action: str, x: float, y: float, x2: float | None = None, y2: float | None = None,
                    amount: int | None = None) -> dict:
        if action not in MOUSE_ACTIONS:
            return _text(f"Unknown action {action!r}; use one of {', '.join(MOUSE_ACTIONS)}.")
        rx, ry = self._to_real(x, y)
        pts = [(rx, ry)]
        if action == "drag":
            if x2 is None or y2 is None:
                return _text("drag needs x2 and y2.")
            pts.append(self._to_real(x2, y2))
        why = self._block_reason(pts)
        if why:
            self._say("Refused: off-limits")
            return _refused(why)
        io_ = self.io
        what = {"move": "Moving the mouse", "drag": "Dragging", "scroll": "Scrolling", "click": "Clicking",
                "double_click": "Double-clicking", "right_click": "Right-clicking"}[action]
        self._say(f"{what} at {int(x)},{int(y)}")  # first: the HUD shrinks to its strip before the click lands
        await asyncio.sleep(SETTLE)
        if action == "move":
            err = await self._do(io_.move, rx, ry)
        elif action == "drag":
            err = await self._do(io_.drag, rx, ry, *pts[1])
        elif action == "scroll":
            err = await self._do(io_.scroll, rx, ry, int(amount or -5))
        else:
            err = await self._do(io_.click, rx, ry, "right" if action == "right_click" else "left",
                                 2 if action == "double_click" else 1)
        if err:
            return err
        return _text(f"Done ({action} at {int(x)},{int(y)}). Look at the screen to check the result.")

    async def keyboard(self, text: str | None = None, keys: str | None = None) -> dict:
        if not text and not keys:
            return _text("Give text to type or keys to press (e.g. 'ctrl+s', 'enter', 'win').")
        kw = mentions_keyword(f"{text or ''} {keys or ''}", self.protect.keywords)
        if kw:
            return _refused(f"that text names protected material ({kw})")
        parts = [k.strip().lower() for k in (keys or "").split("+") if k.strip()]
        why = self._block_reason(typing=bool(text), keys="+".join(parts) or None)
        if why:
            self._say("Refused: off-limits")
            return _refused(why)
        self._say(f"Typing “{text[:40]}”" if text else f"Pressing {'+'.join(parts)}")
        await asyncio.sleep(SETTLE)
        err = await (self._do(self.io.type_text, text) if text else self._do(self.io.hotkey, *parts))
        if err:
            return err
        return _text("Done. Look at the screen to check the result.")

    async def ask(self, question: str) -> dict:
        confirm = self.confirm_getter()
        if not confirm:
            return _text("There is no way to ask the user right now; don't do it.")
        self._say("Asking you")
        ok = await confirm(question)
        return _text("The user said yes; go ahead." if ok else "The user said no (or didn't answer); don't do it.")

    def mcp_tools(self) -> list:
        from claude_agent_sdk import tool

        @tool("screen_look", "Take a screenshot of the user's screen to see it. Call it before acting and after "
              "each action to check the result. Off-limits windows appear black.", {})
        async def _look(args):
            return await self.look()

        @tool("mouse", "Use the mouse at screenshot coordinates. action = move | click | double_click | "
              "right_click | drag (needs x2, y2) | scroll (amount: negative = down).",
              {"type": "object", "required": ["action", "x", "y"], "properties": {
                  "action": {"type": "string", "enum": list(MOUSE_ACTIONS)},
                  "x": {"type": "number"}, "y": {"type": "number"}, "x2": {"type": "number"},
                  "y2": {"type": "number"}, "amount": {"type": "integer"}}})
        async def _mouse(args):
            return await self.mouse(args.get("action", "click"), args.get("x", 0), args.get("y", 0),
                                    args.get("x2"), args.get("y2"), args.get("amount"))

        @tool("keyboard", "Type text into the active window, or press keys/shortcuts like 'enter', 'ctrl+s', "
              "'alt+tab', 'win'. Give either text or keys.",
              {"type": "object", "properties": {"text": {"type": "string"}, "keys": {"type": "string"}}})
        async def _keyboard(args):
            return await self.keyboard(args.get("text"), args.get("keys"))

        @tool("ask_permission", "Ask the user a short yes/no question out loud and wait for the answer. "
              "Use it before deleting, installing, sending or buying anything.", {"question": str})
        async def _ask(args):
            return await self.ask(args.get("question", "Shall I go ahead?"))

        return [_look, _mouse, _keyboard, _ask]
