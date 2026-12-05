"""Run the asyncio side of Jarvis in a background thread (pywebview must own the main thread)."""
from __future__ import annotations

import asyncio
import contextlib
import threading
from typing import Awaitable, Callable


class LoopThread:
    def __init__(self, main: Callable[[], Awaitable[object]]) -> None:
        self._main = main
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="jarvis-loop", daemon=True)
        self._task: asyncio.Task | None = None
        self.result = None
        self.error: BaseException | None = None

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self._task = self.loop.create_task(self._main())
        try:
            self.result = self.loop.run_until_complete(self._task)
        except asyncio.CancelledError:
            pass
        except BaseException as e:  # surfaced to the main thread via .error
            self.error = e
        finally:
            with contextlib.suppress(Exception):
                pending = asyncio.all_tasks(self.loop)
                for t in pending:
                    t.cancel()
                self.loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self.loop.close()

    def start(self) -> None:
        self.thread.start()

    def call(self, coro, timeout: float | None = None):
        """Run a coroutine on the loop from another thread and wait for its result."""
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def call_soon(self, fn, *args) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(fn, *args)

    def stop(self, timeout: float = 10) -> None:
        if self._task is not None and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._task.cancel)
        self.thread.join(timeout)
