"""Once another project is open, nothing of the page keeps the one before it, or still works for it."""
import gc
import os
import time
import weakref

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_managed_recognition_project_20261207 import recognised
from twobyteasr.projects import save_changes_dialog
from twobyteasr.projects.document_read import read_cues, root_of
from twobyteasr.projects.studio_project import save_project
from twobyteasr.studio import studio_video_canvas
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import BatchReplaceTextCommand


@pytest.fixture(scope='module')
def studio(tmp_path_factory):
    app = QApplication.instance() or QApplication([])
    patch = pytest.MonkeyPatch()
    patch.setattr(studio_video_canvas.MpvCanvas, 'load', lambda self, *_a, **_k: None)
    patch.setattr(SubtitleStudioPage, '_generate_waveform', lambda *_a, **_k: None)
    folder = tmp_path_factory.mktemp('two')
    paths = []
    for index in range(2):
        project = recognised(5, 90)
        paths.append(save_project(project, folder / f'{index}.2byteproj'))
    page = SubtitleStudioPage()
    page.resize(1400, 900)
    page.show()
    yield page, paths
    patch.setattr(save_changes_dialog, 'ask_save_changes', lambda *_a, **_k: 'discard')
    page.close_page()
    page.deleteLater()
    app.processEvents()
    patch.undo()


def pump(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        QApplication.processEvents()
        time.sleep(.005)
    return until()


@pytest.fixture
def page(studio):
    page, paths = studio
    page.open_project(paths[0], skip_dirty_guard=True)
    pump(.4)
    assert root_of(page.project) is not None
    return page


def cut(page, start=20_000, length=1_500):
    page.undo_stack.push(ripple_ranges_command(page.project, ((start, start + length),), page=page))


def leave(studio, page):
    """Open the other project; what the page's queues still hold for this moment is let through."""
    page.open_project(studio[1][1], skip_dirty_guard=True)
    pump(.4)
    gc.collect()


@pytest.mark.parametrize('tabs', (False, True))
def test_an_edited_project_is_freed_when_the_next_one_is_open(studio, page, tabs):
    if tabs:
        drawer = page.context_drawer
        for index in range(drawer.count()):
            drawer.setCurrentIndex(index)
            pump(.05)
    cut(page)
    pump(.2)
    page.select_cue(read_cues(page.project)[7].id)
    pump(.2)
    page.undo_stack.undo()
    pump(.2)
    page.select_cue(read_cues(page.project)[3].id)
    pump(.2)
    old = weakref.ref(page.project)
    leave(studio, page)
    assert old() is None


def test_work_waiting_for_the_old_project_does_not_run_for_it(studio, page):
    old = page.project
    page._review_publish_timer.start(60_000)
    page._review_publish_project = old
    cut(page)
    page._after_caption_paint.timer.start(60_000)
    page._published_seek = (id(old), page.session.runtime.revision, 1_000, False)
    page.project = None
    assert not page._review_publish_timer.isActive() and page._review_publish_project is None
    assert not page._after_caption_paint.timer.isActive() and page._after_caption_paint.pending is None
    assert page._published_seek is None


def test_no_mark_answers_for_a_later_project_at_the_same_address(studio, page):
    cut(page)
    pump(.2)
    old = page.project
    assert page._media_graph_refreshed[0] == id(old)
    page.project = None
    marks = {name for name, value in vars(page).items() if value == id(old)
             or type(value) is tuple and value and value[0] == id(old)}
    # These name the opening too (``session.generation``), and no two projects share one.
    marks -= {'_foreground_transport_owner', '_hidden_state_identity', '_pending_review_start'}
    assert not marks


def test_a_measurement_for_the_old_project_is_stopped(studio, page):
    panel, stopped = page.caption_transform_panel, []
    panel._warming = (1, lambda: stopped.append('layers'))
    panel._cancel_geometry_summary = lambda: stopped.append('summary')
    page.project = None
    assert stopped == ['layers', 'summary']
    assert panel._warming is None and panel._cancel_geometry_summary is None


def test_the_work_a_cut_puts_off_is_done_though_a_smaller_edit_came_first(studio, page, monkeypatch):
    """The player takes over the cut film in it; a word typed meanwhile does not do that."""
    cut(page)
    pump(.4)
    done = []
    monkeypatch.setattr(page, '_seek', lambda seconds, *_a, **_k: done.append('player'))
    monkeypatch.setattr(page, '_refresh_video_transform_panel', lambda *_a, **_k: done.append('panel'))
    cut(page, 40_000)
    assert page._after_caption_paint.pending and not done
    page.undo_stack.push(BatchReplaceTextCommand(page.project, {read_cues(page.project)[2].id: 'typed right after'}))
    pump(1, lambda: 'player' in done)
    assert 'player' in done and 'panel' in done


def test_an_edit_committed_by_the_put_off_work_keeps_its_own(studio, page, monkeypatch):
    cut(page)
    pump(.4)
    sought = []
    monkeypatch.setattr(page, '_seek', lambda seconds, *_a, **_k: sought.append(page.session.runtime.revision))
    cut(page, 40_000)
    first = page.session.runtime.revision

    def another():
        if len(sought) < 1 and page.session.runtime.revision == first:
            cut(page, 60_000)
    page._after_caption_paint.controls['another'] = another
    pump(1.5, lambda: page.session.runtime.revision in sought)
    assert page.session.runtime.revision > first and page.session.runtime.revision in sought
