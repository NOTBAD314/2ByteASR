"""Say that a recognition started in the workbench is done.

The home page always raised a completion card and the workbench raised it for
failures, but a success only changed one small line above the caption list
(2026-12-12, user: 不然我都不知道識別完了). The card waits until the new
subtitles are on the timeline, so it never announces something not there yet.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer
from PySide6.QtWidgets import QMessageBox

from ..i18n import tr

_PENDING = "_studio_completion_note"


def remember(window, note, elapsed_seconds) -> None:
    """Keep the finished run's note until its subtitles are loaded (``None``: nothing to say)."""
    setattr(window, _PENDING, (note, float(elapsed_seconds or 0)) if note else None)


def come_back(window) -> None:
    """A minimized window puts off loading a project until it is shown again, so the
    card would wait for the very person it has to call (the home page's card restores too)."""
    if vars(window).get(_PENDING) is not None and callable(getattr(window, "isMinimized", None)) and window.isMinimized():
        from .window_constraints import restore_minimized_window
        restore_minimized_window(window)


def _say_where(window, synced) -> None:
    """Opening adjusts the captions a little, so the card cannot tell by comparing them."""
    update = getattr(window, "_update_completion_delivery_hint", None)
    if callable(update):
        update(synced=synced)


def announce(window, *, applied=True, message="") -> None:
    """Show the pending note once; ``message`` replaces the default subtitle count."""
    pending = vars(window).pop(_PENDING, None)
    if pending is None:
        return
    (title, _summary, icon, details), elapsed = pending
    if not message:
        seconds = int(elapsed)
        clock = (f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}" if seconds >= 3600
                 else f"{seconds // 60}:{seconds % 60:02d}")
        cues = getattr(getattr(window.studio_page, "project", None), "cues", None) or ()
        message = (tr("已载入 {count} 条字幕", count=len(cues)) + " · " + tr("共用时 {elapsed}", elapsed=clock))
    if not applied:
        icon = QMessageBox.Icon.Warning
    # The caller is still inside the project's ready callback.
    owner = (window,) if isinstance(window, QObject) else ()

    def show():
        window._show_task_notification(title, message, icon, details)
        _say_where(window, applied)
    QTimer.singleShot(0, *owner, show)


def loaded(window) -> None:
    """The result's project is open: correct a card already shown, then announce the run."""
    _say_where(window, True)
    announce(window)


def announce_range(window, applied) -> None:
    from ..studio.studio_range_recognition import kept_by_choice
    message = str(getattr(window.studio_page, "_recognition_status_sticky", "") or "")
    if not applied and message == kept_by_choice():
        vars(window).pop(_PENDING, None)        # the user has just answered a question about it
        return
    announce(window, applied=applied, message=message)
