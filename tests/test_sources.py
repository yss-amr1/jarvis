import dataclasses
import os
from pathlib import Path

import pytest

from jarvis.config import load_config
from jarvis.nightly.scrub import scrub_secrets
from jarvis.nightly.sources import content_hash, inventory, iter_sources

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    files = [
        ".claude/uploads/abc/img1.jpg", ".claude/uploads/abc/notes.txt", ".claude/.credentials.json",
        ".claude/settings.json", ".claude/projects/C--proj/s1.jsonl", ".claude/projects/C--proj/s1.txt",
        ".claude/projects/C--Users-tester-JarvisWorkspace/s9.jsonl",
        "Downloads/01_Documents/invoice.pdf", "Downloads/01_Documents/report.docx",
        "Downloads/02_Media/Course_LM/lesson1.pdf", "Downloads/02_Media/Movies/film.mp4",
        "Downloads/02_Media/Images/photo.png", "Downloads/02_Media/FoneBackup/voice.m4a",
        "Downloads/02_Media/FoneBackup/clip.mov", "Downloads/03_Software/setup.exe",
        "Downloads/_to_delete/old.pdf", "Downloads/kids app/node_modules/pkg/readme.md",
        "Downloads/kids app/src/notes.md", "Downloads/proj/.venv/lib/x.txt", "Downloads/proj/build/out.txt",
    ]
    for f in files:
        p = h / f
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x" * 10 + f.encode())
    return h


def cfg_for(home):
    base = load_config(ROOT / "config.toml")
    n = base.nightly
    swap = lambda p: Path(str(p).replace(str(Path.home()), str(home)))  # noqa: E731
    nightly = dataclasses.replace(n, sources=tuple(swap(p) for p in n.sources),
                                  exclude_paths=tuple(swap(p) for p in n.exclude_paths))
    paths = dataclasses.replace(base.paths, workspace=home / "JarvisWorkspace")
    return dataclasses.replace(base, nightly=nightly, paths=paths)


def rel(items, home):
    return {str(i.path.relative_to(home)).replace("\\", "/") for i in items}


def test_sources_selection(home):
    got = rel(iter_sources(cfg_for(home), home=home), home)
    assert got == {
        ".claude/uploads/abc/img1.jpg", ".claude/uploads/abc/notes.txt", ".claude/projects/C--proj/s1.jsonl",
        "Downloads/01_Documents/invoice.pdf", "Downloads/01_Documents/report.docx",
        "Downloads/02_Media/Images/photo.png", "Downloads/02_Media/FoneBackup/voice.m4a",
        "Downloads/kids app/src/notes.md",
    }


def test_kinds(home):
    kinds = {i.path.name: i.kind for i in iter_sources(cfg_for(home), home=home)}
    assert kinds["img1.jpg"] == "image" and kinds["s1.jsonl"] == "transcript"
    assert kinds["voice.m4a"] == "audio" and kinds["invoice.pdf"] == "document"


def test_never_yields_credentials_or_settings(home):
    names = {i.path.name for i in iter_sources(cfg_for(home), home=home)}
    assert ".credentials.json" not in names and "settings.json" not in names


def test_does_not_follow_junctions(home, tmp_path):
    target = tmp_path / "outside"
    target.mkdir()
    (target / "secret.pdf").write_bytes(b"x")
    link = home / "Downloads" / "link"
    try:
        if os.name == "nt":
            import subprocess
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        else:
            link.symlink_to(target, target_is_directory=True)
    except Exception:
        pytest.skip("cannot create junction")
    assert "secret.pdf" not in {i.path.name for i in iter_sources(cfg_for(home), home=home)}


def test_content_hash_stable(home):
    p = home / "Downloads/01_Documents/invoice.pdf"
    assert content_hash(p) == content_hash(p) and len(content_hash(p)) == 64


def test_inventory_counts(home):
    inv = inventory(cfg_for(home), home=home)
    assert inv.counts["image"] == 2 and inv.counts["transcript"] == 1 and inv.est_nights >= 1


@pytest.mark.parametrize("secret", [
    "sk-ant-" + "api03-AbCdEf1234567890_abcdefghijklmnopqrstuvwxyz",  # split: not a real key
    "sk-proj-abcdefghijklmnopqrstuvwxyz123456",
    "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz",
    "AKIAIOSFODNN7EXAMPLE",
    "xoxb-123456789012-abcdefghijkl",
    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
])
def test_scrub_redacts_each_pattern(secret):
    out, n = scrub_secrets(f"here is my key {secret} ok")
    assert secret not in out and n >= 1 and "[REDACTED]" in out


def test_scrub_assignments_and_private_keys():
    text = "password = hunter2!!\napi_key: 'abc123def456'\n-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    out, n = scrub_secrets(text)
    assert "hunter2" not in out and "abc123def456" not in out and "MIIabc" not in out and n == 3


def test_scrub_keeps_normal_text():
    text = "The token ring network and my password policy doc are in Downloads."
    assert scrub_secrets(text) == (text, 0)
