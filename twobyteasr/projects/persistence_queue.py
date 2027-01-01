"""One bounded Studio writer. Only adjacent saves of the same destination can coalesce."""
from collections import deque
from dataclasses import dataclass, field, replace
from pathlib import Path
from contextvars import copy_context
import os
import sys
import threading
import time

from PySide6.QtCore import QObject, Signal, Slot, Qt

from ..diagnostics.save_trace import SaveTrace
from .studio_project import save_project_revision, save_autosave_revision, SubtitleProject
from .unified_background import BackgroundRevision

from .project_disk import SaveConflictError, path_key, write_lock as _write_lock, writing


def same_content(left, right):
    if left is right:
        return True
    a, b = getattr(left, 'content_token', None), getattr(right, 'content_token', None)
    if a is not None or b is not None:
        # dataclasses.replace can retain the token while replacing a field.
        return a is b and all(getattr(left, key) is getattr(right, key) for key in left.__dataclass_fields__
                              if key not in ('generation', 'updated_at', 'content_token'))
    return replace(left, generation=0, updated_at='') == replace(right, generation=0, updated_at='')


def file_identity(path):
    stat = Path(path).stat()
    return stat.st_size, stat.st_mtime_ns


def puppet_export_incomplete(path):
    """Whether this run's latest copy of puppet documents or painted strokes next to ``path`` failed; never
    imports the modules that copy them."""
    paint_store = sys.modules.get('twobyteasr.playback.paint_store')
    if paint_store is not None and paint_store.export_failures(path):
        return True
    if 'twobyteasr.puppet.store' not in sys.modules:
        return False
    from ..puppet.store import export_failures, project_folder_for
    return bool(export_failures(project_folder_for(path)))


def newer_recovery_exists(project_id, path, formal_mtime_ns):
    from .studio_project import autosave_effective_mtime_ns, recovery_points
    try:
        return any(autosave_effective_mtime_ns(candidate) > formal_mtime_ns
                   for candidate in recovery_points(project_id, path))
    except OSError:
        return True  # A normal durable rewrite safely restores formal precedence.


def _binary_save_requested():
    from .rust_native_commands import binary_only
    return binary_only() and os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1'


@dataclass(frozen=True)
class SaveRequest:
    kind: str
    revision: object
    path: object
    trace: SaveTrace
    session_id: str = ''
    draft: object = None
    writer: object = None
    exclusive: bool = False
    disk_base: object = None
    owner: tuple = ()
    switch: bool = False
    manual: bool = False
    discarded: threading.Event = field(default_factory=threading.Event, compare=False, repr=False)
    retired: threading.Event = field(default_factory=threading.Event, compare=False, repr=False)
    queued_ns: int = field(default_factory=time.perf_counter_ns, compare=False, repr=False)
    binary_only: bool = field(default_factory=_binary_save_requested)

    @property
    def save_id(self):
        return self.trace.save_id


@dataclass
class SaveOutcome:
    request: SaveRequest
    path: object = None
    phases: object = None
    error: object = None
    identity: object = None
    disk_version: object = None
    reused: bool = False
    updated_at: str = ''
    superseded: bool = False
    refinement: dict | None = None
    posted_ns: int = 0


def _verify_saved_refinement(path, revision, previous=None, previous_revision=None):
    from .studio_revisions import FrozenMap, thaw_json
    frozen = revision.studio_state
    if not isinstance(frozen, FrozenMap):
        return None
    state = next((thaw_json(value) for key, value in frozen.items if key == 'ai_sentence_refine'), {})
    output_ids = {key for row in state.get('range_results', ()) if row.get('status') == 'applied'
                  for key in row.get('output_ids', ())}
    if not output_ids or not state.get('task_id'):
        return None
    import json
    fields = ('id', 'text', 'start_ms', 'end_ms', 'speaker_id', 'evidence_refs')
    def refinement_rows(snapshot):
        rows = snapshot.cues
        if hasattr(rows, 'get_by_id'):
            lookup = rows.get_by_id
            rows = (lookup(key) for key in output_ids)
        result = {}
        for cue in rows:
            if cue is not None and cue.id in output_ids:
                row = cue.to_dict()
                result[cue.id] = tuple(row.get(field) for field in fields)
        return result
    expected = refinement_rows(revision)
    if (previous and previous.get('verified') and previous.get('task_id') == state['task_id']
            and set(previous['output_ids']) == output_ids and previous_revision is not None
            and (previous_revision.cues is revision.cues or refinement_rows(previous_revision) == expected)):
        return previous
    from .project_read_cache import read_payload
    saved = read_payload(path, defer_journal=True)
    actual = {cue['id']: tuple(cue.get(field) for field in fields)
              for cue in saved['cues'] if cue['id'] in output_ids}
    ok = (saved['project_id'] == revision.project_id and len(expected) == len(output_ids)
          and actual == expected
          and saved.get('studio_state', {}).get('ai_sentence_refine', {}).get('task_id') == state['task_id'])
    return dict(task_id=state['task_id'], verified=ok, output_ids=sorted(output_ids) if ok else [])


def _equivalent(left, right):
    if isinstance(left, BackgroundRevision):
        return (left.ticket is right.ticket and left.stamp == right.stamp
                and left.proof == right.proof and left.legacy_media == right.legacy_media
                and left.legacy_captions == right.legacy_captions and left.extensions == right.extensions
                and same_content(left.snapshot, right.snapshot))
    return same_content(left, right)


class PersistenceQueue(QObject):
    completed = Signal(object)
    idle = Signal()

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.active = None
        self.pending = None
        self._following = deque()
        self.callbacks = {}
        self.worker_thread = None
        if not hasattr(page, '_autosave_write_lock'):
            page._autosave_write_lock = threading.Lock()
        self.last_formal = None
        self.jobs_started = 0
        self.requests_coalesced = 0
        self.max_pending = 0
        self.completing = False
        self.completed.connect(self._finished, Qt.ConnectionType.QueuedConnection)
        self.idle.connect(self._schedule_recovery)

    def _schedule_recovery(self):
        page = self.page
        if getattr(page, '_navigation_after_manual_save', None):
            return
        deadline = getattr(page, '_autosave_deadline', None)
        if deadline is None or deadline.dirty_since is None:
            return
        preferences = page._studio_preferences() if hasattr(page, '_studio_preferences') else {}
        if preferences.get('autosave_enabled', True):
            delay = deadline.delay_seconds(time.monotonic())
            page._autosave_timer.start(max(100, round(delay*1000)))

    @property
    def busy(self):
        return self.active is not None or self.pending is not None or self.completing

    @property
    def saving_formal(self):
        return any(task is not None and task.kind == 'formal' for task in (self.active, self.pending))

    @property
    def switching_path(self):
        return any(task and task.switch for task in (self.active, self.pending, *self._following))

    def _bind(self, request):
        if request.kind != 'formal':
            return request
        project = getattr(self.page, 'project', None)
        owner = (id(project), getattr(getattr(self.page, 'session', None), 'generation', None))
        base = getattr(project, '_studio_disk_version', None)
        path = Path(request.path).absolute()
        key = path_key(path)
        # A detached copy has no right to overwrite an existing destination.
        mismatch = base is not None and base[0] != key
        current = getattr(getattr(self.page, 'session', None), 'project_path', None)
        if mismatch and current and path_key(current) == key and not request.switch:
            raise SaveConflictError('当前工程与磁盘基准路径不一致，请重新打开')
        exclusive = request.exclusive or mismatch or bool(current and path_key(current) != key)
        if exclusive:
            base = None
        elif base is None:
            # Legacy callers can install an in-memory project without a load receipt.
            # While its first save runs, never adopt an intermediate disk state.
            prior = next((r for r in (self.active, self.pending, *self._following)
                          if r and r.owner == owner and r.path == path), None)
            if prior:
                base, exclusive = prior.disk_base, prior.exclusive
            else:
                from .project_read_cache import identity
                try:
                    base = identity(path)
                except FileNotFoundError:
                    exclusive = True
        return replace(request, path=path, owner=owner, disk_base=base, exclusive=exclusive)

    def submit(self, request, callback):
        if self.switching_path:
            request.trace.stop_gc()
            if request.kind == 'recovery':
                return None
            raise RuntimeError('正在另存工程，请等另存完成再保存')
        request = self._bind(request)
        # A writing, B pending, undo and save A again: coalescing the last
        # request with the active one would let B overwrite A afterwards.
        previous = self._following[-1] if self._following else self.pending or self.active
        adjacent = (previous is not None and previous.kind == request.kind and previous.path == request.path
                    and previous.binary_only == request.binary_only
                    and previous.session_id == request.session_id and previous.draft is request.draft
                    and previous.writer is request.writer and previous.exclusive == request.exclusive
                    and previous.owner == request.owner and previous.disk_base == request.disk_base
                    and previous.switch == request.switch and previous.manual == request.manual
                    and type(previous.revision) is type(request.revision))
        if request.kind == 'formal' and sum(map(len, self.callbacks.values())) >= 32:
            request.trace.stop_gc()
            raise RuntimeError('保存回调过多，请稍后重试')
        if adjacent and _equivalent(previous.revision, request.revision):
            self.requests_coalesced += 1
            request.trace.counters['coalesced_same_version'] = 1
            self.callbacks[previous.save_id].append((request, callback))
            request.trace.stop_gc()
            return previous.save_id
        self.callbacks[request.save_id] = [(request, callback)]
        if self.busy:
            if request.kind != 'formal':
                self.callbacks.pop(request.save_id, None)
                request.trace.stop_gc()
                return None
            superseded = None
            if self.pending is None:
                self.pending = request
            elif adjacent and previous.manual and request.manual:
                superseded = previous
                if self._following:
                    self._following[-1] = request
                else:
                    self.pending = request
            elif len(self._following) < 3:
                self._following.append(request)
            else:
                del self.callbacks[request.save_id]
                request.trace.stop_gc()
                raise RuntimeError('保存队列已满，修改仍保留，请稍后重试')
            self.max_pending = max(self.max_pending, 1 + len(self._following))
            self.page._manual_save_in_progress = True
            # Publish the new slot *before* callbacks can submit another
            # revision. Never overwrite a reentrant, newer save on return.
            if superseded is not None:
                superseded.trace.stop_gc()
                self.requests_coalesced += 1
                for old_request, old_callback in self.callbacks.pop(superseded.save_id, ()):
                    try:
                        old_callback(SaveOutcome(old_request, superseded=True))
                    except Exception as error:
                        from ..diagnostics.event_log import emit
                        emit('project.save_callback_failed', module=__name__, level='ERROR',
                             save_id=old_request.save_id, error=str(error))
        else:
            self._start(request)
        return request.save_id

    def _start(self, request):
        self.active = request
        self.jobs_started += 1
        page = self.page
        page._manual_save_in_progress = self.saving_formal
        page._autosave_worker_running = True
        launched_at = time.perf_counter_ns()
        context = copy_context()
        last_formal = self.last_formal
        save_lock = page._autosave_write_lock
        base = request.disk_base
        if request.kind == 'formal' and request.owner != (
                id(getattr(page, 'project', None)), getattr(getattr(page, 'session', None), 'generation', None)):
            self._finished(SaveOutcome(request, error=SaveConflictError('工程已切换，排队保存已取消')))
            return

        def work(request=request):
            outcome = SaveOutcome(request)
            trace = request.trace
            try:
                from ..system import studio_mode
                from .unified_document import check_destination
                # A recovery point is a file of its own. A project of an older version may not be replaced, but
                # what was done in it since must survive a crash (2026-12-31).
                if request.kind == 'formal' or not studio_mode.daily():
                    check_destination(request.path)
                with trace.activate(), trace.observe_gc():
                    trace.add('writer.queue', request.queued_ns, launched_at)
                    trace.add('writer.thread_start', launched_at, time.perf_counter_ns())
                    background = None
                    strict_binary = request.binary_only and request.kind == 'formal' and request.writer is None
                    if isinstance(request.revision, BackgroundRevision):
                        if (request.path
                                and os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1'
                                and Path(request.path).suffix.lower() == '.2byteproj'):
                            background = request.revision
                        with trace.span('writer.rust_projection'):
                            # Nobody waits for a recovery point: it is checked beside the editing, not in its way.
                            if request.kind == 'recovery':
                                revision = request.revision.for_recovery(stopped=lambda: False)
                                if revision is None:
                                    revision, background = request.revision.as_shown(), None
                            else:
                                revision = request.revision.resolve()
                            request = replace(request, revision=revision)
                            outcome.request = request
                    if strict_binary and background is None:
                        raise RuntimeError('二进制保存需要已绑定的 Rust 工程，已停止写入')
                    lock_started = time.perf_counter_ns()
                    guard = (writing(request.path, base, exclusive=request.exclusive)
                             if request.kind == 'formal' else _write_lock(request.path, request.revision.project_id))
                    with save_lock, guard as ticket:
                        trace.add('writer.lock_wait', lock_started, time.perf_counter_ns())
                        can_reuse = (request.kind == 'formal' and last_formal is not None
                            and base == last_formal.disk_version
                            and request.path == last_formal.request.path
                            and same_content(request.revision, last_formal.request.revision))
                        try:
                            can_reuse = can_reuse and file_identity(request.path) == last_formal.identity
                        except OSError:
                            can_reuse = False
                        if can_reuse and newer_recovery_exists(
                                request.revision.project_id, request.path, last_formal.identity[1]):
                            can_reuse = False
                            trace.counters['formal_rewrite_for_recovery_order'] = 1
                        if can_reuse and puppet_export_incomplete(request.path):
                            can_reuse = False          # write again, so the documents are copied again
                        if can_reuse and strict_binary:
                            from .unified_storage import MAGIC
                            with Path(request.path).open('rb') as stream:
                                can_reuse = stream.read(len(MAGIC)) == MAGIC
                        if can_reuse:
                            outcome.path = last_formal.path
                            outcome.identity = last_formal.identity
                            outcome.updated_at = last_formal.updated_at
                            outcome.phases = dict(materialize_ms=0, serialize_ms=0, persist_ms=0, fsync_ms=0)
                            outcome.reused = True
                            trace.counters['unchanged_file_reused'] = 1
                        else:
                            with trace.span('writer.persist'):
                                if request.writer is not None:
                                    custom_started = time.perf_counter()
                                    detached = (SubtitleProject.from_dict(request.revision.to_payload())
                                                if request.kind == 'formal' else request.revision)
                                    outcome.path = request.writer(detached, request.path)
                                    outcome.phases = dict(materialize_ms=0, serialize_ms=0,
                                        persist_ms=(time.perf_counter()-custom_started)*1000, fsync_ms=0)
                                elif background is not None and (strict_binary or request.kind == 'recovery' or request.exclusive
                                                                  or background.extensions or Path(request.path).is_file()):
                                    from .unified_storage import save
                                    outcome.path, outcome.phases = save(background, request, ticket)
                                elif request.kind == 'formal':
                                    outcome.path, outcome.phases = save_project_revision(
                                        request.revision, request.path, compact=True)
                                else:
                                    outcome.path, outcome.phases = save_autosave_revision(
                                        request.revision, request.path, session_id=request.session_id)
                                if request.draft is not None:
                                    from .editor_recovery import persist_snapshot
                                    persist_snapshot(request.draft, outcome.path)
                            outcome.updated_at = request.revision.updated_at
                            outcome.identity = file_identity(outcome.path)
                        if request.kind == 'formal':
                            with trace.span('writer.disk_receipt'):
                                outcome.disk_version = ticket.receipt()
                            previous = (last_formal.refinement if last_formal and request.writer is None
                                        and last_formal.request.writer is None and last_formal.path == outcome.path
                                        and last_formal.request.revision.project_id == request.revision.project_id else None)
                            with trace.span('writer.verify_refinement'):
                                outcome.refinement = _verify_saved_refinement(outcome.path, request.revision, previous,
                                    last_formal.request.revision if previous else None)
            except BaseException as exc:
                outcome.error = exc
            # A modal prompt runs its own event loop. Discard can arrive
            # after the writer started, even if the page is then destroyed.
            if request.kind == 'recovery' and request.discarded.is_set():
                from .studio_project import discard_own_autosave, session_recovery_points
                try:
                    for found in session_recovery_points(request.revision.project_id, request.path, request.session_id):
                        discard_own_autosave(found)
                except OSError as error:
                    outcome.error = error
                outcome.superseded = True
            if request.kind == 'recovery' and request.retired.is_set():
                from .studio_project import release_autosave_session
                release_autosave_session(request.session_id)
            try:
                outcome.posted_ns = time.perf_counter_ns()
                self.completed.emit(outcome)
            except RuntimeError:
                pass

        self.worker_thread = threading.Thread(target=lambda: context.run(work), name='studio-persistence', daemon=False)
        page._autosave_thread = self.worker_thread
        try:
            self.worker_thread.start()
        except Exception as error:
            self._finished(SaveOutcome(request, error=error))

    @Slot(object)
    def _finished(self, outcome):
        if self.active is None or self.active.save_id != outcome.request.save_id:
            return
        dispatch_started = time.perf_counter_ns()
        if outcome.posted_ns:
            outcome.request.trace.add('gui.receipt_wait', outcome.posted_ns, dispatch_started)
        if (outcome.error is None and outcome.request.kind == 'formal'
                and outcome.disk_version is not None):
            # A different process can publish after the worker released the file lock,
            # even while this queued signal is waiting for the editor thread.
            from .project_disk import check_version
            try:
                if path_key(outcome.path) != path_key(outcome.request.path):
                    raise SaveConflictError('保存回执路径不一致')
                check_version(outcome.path, outcome.disk_version)
            except (OSError, RuntimeError, ValueError) as error:
                outcome.error = error
                outcome.path = None
        self.active = None
        self.completing = True
        if outcome.request.kind == 'recovery' and outcome.request.discarded.is_set():
            outcome.superseded = True
        if outcome.error is None and outcome.request.kind == 'formal':
            self.last_formal = outcome
            saved = outcome.request

            def advance(task):
                if (task and task.kind == 'formal' and task.owner == saved.owner
                        and task.path == saved.path and task.disk_base == saved.disk_base
                        and not task.switch and not saved.switch
                        and task.exclusive == saved.exclusive):
                    return replace(task, disk_base=outcome.disk_version, exclusive=False)
                return task

            self.pending = advance(self.pending)
            self._following = deque(advance(task) for task in self._following)
        self.page._manual_save_in_progress = self.saving_formal
        self.page._autosave_worker_running = False
        callbacks = self.callbacks.pop(outcome.request.save_id, ())
        try:
            with outcome.request.trace.activate(), outcome.request.trace.span('gui.completion'):
                for request, callback in callbacks:
                    try:
                        callback(replace(outcome, request=outcome.request if isinstance(
                            request.revision, BackgroundRevision) else request))
                    except Exception as error:
                        from ..diagnostics.event_log import emit
                        emit('project.save_callback_failed', module=__name__, level='ERROR',
                             save_id=request.save_id, error=str(error))
        finally:
            following = self.pending
            self.pending = self._following.popleft() if self._following else None
            self.completing = False
            if following is not None:
                self._start(following)
            else:
                self.page._manual_save_in_progress = False
                self.idle.emit()
            outcome.request.trace.add('gui.completion_dispatch', dispatch_started, time.perf_counter_ns())
            outcome.request.trace.stop_gc()
            self.page._last_save_timeline = outcome.request.trace.payload()
            self.page._last_save_timeline.update(
                generation=outcome.request.revision.generation,
                save_kind=outcome.request.kind,
                target=str(outcome.request.path),
                phases=outcome.phases,
                error=str(outcome.error) if outcome.error else None)
            from ..diagnostics.event_log import emit
            emit('project.persistence_timeline', module=__name__, result='failed' if outcome.error else 'completed',
                 save_id=outcome.request.save_id, generation=outcome.request.revision.generation,
                 save_kind=outcome.request.kind, timeline=self.page._last_save_timeline)


def retire_autosave_session(page):
    """Also evict caches repopulated by a writer still in flight at close."""
    from .studio_project import release_autosave_session
    session_id = getattr(page, '_autosave_session_id', '')
    active = getattr(getattr(page, '_persistence_queue', None), 'active', None)
    if active is not None and active.kind == 'recovery' and active.session_id == session_id:
        active.retired.set()
    release_autosave_session(session_id)


def queue_for(page):
    queue = getattr(page, '_persistence_queue', None)
    if queue is None:
        queue = page._persistence_queue = PersistenceQueue(page)
    return queue
