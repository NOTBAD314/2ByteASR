"""The project, its session, undo stack and filesystem watcher are real; no media renderer."""
from types import SimpleNamespace
import weakref

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QFileSystemWatcher, QObject
from PySide6.QtWidgets import QApplication
from shiboken6 import isValid

from twobyteasr.projects import project_disk
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue, load_project, save_project
from twobyteasr.projects.studio_session import StudioSession
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def _unused(*args, **kwargs):
    pass


class SessionPage(QObject):
    project = SubtitleStudioPage.project
    project_path = SubtitleStudioPage.project_path
    _detach_project_observers = SubtitleStudioPage._detach_project_observers
    _retire_project_panels = SubtitleStudioPage._retire_project_panels
    _watch_recognition_lyrics = SubtitleStudioPage._watch_recognition_lyrics
    _history_grew = SubtitleStudioPage._history_grew
    _shorten_history = SubtitleStudioPage._shorten_history
    _close_project_session = StudioProjectFlowMixin._close_project_session
    _retire_review_publication = _cancel_media_ingest = _stop_current_cue_loop = _unused
    _revoke_advanced_preview = _studio_trace = _unused

    def __init__(self):
        super().__init__()
        self.session = StudioSession()
        self.undo_stack = self.session.undo_stack = HistoryStack(self)
        self._resource_governor = SimpleNamespace(set_dragging=_unused, set_playback=_unused)
        self._ai_request_generation = self._ai_provider_probe_generation = self._ai_variant_preview_generation = 0
        self._advanced_preview_generation = self._autosave_generation = self._ass_generation = 0
        self._advanced_prefetch_queue = []
        self._ai_variant_motion_timers = {}

    def _consume_state_delta(self, delta):
        self._revision_store.consume(delta)


def drain():
    QCoreApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


@pytest.fixture
def page():
    app = QApplication.instance() or QApplication([])
    widget = SessionPage()
    try:
        yield widget
    finally:
        if widget.project is not None:
            widget._close_project_session('test')
        widget.deleteLater()
        drain()
        assert app is not None


def fixture(root, pending=False):
    root.mkdir(exist_ok=True)
    p = SubtitleProject(StudioMedia(str(root / 'fixture.png'), duration_ms=2400, width=640, height=360),
                        cues=[StudioCue('same', 20, 1500, 'original')])
    if pending:
        p.generation_metadata['background_lyrics'] = dict(status='pending', request='a' * 32)
    p.validate()
    return save_project(p, root / 'same.2byteproj')


def assign(page, path):
    page.project = project_disk.read_for_studio(path, load_project)
    page.session.project_path = path
    page._watch_recognition_lyrics(path)


@pytest.mark.parametrize('reason', ['project_switch', 'project_hub'])
def test_retire_pending_file_watch_even_without_a_second_request(page, tmp_path, reason):
    first = fixture(tmp_path / 'a', pending=True)
    second = fixture(tmp_path / 'b')
    assign(page, first)
    ref = weakref.ref(page.project)
    old = page._lyrics_watcher
    assert old.directories() and page.findChildren(QFileSystemWatcher) == [old]
    page._close_project_session(reason)
    assign(page, second)
    drain()
    assert page.project.cues[0].text == 'original'
    assert not isValid(old) and not page.findChildren(QFileSystemWatcher)
    assert ref() is None


def test_watcher_replaced_on_same_page_without_affecting_new_watch(page, tmp_path):
    first = fixture(tmp_path / 'a', pending=True)
    second = fixture(tmp_path / 'b', pending=True)
    assign(page, first)
    old = page._lyrics_watcher
    page._close_project_session('project_switch')
    assign(page, second)
    fresh = page._lyrics_watcher
    drain()
    assert not isValid(old) and isValid(fresh)
    assert page.findChildren(QFileSystemWatcher) == [fresh] and fresh.directories()
    page._close_project_session('project_hub')
    drain()
    assert not isValid(fresh)


def test_a_live_owner_of_the_same_path_stays_reserved(page, tmp_path):
    path = fixture(tmp_path / 'a')
    assign(page, path)
    old = page.project
    other = project_disk.read_for_studio(path, load_project)
    assert old is not other and project_disk.in_use(path)
    try:
        page._close_project_session('project_switch')
        assert project_disk.in_use(path)
        project_disk.release_open(other)
        assert not project_disk.in_use(path)
        assert old.cues[0].text == 'original'
    finally:
        project_disk.release_open(other)
        project_disk.release_open(old)
