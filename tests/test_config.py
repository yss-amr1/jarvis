from pathlib import Path

import pytest

from jarvis.config import ConfigError, Tier, load_config

ROOT = Path(__file__).resolve().parents[1]


def test_load_default_config():
    cfg = load_config(ROOT / "config.toml")
    assert cfg.tier("simple") == Tier("haiku", "low")
    assert cfg.tier("max") == Tier("opus", "high")
    assert cfg.tier("heavy") == Tier("opus", "medium")
    assert cfg.tier("hard") == Tier("sonnet", "high")
    assert cfg.followup_seconds == 15


def test_unknown_tier_falls_back_to_default():
    cfg = load_config(ROOT / "config.toml")
    assert cfg.tier("bogus") == cfg.tier("default") == Tier("sonnet", "medium")


def test_missing_default_tier_is_config_error(tmp_path):
    text = (ROOT / "config.toml").read_text(encoding="utf-8")
    start = text.index("[claude.tiers.default]")
    end = text.index("[claude.tiers.hard]")
    bad = tmp_path / "config.toml"
    bad.write_text(text[:start] + text[end:], encoding="utf-8")
    with pytest.raises(ConfigError):
        load_config(bad)


def test_empty_effort_becomes_none(tmp_path):
    text = (ROOT / "config.toml").read_text(encoding="utf-8")
    text = text.replace('[claude.tiers.simple]\nmodel = "haiku"\neffort = "low"',
                        '[claude.tiers.simple]\nmodel = "haiku"\neffort = ""')
    p = tmp_path / "config.toml"
    p.write_text(text, encoding="utf-8")
    assert load_config(p).tier("simple") == Tier("haiku", None)


def test_paths_expand_home():
    cfg = load_config(ROOT / "config.toml")
    assert cfg.paths.vault.is_absolute()
    assert "~" not in str(cfg.paths.workspace)
