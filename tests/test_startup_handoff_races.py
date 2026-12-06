import pytest
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.app import launch_picture
from twobyteasr.app.startup_window import StartupPhase, StartupWindow

APP = QApplication.instance() or QApplication([])


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.show_requests = 0

    def _apply_initial_geometry_once(self):
        pass

    def show(self):
        self.show_requests += 1
        super().show()


def _start(monkeypatch):
    events = []
    monkeypatch.setattr(launch_picture, 'adopt', lambda _window: events.append('adopt'))
    monkeypatch.setattr(launch_picture, 'dismiss', lambda *, fade: events.append(('cover gone', fade)))
    monkeypatch.setattr(launch_picture, 'cancel_handoff', lambda: events.append('shutdown'))
    window = Window()
    owner = StartupWindow(window, lambda: events.append('interactive'))
    owner.present()
    return window, owner, events


def test_visible_cover_releases_on_first_painted_event_loop_turn(monkeypatch):
    window, owner, events = _start(monkeypatch)
    monkeypatch.setattr(launch_picture, 'covering', lambda: True)
    try:
        owner.eventFilter(window, QEvent(QEvent.Type.Paint))
        APP.processEvents()
        assert owner.cover_released and owner.phase is StartupPhase.RUNNING
        assert events == ['adopt', ('cover gone', True), 'interactive']
    finally:
        owner.shutdown()
        window.close()


def test_cover_timeout_before_first_paint_never_changes_main_visibility(monkeypatch):
    window, owner, events = _start(monkeypatch)
    try:
        owner._cover_timeout()
        owner.first_paint = True
        owner._presented()
        owner.present()
        owner._cover_timeout()
        assert events == ['adopt', ('cover gone',False), 'interactive']
        assert owner.phase is StartupPhase.RUNNING
        assert window.isVisible() and window.show_requests == 1
    finally:
        owner.shutdown()
        window.close()


def test_minimize_and_restore_before_first_frame_respects_user(monkeypatch):
    window, owner, events = _start(monkeypatch)
    try:
        window.showMinimized()
        owner.first_paint = True
        owner._presented()
        owner._window_withdrawn()
        assert window.isMinimized() and 'interactive' not in events
        window.showNormal()
        owner.eventFilter(window, QEvent(QEvent.Type.Paint))
        owner._presented()
        assert not window.isMinimized() and events.count('interactive') == 1
        assert events.count(('cover gone',False)) == 1
    finally:
        owner.shutdown()
        window.close()


def test_delayed_events_cannot_revive_shutdown(monkeypatch):
    window, owner, events = _start(monkeypatch)
    owner.shutdown()
    window.close()
    owner.first_paint = True
    owner._presented()
    owner._cover_timeout()
    owner._window_withdrawn()
    owner.present()
    assert events == ['adopt', 'shutdown']
    assert not window.isVisible() and window.show_requests == 1


@pytest.mark.parametrize('action', ['close', 'hide', 'showMinimized'])
def test_withdrawal_survives_cover_release(monkeypatch, action):
    window, owner, events = _start(monkeypatch)
    try:
        getattr(window, action)()
        owner._release_cover(animate=False, reason='first_frame')
        APP.processEvents()
        owner._sample(1000)
        assert not owner.recovery_available and owner.cover_released
        assert window.show_requests == 1
        assert window.isMinimized() if action == 'showMinimized' else not window.isVisible()
    finally:
        owner.shutdown()
        window.close()
