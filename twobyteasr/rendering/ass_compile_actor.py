"""Persistent process actor for authoritative ASS compilation."""

from __future__ import annotations

import multiprocessing
import os
import threading
import time
from dataclasses import dataclass
from multiprocessing.connection import Connection
from multiprocessing.reduction import ForkingPickler
from typing import Callable

from ..projects.studio_revisions import SubtitleRenderRevision
from . import ass_preview_wire as wire


def _send_revision(connection, generation, revision):
    """Self-contained snapshot for object-only connection adapters."""
    connection.send((generation, wire.snapshot(wire.inputs(revision))))


class _Superseded(Exception):
    pass


@dataclass(frozen=True, slots=True)
class AssCompileResult:
    generation: int
    revision: SubtitleRenderRevision
    content: str
    compile_ms: float
    cache_hit: bool = False
    process_id: int = 0


def _compile_process(connection: Connection) -> None:
    os.environ["TWOBYTEASR_PROCESS_ROLE"] = "ass-compiler"
    from .ass_compiler import compile_ass_revision
    from .ass_preview_events import PreviewEvents

    previous = serial = None
    events = PreviewEvents()
    last_content = ""
    try:
        while True:
            try:
                raw = connection.recv_bytes()
            except (EOFError, OSError):
                break
            started = time.perf_counter()
            request = ForkingPickler.loads(raw)
            del raw
            if request is None:
                break
            generation, packet = request
            incremental = isinstance(packet, wire.Delta)
            try:
                revision = packet.apply(serial, previous) if incremental else packet
                decode_ms = (time.perf_counter() - started) * 1000
                started = time.perf_counter()
                cpu = time.process_time()
                if not incremental:
                    events.clear()
                content = compile_ass_revision(revision, preview_events=events)
                compile_ms = (time.perf_counter() - started) * 1000
                compile_cpu_ms = (time.process_time() - cpu) * 1000
                output = wire.output_patch(last_content, content) if incremental else content
                response = generation, output, compile_ms, "", decode_ms, compile_cpu_ms, events.reused
                previous, serial, last_content = revision, generation, content
            except BaseException as exc:
                # A bad base and a failed compile both invalidate the session.
                # The actor will retry once from a complete, detached snapshot.
                response = generation, "", 0.0, f"{type(exc).__name__}: {exc}", 0.0, 0.0, 0
            try:
                connection.send(response)
            except (BrokenPipeError, EOFError, OSError):
                break
            del response, packet, request
    finally:
        connection.close()


_spare_lock=threading.Lock()
_spare=None
_requested=False


def _new_compiler():
    context=multiprocessing.get_context('spawn')
    parent,child=context.Pipe(duplex=True)
    process=context.Process(target=_compile_process,args=(child,),daemon=True,name='studio-ass-compiler')
    try:
        process.start()
    except BaseException:
        parent.close()
        raise
    finally:
        child.close()
    return process,parent


def warm_compiler():
    global _spare
    import atexit
    with _spare_lock:
        if _requested or _spare is not None:
            return
        _spare=_new_compiler()
    def release():
        global _spare
        with _spare_lock:
            pair,_spare=_spare,None
        if pair:
            process,connection=pair
            connection.close()
            if process.is_alive():process.terminate()
            process.join(1)
    atexit.register(release)


class AssCompileActor:
    """Latest-wins request queue backed by one reusable Python process."""

    def __init__(
        self,
        on_ready: Callable[[AssCompileResult], None],
        on_failed: Callable[[int, str], None],
    ) -> None:
        self._on_ready = on_ready
        self._on_failed = on_failed
        self._condition = threading.Condition()
        self._pending: tuple[int, SubtitleRenderRevision, int] | None = None
        self._stopping = False
        self._process: multiprocessing.Process | None = None
        self._connection: Connection | None = None
        self._last_key: tuple | None = None
        self._last_content = ""
        self._cache_epoch = 0
        self._base = None
        self._metrics: dict[int, dict] = {}
        self._restart_count = 0
        self._queued_at = 0.0
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="studio-ass-actor",
        )
        self._thread.start()

    @property
    def idle(self) -> bool:
        with self._condition:
            return self._pending is None and not bool(getattr(self, "_compiling", False))

    @property
    def process_id(self) -> int:
        process = self._process
        return int(process.pid or 0) if process is not None else 0

    @property
    def restart_count(self) -> int:
        return self._restart_count

    def submit(self, generation: int, revision: SubtitleRenderRevision) -> None:
        with self._condition:
            if self._stopping:
                return
            if self._pending is not None:
                self._mark(self._pending[0], status="stale")
            self._metrics[generation] = dict(
                generation=generation, submitted_at=time.perf_counter(), status="queued",
                mode="", executions=0, serialized_bytes=0, sent_bytes=0, received_bytes=0,
                serialize_cpu_ms=0., serialize_ms=0., queue_ms=0., send_ms=0., wait_ms=0.,
                decode_ms=0., compile_ms=0., compile_cpu_ms=0., write_ms=0.,
                reply_decode_ms=0., apply_ms=0., elapsed_ms=0.,
            )
            if len(self._metrics) > 256:
                del self._metrics[next(iter(self._metrics))]
            self._pending = (int(generation), revision, self._cache_epoch)
            self._queued_at = self._metrics[generation]["submitted_at"]
            self._condition.notify_all()

    def telemetry(self) -> list[dict]:
        """Bounded per-generation counters. No cue, project or widget references."""
        with self._condition:
            return [row.copy() for row in self._metrics.values()]

    def _mark(self, generation, **values):
        with self._condition:
            row = getattr(self, "_metrics", {}).get(generation)
            if row is not None:
                row.update(values)
                row["elapsed_ms"] = (time.perf_counter() - row["submitted_at"]) * 1000

    def note_publication(self, generation: int, status: str, **values):
        self._mark(generation, status=status, **values)

    def diagnostic_state(self) -> dict:
        with self._condition:
            pending = self._pending is not None
            return dict(queued=int(pending), oldest_ms=(time.perf_counter()-self._queued_at)*1000 if pending else 0,
                        compiling=bool(getattr(self, '_compiling', False)),
                        restarts=self._restart_count, cached_chars=len(self._last_content))

    def invalidate_cache(self) -> None:
        """A reopened/copied project can reuse its id and revision counters."""
        with self._condition:
            self._cache_epoch += 1
            if getattr(self, "_pending", None) is not None:
                self._mark(self._pending[0], status="stale")
            self._pending = None
            self._base = None
            self._last_key = None
            self._last_content = ""
            self._condition.notify_all()

    def _start_process(self) -> None:
        if self._process is not None and self._process.is_alive() and self._connection is not None:
            return
        replacing_dead_process = self._process is not None
        self._stop_process(force=False)
        global _spare, _requested
        with _spare_lock:
            _requested=True
            pair,_spare=_spare,None
        if pair and not pair[0].is_alive():
            pair[1].close()
            pair[0].join(0)
            pair[0].close()
            pair=None
        self._process,self._connection=pair or _new_compiler()
        self._base = None
        if replacing_dead_process:
            self._restart_count += 1

    def _stop_process(self, *, force: bool) -> None:
        process, connection = self._process, self._connection
        self._base = None
        self._process = None
        self._connection = None
        if connection is not None:
            if not force:
                try:
                    connection.send(None)
                except (BrokenPipeError, EOFError, OSError):
                    pass
            try:
                connection.close()
            except OSError:
                pass
        if process is not None:
            if force and process.is_alive():
                process.terminate()
            process.join(timeout=1.0)
            if force and process.is_alive():
                process.kill()
                process.join(timeout=1.0)
            if not process.is_alive():
                try:
                    process.close()
                except ValueError:
                    pass

    def _compile(self, generation: int, revision: SubtitleRenderRevision) -> AssCompileResult:
        # Revision key computation belongs outside the queue lock: callers
        # on the GUI thread must be able to replace pending work immediately.
        revision_key = revision.compile_key
        if isinstance(revision, SubtitleRenderRevision) and not revision.cues:
            # Independent subtitles use CaptionScene. A new text revision
            # leaves the native source-clock header exactly unchanged.
            revision_key = ("header", revision.project_id, revision.play_res_x,
                            revision.play_res_y, revision.styles)
        with self._condition:
            # Bound at submit/dequeue before a close can race this worker.
            key = (getattr(self, "_compile_cache_epoch", self._cache_epoch), revision_key)
            old_key, content = self._last_key, self._last_content
        if key == old_key and content:
            self._mark(generation, mode="cache")
            return AssCompileResult(generation, revision, content, 0.0,
                                    cache_hit=True, process_id=self.process_id)
        serialized = sent = received = executions = 0
        serialize_ms = serialize_cpu_ms = send_ms = wait_ms = 0.
        for attempt in range(2):
            try:
                if self._superseded(key[0]):
                    raise _Superseded
                self._start_process()
                connection = self._connection
                process = self._process
                if connection is None or process is None:
                    raise RuntimeError("ASS compiler process unavailable")
                binary = hasattr(connection, "send_bytes")
                if binary:
                    started = time.perf_counter()
                    cpu = time.thread_time()
                    current = wire.inputs(revision)
                    base = self._base
                    if base and base[1].project_id == current.project_id:
                        packet = wire.delta(*base, current)
                        mode = "delta"
                    else:
                        packet = wire.snapshot(current)
                        mode = "snapshot"
                    raw = ForkingPickler.dumps((generation, packet))
                    serialize_cpu_ms += (time.thread_time() - cpu) * 1000
                    serialize_ms += (time.perf_counter() - started) * 1000
                    serialized += len(raw)
                    self._mark(generation, mode=mode, serialized_bytes=serialized,
                               serialize_ms=serialize_ms, serialize_cpu_ms=serialize_cpu_ms)
                    if self._superseded(key[0]):
                        raise _Superseded
                    started = time.perf_counter()
                    connection.send_bytes(raw)
                    send_ms += (time.perf_counter() - started) * 1000
                    sent += len(raw)
                    del raw, packet
                else:
                    mode = "snapshot"
                    _send_revision(connection, generation, revision)
                executions += 1
                self._mark(generation, mode=mode, executions=executions, sent_bytes=sent, send_ms=send_ms)
                started = time.perf_counter()
                while not connection.poll(0.05):
                    if self._stopping or key[0] != self._cache_epoch:
                        self._stop_process(force=True)
                        raise _Superseded
                    if not process.is_alive():
                        raise RuntimeError("ASS compiler process exited")
                if binary:
                    raw = connection.recv_bytes()
                    received += len(raw)
                    wait_ms += (time.perf_counter() - started) * 1000
                    started = time.perf_counter()
                    response_generation, output, compile_ms, error, decode_ms, cpu_ms, reused = ForkingPickler.loads(raw)
                    if isinstance(output, tuple):
                        start, stop, middle = output
                        content = content[:start] + middle + content[stop:]
                    else:
                        content = output
                    self._mark(generation, received_bytes=received, wait_ms=wait_ms, decode_ms=decode_ms,
                               compile_ms=compile_ms, compile_cpu_ms=cpu_ms, reused_events=reused,
                               reply_decode_ms=(time.perf_counter() - started) * 1000)
                else:
                    response_generation, content, compile_ms, error = connection.recv()
                if error or generation != response_generation:
                    raise RuntimeError(error or "ASS response generation mismatch")
                result = AssCompileResult(
                    int(response_generation), revision, str(content), float(compile_ms),
                    process_id=int(process.pid or 0),
                )
                with self._condition:
                    if key[0] == self._cache_epoch:
                        if binary:
                            self._base = (generation, current)
                        self._last_key = key
                        self._last_content = result.content
                return result
            except (BrokenPipeError, EOFError, OSError, RuntimeError):
                self._stop_process(force=True)
                if attempt == 0 and not self._stopping:
                    self._restart_count += 1
                    continue
                raise
        raise RuntimeError("ASS compiler retry exhausted")

    def _superseded(self, epoch):
        with self._condition:
            return self._stopping or epoch != self._cache_epoch or getattr(self, "_pending", None) is not None

    def _run(self) -> None:
        self._compiling = False
        while True:
            with self._condition:
                while self._pending is None and not self._stopping:
                    self._condition.wait()
                if self._stopping:
                    break
                request = self._pending
                queue_ms = (time.perf_counter()-self._queued_at)*1000
                self._pending = None
                self._compiling = True
                self._compile_cache_epoch = request[2]
            assert request is not None
            generation, revision, _epoch = request
            self._mark(generation, status="compiling", queue_ms=queue_ms)
            from ..diagnostics.editor_diagnostics import record
            record('ASS_COMPILE_START', generation=generation, project_id=getattr(revision, 'project_id', ''), queue_ms=queue_ms)
            try:
                result = self._compile(generation, revision)
            except _Superseded:
                self._mark(generation, status="stale")
            except BaseException as exc:
                stale = self._superseded(_epoch)
                self._mark(generation, status="stale" if stale else "failed")
                if not stale:
                    self._on_failed(generation, f"{type(exc).__name__}: {exc}")
            else:
                stale = self._superseded(_epoch)
                self._mark(generation, status="stale" if stale else "ready")
                if not stale:
                    self._on_ready(result)
            finally:
                # Avoid keeping the last project's complete caption root while idle.
                request = revision = result = None
                with self._condition:
                    self._compiling = False
                    self._condition.notify_all()
        self._stop_process(force=True)

    def wait_idle(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        with self._condition:
            while (self._pending is not None or self._compiling) and time.monotonic() < deadline:
                self._condition.wait(min(0.05, deadline - time.monotonic()))
            return self._pending is None and not self._compiling

    def close(self) -> None:
        with self._condition:
            self._stopping = True
            self.invalidate_cache()
            self._condition.notify_all()
        if self._thread.is_alive() and threading.current_thread() is not self._thread:
            self._thread.join(timeout=2.0)
        if self._thread.is_alive():
            self._stop_process(force=True)
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=1.0)
