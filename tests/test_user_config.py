"""Per-user settings live outside the repo (%APPDATA%\Jarvis\config.toml) and are layered over the defaults."""
from pathlib import Path

from jarvis.config import load_config, user_config_path

ROOT = Path(__file__).resolve().parents[1]


def test_shipped_defaults_hold_no_personal_data():
    c = load_config(ROOT / "config.toml", user=False)
    assert c.protect.paths == () or list(c.protect.paths) == []
    assert list(c.protect.keywords) == []
    assert c.weather.label == ""
    assert "regedit.exe" in c.protect.programs  # system protections stay on for everyone


def test_user_layer_overrides_only_what_it_sets(tmp_path, monkeypatch):
    u = tmp_path / "config.toml"
    u.write_text('[protect]\nkeywords = ["Secret"]\n[stt]\nbeam_size = 3\n', encoding="utf-8")
    monkeypatch.setenv("JARVIS_USER_CONFIG", str(u))
    c = load_config()
    assert list(c.protect.keywords) == ["Secret"]
    assert c.stt.beam_size == 3
    assert "regedit.exe" in c.protect.programs and c.stt.cloud == "groq"  # untouched defaults survive


def test_default_user_config_is_under_appdata(monkeypatch):
    monkeypatch.delenv("JARVIS_USER_CONFIG")
    monkeypatch.setenv("APPDATA", r"C:\Users\x\AppData\Roaming")
    assert user_config_path() == Path(r"C:\Users\x\AppData\Roaming\Jarvis\config.toml")
