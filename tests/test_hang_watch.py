"""GUI hang watchdog: when the window thread stops answering, dump every thread's stack once per hang."""
from jarvis.ui.hang_watch import HangWatch, thread_stacks


def test_dumps_once_per_hang_and_rearms_after_recovery():
    answers = iter([True, False, False, False, True, False])
    dumps = []
    w = HangWatch(ping=lambda: next(answers), dump=dumps.append)
    for _ in range(6):
        w.check()
    assert len(dumps) == 2
    assert "Thread" in dumps[0] or "thread" in dumps[0]


def test_ping_exception_counts_as_no_answer_but_never_raises():
    def boom():
        raise RuntimeError("window gone")
    dumps = []
    w = HangWatch(ping=boom, dump=dumps.append)
    w.check()
    assert len(dumps) == 1


def test_thread_stacks_includes_current_function():
    assert "test_thread_stacks_includes_current_function" in thread_stacks()
