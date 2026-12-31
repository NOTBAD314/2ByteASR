"""Esc during a pending manual pick belongs to that pick, not the timeline."""
import pytest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from twobyteasr.studio.host_selection import HostSelection
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from .test_studio_portrait_layout import project, page_for


@pytest.mark.parametrize('button_focus', [False, True])
def test_unconfirmed_picker_owns_only_escape(button_focus):
    app = QApplication.instance() or QApplication([])
    page = page_for(project())
    page.video = QWidget()
    page.video.resize(640, 360)
    page.video.show()
    image = QImage(320, 180, QImage.Format_RGB888)
    image.fill(Qt.black)
    picker = HostSelection(page, image, (.75, .6, 1, 1))
    page.host_picker = picker
    picker.show()
    try:
        page.video.activateWindow()
        target = picker.confirm if button_focus else picker
        target.setFocus()
        QTest.qWait(50)
        assert app.focusWidget() is target
        assert SubtitleStudioPage._focus_owns_key('Esc')
        assert not SubtitleStudioPage._focus_owns_key('Ctrl+S')
        QTest.keyClick(target, Qt.Key_Escape)
        assert page.host_picker is None and page.undo_stack.index() == 0
    finally:
        page.video.close()
        page.video.deleteLater()
        app.processEvents()
