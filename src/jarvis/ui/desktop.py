"""Desktop shell: pywebview windows (dashboard + corner pill) on the main thread, tray icon,
and the asyncio core in a background LoopThread."""
from __future__ import annotations

import logging
import threading
from typing import Awaitable, Callable

from jarvis.ui.loop_thread import LoopThread
from jarvis.ui.tray import Tray

log = logging.getLogger(__name__)
PILL_W, PILL_H = 340, 72
STRIP_W, STRIP_H = 520, 48
GWL_EXSTYLE = -20
WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_LAYERED, WS_EX_NOACTIVATE = 0x20, 0x80, 0x80000, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11
EXCLUDE_FROM_CAPTURE = True  # tests may switch this off to screenshot the HUD itself


def _set_window_style(hwnd: int, click_through: bool) -> None:
    """Never steals focus, not in Alt+Tab, invisible to screenshots; click-through only as the strip."""
    import ctypes
    u = ctypes.windll.user32
    u.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    u.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    ex = u.GetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE) | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_LAYERED
    ex = ex | WS_EX_TRANSPARENT if click_through else ex & ~WS_EX_TRANSPARENT
    u.SetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, ex)
    u.SetLayeredWindowAttributes(ctypes.c_void_p(hwnd), 0, 255, 2)  # LWA_ALPHA, fully opaque
    u.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE if EXCLUDE_FROM_CAPTURE else 0)


class _HudApi:
    """The only thing the HUD page may call (window.pywebview.api.dismiss)."""
    def __init__(self, app: "DesktopApp") -> None:
        self._app = app

    def dismiss(self) -> None:
        self._app.dismiss_hud()


class DesktopApp:
    def __init__(self, cfg) -> None:
        self.cfg = cfg
        self.ready = threading.Event()
        self.assistant = None
        self.dash = self.pill = self.hud = None
        self.tray: Tray | None = None
        self.loop_thread: LoopThread | None = None
        self._quitting = False
        self.show_on_start = False  # desktop shortcut: open the big window right away
        from jarvis.ui.hud_controller import HudController
        self.hud_ctl = HudController(cfg.hud)
        self._hud_lock = threading.Lock()

    # -- called from the asyncio thread ------------------------------------
    def attach(self, assistant) -> None:
        self.assistant = assistant
        self.ready.set()

    def on_state(self, state: str) -> None:
        if self.tray:
            self.tray.set_state(state)

    def on_hud_event(self, e: dict) -> None:
        with self._hud_lock:
            mode = self.hud_ctl.on_event(e)
        if mode:
            self._apply_hud(mode)

    def dismiss_hud(self) -> None:
        with self._hud_lock:
            mode = self.hud_ctl.dismiss()
        if mode:
            self._apply_hud(mode)

    def _apply_hud(self, mode: str) -> None:
        w = self.hud
        if not w:
            return
        try:
            import webview
            if mode == "hidden":
                w.hide()
                return
            screens = webview.screens
            sc = screens[self.cfg.hud.monitor] if self.cfg.hud.monitor < len(screens) else screens[0]
            if mode == "full":
                w.resize(sc.width, sc.height)
                w.move(sc.x, sc.y)
            else:
                w.resize(STRIP_W, STRIP_H)
                w.move(sc.x + (sc.width - STRIP_W) // 2, sc.y + 8)
            w.evaluate_js(f"window.jarvisMode && window.jarvisMode('{mode}')")
            import ctypes
            u = ctypes.windll.user32
            hwnd = int(w.native.Handle.ToInt64())
            prev = u.GetForegroundWindow()
            _set_window_style(hwnd, click_through=(mode == "strip"))
            w.show()  # must go through pywebview, or WebView2 never paints
            if prev and prev != hwnd and u.GetForegroundWindow() != prev:
                u.SetForegroundWindow(prev)  # hand the keyboard straight back to what the user was using
        except Exception as e:
            log.warning("HUD window update failed: %s", e)

    def window_action(self, name: str) -> None:
        (self.show_dashboard if name == "show_dashboard" else self.hide_dashboard)()

    # -- window control (thread-safe pywebview calls) ------------------------
    def show_dashboard(self) -> None:
        if self.dash:
            self.dash.show()
            self.dash.maximize()  # big window: the chat needs the room
        if self.pill:
            self.pill.hide()

    def hide_dashboard(self) -> None:
        if self.dash:
            self.dash.hide()
        if self.pill and self.cfg.ui.pill:
            self.pill.show()

    def toggle_mute(self) -> None:
        a = self.assistant
        if a and self.loop_thread:
            self.loop_thread.call_soon(a.set_muted, not a.muted)

    def quit(self) -> None:
        self._quitting = True
        import webview
        for w in list(webview.windows):
            try:
                w.destroy()
            except Exception:
                pass

    def _on_dash_closing(self):
        if self._quitting:
            return True
        self.hide_dashboard()  # the X button hides; quitting is in the tray menu
        return False

    def _start_hang_watch(self, stop: threading.Event) -> None:
        """Log all thread stacks if the window thread freezes (Windows then kills Jarvis)."""
        from jarvis.ui.hang_watch import HangWatch, win32_ping
        cached: dict = {}

        def hwnd():
            if "h" not in cached:
                try:
                    cached["h"] = int(self.dash.native.Handle.ToInt64())  # read once; the handle never changes
                except Exception:
                    return None
            return cached["h"]
        watch = HangWatch(win32_ping(hwnd))
        threading.Thread(target=watch.run, args=(stop,), name="hang-watch", daemon=True).start()

    # -- main thread -----------------------------------------------------------
    def run(self, core: Callable[["DesktopApp"], Awaitable[int]]) -> int:
        import webview
        self.loop_thread = LoopThread(lambda: core(self))
        self.loop_thread.start()
        while not self.ready.wait(0.5):
            if not self.loop_thread.thread.is_alive():
                if self.loop_thread.error:
                    raise self.loop_thread.error
                return 1
        url = f"http://127.0.0.1:{self.cfg.ui.port}"
        self.dash = webview.create_window("Jarvis", url, width=1440, height=900, min_size=(1000, 640),
                                          hidden=not self.show_on_start, maximized=self.show_on_start,
                                          background_color="#050B10")
        self.dash.events.closing += self._on_dash_closing
        if self.cfg.ui.pill:
            try:
                screen = webview.screens[0]
                x, y = screen.width - PILL_W - 24, screen.height - PILL_H - 64
            except Exception:
                x = y = None
            self.pill = webview.create_window("Jarvis pill", f"{url}/pill", width=PILL_W, height=PILL_H, x=x, y=y,
                                              frameless=True, on_top=True, easy_drag=True, resizable=False,
                                              focus=False, background_color="#050B10")
            self.pill.events.closing += lambda: self._quitting
        if self.cfg.hud.fullscreen_on_wake or self.cfg.hud.strip_while_working:
            self.hud = webview.create_window("J.A.R.V.I.S.", f"{url}/arc", width=STRIP_W, height=STRIP_H,
                                             frameless=True, on_top=True, focus=False, hidden=True, resizable=False,
                                             background_color="#02070C", js_api=_HudApi(self))
            self.hud.events.closing += lambda: self._quitting
        self.tray = Tray(on_show=self.show_dashboard, on_toggle_mute=self.toggle_mute, on_quit=self.quit,
                         is_muted=lambda: bool(self.assistant and self.assistant.muted))
        self.tray.start()
        stop_watch = threading.Event()
        self._start_hang_watch(stop_watch)
        try:
            webview.start(gui="edgechromium")
        finally:
            stop_watch.set()
            self.tray.stop()
            self.loop_thread.stop()
        return 1 if self.loop_thread.error else 0  # non-zero lets Task Scheduler restart Jarvis
