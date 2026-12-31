"""RC1: ordering, close durability, private recovery, interrupted publication."""
from dataclasses import replace
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QObject
from PySide6.QtGui import QUndoCommand

from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.edit_journal import KEY
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.projects.close_recovery import finish_recovery


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def document(tmp_path):
    project = sp.SubtitleProject(
        media=sp.StudioMedia(path=str(tmp_path / '测试.mp4'), duration_ms=3000),
        cues=[sp.StudioCue('a', 100, 900, 'A'), sp.StudioCue('b', 910, 1850, 'B')],
        styles=[sp.SubtitleStyle('default', '测试样式', font_size=61)],
        studio_state={KEY: {'head': 'n', 'nodes': {'n': {'label': '变更',
            'delta': [[['cues', 0, 'text'], ['原文'], ['A']]]}}}},
    )
    return project, sp.save_project(project, tmp_path / '项目.2byteproj')


def check(project, expected, source):
    assert [(cue.text, cue.start_ms, cue.end_ms) for cue in project.cues] == [
        (expected, 100, 900), ('B', 910, 1850)]
    assert project.styles[0].font_size == 61
    assert project.media.path == str(source / '测试.mp4')
    assert project.studio_state[KEY]['head'] == 'n'
    assert project.studio_state[KEY]['nodes']['n']['delta'][0][1] == ['原文']


def test_aba_save_order(app, tmp_path, monkeypatch):
    from tests.test_studio_manual_save import _Page, drain
    project, path = document(tmp_path)
    page = _Page(project, path)
    entered, resume = threading.Event(), threading.Event()
    writer = sp._atomic_json_blob_write

    def delayed(*args):
        entered.set()
        assert resume.wait(3)
        return writer(*args)

    monkeypatch.setattr(sp, '_atomic_json_blob_write', delayed)
    try:
        page.undo_stack.push(QUndoCommand('A'))
        page.save()
        assert entered.wait(2)
        for text in ('B', 'A'):
            page.project.cues[0].text = text
            page.undo_stack.push(QUndoCommand(text))
            page.save()
    finally:
        resume.set()
        drain(page)
        page.deleteLater()
    check(sp.load_project(path), 'A', tmp_path)
    assert page.undo_stack.isClean()
    assert page._persistence_queue.max_pending == 1
    assert {'writer.queue', 'writer.thread_start', 'gui.receipt_wait'} <= {
        event['stage'] for event in page._last_save_timeline['events']}


def test_interrupted_overwrite_and_recovery(tmp_path, monkeypatch):
    from twobyteasr.projects import project_disk
    project, path = document(tmp_path)
    original = path.read_bytes()
    project.cues[0].text = '最新内容'
    snap = StudioRevisionStore(project).refresh_persistence(3)

    def interrupt(*args):
        raise OSError('simulated interruption after fsync, before publication')

    with monkeypatch.context() as patch:
        patch.setattr(project_disk, 'before_replace', interrupt)
        with pytest.raises(OSError, match='interruption'):
            sp.save_project_revision(snap, path, compact=True)
    assert path.read_bytes() == original
    check(sp.load_project(path), 'A', tmp_path)
    autosave, _ = sp.save_autosave_revision(snap, path, session_id='temp')
    old = replace(snap, generation=2, cues=(replace(snap.cues[0], text='旧的'), snap.cues[1]))
    sp.save_autosave_revision(old, path, session_id='temp')
    check(sp.load_project(autosave), '最新内容', tmp_path)
    sp.save_project_revision(snap, path, compact=True)
    check(sp.load_project(path), '最新内容', tmp_path)
    assert sp.project_backup_path(path).read_bytes() == original


def test_isolated_rc1_recovery_never_selects_or_deletes_daily(tmp_path, monkeypatch):
    from twobyteasr.projects.project_recovery_inspection import inspect_recovery
    monkeypatch.delenv('TWOBYTEASR_PORTABLE_RC1', raising=False)
    project, path = document(tmp_path)
    original = path.read_bytes()
    (tmp_path / 'autosave').mkdir()
    project.cues[0].text = '旧版自动保存'
    daily = sp.save_autosave(project, path)
    daily_bytes = daily.read_bytes()
    assert daily.parent == tmp_path / 'autosave'
    monkeypatch.setenv('TWOBYTEASR_PORTABLE_RC1', '1')
    assert sp.recoverable_autosave(path) is None
    assert not sp._project_autosave_snapshots(path)
    project.cues[0].text = '独立恢复点'
    revision = StudioRevisionStore(project).refresh_persistence(7)
    target, _ = sp.save_autosave_revision(revision, path, session_id='rc1')
    assert target.parent == sp.studio_data_root() / 'autosaves'
    assert sp.recoverable_autosave(path) == target
    result = inspect_recovery(path, sp.load_project(path))
    assert result and not result.equivalent
    check(result.recovered, '独立恢复点', tmp_path)
    sp.discard_autosave(target)
    assert not sp.recoverable_autosave(path)
    assert daily.read_bytes() == daily_bytes and path.read_bytes() == original


def test_close_waits_for_writer_reuses_checkpoint_retries_and_releases(tmp_path):
    project, path = document(tmp_path)
    revision = StudioRevisionStore(project).refresh_persistence(7)
    sid = 'closing'
    target, _ = sp.save_autosave_revision(revision, path, session_id=sid)
    revision = replace(revision, generation=8, cues=(replace(revision.cues[0], text='退出前'), revision.cues[1]))
    lock = threading.Lock()
    attempts, phases, errors = [], {}, []

    class Writer:
        def is_alive(self):
            return True

        def join(self, timeout=None):
            assert timeout is None
            attempts.append('old')

    def write():
        assert lock.locked()
        assert str(target) in sp._AUTOSAVE_CHECKPOINTS
        attempts.append('new')
        if len(attempts) == 2:
            raise OSError('full')
        return sp.save_autosave_revision(revision, path, session_id=sid)[1]

    finish_recovery(Writer(), lock, write, sid, phases, retry=lambda error: not errors.append(error))
    assert attempts == ['old', 'new', 'new'] and errors == ['full']
    assert phases['autosave_status'] == 'saved' and phases['autosave_overlay_chars'] > 0
    assert str(target) not in sp._AUTOSAVE_TEXT_CACHES
    check(sp.load_project(target), '退出前', tmp_path)
    # Generation ordering must survive eviction (checkpoint 7 + overlay 8).
    sp.save_autosave_revision(replace(revision, generation=6), path, session_id=sid)
    assert sp.autosave_fingerprint_sidecar(target)['generation'] == 8


def test_killed_encoder_preserves_latest_snapshot_and_respawns(tmp_path, monkeypatch):
    from twobyteasr.system import resident_worker as workers
    from twobyteasr.projects.studio_revisions import FrozenBlob
    worker = workers.ResidentWorker('rc1-test-encoder')
    monkeypatch.setattr(workers, 'persistence_worker', lambda **kwargs: worker)
    send = worker._send
    stopped = []

    def interrupt(conn, process, message, deadline):
        if not stopped:
            stopped.append(process.pid)
            process.terminate()
            process.join(timeout=2)
            raise BrokenPipeError('encoder interrupted')
        return send(conn, process, message, deadline)

    monkeypatch.setattr(worker, '_send', interrupt)
    project, path = document(tmp_path)
    project.cues[0].text = '工作进程中断'
    revision = StudioRevisionStore(project).refresh_persistence(3)
    try:
        for i in (1, 2):
            payload = {'note': 'text' * 80000, 'counter': i}
            snap = replace(revision, generation=i, generation_metadata=FrozenBlob.capture(payload))
            target, _ = sp.save_autosave_revision(snap, path, session_id='worker')
            check(sp.load_project(target), '工作进程中断', tmp_path)
            assert sp.load_project(target).generation_metadata['counter'] == i
        assert worker.failures and worker.running and worker._process.pid != stopped[0]
    finally:
        worker.close()
    assert not worker.running


def test_settle_guard_during_write_is_bounded_and_respects_low_memory(app, monkeypatch):
    from twobyteasr.playback import playback_gc_budget as gc_budget
    monkeypatch.setattr(gc_budget, 'input_collection_deferred', lambda: False)
    monkeypatch.setattr(gc_budget, 'recent_gui_interaction', lambda seconds: False)
    monkeypatch.setattr(gc_budget, '_collect_observed', lambda **kwargs: None)
    monkeypatch.setattr(gc_budget, '_skip_extra_sweep', lambda: False)
    page = QObject()
    page._autosave_worker_running = True
    policy = gc_budget.ProjectHeapPolicy(page)
    try:
        for available in (2**31, 2**29):
            monkeypatch.setattr(gc_budget.memory_budget, 'memory_status', lambda: {'available': available})
            policy.load_started()
            policy.load_finished()
            before = policy.settles
            policy.settle()
            if available > 2**30:
                assert policy.settles == before
                policy._writer_started = (0, None)
                policy.settle()
            assert policy.settles == before + 1
    finally:
        policy.close()


def test_whole_evidence_blob_requires_exact_match_for_overlay(tmp_path):
    from twobyteasr.projects.studio_revisions import FrozenBlob
    project, path = document(tmp_path)
    snap = StudioRevisionStore(project).refresh_persistence(1)
    snap = replace(snap, asr_evidence=FrozenBlob.capture({'r': {'text': 'source'}}))
    target, _ = sp.save_autosave_revision(snap, path, session_id='blob')
    next_snap = replace(snap, generation=2, cues=(replace(snap.cues[0], text='编辑'), snap.cues[1]))
    _, phases = sp.save_autosave_revision(next_snap, path, session_id='blob')
    assert phases['overlay_chars']
    check(sp.load_project(target), '编辑', tmp_path)
    changed = replace(next_snap, generation=3, asr_evidence=FrozenBlob.capture({'r': {'text': 'changed'}}))
    _, phases = sp.save_autosave_revision(changed, path, session_id='blob')
    assert 'overlay_chars' not in phases
    assert sp.load_project(target).asr_evidence['r']['text'] == 'changed'


def test_prepared_evidence_is_verified_and_hints_follow_cue_text(tmp_path, monkeypatch):
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects.studio_revisions import FrozenBlob
    from twobyteasr.projects.frozen_json_text import FrozenTextCache
    from twobyteasr.system import resident_worker
    project, path = document(tmp_path)
    metadata = {'segmentation_source_spans': {
        'cues': {'a': {'parts': [{'raw_text': '试验'}]}}, 'source': 'x' * 70000}}
    frozen = {'generation_metadata': FrozenBlob.capture(metadata),
              'asr_evidence': FrozenBlob.capture({'k': {'words': ['x' * 1100000]}})}
    cache = FrozenTextCache()
    calls = []

    class Worker:
        def call(self, job, request, *, wait):
            calls.append(job)
            return store.prepare_evidence(request)

    monkeypatch.setattr(resident_worker, 'persistence_worker', lambda **kwargs: Worker())
    def save(text):
        return store.externalize_in_encoder(frozen, [{'id': 'a', 'text': text}], path, cache)[store.KEY]['fields']

    first = save('试验')
    assert first['segmentation_source_spans']['legacy_spans'] is False
    edited = save('不同')
    assert edited['segmentation_source_spans']['legacy_spans'] is True
    assert len(calls) == 1
    blob = tmp_path / first['asr_evidence']['file']
    blob.write_bytes(b'damaged')
    repaired = save('不同')
    assert len(calls) == 2 and repaired == edited
    assert store.read_field(tmp_path, repaired['asr_evidence'])['k']['words'][0] == 'x' * 1100000
    frozen['asr_evidence'] = FrozenBlob.capture({'k': {'words': ['y' * 1100000]}})
    assert save('不同')['asr_evidence'] != first['asr_evidence'] and len(calls) == 3


def test_failed_close_waits_for_explicit_gui_decision(app, monkeypatch):
    from twobyteasr.projects import close_recovery
    page = QObject()
    calls, phases = [], {}
    def confirm(message):
        calls.append((message, threading.current_thread()))
        return False
    monkeypatch.setattr(close_recovery, 'confirm_retry', confirm)

    def fail():
        raise OSError('full')

    def run():
        finish_recovery(None, threading.Lock(), fail, 'broken', phases,
                        retry=lambda msg: close_recovery.retry_from_cleanup(page, msg))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    until = time.monotonic() + 2
    while thread.is_alive() and time.monotonic() < until:
        app.processEvents()
        thread.join(.005)
    assert calls == [('full', threading.main_thread())]
    assert phases['autosave_status'] == 'failed:OSError'
    assert phases['autosave_discard_confirmed'] and not thread.is_alive()
