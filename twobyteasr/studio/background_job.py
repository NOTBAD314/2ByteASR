"""One piece of work off the GUI thread, for a widget that shows its result."""
from __future__ import annotations

import queue
import threading

from PySide6.QtCore import QTimer


class BackgroundJob:
    """``work(cancelled, report)`` runs on a thread (``cancelled()`` says ``cancel`` was called,
    ``report(value)`` hands ``on_progress`` a value); every ``interval`` ms the GUI thread looks for news, and
    when the work is over ``on_finished(kind, value)`` gets ('done', its result), ('failed', the
    exception) or ('cancelled', whatever it came to). Nothing is called any more once ``owner`` is gone."""

    def __init__(self, owner, work, on_finished, *, on_progress=None, name='studio-background-job',
                 interval=120):
        self._cancel, self._mailbox = threading.Event(), queue.Queue()
        self._on_finished, self._on_progress = on_finished, on_progress
        self._timer = QTimer(owner)
        self._timer.setInterval(interval)
        self._timer.timeout.connect(self.poll)
        cancel, mailbox = self._cancel, self._mailbox

        def run():
            try:
                mailbox.put(('done', work(cancel.is_set, lambda value: mailbox.put(('progress', value)))))
            except Exception as exc:  # noqa: BLE001 - shown in the window, never raised into Qt
                mailbox.put(('failed', exc))

        self._timer.start()
        self.thread = threading.Thread(target=run, daemon=True, name=name)
        self.thread.start()

    def cancel(self):
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def poll(self):
        """Look for news now (GUI thread); nothing happens when there is none or the work was over before."""
        while True:
            try:
                kind, value = self._mailbox.get_nowait()
            except queue.Empty:
                return
            if kind != 'progress':
                break
            if self._on_progress is not None:
                self._on_progress(value)
        self._timer.stop()
        self._timer.deleteLater()
        self._on_finished('cancelled' if self._cancel.is_set() else kind, value)
