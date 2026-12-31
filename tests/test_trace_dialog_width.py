"""Long imported cue IDs must not force the trace actions off screen."""
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.caption_trace_ui import CaptionTraceDialog


def test_trace_long_identity_keeps_actions_reachable(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    key = '字幕片段識別碼_Abspannfassung_' * 10
    page.project = SubtitleProject(StudioMedia(str(tmp_path / 'clip.mp4'), duration_ms=3000),
                                   cues=[StudioCue(key, 100, 400, '定稿')])
    page.project.validate()
    page.session = SimpleNamespace(generation=1)
    dialog = CaptionTraceDialog(page, key)
    try:
        dialog.open()
        dialog.resize(640, 400)
        app.processEvents()
        assert dialog.width() == 640
        heading = dialog.layout().itemAt(0).widget()
        assert isinstance(heading, QLabel) and key in heading.toolTip()
        point = dialog.close_button.mapTo(dialog, dialog.close_button.rect().center())
        assert dialog.childAt(point) is dialog.close_button
        QTest.mouseClick(dialog.windowHandle(), Qt.LeftButton, Qt.NoModifier, point)
        assert not dialog.isVisible()
        assert page.project.cues[0].text == '定稿'
    finally:
        dialog.close()
        page.deleteLater()
