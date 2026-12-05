from pathlib import Path

from PIL import Image

from jarvis.computer.guard import WindowInfo, protected_reason, redact, window_at
from jarvis.config import load_config

P = load_config(Path(__file__).resolve().parents[1] / "config.toml").protect
HOME = Path.home()


def w(title, exe="notepad.exe", rect=(0, 0, 100, 100), folder=None, hwnd=1):
    return WindowInfo(hwnd, title, exe, rect, folder)


def test_protected_reasons():
    assert protected_reason(w("Registry Editor", r"C:\Windows\regedit.exe"), P, HOME)
    assert protected_reason(w("Taxes_2026.xlsx - Excel", "EXCEL.EXE"), P, HOME)
    assert protected_reason(w("Ledger", "explorer.exe", folder=str(HOME / "Downloads" / "Ledger")), P, HOME)
    assert protected_reason(w("x", "explorer.exe", folder=r"C:\Windows\System32"), P, HOME)
    assert protected_reason(w("System32", "explorer.exe"), P, HOME)
    assert protected_reason(w(r"C:\Program Files", "explorer.exe"), P, HOME)
    assert protected_reason(w("x", "explorer.exe", folder=str(HOME / ".ssh")), P, HOME)
    assert protected_reason(w("notes.txt - Notepad"), P, HOME) is None
    assert protected_reason(w("Windows Terminal", "WindowsTerminal.exe"), P, HOME) is None


def test_localized_explorer_titles():
    assert protected_reason(w("System32 : Explorateur de fichiers", "explorer.exe"), P, HOME)
    assert protected_reason(w("Program Files - File Explorer", "explorer.exe"), P, HOME)
    assert protected_reason(w("Downloads : Explorateur de fichiers", "explorer.exe"), P, HOME) is None


def test_window_at_returns_topmost():
    top = w("a", rect=(0, 0, 50, 50), hwnd=1)
    under = w("b", rect=(0, 0, 200, 200), hwnd=2)
    assert window_at(10, 10, [top, under]) is top
    assert window_at(100, 100, [top, under]) is under
    assert window_at(500, 500, [top, under]) is None


def test_redact_blacks_out_protected_even_when_covered():
    img = Image.new("RGB", (300, 200), (255, 255, 255))
    cover = w("notes - Notepad", rect=(0, 0, 120, 120), hwnd=1)
    taxes = w("Taxes.xlsx - Excel", "EXCEL.EXE", rect=(50, 50, 150, 150), hwnd=2)
    out, n = redact(img, [cover, taxes], P, HOME)
    assert n == 1
    assert out.getpixel((60, 60)) == (0, 0, 0)          # covered part too
    assert out.getpixel((140, 140)) == (0, 0, 0)
    assert out.getpixel((10, 10)) == (255, 255, 255)
    assert out.getpixel((200, 180)) == (255, 255, 255)
    assert img.getpixel((60, 60)) == (255, 255, 255)    # original untouched
