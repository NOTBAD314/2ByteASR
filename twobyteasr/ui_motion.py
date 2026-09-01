"""Small, interruptible motion policy for independent UI surfaces."""

from __future__ import annotations

import os

from PySide6.QtWidgets import QApplication


MOTION_FAST_MS = 120
MOTION_STANDARD_MS = 180
MOTION_EMPHASIS_MS = 280


def system_reduced_motion() -> bool:
    if os.environ.get("TWOBYTEASR_REDUCE_MOTION") == "1":
        return True
    if os.name == "nt":
        try:
            import ctypes

            enabled = ctypes.c_int(1)
            # SPI_GETCLIENTAREAANIMATION: Windows accessibility animation policy.
            ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
            return not bool(enabled.value)
        except (AttributeError, OSError):
            pass
    return False


def reduced_motion() -> bool:
    app = QApplication.instance()
    explicit = app.property("reduceMotion") if app is not None else None
    return bool(explicit) if explicit is not None else system_reduced_motion()


def motion_duration(token_ms: int) -> int:
    return 0 if reduced_motion() else max(0, int(token_ms))


__all__ = [
    "MOTION_EMPHASIS_MS", "MOTION_FAST_MS", "MOTION_STANDARD_MS",
    "motion_duration", "reduced_motion", "system_reduced_motion",
]
