"""A Windows drop callback returns before application dialogs or media import."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.app.ui import MainWindow


@pytest.mark.parametrize('busy_at_drop,busy_before_dispatch', [(False, False), (True, True), (False, True)])
def test_drop_returns_before_application_work(tmp_path, busy_at_drop, busy_before_dispatch):
    app = QApplication.instance() or QApplication([])
    host = QWidget()
    calls = []
    running = busy_at_drop
    host.worker = SimpleNamespace(isRunning=lambda: running)
    host._set_drop_active = lambda _active: None
    host._show_busy_drop_notice = lambda: calls.append('notice')
    host.import_media = lambda paths: calls.append(paths)
    host._import_dropped_media = lambda paths: MainWindow._import_dropped_media(host, paths)
    url = QUrl.fromLocalFile(str(tmp_path / 'sample.wav'))
    mime = QMimeData()
    mime.setUrls([url])
    event = QDropEvent(QPointF(), Qt.DropAction.CopyAction, mime,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    try:
        MainWindow.dropEvent(host, event)
        assert event.isAccepted() is not busy_at_drop
        assert not calls
        running = busy_before_dispatch
        app.processEvents()
        assert calls == (['notice'] if busy_before_dispatch else [[url.toLocalFile()]])
    finally:
        host.close()
