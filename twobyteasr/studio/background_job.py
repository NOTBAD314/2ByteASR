"""One piece of work off the GUI thread, for a widget that shows its result."""
from __future__ import annotations

import queue
import threading
import weakref

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot


class _Bell(QObject):
    """Tells the GUI thread at once that a job has news.

    2026-12-29: one for the whole program, never deleted. A thread that sends a signal of a page, or of a
    child of it, crashes the program when the page is deleted during that call."""

    rang = Signal(object)
    _instance = None

    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def __init__(self):
        super().__init__()
        self.rang.connect(self._answer, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _answer(self, job_ref):
        from shiboken6 import isValid
        job = job_ref()
        if job is not None and isValid(job._timer):
            job._take()     # the one it rang for: whatever came to the GUI thread before the next has its turn first


class BackgroundJob:
    """``work(cancelled, report)`` runs on a thread (``cancelled()`` says ``cancel`` was called,
    ``report(value)`` hands ``on_progress`` a value); every 120 ms the GUI thread looks for news, and
    when the work is over ``on_finished(kind, value)`` gets ('done', its result), ('failed', the
    exception) or ('cancelled', whatever it came to). Nothing is called any more once ``owner`` is gone.

    ``at_once``: the news comes as soon as there is any, in its turn after what already waits for the GUI
    thread, like a signal from a thread. For work that is over within milliseconds."""

    def __init__(self, owner, work, on_finished, *, on_progress=None, name='studio-background-job', at_once=False):
        self._cancel, self._mailbox = threading.Event(), queue.Queue()
        self._on_finished, self._on_progress = on_finished, on_progress
        self._timer = QTimer(owner)     # with at_once it never runs, it only ends together with the owner
        self._timer.setInterval(120)
        self._timer.timeout.connect(self._poll)
        cancel, mailbox = self._cancel, self._mailbox
        bell, this = _Bell.instance() if at_once else None, weakref.ref(self)

        def post(kind, value):
            mailbox.put((kind, value))
            if bell is not None:
                try:
                    bell.rang.emit(this)
                except RuntimeError:
                    pass  # the program is ending

        def run():
            try:
                post('done', work(cancel.is_set, lambda value: post('progress', value)))
            except Exception as exc:  # noqa: BLE001 - shown in the window, never raised into Qt
                post('failed', exc)

        if not at_once:
            self._timer.start()
        self.thread = threading.Thread(target=run, daemon=True, name=name)
        self.thread.start()

    def cancel(self):
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _poll(self):
        while self._take():
            pass

    def _take(self) -> bool:
        """Pass on one piece of news; whether there can be more."""
        try:
            kind, value = self._mailbox.get_nowait()
        except queue.Empty:
            return False
        if kind == 'progress':
            if self._on_progress is not None:
                self._on_progress(value)
            return True
        self._timer.stop()
        self._timer.deleteLater()
        # What is called now often holds this job: kept, the two would keep the page until Python's next collection.
        finished, self._on_finished, self._on_progress = self._on_finished, None, None
        finished('cancelled' if self._cancel.is_set() else kind, value)
        return False
