import pytest

from jarvis.tools import system_tools as st


def test_save_output_code_writes_file_no_clipboard(tmp_path):
    copied = []
    r = st.save_output(tmp_path, "rename photos", "print(1)\n", "code", "py", clipboard=copied.append)
    p = tmp_path / "outputs" / r["file"]
    assert p.exists() and p.suffix == ".py" and p.read_text(encoding="utf-8") == "print(1)\n"
    assert r["copied"] is False and copied == []


def test_save_output_text_writes_and_copies(tmp_path):
    copied = []
    r = st.save_output(tmp_path, "Trip plan", "Day 1 ...", "text", None, clipboard=copied.append)
    assert (tmp_path / "outputs" / r["file"]).suffix == ".md"
    assert r["copied"] is True and copied == ["Day 1 ..."]


def test_save_output_slug_is_safe(tmp_path):
    r = st.save_output(tmp_path, "../../evil:name?<>", "x", "text", "../exe", clipboard=lambda t: None)
    p = (tmp_path / "outputs" / r["file"]).resolve()
    assert p.parent == (tmp_path / "outputs").resolve()
    assert ".." not in r["file"] and ":" not in r["file"]


def test_clipboard_failure_is_reported(tmp_path):
    def boom(_):
        raise RuntimeError("no clipboard")
    r = st.save_output(tmp_path, "t", "x", "text", None, clipboard=boom)
    assert r["copied"] is False


@pytest.mark.parametrize("url,ok", [("https://example.com", True), ("http://x.y/z", True),
                                    ("file:///C:/Windows/x", False), ("javascript:alert(1)", False),
                                    ("ms-settings:", False)])
def test_open_url_rejects_non_http(url, ok):
    opened = []
    assert st.open_url(url, opener=opened.append) is ok
    assert opened == ([url] if ok else [])
