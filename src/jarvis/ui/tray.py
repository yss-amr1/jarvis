"""System tray icon (pystray): colour = state; menu = status, dashboard, mute, quit."""
from __future__ import annotations

from typing import Callable

from PIL import Image, ImageDraw

STATE_COLORS = {
    "idle": (120, 140, 150), "listening": (34, 211, 238), "followup": (34, 211, 238),
    "thinking": (217, 119, 6), "speaking": (34, 197, 94), "muted": (239, 68, 68), "lost": (239, 68, 68),
}


def make_icon(state: str) -> Image.Image:
    color = STATE_COLORS.get(state, STATE_COLORS["idle"])
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((4, 4, 60, 60), outline=color + (255,), width=5)
    d.ellipse((18, 18, 46, 46), fill=color + (255,))
    if state == "lost":
        d.ellipse((42, 0, 63, 21), fill=(255, 255, 255, 255))  # 'mic lost' badge
        d.line((47, 10, 58, 10), fill=color + (255,), width=4)
    return img


class Tray:
    def __init__(self, *, on_show: Callable[[], None], on_toggle_mute: Callable[[], None],
                 on_quit: Callable[[], None], is_muted: Callable[[], bool]) -> None:
        import pystray
        self.state = "idle"
        menu = pystray.Menu(
            pystray.MenuItem(lambda _: f"Jarvis — {self.state}", None, enabled=False),
            pystray.MenuItem("Show dashboard", lambda *_: on_show(), default=True),
            pystray.MenuItem("Mute", lambda *_: on_toggle_mute(), checked=lambda _: is_muted()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Quit Jarvis", lambda *_: on_quit()),
        )
        self.icon = pystray.Icon("jarvis", make_icon("idle"), "Jarvis — idle", menu)

    def start(self) -> None:
        self.icon.run_detached()

    def set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        self.icon.icon = make_icon(state)
        self.icon.title = f"Jarvis — {state}"
        self.icon.update_menu()

    def stop(self) -> None:
        try:
            self.icon.stop()
        except Exception:
            pass
