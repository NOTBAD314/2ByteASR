"""Coalesce draft receipts by path. The worker never reads a controller or Qt object."""
from __future__ import annotations

import json
import logging
from pathlib import Path
import threading
import time

from .design_stream import receipt_state
from ..storage.atomic_files import write_text_atomic


def snapshot(value, memo=None):
    """Detach mutable JSON containers once. Strings, including artwork, are immutable."""
    kind = type(value)
    if kind in (str, int, float, bool, type(None)):
        return value
    if memo is None:
        memo = {}
    key = id(value)
    if key in memo:
        return memo[key]
    if isinstance(value, dict):
        result = value.copy()
        memo[key] = result
        for name, item in value.items():
            if isinstance(item, (dict, list, tuple)):
                result[name] = snapshot(item, memo)
        return result
    if isinstance(value, (list, tuple)):
        result = list(value)
        memo[key] = result
        for i, item in enumerate(value):
            if isinstance(item, (dict, list, tuple)):
                result[i] = snapshot(item, memo)
        return result
    return value


class DraftStateWriter:
    """One ordered writer. A terminal receipt supersedes any pending one for that path."""
    def __init__(self, delay=.12):
        self.delay = delay
        self._condition = threading.Condition()
        self._pending = {}
        self._active = False
        self._errors = {}

    def submit(self, path: Path, state, *, urgent=False):
        state = snapshot(state)
        with self._condition:
            now = time.monotonic()
            # Even a continuous stream of events must reach disk periodically.
            latest = self._pending[path][1] if path in self._pending else now + 1.
            due = now if urgent else min(latest, now + self.delay)
            self._pending[path] = (due, latest, state)
            if not self._active:
                self._active = True
                threading.Thread(target=self._run, name='theme-draft-writer', daemon=False).start()
            self._condition.notify_all()

    def expedite(self):
        """Do not wait on disk when a page closes or a request changes."""
        with self._condition:
            for path, (_, _, state) in self._pending.items():
                self._pending[path] = (0., 0., state)
            self._condition.notify_all()

    def flush(self, timeout=10.):
        """Only for the final process shutdown barrier and explicit receipt readers."""
        with self._condition:
            self.expedite()
            return self._condition.wait_for(lambda: not self._active, timeout) and not self._errors

    def shutdown(self):
        # quick_start terminates the process after the Qt loop, bypassing atexit.
        if not self.flush():
            logging.getLogger(__name__).error('Caption draft receipts did not finish before shutdown')

    def _run(self):
        while True:
            with self._condition:
                if not self._pending:
                    self._active = False
                    self._condition.notify_all()
                    return
                path = min(self._pending, key=lambda p: self._pending[p][0])
                wait = self._pending[path][0] - time.monotonic()
                if wait > 0:
                    self._condition.wait(wait)
                    continue
                _, _, state = self._pending.pop(path)
            try:
                state['compiler_phases'] = receipt_state(state['compiler_phases'])
                write_text_atomic(path, json.dumps(state, ensure_ascii=False, indent=2))
            except Exception as error:
                logging.getLogger(__name__).exception('Cannot save caption draft %s', path)
                self._errors[path] = str(error)
            else:
                self._errors.pop(path, None)


draft_writer = DraftStateWriter()
