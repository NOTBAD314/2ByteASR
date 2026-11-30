"""Deliver cover worker results to the owning Qt object."""
from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal


class CoverJob(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def start(self, function):
        def run():
            from shiboken6 import isValid

            try:
                value = function()
            except Exception as exc:
                if isValid(self):
                    self.failed.emit(str(exc))
            else:
                if isValid(self):
                    self.finished.emit(value)

        threading.Thread(target=run, name='cover-file-io', daemon=True).start()
