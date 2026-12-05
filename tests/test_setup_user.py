"""Installer helper: writes the user's own config (sign-in mode, city) without touching their other settings."""
import tomllib

from jarvis.setup_user import geocode, update_user_config


def test_update_keeps_existing_sections_and_sets_new_values(tmp_path):
    p = tmp_path / "Jarvis" / "config.toml"
    p.parent.mkdir()
    p.write_text('[protect]\nkeywords = ["Payroll"]\npaths = ["~/Documents/Taxes"]\n', encoding="utf-8")
    update_user_config(p, mode="anthropic-key", weather={"label": "Lyon, France", "lat": 45.75, "lon": 4.85})
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    assert raw["protect"]["keywords"] == ["Payroll"] and raw["protect"]["paths"] == ["~/Documents/Taxes"]
    assert raw["auth"]["mode"] == "anthropic-key"
    assert raw["weather"] == {"label": "Lyon, France", "lat": 45.75, "lon": 4.85}


def test_update_creates_file_and_escapes_quotes(tmp_path):
    p = tmp_path / "new" / "config.toml"
    update_user_config(p, mode="claude-account", weather={"label": 'Saint "X"', "lat": 1.0, "lon": 2.0})
    assert tomllib.loads(p.read_text(encoding="utf-8"))["weather"]["label"] == 'Saint "X"'


def test_update_rejects_unknown_mode(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        update_user_config(tmp_path / "c.toml", mode="hack")


def test_geocode_uses_first_result_and_handles_none():
    calls = []

    def fetch(url):
        calls.append(url)
        return {"results": [{"name": "Lyon", "country": "France", "latitude": 45.75, "longitude": 4.85}]}
    assert geocode("Lyon", fetch) == {"label": "Lyon, France", "lat": 45.75, "lon": 4.85}
    assert "name=Lyon" in calls[0] and calls[0].startswith("https://geocoding-api.open-meteo.com/")
    assert geocode("Nowhereville", lambda u: {}) is None


def test_update_keeps_top_level_settings(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('time_offset_minutes = -60\n[protect]\nkeywords = ["X"]\n', encoding="utf-8")
    update_user_config(p, mode="claude-account")
    raw = tomllib.loads(p.read_text(encoding="utf-8"))
    assert raw["time_offset_minutes"] == -60 and raw["protect"]["keywords"] == ["X"]


def test_update_keeps_nested_tables(tmp_path):
    p = tmp_path / "config.toml"
    p.write_text('[claude.tiers.default]\nmodel = "opus"\n', encoding="utf-8")
    update_user_config(p, mode="claude-account")
    assert tomllib.loads(p.read_text(encoding="utf-8"))["claude"]["tiers"]["default"]["model"] == "opus"
