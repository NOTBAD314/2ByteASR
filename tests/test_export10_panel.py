"""An early mode switch must be safe while the immutable export ticket is pending."""
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
import pytest

from twobyteasr.exports import studio_export_ui
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle


@pytest.fixture
def panel(monkeypatch, tmp_path):
    from twobyteasr.projects import unified_document
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path/'test.ini'), QSettings.IniFormat)
    monkeypatch.setattr(studio_export_ui, 'QSettings', lambda *_:settings)
    monkeypatch.setattr(studio_export_ui, 'encoder_choices_from_snapshot', lambda *_:['libx264'])
    monkeypatch.setattr(studio_export_ui, 'load_encoder_capabilities', lambda *_:{})
    monkeypatch.setattr(unified_document, 'attached', lambda *_:object())
    source = SubtitleProject(media=StudioMedia(str(tmp_path/'film.mp4'),duration_ms=1000,width=1920,height=1080),
        cues=[StudioCue('first',0,1000,'test')],styles=[SubtitleStyle('default','Default')])
    workspace = studio_export_ui.StudioExportWorkspace(source,'')
    try:
        yield workspace
    finally:
        workspace.release_preview()
        workspace.deleteLater()
        app.processEvents()


def test_original_controls_before_checks_and_early_subtitle_selection(panel):
    w = panel
    assert w.filename.isEnabled() and w.directory.isEnabled()
    assert w._preflight.pending and w.page.subtitles is None
    assert not w.export_button.isEnabled()
    w._append_running_log('before')
    w.output_kind.setCurrentIndex(w.output_kind.findData('subtitles'))
    assert not w.subtitle_export_button.isEnabled()
    assert not w.page.subtitles.issues.isEnabled()
    original = w.page.subtitles
    w.output_kind.setCurrentIndex(w.output_kind.findData('video'))
    w._prepare_run_pages()
    assert w.running_log.toPlainText() == 'before'
    assert w.pages.indexOf(w.exporting_page) == 1
    assert w.pages.indexOf(w.failure_page) == 3
    w.page.prepare_subtitles()
    assert w.page.subtitles is original
    assert not w._running and not w.export_button.isEnabled()


def test_retired_workspace_never_builds_hidden_pages(panel):
    panel.release_preview()
    panel._prepare_run_pages()
    panel._preflight._poll()
    assert not hasattr(panel, 'exporting_page')
    assert panel.page.subtitles is None


def test_preflight_never_constructs_unused_subtitle_widgets(panel):
    assert panel.page.kind=='video'
    # The detached test panel fails verification. Even that path used to
    # construct every hidden subtitle control before checking the owner.
    panel._preflight._poll()
    assert panel.page.subtitles is None
    panel.output_kind.setCurrentIndex(panel.output_kind.findData('subtitles'))
    assert panel.page.subtitles is not None
    assert not panel.subtitle_export_button.isEnabled()
