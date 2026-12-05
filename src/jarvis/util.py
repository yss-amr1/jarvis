"""Small helpers shared by entry points."""
from __future__ import annotations

import sys


def utf8_stdout() -> None:
    """Use UTF-8 on the console; no-op under pythonw/Task Scheduler where there is no stdout."""
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8")
            except (ValueError, OSError):
                pass
