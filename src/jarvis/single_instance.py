"""One Jarvis per Windows session, via a named mutex (released automatically when the process exits)."""
from __future__ import annotations

import ctypes

ERROR_ALREADY_EXISTS = 183
DEFAULT_NAME = "Local\\JarvisVoiceAssistant"

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = ctypes.c_void_p
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
_k32.CloseHandle.argtypes = [ctypes.c_void_p]


def acquire(name: str = DEFAULT_NAME):
    """A handle if this is the only instance, None if another one already holds `name`."""
    handle = _k32.CreateMutexW(None, False, name)
    if not handle:
        return None
    if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
        _k32.CloseHandle(handle)
        return None
    return handle


def release(handle) -> None:
    if handle:
        _k32.CloseHandle(handle)
