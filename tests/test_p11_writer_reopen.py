"""Two concurrent owners of a native project, plus a new reader for the recovery branch."""
from contextlib import ExitStack

import pytest
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QFileDialog

from tests.test_studio_manual_save import drain
from tests.test_studio_portrait_layout import project
from tests.writer_desk import needs_writer
from twobyteasr.projects import studio_project as files, studio_save
from twobyteasr.projects.document_read import read_cues
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.unified_document import attached, wait_for_closed_writers
from twobyteasr.studio.studio_ui import SubtitleStudioPage


def text(p):
    return next(iter(read_cues(p))).text


@pytest.fixture
def desks(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTEASR_DIAGNOSTIC_NO_PLAYER', '1')
    app = QApplication.instance() or QApplication([])
    image = tmp_path / 'frame.png'
    frame = QImage(320, 180, QImage.Format_RGB32)
    frame.fill(0xff384958)
    assert frame.save(str(image))
    # These tests concern document ownership. Supply the usual cached project picture up front.
    cover = tmp_path / 'preview' / 'project-cover.jpg'
    cover.parent.mkdir()
    assert frame.save(str(cover)) and cover.stat().st_size > 1024
    target = files.save_project(project(image), tmp_path / 'shared.2byteproj')
    with ExitStack() as scope:
        def reader():
            page = SubtitleStudioPage()
            page.audio_engine.set_output_suppressed(True)
            unload = page.audio_engine.unload

            def muted():
                result = unload()
                page.audio_engine.set_output_suppressed(True)
                return result

            page.audio_engine.unload = muted
            scope.callback(page.deleteLater)
            scope.callback(page.close)
            scope.callback(page.close_page)
            page.open_project(target)
            assert attached(page.project) is not None
            page._autosave_timer.stop()
            return page

        a = reader()
        a.save()
        drain(a)
        assert a.undo_stack.isClean() and target.read_bytes().startswith(b'2BYTES01')
        b = reader()
        assert a._autosave_session_id != b._autosave_session_id
        assert attached(a.project).client.proc.pid != attached(b.project).client.proc.pid
        yield a, b, target, reader
    wait_for_closed_writers()
    app.processEvents()


def commit_a(a):
    assert a.cue_controller.set_text('a', 'first writer')
    a.save()
    drain(a)
    assert a.undo_stack.isClean() and text(files.load_project(a.project_path)) == 'first writer'


def checkpoint(b):
    b._autosave_timer.stop()
    b._start_autosave_worker(b._autosave_generation)
    drain(b)
    owned = files.session_recovery_points(b.project.project_id, b.project_path, b._autosave_session_id)
    assert len(owned) == 1
    assert text(files.load_recovery_point(owned[0], b.project_path)) == text(b.project)
    assert ProjectDirtyGuard(b).is_dirty()
    return owned[0]


def test_same_path_request_cannot_bypass_dirty_prompt(desks, monkeypatch):
    a, b, target, _ = desks
    assert b.cue_controller.set_text('a', 'second writer')
    before = b.project
    head = attached(before).head
    commit_a(a)
    prompts, ready = [], []

    def cancel(guard, reason):
        assert guard.page is b
        prompts.append(reason)
        return DirtyGuardChoice.CANCEL

    monkeypatch.setattr(ProjectDirtyGuard, '_prompt', cancel)
    b.open_project(target, on_ready=lambda: ready.append(True))
    assert prompts and not ready
    assert b.project is before and attached(b.project).head == head
    assert not b.undo_stack.isClean() and text(b.project) == 'second writer'
    assert text(files.load_project(target)) == 'first writer'


def test_later_recovery_does_not_rebase_a_different_history(desks, tmp_path, monkeypatch):
    a, b, target, reader = desks
    assert b.cue_controller.set_text('a', 'independent recovery')
    commit_a(a)
    saved = target.read_bytes()
    point = checkpoint(b)
    assert point.stat().st_mtime_ns > target.stat().st_mtime_ns
    recovered = reader()
    assert text(recovered.project) == 'independent recovery'
    assert ProjectDirtyGuard(recovered).is_dirty()
    monkeypatch.setattr(studio_save, '_conflict_choice', lambda *_: 'cancel')
    recovered.save()
    drain(recovered)
    assert target.read_bytes() == saved and ProjectDirtyGuard(recovered).is_dirty()
    assert recovered._save_conflict
    copy = tmp_path / 'own-copy.2byteproj'
    monkeypatch.setattr(studio_save, '_conflict_choice', lambda *_: 'copy')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(copy), ''))
    recovered.save()
    drain(recovered)
    assert target.read_bytes() == saved and text(files.load_project(copy)) == 'independent recovery'
    assert not ProjectDirtyGuard(recovered).is_dirty()
    assert b.undo_stack.canUndo() and not b.undo_stack.isClean()
    assert text(files.load_recovery_point(point, target)) == 'independent recovery'


def test_own_forward_recovery_keeps_ordinary_save(desks):
    a, _, target, reader = desks
    commit_a(a)
    assert a.cue_controller.set_text('a', 'next step')
    point = checkpoint(a)
    assert point.stat().st_mtime_ns > target.stat().st_mtime_ns
    reopened = reader()
    assert text(reopened.project) == 'next step' and not reopened._save_conflict
    reopened.save()
    drain(reopened)
    assert not ProjectDirtyGuard(reopened).is_dirty()
    assert text(files.load_project(target)) == 'next step'
