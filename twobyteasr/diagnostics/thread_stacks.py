"""Where every thread is, read without holding its frames.

A frame from ``sys._current_frames()`` keeps the locals of its function alive. If the function returns
meanwhile, they end later, on the thread that looked. A ``paintEvent`` then leaves its ``QPainter`` open:
Qt reports "Cannot destroy paint device that is being painted", and the GUI thread crashes with an
access violation in some later paint (seen 2026-12-09 and 2026-12-27). ``faulthandler`` writes the
stacks as text in one go and takes no reference.
"""
from __future__ import annotations

import faulthandler
import re
import tempfile

_THREAD = re.compile(r'(?:Current thread|Thread) 0x([0-9a-fA-F]+)')
_FRAME = re.compile(r'  File "(.*)", line (\d+) in (.*)')


class ThreadStacks:
    """Reads the stacks again and again into one temporary file. For one thread at a time."""

    def __init__(self) -> None:
        self._file = None

    def read(self) -> dict[int, list[tuple[str, int, str]]]:
        """``(file, line, function)`` by thread ident, innermost call first. Empty when it cannot be read."""
        try:
            if self._file is None:
                self._file = tempfile.TemporaryFile(buffering=0)
            self._file.seek(0)
            self._file.truncate()
            faulthandler.dump_traceback(file=self._file, all_threads=True)
            self._file.seek(0)
            text = self._file.read().decode('ascii', 'replace')
        except (OSError, ValueError, RuntimeError):
            return {}
        stacks: dict[int, list[tuple[str, int, str]]] = {}
        frames: list[tuple[str, int, str]] = []
        for line in text.splitlines():
            thread = _THREAD.match(line)
            if thread:
                frames = stacks[int(thread[1], 16)] = []
                continue
            frame = _FRAME.match(line)
            if frame:
                frames.append((frame[1], int(frame[2]), frame[3]))
        return stacks
