"""Disk reload in the visible window: what happens to the old project while the new writer starts."""
import os
from contextlib import contextmanager

from PySide6.QtCore import QTimer

import pytest
from tests.layer_parity import write_movie, SIZE, FPS
from tests.studio_layers import opened
from tests.test_studio_disk_reload import conflict
from twobyteasr.design.gui_slices import GUI_YIELD
from twobyteasr.projects import studio_project as files, studio_save
from twobyteasr.projects import unified_document as ud

pytestmark = pytest.mark.skipif(not os.environ.get('TWOBYTE_DOCUMENT_EXE') or os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1',
                                reason='needs the Rust worker and the unified Studio')


@pytest.fixture(autouse=True)
def no_box(monkeypatch):
    def said(*a, **k): raise AssertionError(f'message box: {a[2:]}')
    monkeypatch.setattr('twobyteasr.projects.studio_project_controller.studio_message_box', said)


@contextmanager
def studio(tmp_path, monkeypatch):
    movie = write_movie(tmp_path/'film.mkv')
    p = files.SubtitleProject(media=files.StudioMedia(str(movie), movie.name, 1000, 'layers', width=SIZE[0], height=SIZE[1]),
                              cues=[files.StudioCue('cue', 0, 900, 'x')])
    p.validate()
    p.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    p.media_pool[0].audio_metadata.update(has_audio=False)
    with opened(files.save_project(p, tmp_path/'layers.2byteproj'), monkeypatch) as page:
        assert ud.attached(page.project) is not None
        yield page


def reload(page, path, at_yield):
    """Drives the steps as the loading gate does; ``at_yield(n, stage)`` is what the event loop runs in between."""
    page.undo_stack.canUndo()
    controller = page.project_controller
    token = studio_save._reload_token(controller)
    n = 0
    for stage in controller._open_project_steps(path, single_shot_fn=QTimer.singleShot, skip_dirty_guard=True,
                                                disk_reload=token, async_recovery=True):
        at_yield(n, stage)
        n += 1


def writers(monkeypatch):
    made = []
    real = ud.Unified.__init__
    monkeypatch.setattr(ud.Unified, '__init__', lambda self, *a: (made.append(self), real(self, *a))[1])
    return made


def test_an_edit_that_lands_while_the_writer_starts_is_kept(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        original, seen, made = page.project, [], writers(monkeypatch)
        def late(n, stage):
            if stage is GUI_YIELD and made and not seen:
                seen.append(page.cue_controller.set_text('cue', 'late edit'))
        with pytest.raises(RuntimeError):
            reload(page, path, late)
        assert seen and page.project is original and page.project.cues[0].text == 'late edit'
        ud.wait_for_closed_writers()
        assert len(made) == 1 and made[0].client.lost and not os.path.isdir(made[0].dir.name)
        assert ud.attached(original) is not None


def test_a_file_replaced_while_the_writer_starts_is_noticed(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        original, seen, made = page.project, [], writers(monkeypatch)
        def late(n, stage):
            if stage is GUI_YIELD and made and not seen:
                newer = files.load_project(path)
                newer.cues[0].text = 'newer'
                files.save_project(newer, path)
                seen.append(1)
        with pytest.raises(OSError):
            reload(page, path, late)
        assert seen and page.project is original


def test_a_reload_without_a_disturbance_still_replaces_the_editor(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        path = conflict(page)
        original = page.project
        reload(page, path, lambda *_: None)
        assert page.project is not original and ud.attached(page.project) is not None
