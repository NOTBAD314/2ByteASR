"""Cross-session and crash regressions with disposable Studio projects."""
from types import SimpleNamespace as NS

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QUndoStack, QUndoCommand

from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
from twobyteasr.projects.studio_save import capture_manual_save

APP = QApplication.instance() or QApplication([])


def fixture(tmp_path):
    project = sp.SubtitleProject(media=sp.StudioMedia('fake.mp4', duration_ms=6000),
                                 cues=[sp.StudioCue('c0', 0, 1000, 'A')])
    path = sp.save_project(project, tmp_path/'sample.2byteproj')
    stack = QUndoStack()
    stack.push(QUndoCommand('edit'))
    return NS(project=project, project_path=path, undo_stack=stack, _autosave_session_id='own')


def recovery(page, session='own', generation=1):
    revision = capture_manual_save(page, page.project, generation)
    return sp.save_autosave_revision(revision, page.project_path, session_id=session)[0]


def test_discard_does_not_remove_unopened_recovery(tmp_path):
    page = fixture(tmp_path)
    page.project.cues[0].text = 'older'
    other = recovery(page, 'other')
    page.project.cues[0].text = 'discard'
    ours = recovery(page)
    assert ProjectDirtyGuard(page).confirm('leave', choice_provider=lambda _: DirtyGuardChoice.DISCARD)
    assert not ours.exists()
    assert other.exists() and sp.load_project(other).cues[0].text == 'older'


def test_explicit_discard_removes_loaded_version_but_not_later_writes(tmp_path):
    from twobyteasr.projects.project_read_cache import identity
    page = fixture(tmp_path)
    other = recovery(page, 'other')
    page._recovered_autosave_pending = True
    page.project._loaded_recovery_source = other, identity(other), sp.autosave_effective_mtime_ns(other)
    page.project.cues[0].text = 'new edit in the other window'
    recovery(page, 'other', 2)
    ProjectDirtyGuard(page)._discard_autosaves()
    assert other.exists()
    page.project._loaded_recovery_source = other, identity(other), sp.autosave_effective_mtime_ns(other)
    ProjectDirtyGuard(page)._discard_autosaves()
    assert not other.exists()


def test_discard_inside_prompt_retracts_inflight_recovery(tmp_path):
    import threading
    from tests.test_studio_manual_save import _Page, drain
    from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
    from twobyteasr.diagnostics.save_trace import SaveTrace
    source = fixture(tmp_path)
    page = _Page(source.project, source.project_path)
    page.project_path = source.project_path
    page._autosave_session_id = 'own'
    page.undo_stack.push(QUndoCommand('edited'))
    page.project.cues[0].text = 'discard-me'
    entered, release = threading.Event(), threading.Event()
    def delayed(revision, path):
        entered.set()
        assert release.wait(4)
        return sp.save_autosave_revision(revision, path, session_id='own')[0]
    def prompt(_):
        request = SaveRequest('recovery', capture_manual_save(page, page.project, 1),
                              page.project_path, SaveTrace(), session_id='own', writer=delayed)
        queue_for(page).submit(request, lambda result: None)
        assert entered.wait(2)
        return DirtyGuardChoice.DISCARD
    try:
        assert ProjectDirtyGuard(page).confirm('leave', choice_provider=prompt)
    finally:
        release.set()
        drain(page)
    assert not sp.session_autosave_path(page.project.project_id, page.project_path, 'own').exists()
    page.deleteLater()


def test_saved_previous_reopens_and_reads_old_adjacent_blob(tmp_path):
    import json
    from twobyteasr.projects.recognition_evidence_store import KEY
    page = fixture(tmp_path)
    (tmp_path/'backup').mkdir()
    path = sp.project_backup_path(page.project_path)
    page.project.asr_evidence = {'row': {'text': 'x' * 90000}}
    page.project.cues[0].text = 'edit previous'
    sp.save_project(page.project, path)
    ref = json.loads(path.read_text('utf8'))[KEY]['fields']['asr_evidence']
    assert sp.load_project(path).asr_evidence['row']['text'] == 'x' * 90000
    assert sp.load_project(page.project_path).cues[0].text == 'A'
    # Some old versions wrote blobs beside the backup.
    (tmp_path/ref['file']).rename(path.parent/ref['file'])
    assert sp.load_project(path).asr_evidence['row']['text'] == 'x' * 90000


def test_interrupted_publish_keeps_the_previous_version(tmp_path, monkeypatch):
    import pytest
    page = fixture(tmp_path)
    path = page.project_path
    (tmp_path/'backup').mkdir()
    backup = sp.project_backup_path(path)
    page.project.cues[0].text = 'B'
    sp.save_project(page.project, path)
    before = path.read_bytes(), backup.read_bytes()
    publish = sp.replace_atomic
    def interrupt(src, dst):
        if dst == path:
            raise OSError('stopped before replace')
        publish(src, dst)
    page.project.cues[0].text = 'C'
    revision = capture_manual_save(page, page.project, 1)
    with monkeypatch.context() as patch:
        patch.setattr(sp, 'replace_atomic', interrupt)
        for save, source in ((sp.save_project_revision, revision), (sp.save_project, page.project)):
            with pytest.raises(OSError, match='stopped'):
                save(source, path)
            assert (path.read_bytes(), backup.read_bytes()) == before
    sp.save_project_revision(revision, path)
    assert sp.load_project(path).cues[0].text == 'C'
    assert backup.read_bytes() == before[0]


def test_reopen_finishes_only_the_published_backup(tmp_path, monkeypatch):
    import pytest
    page = fixture(tmp_path)
    path = page.project_path
    backup = sp.project_backup_path(path)
    page.project.cues[0].text = 'B'
    sp.save_project(page.project, path)
    page.project.cues[0].text = 'C'
    publish = sp.replace_atomic
    def interrupt(src, dst):
        publish(src, dst)
        if dst == path:
            raise OSError('stopped after replace')
    with monkeypatch.context() as patch:
        patch.setattr(sp, 'replace_atomic', interrupt)
        with pytest.raises(OSError, match='stopped'):
            sp.save_project(page.project, path)
    assert sp.load_project(path).cues[0].text == 'C'
    assert sp.load_project(backup).cues[0].text == 'B'


def test_discard_and_close_release_only_their_autosave_entries(tmp_path):
    page = fixture(tmp_path)
    page.project.asr_evidence = {'e': {'text': 'x' * 100000}}
    own, other = recovery(page), recovery(page, 'other')
    caches = (sp._AUTOSAVE_CHECKPOINTS, sp._AUTOSAVE_GENERATIONS, sp._AUTOSAVE_TEXT_CACHES)
    assert all(str(own) in cache and str(other) in cache for cache in caches)
    sp.discard_autosave(other)
    assert all(str(own) in cache and str(other) not in cache for cache in caches)
    sp.release_autosave_session(page._autosave_session_id)
    assert all(str(own) not in cache for cache in caches)
    assert own.exists() and sp.load_project(own).asr_evidence['e']['text'] == 'x' * 100000


def test_evicted_checkpoint_rebuilds_without_losing_newer_overlay(tmp_path, monkeypatch):
    page = fixture(tmp_path)
    page.project.asr_evidence = {'e': {'text': 'x' * 100000}}
    dest = recovery(page)
    page.project.cues[0].text = 'newest'
    recovery(page, generation=4)
    overlay = sp._autosave_overlay_path(dest)
    assert overlay.exists()
    sp.release_autosave_session('own')
    dest.with_name(dest.stem + '.fingerprint.json').unlink()
    page.project.cues[0].text = 'stale'
    recovery(page, generation=3)
    assert sp.load_project(dest).cues[0].text == 'newest'
    monkeypatch.setattr(sp, '_CHECKPOINT_BUDGET', 1000)
    page.project.cues[0].text = 'fresh'
    recovery(page, generation=5)
    assert not overlay.exists() and str(dest) not in sp._AUTOSAVE_CHECKPOINTS
    assert sp.load_project(dest).cues[0].text == 'fresh'


def test_retired_writer_keeps_recovery_without_repopulating_caches(tmp_path):
    import threading
    from tests.test_studio_manual_save import _Page, drain
    from twobyteasr.projects.persistence_queue import SaveRequest, queue_for, retire_autosave_session
    from twobyteasr.diagnostics.save_trace import SaveTrace
    source = fixture(tmp_path)
    page = _Page(source.project, source.project_path)
    page._autosave_session_id = 'closing'
    release = threading.Event()
    def delayed(revision, path):
        assert release.wait(4)
        return sp.save_autosave_revision(revision, path, session_id='closing')[0]
    request = SaveRequest('recovery', capture_manual_save(page, page.project, 1),
                          source.project_path, SaveTrace(), session_id='closing', writer=delayed)
    queue_for(page).submit(request, lambda result: None)
    try:
        retire_autosave_session(page)
    finally:
        release.set()
        drain(page)
    dest = sp.session_autosave_path(page.project.project_id, source.project_path, 'closing')
    assert dest.is_file()
    assert str(dest) not in sp._AUTOSAVE_CHECKPOINTS and str(dest) not in sp._AUTOSAVE_GENERATIONS
    assert str(dest) not in sp._AUTOSAVE_TEXT_CACHES
    page.deleteLater()
