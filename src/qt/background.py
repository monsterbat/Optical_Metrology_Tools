"""Run one slow function (a JMP run, a download) in a worker thread.

The job and its thread stay referenced until the thread has stopped: dropping the
last reference to a running QObject deletes it while it runs. The callbacks are
called in the window's thread.
"""

from __future__ import annotations

import time
from typing import Callable, Optional

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot


class _Job(QObject):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, fn: Callable[[], object]):
        super().__init__()
        self._fn = fn

    def run(self):
        try:
            result = self._fn()
        except Exception as e:  # passed to the window, which shows it
            self.failed.emit(str(e) or type(e).__name__)
            return
        self.done.emit(result)


class Background(QObject):
    def __init__(self, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.job: Optional[_Job] = None
        self.thread: Optional[QThread] = None
        self._on_done: Optional[Callable[[object], None]] = None
        self._on_failed: Optional[Callable[[str], None]] = None

    @property
    def busy(self) -> bool:
        return self.job is not None

    def start(self, fn: Callable[[], object], on_done: Callable[[object], None],
              on_failed: Callable[[str], None]) -> bool:
        """Start fn in a worker thread; False when a job is already running."""
        if self.job is not None:
            return False
        job, thread = _Job(fn), QThread()
        job.moveToThread(thread)
        thread.started.connect(job.run)
        job.done.connect(self._done)
        job.failed.connect(self._failed)
        self.job, self.thread, self._on_done, self._on_failed = job, thread, on_done, on_failed
        thread.start()
        return True

    def _stop(self):
        thread = self.thread
        if thread is not None:
            thread.quit()
            thread.wait()
        self.job = self.thread = None

    @Slot(object)
    def _done(self, result):
        callback = self._on_done
        self._stop()
        if callback:
            callback(result)

    @Slot(str)
    def _failed(self, message: str):
        callback = self._on_failed
        self._stop()
        if callback:
            callback(message)

    def wait(self, timeout: float = 30.0) -> bool:
        """Process events until the job has finished (tests, closing a window). False on timeout."""
        end = time.monotonic() + timeout
        while self.job is not None and time.monotonic() < end:
            QCoreApplication.processEvents()
            time.sleep(0.01)
        return self.job is None
