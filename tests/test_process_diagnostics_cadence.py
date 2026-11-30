"""The child-window observer must not poll long-lived children at 2 Hz."""
from twobyteasr.diagnostics import process_diagnostics as diagnostics


def test_new_children_are_watched_closely_then_backed_off():
    owned = {1: ("process", "path", {}, 100.0)}
    # A child that just started: every 0.5 s.
    assert diagnostics._poll_due(owned, 100.6, 100.0)
    assert not diagnostics._poll_due(owned, 100.4, 100.0)
    # After it settled (mpv, media probe...): only every few seconds.
    settled = 100.0 + diagnostics._YOUNG_CHILD_S + 1
    assert not diagnostics._poll_due(owned, settled + 0.6, settled)
    assert diagnostics._poll_due(owned, settled + diagnostics._SETTLED_POLL_S, settled)
    # One new child brings the close watch back for everyone.
    owned[2] = ("process", "path", {}, settled + 1)
    assert diagnostics._poll_due(owned, settled + 1.6, settled + 1.0)


def test_visible_window_snapshot_skips_hidden_titles(monkeypatch):
    import ctypes
    import os
    from types import SimpleNamespace

    import pytest

    from twobyteasr.system.processes import _window_snapshot

    if os.name != 'nt':
        pytest.skip('Win32 window enumeration')
    read_titles = []

    def read_owner(window, owner):
        ctypes.cast(owner, ctypes.POINTER(ctypes.c_ulong))[0] = window + 10

    def read_title(window, buffer, _size):
        read_titles.append(window)
        buffer.value = f'window {window}'

    monkeypatch.setattr(ctypes.windll, 'user32', SimpleNamespace(
        EnumWindows=lambda callback, data: [callback(window, data) for window in (1, 2, 3)],
        GetWindowThreadProcessId=read_owner, IsWindowVisible=lambda window: window != 2,
        GetWindowTextLengthW=lambda _window: 8, GetWindowTextW=read_title))

    baseline = _window_snapshot(None)
    assert read_titles == [1, 2, 3]
    read_titles.clear()
    assert _window_snapshot(None, visible_only=True) == [window for window in baseline if window['visible']]
    assert read_titles == [1, 3]
