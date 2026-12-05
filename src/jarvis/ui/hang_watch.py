"""Watchdog for the window (GUI) thread: if it stops answering, write every thread's stack to the log.

Windows kills a window that stays frozen, so the stacks logged here are the only record of where it got stuck.
"""
from __future__ import annotations

import logging
import sys
import threading
import traceback
from typing import Callable

log = logging.getLogger(__name__)
WM_NULL, SMTO_ABORTIFHUNG = 0x0000, 0x0002


def thread_stacks() -> str:
    names = {t.ident: t.name for t in threading.enumerate()}
    out = []
    for ident, frame in sys._current_frames().items():
        out.append(f"--- Thread {names.get(ident, '?')} ({ident}):\n" + "".join(traceback.format_stack(frame)))
    return "\n".join(out)


class HangWatch:
    def __init__(self, ping: Callable[[], bool], dump: Callable[[str], None] | None = None) -> None:
        self.ping = ping
        self.dump = dump or (lambda s: log.error("window thread not responding; thread stacks:\n%s", s))
        self.hung = False

    def check(self) -> None:
        try:
            ok = bool(self.ping())
        except Exception as e:
            log.debug("hang ping failed: %s", e)
            ok = False
        if ok:
            if self.hung:
                log.warning("window thread responding again")
            self.hung = False
        elif not self.hung:
            self.hung = True
            self.dump(thread_stacks())

    def run(self, stop: threading.Event, interval: float = 2.0) -> None:
        while not stop.wait(interval):
            self.check()


def win32_ping(hwnd_getter: Callable[[], int | None], timeout_ms: int = 3000) -> Callable[[], bool]:
    """Ping a window with WM_NULL; False if its thread doesn't answer within timeout_ms."""
    import ctypes

    def ping() -> bool:
        hwnd = hwnd_getter()
        if not hwnd:
            return True  # no window yet: nothing to watch
        res = ctypes.c_size_t()
        return bool(ctypes.windll.user32.SendMessageTimeoutW(hwnd, WM_NULL, 0, 0, SMTO_ABORTIFHUNG, timeout_ms,
                                                             ctypes.byref(res)))
    return ping
