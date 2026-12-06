from collections import defaultdict

from PySide6.QtCore import QEvent, QObject, QPoint, Qt
from PySide6.QtTest import QTest

from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.exports.studio_export_ui import SubtitleExportDialog
from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog


class Probe(QObject):
    def __init__(self):
        super().__init__()
        self.events = defaultdict(list)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Show, QEvent.Type.Paint, QEvent.Type.Move, QEvent.Type.Resize):
            self.events[watched].append(event.type())
        return False


def test_playing_e_commits_geometry_before_show(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 5000, '他看见她和它。')])
    editor = page.subtitle_edit_dock
    probe = Probe()
    editor.installEventFilter(probe)
    try:
        page.select_cue('a')
        monkeypatch.setattr(page.video, '_paused', False)
        page.timeline.setFocus()
        QTest.keyClick(page.timeline, Qt.Key.Key_E)
        QTest.qWait(160)
        assert page.video._paused
        assert page._caption_draft.target.cue_id == 'a'
        events = probe.events[editor]
        assert not {QEvent.Type.Move, QEvent.Type.Resize}.intersection(events[events.index(QEvent.Type.Show) + 1:])
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_large_project_first_paint_precedes_dialog_work(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 1000, '台词', speaker_id='host')])
    page.project.speakers = [StudioSpeaker('host', '主播')]
    page.project.cues.extend(StudioCue(f'c{index}', index * 1500, index * 1500 + 1000, '台词', speaker_id='host')
                             for index in range(1, 14001))
    probe = Probe()
    for dialog, method in ((SubtitleExportDialog(page.project, parent=page, defer_setup=True), '_build_setup'),
                           (SpeakerManagerDialog(page, defer_board=True), '_initialize_board')):
        dialog.installEventFilter(probe)
        original = getattr(dialog, method)
        initialized = []

        def observe():
            initialized.append(QEvent.Type.Paint in probe.events[dialog])
            original()

        monkeypatch.setattr(dialog, method, observe)
        try:
            assert not initialized
            dialog.show()
            QTest.qWait(160)
            assert initialized == [True]
        finally:
            dialog.reject()
    page.close_page()
    page.deleteLater()
    app.processEvents()


def test_find_centers_then_clamps_drag_to_workspace(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 1000, '台词')])
    try:
        page._open_find_replace()
        dialog = page._find_dialog
        assert dialog is not None and dialog.isVisible()
        def visible_bounds():
            bounds = page.screen().availableGeometry()
            bounds.moveTopLeft(page.mapFromGlobal(bounds.topLeft()))
            return page.rect().intersected(bounds)

        bounds = visible_bounds()
        assert (dialog.geometry().center() - bounds.center()).manhattanLength() <= 2
        page.move(20, 30)
        app.processEvents()
        bounds = visible_bounds()
        assert (dialog.geometry().center() - bounds.center()).manhattanLength() <= 2
        origin = dialog.title_bar.rect().center()
        destination = origin - QPoint(1000, 1000)
        QTest.mousePress(dialog.title_bar, Qt.MouseButton.LeftButton, pos=origin)
        QTest.mouseMove(dialog.title_bar, destination)
        QTest.mouseRelease(dialog.title_bar, Qt.MouseButton.LeftButton, pos=origin)
        assert dialog.pos() == bounds.topLeft()
        page.resize(page.width() + 100, page.height() - 50)
        app.processEvents()
        bounds = visible_bounds()
        assert bounds.contains(dialog.geometry()) and dialog.pos() == bounds.topLeft()
        dialog.reject()
        dialog.present()
        assert (dialog.geometry().center() - bounds.center()).manhattanLength() <= 2
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
