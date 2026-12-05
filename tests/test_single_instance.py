"""Only one Jarvis may run at a time (two would both answer the wake word and fight over the dashboard port)."""
import uuid

from jarvis.single_instance import acquire, release


def test_second_acquire_is_refused_until_released():
    name = f"JarvisTest-{uuid.uuid4().hex}"
    first = acquire(name)
    assert first is not None
    assert acquire(name) is None
    release(first)
    again = acquire(name)
    assert again is not None
    release(again)
