"""Final-review regressions (HUD + computer use): absolute limits must hold on every channel."""
from pathlib import Path

from PIL import Image

from jarvis.computer.guard import WindowInfo, protected_reason
from jarvis.config import HudCfg, load_config
from jarvis.tools.policy import classify_tool_call
from jarvis.ui.hud_controller import HudController
from test_computer_tools import NOTEPAD, FakeIO, make, text_of

CFG = load_config(Path(__file__).resolve().parents[1] / "config.toml")
P = CFG.protect
HOME = Path.home()
DL = HOME / "Downloads"


def decide(tool, **args):
    return classify_tool_call(tool, args, home=HOME, cwd=HOME / "JarvisWorkspace", protect=P).action


# C1
def test_legacy_unredacted_screenshot_tool_removed():
    from jarvis.tools.system_tools import create_jarvis_server
    _, names = create_jarvis_server(CFG)
    assert "mcp__jarvis__screenshot" not in names


# C2
def test_search_or_recursion_over_a_parent_of_protected_folders_blocked():
    assert decide("Grep", pattern="facture", path="~/Downloads") == "block"
    assert decide("Glob", pattern="**/*.pdf", path="~/Downloads") == "block"
    assert decide("Glob", pattern="~/Downloads/**/*.pdf") == "block"
    assert decide("PowerShell", command=r"Get-ChildItem ~\Downloads -Recurse | Select-String x") == "block"
    assert decide("PowerShell", command=r"Get-ChildItem ~\Downloads\Plas* -Recurse") == "block"
    assert decide("PowerShell", command=r"type %USERPROFILE%\Downloads\T?xes\*.csv") == "block"
    assert decide("PowerShell", command=r"cd ~\Downloads; dir /s") == "block"


def test_non_recursive_parent_listing_and_unrelated_search_still_allowed():
    assert decide("PowerShell", command=r"Get-ChildItem ~\Downloads") == "allow"
    assert decide("Grep", pattern="x", path="~/Downloads/01_Documents") == "allow"
    assert decide("Read", file_path=str(DL / "notes.txt")) == "allow"


# C3
TERM = WindowInfo(9, "Windows PowerShell", r"C:\x\WindowsTerminal.exe", (0, 0, 1920, 1080))
RUN = WindowInfo(9, "Exécuter", "explorer.exe", (0, 900, 400, 1080), cls="#32770")


async def test_typing_into_terminal_or_run_dialog_refused():
    for fg in (TERM, RUN):
        fio = FakeIO(windows=(fg,), fg=fg)
        t, _ = make(fio)
        assert text_of(await t.keyboard(text="Remove-Item x -Recurse")).startswith("Refused")
        assert not fio.calls


# C4
EXPLORER_DL = WindowInfo(3, "Downloads : Explorateur de fichiers", "explorer.exe", (0, 0, 1920, 1080),
                         str(DL), cls="CabinetWClass")


async def test_clicking_or_dragging_a_protected_item_refused():
    fio = FakeIO(windows=(EXPLORER_DL,), fg=EXPLORER_DL)
    fio.element_name = lambda x, y: "Taxes" if x < 500 else "photos"
    t, _ = make(fio)
    assert text_of(await t.mouse("right_click", 100, 100)).startswith("Refused")
    assert text_of(await t.mouse("drag", 800, 100, 100, 100)).startswith("Refused")   # drop onto Taxes
    assert not [c for c in fio.calls if c[0] in ("click", "drag")]
    assert not text_of(await t.mouse("click", 900, 100)).startswith("Refused")


async def test_destructive_keys_refused_in_parent_of_protected_folder():
    fio = FakeIO(windows=(EXPLORER_DL,), fg=EXPLORER_DL)
    t, _ = make(fio)
    for keys in ("delete", "shift+delete", "ctrl+a", "ctrl+x", "f2"):
        assert text_of(await t.keyboard(keys=keys)).startswith("Refused"), keys
    assert not text_of(await t.keyboard(keys="ctrl+n")).startswith("Refused")


# I5 / I6
def test_any_protected_explorer_tab_protects_the_window():
    w = WindowInfo(4, "2024 - File Explorer", "explorer.exe", (0, 0, 9, 9), str(HOME / "Documents"),
                   cls="CabinetWClass", extra_folders=(str(DL / "Taxes" / "2024"),))
    assert protected_reason(w, P, HOME)


def test_unknown_explorer_folder_fails_closed_but_desktop_does_not():
    assert protected_reason(WindowInfo(5, "2024", "explorer.exe", (0, 0, 9, 9), "?", cls="CabinetWClass"), P, HOME)
    assert protected_reason(WindowInfo(6, "Program Manager", "explorer.exe", (0, 0, 9, 9), None, cls="Progman"), P, HOME) is None


# I7
async def test_look_refused_when_screenshot_and_screen_sizes_disagree():
    fio = FakeIO()
    fio.grab = lambda: Image.new("RGB", (2400, 1350))
    t, _ = make(fio)
    assert text_of(await t.look()).startswith("Refused")


# I8
async def test_computer_event_published_before_acting():
    fio = FakeIO()
    t, events = make(fio)
    seen = []
    fio.click = lambda *a, **k: seen.append(len(events))
    await t.mouse("click", 10, 10)
    assert seen and seen[0] >= 1


def test_hud_stays_strip_while_speaking_and_returns_full_on_reply_done():
    c = HudController(HudCfg())
    c.on_event({"kind": "state", "state": "listening"})
    c.on_event({"kind": "computer", "action": "x"})
    assert c.on_event({"kind": "state", "state": "speaking"}) is None
    assert c.on_event({"kind": "reply_done", "text": "done"}) == "full"
