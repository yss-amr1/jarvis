"""Absolute limits: enterprise/tax folders (Acme, Taxes, Ledger) are off-limits to every local channel."""
import dataclasses
from pathlib import Path

from jarvis.config import load_config
from jarvis.nightly.sources import iter_sources
from jarvis.tools.policy import classify_tool_call, mentions_keyword

ROOT = Path(__file__).resolve().parents[1]
CFG = load_config(ROOT / "config.toml")
P = CFG.protect
KW = P.keywords
HOME = Path.home()


def decide(tool, **args):
    return classify_tool_call(tool, args, home=HOME, cwd=HOME / "JarvisWorkspace", protect=P).action


def test_config_loads_protect():
    assert P.keywords == ("Acme", "Taxes", "Ledger")
    assert HOME / "Downloads" / "Taxes" in P.paths
    assert all(p.is_absolute() for p in P.paths)
    assert "regedit.exe" in P.programs and "System32" in P.system_folder_names


def test_keyword_match_rules():
    assert mentions_keyword("C:/Users/x/Downloads/Taxes/a.xlsx", KW) == "Taxes"
    assert mentions_keyword("Ledger_COMPLET_00", KW) == "Ledger"
    assert mentions_keyword("from contextvars import x", KW) is None
    assert mentions_keyword("the acme report", KW) == "Acme"


def test_read_of_protected_folder_blocked():
    assert decide("Read", file_path=str(HOME / "Downloads" / "Taxes" / "x.pdf")) == "block"
    assert decide("Glob", pattern="~/Downloads/Ledger*/**") == "block"
    assert decide("Grep", pattern="total", path=str(HOME / "Downloads" / "Acme")) == "block"
    assert decide("Write", file_path=str(HOME / "Downloads" / "Ledger_Full_2024" / "n.txt")) == "block"


def test_protected_path_without_keyword_in_args_blocked(tmp_path):
    p = dataclasses.replace(P, paths=(tmp_path / "secretco",))
    d = classify_tool_call("Read", {"file_path": str(tmp_path / "secretco" / "a.txt")}, home=HOME, cwd=HOME, protect=p)
    assert d.action == "block"


def test_shell_touching_protected_blocked():
    assert decide("PowerShell", command=r"Get-Content ~\Downloads\Acme\f.docx") == "block"
    assert decide("PowerShell", command=r"dir $HOME\Downloads | findstr Taxes") == "block"


def test_unrelated_still_allowed():
    assert decide("Read", file_path=str(HOME / "Downloads" / "notes.txt")) == "allow"
    assert decide("WebSearch", query="Taxes rate Morocco") == "allow"
    assert decide("PowerShell", command="python -c \"import contextvars\"") != "block"


def test_nightly_skips_protected(tmp_path):
    home = tmp_path / "home"
    for f in ("Downloads/Taxes/a.pdf", "Downloads/ok.pdf", "Downloads/Ledger_COMPLET_X/b.pdf", "Downloads/misc/acme.pdf"):
        (home / f).parent.mkdir(parents=True, exist_ok=True)
        (home / f).write_bytes(b"x" * 20)
    n = dataclasses.replace(CFG.nightly, sources=(home / "Downloads",), exclude_paths=())
    cfg = dataclasses.replace(CFG, nightly=n, paths=dataclasses.replace(CFG.paths, workspace=home / "JarvisWorkspace"))
    got = {i.path.name for i in iter_sources(cfg, home=home)}
    assert got == {"ok.pdf"}
