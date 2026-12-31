"""An old badge owner must leave with the detached Studio page."""
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent
from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def test_hidden_badge_releases_detached_project_without_new_lookup(tmp_path):
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'offscreen'
    page = SubtitleStudioPage()
    try:
        first = SubtitleProject(StudioMedia(str(tmp_path/'old.mp4'), duration_ms=1000))
        page.project = first
        badge = page._term_harvest
        badge.sync()
        assert badge.owner is first
        old_epoch = badge.epoch
        page.project = None
        assert badge.owner is None
        assert badge.epoch > old_epoch
        assert not badge.debounce.isActive()
        assert badge.reading is None and badge.writing is None
        second = SubtitleProject(StudioMedia(str(tmp_path/'new.mp4'), duration_ms=1000))
        page.project = second
        badge.sync()
        assert badge.owner is second and badge.debounce.isActive()
    finally:
        page.close_page()
        page.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)
