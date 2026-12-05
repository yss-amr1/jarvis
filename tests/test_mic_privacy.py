"""A microphone blocked by Windows privacy settings must be explained (once), not logged as a raw error every second."""
import asyncio
import logging

from jarvis.audio.mic import MicStream
from jarvis.audio.privacy import mic_privacy_block, package_family

STORE = r"C:\Program Files\WindowsApps\PythonSoftwareFoundation.Python.3.11_3.11.2544.0_x64__qbz5n2kfra8p0"
FAMILY = "PythonSoftwareFoundation.Python.3.11_qbz5n2kfra8p0"


def reader(values):
    return lambda sub: values.get(sub)


def test_package_family_from_store_python_path():
    assert package_family(STORE) == FAMILY
    assert package_family(r"C:\Python311") is None


def test_store_python_denied_is_explained():
    msg = mic_privacy_block(reader({"": "Allow", FAMILY: "Deny", "NonPackaged": "Allow"}), STORE)
    assert "Privacy" in msg and "Python" in msg


def test_regular_python_uses_desktop_apps_switch():
    assert mic_privacy_block(reader({"": "Allow", "NonPackaged": "Allow"}), r"C:\Python311") is None
    assert "desktop apps" in mic_privacy_block(reader({"": "Allow", "NonPackaged": "Deny"}), r"C:\Python311")


def test_global_switch_off_is_explained():
    assert "all apps" in mic_privacy_block(reader({"": "Deny"}), STORE)


def test_everything_allowed_gives_no_hint():
    assert mic_privacy_block(reader({"": "Allow", FAMILY: "Allow"}), STORE) is None


async def test_open_failure_logs_hint_once(caplog):
    def broken(**kw):
        raise OSError("MME error 1")
    loop = asyncio.get_running_loop()
    mic = MicStream(None, loop, stream_factory=broken, retry_seconds=0.01,
                    diagnose=lambda: "Windows is blocking the microphone for Python.")
    with caplog.at_level(logging.WARNING, logger="jarvis.audio.mic"):
        mic.start()
        await asyncio.sleep(0.1)
        mic.stop()
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1 and "blocking the microphone" in warnings[0]
