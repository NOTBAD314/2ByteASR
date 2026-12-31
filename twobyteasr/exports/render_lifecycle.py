"""Transient state of one render attempt, independent of its window and queue entry."""
from __future__ import annotations

import threading
from time import monotonic


TERMINAL = frozenset({"Failed", "Cancelled", "Completed"})


class RenderRun:
    """The same owner and cancellation token follow a foreground job into the queue.

    Only the renderer decides the outcome. A cancellation request can arrive
    after atomic publication, when the only truthful result is Completed.
    """
    def __init__(self, cancel: threading.Event, worker: threading.Thread | None = None):
        self.event = cancel
        self.worker = worker
        self._lock = threading.Lock()
        self.state = "Preparing"
        self.interrupted = False

    def __call__(self):
        return self.event.is_set()

    def start(self, *, background=False):
        with self._lock:
            if self.state in {"Preparing", "Running"}:
                self.state = "Background" if background else "Running"

    def cancel(self, *, interrupted=False):
        with self._lock:
            if self.state in TERMINAL or self.state == "Reclaiming":
                return False
            if self.state != "Cancelling":
                self.interrupted = interrupted and not self.event.is_set()
                self.state = "Cancelling"
            if not interrupted:
                self.interrupted = False
            self.event.set()
            return True

    def reclaim(self):
        with self._lock:
            if self.state not in TERMINAL:
                self.state = "Reclaiming"

    def finish(self, outcome):
        if outcome not in TERMINAL:
            raise ValueError(outcome)
        self.reclaim()
        with self._lock:
            if self.state == "Reclaiming":
                self.state = outcome
            return self.state


def join_workers(workers, deadline):
    """One shutdown budget for all workers. Never hold a queue lock while joining."""
    for worker in workers:
        if worker and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=max(0., deadline - monotonic()))
