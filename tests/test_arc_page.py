import shutil
import subprocess

import pytest

from jarvis.events import EventBus
from jarvis.ui.provider import _short, LOGGED
from jarvis.ui.server import STATIC, create_app


class P:
    def snapshot(self):
        return {}

    def subscribe(self):
        import asyncio
        return asyncio.Queue()

    def unsubscribe(self, q):
        pass


async def test_arc_page_and_fonts_served():
    from aiohttp.test_utils import TestClient, TestServer
    client = TestClient(TestServer(create_app(P(), port=8765)))
    await client.start_server()
    r = await client.get("/arc")
    assert r.status == 200
    html = await r.text()
    assert "J.A.R.V.I.S." in html and "arc.js" in html and "arc.css" in html
    for f in ("Orbitron-Bold.woff2", "Orbitron-Regular.woff2", "ShareTechMono-Regular.woff2"):
        assert (await client.get(f"/static/fonts/{f}")).status == 200
    css = (STATIC / "arc.css").read_text(encoding="utf-8")
    await client.close()
    assert "Orbitron" in css and "http" not in css.replace("http://www.w3.org", "")  # no CDN


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_arc_js_parses():
    assert subprocess.run(["node", "--check", str(STATIC / "arc.js")]).returncode == 0


def test_snapshot_clock_offset_is_independent_of_browser_timezone(tmp_path):
    """Pages show UTC + clock_offset_minutes: Windows' own UTC offset plus the configured correction."""
    import time as _t
    from jarvis.ui.provider import DashboardProvider

    class A:
        state, muted = "idle", False
    p = DashboardProvider(bus=EventBus(), assistant=A(), requests_path=tmp_path / "r.jsonl",
                          nightly_path=tmp_path / "n.json", usage=lambda: {}, memory=lambda: {}, weather=None,
                          mic_level=lambda: 0.0, palette="cyan", time_offset_minutes=-60)
    windows_offset = _t.localtime().tm_gmtoff / 60
    assert p.snapshot()["clock_offset_minutes"] == windows_offset - 60


def test_pages_use_utc_clock():
    for name in ("arc.js", "hud.js"):
        js = (STATIC / name).read_text(encoding="utf-8")
        assert "clock_offset_minutes" in js and "getUTCHours" in js and "getHours()" not in js


def test_computer_events_are_logged():
    assert "computer" in LOGGED
    assert _short({"kind": "computer", "action": "Clicking at 10,20"}) == "Clicking at 10,20"
