"""Jarvis runs under pythonw: each Claude Code child process must not pop up an empty console window."""
import types

from jarvis.claude.no_console import CREATE_NO_WINDOW, hide_child_consoles


async def test_child_processes_get_create_no_window():
    seen = {}

    async def fake_open_process(cmd, **kw):
        seen.update(kw)
        return "proc"
    mod = types.SimpleNamespace(open_process=fake_open_process)
    hide_child_consoles(mod)
    hide_child_consoles(mod)  # idempotent
    assert await mod.open_process(["claude"], stdin=-1) == "proc"
    assert seen["creationflags"] & CREATE_NO_WINDOW
    assert seen["stdin"] == -1
    await mod.open_process(["claude"], creationflags=0x200)
    assert seen["creationflags"] == 0x200 | CREATE_NO_WINDOW
