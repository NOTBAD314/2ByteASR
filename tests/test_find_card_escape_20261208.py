"""2026-12-08 (user: 批量替换 sometimes stays on screen).

The Studio's native key bridge turns Win32 key messages into Studio commands before Qt makes
key events whenever the focus is outside a text field. With the card open and the focus on the
workbench (entering review moves it to the timeline) Esc ran 退出审核 and the card stayed.
The card's own native filter closes it first while it is shown. Reopening also no longer adds
one more undo-stack connection each time.
"""
from __future__ import annotations

import ctypes
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import SIGNAL
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue
from tests.test_review_replay_and_window_bounds import _page

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Win32 key messages")

CUES = [StudioCue("a", 0, 2000, "他说马上到"), StudioCue("b", 3000, 5000, "下一句")]


@pytest.fixture
def studio(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue(c.id, c.start_ms, c.end_ms, c.text) for c in CUES])
    yield app, page
    dialog = getattr(page, "_find_dialog", None)
    if dialog is not None and dialog.isVisible():
        dialog.reject()
    page.close_page()
    page.deleteLater()
    app.processEvents()


def _escape(dialog, hwnd, *, message=0x0100, key=0x1B, repeat=False):
    from twobyteasr.studio.studio_find_replace import _native_escape_filter
    from twobyteasr.studio.studio_shortcuts import _WindowsMessage
    msg = _WindowsMessage(hwnd=hwnd, message=message, wParam=key, lParam=(1 << 30) if repeat else 1)
    return _native_escape_filter(dialog).nativeEventFilter(b"windows_generic_MSG", ctypes.addressof(msg))


def test_escape_closes_the_open_card_before_the_review_key(studio):
    app, page = studio
    page._open_find_replace()
    dialog = page._find_dialog
    app.processEvents()
    assert dialog.isVisible()
    page._review_mode = True                     # Esc would be 退出审核 for the workbench
    page.timeline.setFocus()
    root = int(page.window().winId())
    assert _escape(dialog, root) == (True, 0)
    app.processEvents()
    assert not dialog.isVisible() and page._review_mode
    # Closed: Esc is the workbench's again.
    assert _escape(dialog, root) == (False, 0)
    page._review_mode = False


def test_other_keys_repeats_and_other_windows_are_left_alone(studio):
    app, page = studio
    page._open_find_replace()
    dialog = page._find_dialog
    app.processEvents()
    root = int(page.window().winId())
    assert _escape(dialog, root, key=0x20) == (False, 0)            # Space
    assert _escape(dialog, root, key=0xE5) == (False, 0)            # IME composing (VK_PROCESSKEY)
    assert _escape(dialog, root, message=0x0101) == (False, 0)      # key up
    assert dialog.isVisible()
    assert _escape(dialog, root, repeat=True) == (True, 0)          # held Esc: swallowed, no close
    assert dialog.isVisible()
    desktop = int(ctypes.windll.user32.GetDesktopWindow())
    assert _escape(dialog, desktop) == (False, 0)                    # not this window
    assert dialog.isVisible()


def test_reopening_keeps_one_undo_stack_connection(studio):
    app, page = studio
    stack = page.session.undo_stack
    name = "captionsIndexChanged(int)" if hasattr(stack, "captionsIndexChanged") else "indexChanged(int)"
    counts = []
    for _ in range(3):
        page._open_find_replace()
        app.processEvents()
        counts.append(stack.receivers(SIGNAL(name)))
        page._find_dialog.reject()
        app.processEvents()
    assert counts[0] == counts[1] == counts[2]
