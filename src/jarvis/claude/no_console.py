"""Start Claude Code child processes without a console window.

Jarvis runs under pythonw (no console), so Windows gives every console child its own new window — with
Windows Terminal as the default terminal that's an empty "claude" window per warm client. The SDK starts
the CLI through anyio.open_process, which accepts creationflags.
"""
from __future__ import annotations

import sys

CREATE_NO_WINDOW = 0x08000000


def hide_child_consoles(module=None) -> None:
    if module is None:
        if sys.platform != "win32":
            return
        import anyio as module
    orig = module.open_process
    if getattr(orig, "_jarvis_no_console", False):
        return

    async def open_process(*args, creationflags: int = 0, **kwargs):
        return await orig(*args, creationflags=creationflags | CREATE_NO_WINDOW, **kwargs)
    open_process._jarvis_no_console = True
    module.open_process = open_process
