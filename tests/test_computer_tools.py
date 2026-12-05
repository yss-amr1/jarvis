import base64
import io
from pathlib import Path

from PIL import Image

from jarvis.computer.guard import WindowInfo
from jarvis.computer.tools import ComputerTools
from jarvis.config import load_config

P = load_config(Path(__file__).resolve().parents[1] / "config.toml").protect
HOME = Path.home()
NOTEPAD = WindowInfo(1, "notes.txt - Notepad", "notepad.exe", (0, 0, 1920, 1080))
Taxes = WindowInfo(2, "Taxes.xlsx - Excel", "EXCEL.EXE", (1000, 0, 1920, 500))


class FailSafeException(Exception):
    pass


class FakeIO:
    def __init__(self, windows=(NOTEPAD,), fg=NOTEPAD, broken=False):
        self.calls, self._windows, self.fg, self.broken = [], list(windows), fg, broken

    def size(self):
        return 1920, 1080

    def grab(self):
        return Image.new("RGB", (1920, 1080), (255, 255, 255))

    def windows(self):
        if self.broken:
            raise OSError("EnumWindows failed")
        return self._windows

    def foreground(self):
        if self.broken:
            raise OSError("no foreground")
        return self.fg

    def move(self, x, y, duration=0.3):
        self.calls.append(("move", x, y))

    def click(self, x, y, button="left", count=1):
        self.calls.append(("click", x, y, button, count))

    def drag(self, x1, y1, x2, y2):
        self.calls.append(("drag", x1, y1, x2, y2))

    def scroll(self, x, y, amount):
        self.calls.append(("scroll", x, y, amount))

    def type_text(self, text):
        self.calls.append(("type", text))

    def hotkey(self, *keys):
        self.calls.append(("hotkey", keys))


def make(io_=None, confirm=None):
    events = []
    t = ComputerTools(io_ or FakeIO(), P, HOME, publish=lambda kind, **d: events.append((kind, d)),
                      confirm_getter=lambda: confirm)
    return t, events


def text_of(result):
    return " ".join(c["text"] for c in result["content"] if c["type"] == "text")


def image_of(result):
    data = next(c["data"] for c in result["content"] if c["type"] == "image")
    return Image.open(io.BytesIO(base64.b64decode(data)))


async def test_look_downscales_and_reports_scale():
    t, _ = make()
    r = await t.look()
    assert image_of(r).size == (1366, 768)
    assert "1366x768" in text_of(r) and "notes.txt - Notepad" in text_of(r)


async def test_click_scales_to_real_pixels():
    fio = FakeIO()
    t, events = make(fio)
    await t.look()
    r = await t.mouse("click", 683, 384)
    assert ("click", 960, 540, "left", 1) in fio.calls
    assert not text_of(r).startswith("Refused")
    assert events and events[-1][0] == "computer"


async def test_click_into_protected_window_refused():
    fio = FakeIO(windows=(Taxes, NOTEPAD))
    t, _ = make(fio)
    r = await t.mouse("click", 1200 * 1366 // 1920, 100 * 1366 // 1920)
    assert text_of(r).startswith("Refused")
    assert not [c for c in fio.calls if c[0] == "click"]


async def test_keyboard_refused_when_foreground_protected():
    fio = FakeIO(windows=(Taxes, NOTEPAD), fg=Taxes)
    t, _ = make(fio)
    r = await t.keyboard(text="hello")
    assert text_of(r).startswith("Refused") and not fio.calls


async def test_typing_protected_keyword_refused():
    fio = FakeIO()
    t, _ = make(fio)
    r = await t.keyboard(text=r"C:\Users\me\Downloads\Taxes")
    assert text_of(r).startswith("Refused") and not fio.calls


async def test_guard_failure_fails_closed():
    fio = FakeIO(broken=True)
    t, _ = make(fio)
    assert text_of(await t.mouse("click", 10, 10)).startswith("Refused")
    assert text_of(await t.keyboard(keys="ctrl+s")).startswith("Refused")
    assert text_of(await t.look()).startswith("Refused")
    assert not fio.calls


async def test_look_redacts_protected_window():
    t, _ = make(FakeIO(windows=(Taxes, NOTEPAD)))
    r = await t.look()
    img = image_of(r)
    assert img.getpixel((1100 * 1366 // 1920, 100 * 1366 // 1920))[:3] == (0, 0, 0)
    assert img.getpixel((100, 100))[:3] == (255, 255, 255)
    assert "1 protected window" in text_of(r)


async def test_failsafe_stops_until_next_look():
    fio = FakeIO()

    def boom(*a, **k):
        raise FailSafeException()
    fio.click = boom
    t, _ = make(fio)
    assert "moved the mouse to the corner" in text_of(await t.mouse("click", 10, 10))
    assert text_of(await t.keyboard(text="x")).startswith("Refused")
    await t.look()
    assert not text_of(await t.keyboard(text="x")).startswith("Refused")


async def test_hotkey_parsing():
    fio = FakeIO()
    t, _ = make(fio)
    await t.keyboard(keys="ctrl+shift+s")
    assert ("hotkey", ("ctrl", "shift", "s")) in fio.calls


async def test_ask_permission_uses_confirmer():
    async def no(q):
        return False

    async def yes(q):
        return True
    t, _ = make(confirm=no)
    assert "said no" in text_of(await t.ask("Delete the old installers?"))
    t, _ = make(confirm=yes)
    assert "said yes" in text_of(await t.ask("Delete the old installers?"))
