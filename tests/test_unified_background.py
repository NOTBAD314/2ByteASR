"""Rust tickets, actual durable writes, revision fencing and QC transport."""
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import json
import os
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from scripts.verify_document_matched import fixture
from tests.test_studio_manual_save import _Page, drain
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject, save_project, load_project
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio import native_intent


@pytest.fixture
def studio(monkeypatch, tmp_path, request):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('requires scripts/unified_sandbox.py with the Rust release worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.delenv('TWOBYTE_STUDIO_VERIFY_PROJECTION', raising=False)
    app = QApplication.instance() or QApplication([])
    raw = fixture('movie.mp4', *getattr(request, 'param', (50, 3)))
    raw['asr_evidence'] = {'independent': {'words': ['before']}}
    project = SubtitleProject.from_dict(raw)
    target = save_project(project, tmp_path / 'formal.2byteproj')
    page = _Page(project, target)
    own_loaded_project(project)
    bind_studio_reader(project)
    page.session.undo_stack = HistoryStack(page)
    page.timeline = SimpleNamespace(playhead_ms=2000, clip_selection=lambda: None)
    monkeypatch.setattr(native_intent, 'refresh', lambda *args, **kwargs: None)
    core = bind(project)
    try:
        assert native_intent.push(page, dict(op='ripple', start=0, end=2000), 'Q')
        assert not project._formal_owner.legacy
        yield page, project, core
    finally:
        drain(page)
        release(project)
        page.deleteLater()
        app.processEvents()


def test_formal_fifo_and_old_completion_never_marks_newer_head_clean(studio, monkeypatch):
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, core = studio
    target = page.session.project_path
    gui = threading.get_ident()
    started, allow = threading.Event(), threading.Event()
    reads, results = [], []
    original = FrozenTicket.read

    def delayed(ticket):
        assert threading.get_ident() != gui
        reads.append(ticket.head)
        started.set()
        assert allow.wait(5)
        return original(ticket)

    def complete(path, error):
        results.append((error, load_project(path).cues[0].start_ms if path else None,
                        page.undo_stack.isClean()))

    monkeypatch.setattr(FrozenTicket, 'read', delayed)
    first = core.head
    try:
        assert page.project_controller.save(on_finished=complete)
        assert started.wait(2)
        page.undo_stack.undo()
        assert page.project_controller.save(on_finished=complete)
        page.undo_stack.redo()
        assert page.project_controller.save(on_finished=complete)
    finally:
        allow.set()
    drain(page)
    assert reads == [first, 'root', first]
    assert results == [(None, 58000, False), (None, 60000, False), (None, 58000, True)]
    saved = load_project(target)
    assert saved.studio_state['playhead_ms'] == 350
    assert saved.asr_evidence['independent']['words'] == ['before']
    assert saved.video_tracks[0].clips[1].timeline_in_ms == 2000
    assert saved.audio_tracks[0].clips[1].timeline_in_ms == 2000
    try:
        assert bind(saved).head == first
    finally:
        release(saved)


def test_ticket_outlives_document_and_skips_gui_media_rebuild(studio, monkeypatch):
    page, project, core = studio
    def forbidden(*args):
        raise AssertionError('full GUI media capture')
    monkeypatch.setattr('twobyteasr.projects.studio_project.borrowed_media_records', forbidden)
    revision = capture_background(page, project, 3)
    assert revision.current(project)
    release(project)
    assert not revision.current(project)
    with ThreadPoolExecutor(1) as pool:
        saved = pool.submit(revision.resolve).result(timeout=5)
    assert saved.cues is revision.snapshot.cues
    assert saved.cues[0].start_ms == 58000
    assert saved.to_payload()['edit_sequence']['segments'][1]['timeline_in_ms'] == 2000


@pytest.mark.parametrize('field', ['media', 'effects', 'video_tracks'])
def test_unaccepted_input_refuses_write(studio, monkeypatch, field):
    page, project, _ = studio
    target = page.session.project_path
    previous = target.read_bytes()
    if field == 'media':
        project.media.path = 'wrong.mp4'
    elif field == 'effects':
        project.effects['bad'] = {'gain': 1}
    else:
        monkeypatch.setenv('TWOBYTE_STUDIO_VERIFY_PROJECTION', '1')
        project.video_tracks[0].clips[0].source_in_ms = 123
    page.save()
    drain(page)
    assert page.errors and not page.undo_stack.isClean()
    assert previous == target.read_bytes()


def test_projection_failure_preserves_disk_and_allows_retry(studio, monkeypatch):
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, _ = studio
    target = page.session.project_path
    before = target.read_bytes()

    def fail(ticket):
        raise OSError('isolated ticket read failure')

    with monkeypatch.context() as patch:
        patch.setattr(FrozenTicket, 'read', fail)
        page.save()
        drain(page)
    assert page.errors == ['isolated ticket read failure']
    assert not page.undo_stack.isClean() and target.read_bytes() == before
    page.save()
    drain(page)
    assert page.undo_stack.isClean()
    assert load_project(target).cues[0].start_ms == 58000


def test_autosave_reopens_with_draft_separate(studio, tmp_path):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.studio_project import recoverable_autosave
    page, project, core = studio
    page.project_path = page.session.project_path
    page._autosave_session_id = 'isolated'
    page._autosave_generation = 8
    page._autosave_profile = []
    page._discard_own_autosave_if_saved = lambda path: False
    completions = []
    page._autosave_ready = completions.append
    page._autosave_failed = lambda _, reason: completions.append(reason)
    lease = dict(path=tmp_path / 'draft' / 'sidecar.json', valid=threading.Event())
    lease['valid'].set()
    payload = dict(text='uncommitted', project_id=project.project_id)
    page._draft_recovery = SimpleNamespace(lease=lease,
        snapshot=lambda: dict(lease=lease, revision=3, payload=payload))
    SubtitleStudioPage._start_autosave_worker(page, 8)
    payload['text'] = 'not in this recovery'
    drain(page)
    assert completions == [8]
    recovery = recoverable_autosave(page.project_path)
    assert recovery == page._draft_autosave_base[1]
    assert page._draft_recovery.saved_revision == 3
    draft = json.loads(lease['path'].read_bytes())
    assert draft['text'] == 'uncommitted' and draft['autosave'] == str(recovery)
    assert load_project(page.project_path).cues[0].start_ms == 60000
    saved = load_project(recovery)
    assert saved.cues[0].start_ms == 58000
    assert saved.cues[0].text != draft['text']
    try:
        assert bind(saved).head == core.head
    finally:
        release(saved)


def test_older_recovery_advances_deadline_without_publishing_stale_head(studio, monkeypatch):
    from twobyteasr.projects import persistence_queue
    from twobyteasr.projects.studio_project import recoverable_autosave
    from twobyteasr.studio import studio_ui
    page, project, core = studio
    clock = SimpleNamespace(now=30., perf_counter_ns=time.perf_counter_ns, perf_counter=time.perf_counter)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(studio_ui, 'time', clock)
    monkeypatch.setattr(persistence_queue, 'time', clock)
    starts, completions = [], []
    page._autosave_timer = SimpleNamespace(start=starts.append, stop=lambda: None)
    page.project_path = page.session.project_path
    page._autosave_session_id = 'inflight'
    page._autosave_generation = 8
    page._autosave_profile = []
    page._discard_own_autosave_if_saved = lambda path: False
    page._autosave_ready = completions.append
    page._autosave_failed = lambda _, reason: completions.append(reason)
    page._draft_recovery = SimpleNamespace(snapshot=lambda: None, lease=None)
    page._draft_autosave_base = None
    deadline = page._autosave_deadline
    deadline.mark_dirty(0)
    deadline.mark_dirty(29)
    deadline.mark_started()
    studio_ui.SubtitleStudioPage._start_autosave_worker(page, 8)
    # A queued GUI receipt cannot run until drain(). Make another actual
    # Rust edit first, with the original 30s hard deadline already expired.
    assert native_intent.push(page, dict(op='ripple', start=0, end=1000), 'Q')
    current = core.head
    page._autosave_generation = 9
    deadline.mark_dirty(31)
    clock.now = 31.1
    drain(page)
    assert not completions and page._draft_autosave_base is None
    assert not page.undo_stack.isClean() and core.head == current
    assert load_project(recoverable_autosave(page.project_path)).cues[0].start_ms == 58000
    assert not deadline.saving and starts[-1] == 2900
    assert not deadline.due(33.9) and deadline.due(34)
    for now in range(32, 60):
        deadline.mark_dirty(now)
    assert not deadline.due(59.9) and deadline.due(60)
    # The next accepted receipt can still promote the newer recovery point.
    clock.now = 60.
    deadline.mark_started()
    studio_ui.SubtitleStudioPage._start_autosave_worker(page, 9)
    drain(page)
    assert completions == [9]
    assert load_project(page._draft_autosave_base[1]).cues[0].start_ms == 57000
    assert not page.undo_stack.isClean() and core.head == current


def test_delayed_checkpoint_does_not_buy_another_interval():
    from twobyteasr.projects.autosave_deadline import AutosaveDeadline
    deadline = AutosaveDeadline()
    deadline.mark_dirty(0)
    deadline.mark_started()
    deadline.mark_dirty(59)
    deadline.mark_older_checkpoint(30)
    assert deadline.due(61)
    deadline.mark_succeeded()
    deadline.mark_dirty(65)
    deadline.mark_older_checkpoint(30)
    assert deadline.dirty_since == deadline.last_edit_at == 65


def test_stale_qc_skips_materialization_without_invalidating_shared_save(studio, monkeypatch):
    from twobyteasr.studio.studio_qc_worker import StudioQCWorker
    page, project, core = studio
    ticket = capture_background(page, project, 1, qc=True)
    save = capture_background(page, project, 1, storage=True)
    assert ticket.ticket is save.ticket
    page.undo_stack.undo()
    assert not ticket.stamp.current(project)
    worker = StudioQCWorker()
    replies = []
    worker.ready.connect(lambda *args: replies.append(args))
    try:
        worker._execute(ticket, None, (), ('stale',), worker._serial, time.perf_counter())
        assert worker.discarded == 1 and replies[0][1] is None and replies[0][2]['superseded']
        assert ticket.ticket._data is None
        assert save.resolve().cues[0].start_ms == 58000
    finally:
        worker.close()


def test_qc_uses_worker_and_fences_stale_rust_results(studio, monkeypatch):
    from twobyteasr.studio.studio_review_ui import StudioReviewMixin
    from twobyteasr.subtitle_rules.studio_qc import SubtitleQCEngine
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, core = studio
    gui = threading.get_ident()
    original = FrozenTicket.read
    reads, replies, failures, restarted = [], [], [], []
    def read(ticket):
        reads.append(threading.get_ident())
        return original(ticket)
    monkeypatch.setattr(FrozenTicket, 'read', read)
    page._qc_engine = SubtitleQCEngine()
    page._qc_terminology = ()
    page._background_qc_ready = lambda *args: replies.append(args)
    page._background_qc_failed = lambda *args: failures.append(args)
    page._background_qc_current = lambda key: StudioReviewMixin._background_qc_current(page, key)
    page._queue_review_publication = lambda: restarted.append(True)
    page._revision_store.qc_snapshot = lambda: pytest.fail('GUI QC snapshot')
    try:
        StudioReviewMixin._start_chunked_qc_scan(page)
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline and not (replies or failures):
            QApplication.processEvents()
            time.sleep(.01)
        assert not failures and replies
        assert reads and all(t != gui for t in reads)
        identity, result, timings, prepared = replies[0]
        assert timings['pid'] != os.getpid() and 'review_risks' in prepared
        assert identity[6].current(project)
        # Deliberately keep the UI tokens unchanged: the Rust head alone must fence it.
        core.checkout('root')
        StudioReviewMixin._background_qc_ready(page, identity, result, timings, prepared)
        assert restarted == [True] and not hasattr(project, '_qc_result')
    finally:
        page._qc_worker.close()


@pytest.mark.parametrize('what', ['text', 'translation', 'receipt', 'track'])
@pytest.mark.parametrize('borrowed', [False, True], ids=['managed', 'borrowed captions'])
def test_a_direct_write_during_a_save_never_leaves_the_page_saved(studio, monkeypatch, borrowed, what):
    import threading
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, _ = studio
    if borrowed:
        project.cues                                    # as after a compatibility command
        assert project._formal_owner.legacy
    started, allow, read, done = threading.Event(), threading.Event(), FrozenTicket.read, []

    def slow(ticket):
        started.set()
        assert allow.wait(20)
        return read(ticket)
    monkeypatch.setattr(FrozenTicket, 'read', slow)
    assert page.project_controller.save(on_finished=lambda path, error: done.append((error, page.undo_stack.isClean())))
    assert started.wait(5)
    if what == 'text':
        project.cues[0].text = 'HACK'
    elif what == 'translation':
        project.generation_metadata['translations'] = {'x': 'HACK'}
    elif what == 'receipt':
        project.studio_state['locked_cue_ids'] = ['HACK']
    else:
        project.video_tracks[0].clips[0].source_in_ms += 7
    allow.set()
    drain(page)
    assert load_project(page.session.project_path).cues[0].text != 'HACK'
    assert done == [(None, False)], 'the page says saved, the screen has another content than the file'


@pytest.mark.skipif(os.getenv('TWOBYTE_BACKGROUND_PROBE') != '1', reason='opt-in cold capture probe')
@pytest.mark.parametrize('studio', [(2500, 1000), (10000, 5000)], indirect=True)
def test_cold_save_profile(studio):
    page, project, _ = studio
    size = len(project._formal_owner.snapshot.cues) + 1  # Q removed the first caption.
    start = time.perf_counter()
    page.save()
    posted = time.perf_counter()
    drain(page)
    end = time.perf_counter()
    assert not page.errors, page.errors
    assert page.undo_stack.isClean()
    timeline = page._last_save_timeline
    print(size, 'manual_post_ms', round((posted-start)*1000, 2), 'total_ms', round((end-start)*1000, 2),
          {e['stage']: round(e['duration_ms'], 2) for e in timeline['events'] if e['stage'] in
           ('gui.snapshot', 'writer.rust_projection', 'writer.persist', 'gui.completion')})
    page.undo_stack.undo()
    from twobyteasr.projects.studio_project import save_autosave_revision
    target = page.session.project_path
    def recover():
        return save_autosave_revision(revision.resolve(), target, session_id='probe')
    start = time.perf_counter()
    revision = capture_background(page, project, 1)
    posted = time.perf_counter()
    with ThreadPoolExecutor(1) as pool:
        saved, _ = pool.submit(recover).result(timeout=15)
    print(size, 'recovery_capture_ms', round((posted-start)*1000, 2),
          'total_ms', round((time.perf_counter()-start)*1000, 2))
    assert len(load_project(saved).cues) == size
    assert len(load_project(target).cues) == size - 1


def test_rust_save_burst_bounds_pins_and_fences_an_external_version(studio, monkeypatch):
    from twobyteasr.projects.unified_document import FrozenTicket
    from twobyteasr.projects.project_disk import SaveConflictError
    page, project, core = studio
    path = page.session.project_path
    entered, release = threading.Event(), threading.Event()
    read = FrozenTicket.read
    results = []

    def held(ticket):
        entered.set()
        assert release.wait(10)
        return read(ticket)

    monkeypatch.setattr(FrozenTicket, 'read', held)
    try:
        assert page.project_controller.save(on_finished=lambda *args: results.append(args))
        assert entered.wait(3)
        for _ in range(10):
            page.undo_stack.undo()
            page.save()
            page.undo_stack.redo()
            page.save()
        queue = page._persistence_queue
        assert queue.max_pending == 1 and queue.requests_coalesced >= 19
        assert len(queue.callbacks) == 2
        foreign = path.read_bytes().replace(b'Line 1', b'Line Y')
        assert foreign != path.read_bytes()
        path.write_bytes(foreign)
    finally:
        release.set()
        drain(page)
    assert isinstance(results[0][1], SaveConflictError)
    assert path.read_bytes() == foreign and not page.undo_stack.isClean()


def test_inflight_same_snapshot_callback_limit_is_explicit(studio, monkeypatch):
    from twobyteasr.projects.unified_document import FrozenTicket
    page, project, core = studio
    entered, release = threading.Event(), threading.Event()
    read = FrozenTicket.read
    results = []

    def held(ticket):
        entered.set()
        assert release.wait(10)
        return read(ticket)

    monkeypatch.setattr(FrozenTicket, 'read', held)
    try:
        for _ in range(40):
            page.project_controller.save(on_finished=lambda *args: results.append(args))
            assert entered.wait(2)
        queue = page._persistence_queue
        assert sum(map(len, queue.callbacks.values())) <= 32
        assert queue.max_pending <= 4 and results and all(error for _, error in results)
    finally:
        release.set()
        drain(page)
    assert len(results) == 40 and any(path and not error for path, error in results)
