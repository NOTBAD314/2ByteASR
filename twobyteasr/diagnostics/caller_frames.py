"""Who called, for a trace line: names and line numbers without reading source files.

``traceback.extract_stack`` checks every file of the stack on disk (``os.stat``)
and loads its source lines. A seek and each pause change did that on the GUI
thread, 3-7 ms when the source sits on a network drive (2026-12-07).
"""
from __future__ import annotations

import sys
from typing import NamedTuple


class CallerFrame(NamedTuple):
    module: str
    line: int
    function: str

    def __str__(self) -> str:
        return f"{self.module}:{self.line}:{self.function}"


def caller_frames(limit: int, skip: int = 0) -> list[CallerFrame]:
    """Up to ``limit`` frames, outermost first, ending ``skip`` frames above the caller."""
    frame = sys._getframe(1 + skip)
    result = []
    while frame is not None and len(result) < limit:
        code = frame.f_code
        name = code.co_filename.replace(chr(92), "/").rsplit("/", 1)[-1]
        result.append(CallerFrame(name, frame.f_lineno, code.co_name))
        frame = frame.f_back
    result.reverse()
    return result
