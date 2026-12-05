import sys

from jarvis.util import utf8_stdout


def test_utf8_stdout_tolerates_missing_console(monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    utf8_stdout()  # pythonw under Task Scheduler has no stdout: must not raise
