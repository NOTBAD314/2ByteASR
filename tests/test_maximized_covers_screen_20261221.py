"""2026-12-21 (user): with the taskbar hidden automatically, the restore button threw the window
back to the whole screen and it flickered. A maximized window that covers its whole screen carries
Qt's full-screen flag as well; it is a maximized window all the same."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from twobyteasr.app import window_constraints as wc
from twobyteasr.app.ui import MainWindow
from twobyteasr.app.window_chrome_widgets import WindowTitleBar

BOTH = Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen


class Shell(QWidget):
    """The main window's own state methods on an empty window."""
    isFullScreen = MainWindow.isFullScreen
    showNormal = MainWindow.showNormal
    showMaximized = MainWindow.showMaximized
    showFullScreen = MainWindow.showFullScreen


@pytest.fixture
def shell():
    app = QApplication.instance() or QApplication([])
    window = Shell(None, Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
    bar = WindowTitleBar(window)
    layout = QVBoxLayout(window)
    layout.addWidget(bar)
    layout.addStretch()
    window.resize(500, 400)
    window.show()
    wc.install_window_bounds(window)
    QTest.qWait(25)
    yield window, bar
    window.close()
    window.deleteLater()
    app.processEvents()


def test_restore_button_restores_a_maximized_window_that_covers_the_screen(shell):
    window, bar = shell
    normal = window.geometry()
    window.setWindowState(BOTH)
    QTest.qWait(25)
    states = []
    window.windowHandle().windowStateChanged.connect(states.append)
    bar.maximize_button.click()
    QTest.qWait(400)
    assert not window.isMaximized() and not window.isFullScreen()
    assert window.geometry() == normal
    assert states == [Qt.WindowState.WindowNoState]          # one change, not five


def test_maximizing_again_leaves_a_window_that_covers_the_screen_alone(shell):
    window, _bar = shell
    window.setWindowState(BOTH)
    QTest.qWait(25)
    states = []
    window.windowHandle().windowStateChanged.connect(states.append)
    window.showMaximized()
    QTest.qWait(25)
    assert states == [] and window.isMaximized()


def test_real_full_screen_is_still_full_screen(shell):
    window, bar = shell
    window.showFullScreen()
    QTest.qWait(25)
    assert window.isFullScreen()
    bar.maximize_button.click()
    assert window.isMaximized() and not window.isFullScreen()


def test_minimize_and_back_does_not_turn_maximized_into_full_screen(shell):
    window, _bar = shell
    bounds = window._window_bounds
    window.setWindowState(BOTH)
    QTest.qWait(25)
    window.setWindowState(BOTH | Qt.WindowState.WindowMinimized)
    assert bounds.resume_state == Qt.WindowState.WindowMaximized
    asked = []
    window.setWindowState = asked.append                     # Windows brings it back as both flags
    QWidget.setWindowState(window, BOTH)
    QTest.qWait(300)
    assert asked == []
