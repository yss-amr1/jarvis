"""Explain a microphone that Windows privacy settings block (read-only registry check)."""
from __future__ import annotations

import re
import sys
from typing import Callable

CONSENT = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
SETTINGS = "Settings > Privacy & security > Microphone"


def package_family(base_prefix: str) -> str | None:
    """Microsoft Store Python lives in WindowsApps\\<Name>_<ver>_<arch>__<publisher>; its consent key is <Name>_<publisher>."""
    m = re.search(r"(PythonSoftwareFoundation\.Python\.\d+\.\d+)_[^\\/]*__(\w+)", base_prefix)
    return f"{m.group(1)}_{m.group(2)}" if m else None


def _read_registry(sub: str) -> str | None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CONSENT + ("\\" + sub if sub else "")) as k:
            return str(winreg.QueryValueEx(k, "Value")[0])
    except OSError:
        return None


def mic_privacy_block(read_value: Callable[[str], str | None] = _read_registry,
                      base_prefix: str = sys.base_prefix) -> str | None:
    """A one-line fix if Windows privacy settings block this Python from the microphone, else None."""
    if read_value("") == "Deny":
        return f"Windows has microphone access turned off for all apps: turn it on in {SETTINGS}, then restart Jarvis."
    family = package_family(base_prefix)
    if family:
        if read_value(family) == "Deny":
            return (f"Windows is blocking the microphone for Python: in {SETTINGS}, "
                    "switch on 'Python', then restart Jarvis.")
    elif read_value("NonPackaged") == "Deny":
        return (f"Windows is blocking the microphone for desktop apps: in {SETTINGS}, "
                "turn on 'Let desktop apps access your microphone', then restart Jarvis.")
    return None
