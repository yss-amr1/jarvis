"""Real screen/mouse/keyboard I/O for the primary monitor (Win32 + pyautogui). Visible on purpose:
the cursor glides to each target so the user can watch."""
from __future__ import annotations

import ctypes
import logging
import os
import time
from ctypes import wintypes

from jarvis.computer.guard import WindowInfo

log = logging.getLogger(__name__)
GLIDE = 0.3
KEY_ALIASES = {"win": "winleft", "windows": "winleft", "cmd": "winleft", "control": "ctrl", "escape": "esc",
               "return": "enter", "del": "delete", "pgup": "pageup", "pgdn": "pagedown"}


def make_dpi_aware() -> None:
    """Physical pixels everywhere (screenshots, window rects, mouse). Call once, early."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# -- unicode typing via SendInput ------------------------------------------------
KEYEVENTF_UNICODE, KEYEVENTF_KEYUP, INPUT_KEYBOARD = 0x0004, 0x0002, 1


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("ki", _KEYBDINPUT), ("pad", ctypes.c_byte * 32)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


def _send_unicode(ch: str) -> None:
    for unit in ch.encode("utf-16-le").decode("utf-16-le"):
        code = ord(unit)
        down = _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code, KEYEVENTF_UNICODE, 0, 0))
        up = _INPUT(type=INPUT_KEYBOARD, ki=_KEYBDINPUT(0, code, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, 0))
        arr = (_INPUT * 2)(down, up)
        ctypes.windll.user32.SendInput(2, arr, ctypes.sizeof(_INPUT))


class Win32ScreenIO:
    def __init__(self) -> None:
        import pyautogui
        pyautogui.FAILSAFE = True   # mouse into the top-left corner aborts
        pyautogui.PAUSE = 0.05
        self.pg = pyautogui
        self._pid = os.getpid()
        self._com = False

    # -- reading ------------------------------------------------------------
    def size(self) -> tuple[int, int]:
        return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)

    def grab(self):
        from PIL import ImageGrab
        return ImageGrab.grab()  # primary monitor

    def _explorer_folders(self) -> dict[int, list[str]] | None:
        """HWND -> paths of all its Explorer tabs (tabs share the HWND). None = lookup failed."""
        out: dict[int, list[str]] = {}
        try:
            import pythoncom
            import win32com.client
            if not self._com:
                pythoncom.CoInitialize()
                self._com = True
            for w in win32com.client.Dispatch("Shell.Application").Windows():
                try:
                    out.setdefault(int(w.HWND), []).append(str(w.Document.Folder.Self.Path))
                except Exception:
                    continue
        except Exception as e:
            log.warning("explorer folder lookup failed: %s", e)
            return None
        return out

    def element_name(self, x: int, y: int) -> str:
        """Name of the UI item under a point (e.g. a file/folder in Explorer) via UI Automation."""
        import comtypes.client
        from ctypes.wintypes import POINT
        if getattr(self, "_uia", None) is None:
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen.UIAutomationClient import CUIAutomation, IUIAutomation
            self._uia = comtypes.client.CreateObject(CUIAutomation, interface=IUIAutomation)
        el = self._uia.ElementFromPoint(POINT(int(x), int(y)))
        return str(el.CurrentName or "") if el else ""

    def _info(self, hwnd: int, folders: dict[int, list[str]] | None) -> WindowInfo:
        import psutil
        import win32gui
        import win32process
        cls = win32gui.GetClassName(hwnd)
        if folders is None:
            paths = ["?"] if cls == "CabinetWClass" else []
        else:
            paths = folders.get(int(hwnd), [])
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            proc = psutil.Process(pid)
            try:
                exe = proc.exe()
            except psutil.AccessDenied:
                exe = proc.name()
        except psutil.Error:
            exe = ""
        return WindowInfo(int(hwnd), win32gui.GetWindowText(hwnd), exe, tuple(win32gui.GetWindowRect(hwnd)),
                          paths[0] if paths else None, cls=cls, extra_folders=tuple(paths[1:]))

    @staticmethod
    def _cloaked(hwnd: int) -> bool:
        val = ctypes.c_int(0)
        try:
            ctypes.windll.dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            return False
        return bool(val.value)

    def windows(self) -> list[WindowInfo]:
        import win32gui
        import win32process
        hwnds: list[int] = []

        def cb(h, _):
            if not win32gui.IsWindowVisible(h) or win32gui.IsIconic(h) or self._cloaked(h):
                return True
            left, top, right, bottom = win32gui.GetWindowRect(h)
            if right - left < 2 or bottom - top < 2:
                return True
            if win32process.GetWindowThreadProcessId(h)[1] == self._pid:
                return True  # Jarvis's own HUD
            hwnds.append(h)
            return True
        win32gui.EnumWindows(cb, None)  # z-order, top-most first
        folders = self._explorer_folders()
        return [self._info(h, folders) for h in hwnds]

    def foreground(self) -> WindowInfo | None:
        import win32gui
        h = win32gui.GetForegroundWindow()
        if not h:
            return None
        return self._info(h, self._explorer_folders())

    # -- acting (all visible) -------------------------------------------------
    def move(self, x: int, y: int, duration: float = GLIDE) -> None:
        self.pg.moveTo(x, y, duration=duration)

    def click(self, x: int, y: int, button: str = "left", count: int = 1) -> None:
        self.pg.moveTo(x, y, duration=GLIDE)
        self.pg.click(x, y, clicks=count, interval=0.08, button=button)

    def drag(self, x1: int, y1: int, x2: int, y2: int) -> None:
        self.pg.moveTo(x1, y1, duration=GLIDE)
        self.pg.dragTo(x2, y2, duration=0.6, button="left")

    def scroll(self, x: int, y: int, amount: int) -> None:
        self.pg.moveTo(x, y, duration=GLIDE)
        self.pg.scroll(int(amount) * 120)

    def type_text(self, text: str) -> None:
        for ch in text:
            if self.pg.position() == (0, 0):
                raise self.pg.FailSafeException("mouse moved to the corner")
            if ch == "\n":
                self.pg.press("enter")
            elif ch == "\t":
                self.pg.press("tab")
            else:
                _send_unicode(ch)
            time.sleep(0.02)

    def hotkey(self, *keys: str) -> None:
        keys = tuple(KEY_ALIASES.get(k, k) for k in keys)
        if len(keys) == 1:
            self.pg.press(keys[0])
        else:
            self.pg.hotkey(*keys)
