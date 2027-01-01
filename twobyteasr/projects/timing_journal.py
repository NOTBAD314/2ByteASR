"""Manual caption timing edits in Studio, appended to a journal (2026-10-22, MFA plan step 5).

The user asked to keep the time every step produced. Recognition writes its
own ledger (``recognition.timing_ledger``); after that, the steps are the
user's edits. This journal subscribes to the project's state deltas and
appends one line per caption whose display time changed: when, which edit
(the action id), before and after. Undo and redo are edits too and are
appended, never removed. The journal lives in the app's data folder (one file
per project path), not in the project, so undo still returns the project
exactly and nothing is written beside the user's files.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import time
import queue
import threading
from operator import attrgetter
from dataclasses import dataclass
from collections import deque
from pathlib import Path

from .studio_runtime_state import DirtyDomain

_LOG = logging.getLogger(__name__)
FOLDER = "timing-journal"
_TIMING_WORK = DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL | DirtyDomain.TIMELINE_INDEX | DirtyDomain.SEQUENCE_STRUCTURE


def journal_path(project_path) -> Path:
    from ..runtime_paths import user_data_root
    source = str(Path(project_path).resolve()) if project_path else "unsaved"
    stem = Path(project_path).stem if project_path else "unsaved"
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in stem)[:40] or "project"
    return user_data_root() / FOLDER / f"{safe}-{hashlib.sha256(source.encode('utf-8')).hexdigest()[:10]}.jsonl"

_STRUCTURE = DirtyDomain.CUE_MODEL | DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.TIMELINE_INDEX
_fields = attrgetter("id", "start_ms", "end_ms", "text")


@dataclass
class _Batch:
    revision: int
    action: str
    stamp: str
    ids: frozenset
    canonical: dict | None
    rows: tuple | list
    frozen_revision: bool
    painted: object = None
    root: object = None


@dataclass
class _Request:
    path: object
    batch: _Batch | None = None
    done: threading.Event | None = None
    stop: bool = False
    result: str | None = None
    slot: bool = False
    overflow: int = 0
    report: str | None = None


class TimingJournal:
    # Room for bursts of small edits when a slow disk occupies all the full-project
    # slots. Bound the extra scalar columns as well as the number of requests.
    _overflow_limit = 128
    _overflow_rows = 65536

    def __init__(self, project, project_path=None, *, frozen_cues=None):
        self.project = project
        self._path = project_path if callable(project_path) else (lambda: project_path)
        self._frozen_cues = frozen_cues
        # Seeding needs four scalar fields. Keep the canonical mutable rows
        # unborrowed so opening the editor can retain its save checkpoint.
        attrs = vars(project)
        root = attrs.get('_caption_revision')
        rows = root.tree if root is not None and 'cues' not in attrs else project.cues
        self._starts, self._ends = {}, {}
        for cue in rows:
            self._starts[cue.id] = int(cue.start_ms)
            self._ends[cue.id] = int(cue.end_ms)
        self._requests = queue.SimpleQueue()
        # A managed request pins an existing root; mutable snapshots still
        # have a bounded number of in-flight column buffers.
        self._snapshot_slots = threading.BoundedSemaphore(16)
        self._gate = threading.Lock()
        self._overflow_count = self._overflow_size = 0
        self._lost = self._write_error = self._timeout_error = None
        self._stop_request = None
        self._process = None
        self._process_failed = False
        self._remote_tree = None
        self._range_tail = None
        self._range_path = None
        self._pending = deque()
        self._writer = None
        self._stopping = threading.Event()

    @property
    def last_error(self):
        """A missing revision stays visible. A transient disk failure clears on retry."""
        return self._lost or self._write_error or self._timeout_error

    def _refuse(self, batch, reason):
        if self._lost is None:
            self._lost = f"字幕时间日志没有记录第 {batch.revision} 次修改，{reason}"
            if threading.current_thread() is self._writer:
                _LOG.error(self._lost)
            else:
                # Logging handlers may block on disk. Only enqueue the first
                # lost revision while the producer owns the gate.
                self._requests.put(_Request(None, report=self._lost))
        return False

    def _submit(self, request):
        # Only enqueue and reserve under the gate. The consumer never holds it
        # during a wait, a file operation or a call into the helper process.
        with self._gate:
            if self._stopping.is_set():
                return False
            if request.stop:
                self._stop_request = request
                self._stopping.set()
                if self._writer is None:
                    request.done.set()
                    return True
            if self._writer is None:
                self._writer = threading.Thread(target=self._run, name="caption-timing-journal", daemon=True)
                self._writer.start()
            if self._buffered(request):
                request.slot = self._snapshot_slots.acquire(blocking=False)
                if not request.slot:
                    batch = request.batch
                    size = max(1, len(batch.ids), len(batch.rows) if batch.frozen_revision else len(batch.rows[0]))
                    if (self._overflow_count >= self._overflow_limit
                            or self._overflow_size + size > self._overflow_rows):
                        return self._refuse(batch, "待写入的修改过多")
                    request.overflow = size
                    self._overflow_count += 1
                    self._overflow_size += size
            self._requests.put(request)
            return True

    @staticmethod
    def _buffered(request):
        batch = request.batch
        return batch is not None and not (batch.frozen_revision and hasattr(batch.ids, "after"))

    def consume(self, delta):
        ids = delta.affected_cue_ids
        if delta.action_id == "caption_editor_preview" or not ids:
            return
        dirty = getattr(delta, "dirty", _TIMING_WORK)
        if not dirty & _TIMING_WORK:
            if self._writer is not None:
                self.flush(wait=False)
            return
        runtime = getattr(self.project, "_studio_state_runtime", None)
        if runtime is None:
            # Standalone compatibility callers may dispatch outside a transaction.
            from .studio_runtime_state import state_for
            runtime = state_for(self.project)
        keys = runtime._canonical_objects if dirty & _STRUCTURE else None
        # Keep the published root alive through the asynchronous handoff.
        # The tree intentionally has only a weak reference to its owner.
        root = getattr(delta, "caption_revision", None)
        rows = root.tree if root is not None and hasattr(ids, "after") else None
        if rows is None and self._frozen_cues and getattr(delta, "cue_replacement_complete", False):
            rows = self._frozen_cues(delta.revision)
        frozen = rows is not None
        if not frozen:
            # Never queue live StudioCue references. Capture columns separately
            # so GUI work doesn't allocate thousands of GC-tracked row tuples.
            lookup = runtime.read_by_id
            cues = [cue for key in ids if (cue := lookup.get(key)) is not None
                    and (keys is None or key in keys)]
            rows = ([c.id for c in cues], [c.start_ms for c in cues],
                    [c.end_ms for c in cues], [c.text for c in cues])
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        fence=getattr(self.project,'_caption_paint_fence',None)
        painted=fence[1] if fence and fence[0]==delta.revision and frozen else None
        return self._submit(_Request(self._path(), _Batch(delta.revision, delta.action_id, stamp, ids, keys, rows,
                                                   frozen, painted, root)))

    def _record(self, batch, path):
        if batch.painted is not None:
            batch.painted.wait(.065)  # closed/hidden pages cannot strand the writer
        wanted = batch.ids
        complete = batch.frozen_revision and hasattr(wanted, "after")
        if complete and hasattr(batch.rows, "timing_rows"):
            values = batch.rows.timing_rows()
        else:
            values = map(_fields, batch.rows) if batch.frozen_revision else zip(*batch.rows)
        if not complete and batch.canonical is not None:
            wanted = wanted.union(self._starts.keys() - batch.canonical.keys())

        # Scalar columns and encoded fragments contain no GC-tracked graph.
        # In particular a large undo must not run a generation-2 collection
        # in the editor process just to journal the shifted suffix.
        starts = {} if complete else self._starts
        ends = {} if complete else self._ends
        seen = None if complete else set()
        entries = {}
        header = _line_bytes(dict(t=batch.stamp, revision=batch.revision, action=batch.action))[:-1] + b","

        def changed(key, before, after, text):
            row = _line_bytes(dict(cue=key,before=before,after=after,text=text))
            entries[key] = header + row[1:-1]
        for i, (key,start,end,text) in enumerate(values):
            if i and i % 256 == 0:
                time.sleep(0)
            if not complete:
                if key not in wanted:
                    continue
                seen.add(key)
            start, end = int(start), int(end)
            old = self._starts.get(key)
            if old != start or self._ends[key] != end:
                before = None if old is None else (old,self._ends[key])
                changed(key,before,(start,end),str(text)[:24])
            starts[key], ends[key] = start,end
        deleted = self._starts.keys()-starts.keys() if complete else wanted-seen
        for key in deleted:
            if key in self._starts:
                changed(key,(self._starts[key],self._ends[key]),None,"")
                if not complete:
                    self._starts.pop(key)
                    self._ends.pop(key)
        self._starts,self._ends = starts,ends
        if entries:
            self._pending.append((path,b"\n".join(entries[k] for k in sorted(entries))))

    def _persist(self, path):
        last = None
        while self._pending:
            destination, rows = self._pending[0]
            destination = destination or path
            if not destination:
                break
            self._pending[0] = (destination, rows)
            target = journal_path(destination)
            target.parent.mkdir(parents=True, exist_ok=True)
            end = b',"project":' + _line_bytes(str(destination)) + b"}" + os.linesep.encode("ascii")
            payload = rows.replace(b"\n",end) + end
            with target.open("ab") as stream:
                start = stream.tell()
                try:
                    stream.write(payload)
                    stream.flush()
                except OSError:
                    stream.truncate(start)
                    raise
            self._pending.popleft()
            last = str(target)
        return last

    def _prepare(self,batch,path):
        tree = batch.rows
        owner_ref = getattr(tree,"_transport_owner",None)
        root = batch.root or (owner_ref() if owner_ref is not None else None)
        if (root is not None and getattr(root,'native_translate',None)
                and hasattr(batch.ids,'before') and batch.ids.after is tree
                and getattr(root,'native_previous_tree_id',None)==id(batch.ids.before)
                and getattr(vars(self.project).get('_formal_owner'),'rust',None) is not None):
            # One exact checkpoint per uninterrupted run and one interval
            # record per step. A journal with no destination remains bounded
            # by the actual edit history, not cues times edits.
            from .timing_ranges import encode_range
            if self._process is not None:
                self._process.close()
                self._process=None
            checkpoint=self._range_tail is not batch.ids.before or path!=self._range_path
            payload=encode_range(batch,root,checkpoint)
            self._pending.append((path,payload))
            self._range_tail=self._remote_tree=tree
            self._range_path=path
            return
        if self._range_tail is not None:
            # Only the compatibility reader needs absolute scalar tables.
            self._starts,self._ends={},{}
            for key,start,end,_ in self._range_tail.timing_rows():
                self._starts[key],self._ends[key]=start,end
            self._range_tail=self._remote_tree=None
            self._range_path=None
        if (root is not None and batch.frozen_revision and hasattr(batch.ids,"after")
                and not self._process_failed and (self._process is not None or len(tree) >= 2048)):
            from .timing_journal_process import JournalProcess
            try:
                if self._process is None:
                    if batch.painted is not None:
                        batch.painted.wait(.065)
                    self._process = JournalProcess()
                seed = None if self._remote_tree is not None else (self._starts,self._ends)
                rows = self._process.record(root,batch,seed)
            except (OSError, EOFError, ValueError, RuntimeError, AssertionError, AttributeError, KeyError):
                self._process_failed = True
                if self._process is not None:
                    self._process.close()
                    self._process = None
            else:
                self._remote_tree = tree
                if rows:
                    self._pending.append((path,rows))
                return
        if self._remote_tree is not None:
            self._starts,self._ends = {},{}
            for key,start,end,_ in self._remote_tree.timing_rows():
                self._starts[key],self._ends[key] = start,end
            self._remote_tree = None
        self._record(batch,path)

    def _run(self):
        while True:
            request = self._requests.get()
            if request.report:
                _LOG.error(request.report)
                continue
            try:
                if request.batch is not None:
                    try:
                        self._prepare(request.batch, request.path)
                    except Exception as error:
                        self._refuse(request.batch, str(error))
                try:
                    request.result = self._persist(request.path)
                    self._write_error = None
                except Exception as error:
                    # _persist retains pending rows at their original destinations.
                    message = f"字幕时间日志写入失败，保留待重试：{error}"
                    if self._write_error != message:
                        _LOG.error(message)
                    self._write_error = message
            finally:
                if request.slot:
                    self._snapshot_slots.release()
                elif request.overflow:
                    with self._gate:
                        self._overflow_count -= 1
                        self._overflow_size -= request.overflow
                if request.stop and self._process is not None:
                    try:
                        self._process.close()
                    except Exception as error:
                        self._write_error = f"字幕时间日志辅助进程关闭失败：{error}"
                        _LOG.error(self._write_error)
                    finally:
                        self._process = None
                if request.done is not None:
                    request.done.set()
            if request.stop:
                return

    def _barrier(self, wait, timeout, stop):
        if not stop and (self._writer is None or self._stopping.is_set()):
            return None
        deadline = time.monotonic() + timeout
        request = self._stop_request
        if request is None:
            request = _Request(self._path(), done=threading.Event() if wait else None, stop=stop)
            if not self._submit(request):
                if not stop:
                    return None
                request = self._stop_request
        if wait:
            if not request.done.wait(max(0, deadline-time.monotonic())):
                self._timeout_error = "字幕时间日志仍在等待写入或关闭"
                return None
            self._timeout_error = None
        return request.result if not self.last_error else None

    def flush(self, wait=True, timeout=3.0):
        return self._barrier(wait, timeout, False)

    def close(self, timeout=3.0):
        return self._barrier(True, timeout, True)


try:
    from orjson import dumps as _encode
except ImportError:
    def _encode(row):
        return json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf8")




def _line_bytes(value):
    try:
        return _encode(value)
    except (TypeError, UnicodeError):
        return json.dumps(value,ensure_ascii=True,separators=(",",":")).encode("ascii")
