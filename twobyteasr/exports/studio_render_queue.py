"""Persistent, crash-recoverable background render queue for Subtitle Studio.

2026-12-09 (user: 后台导出、加入队列, so the next project can be edited while a video
exports): jobs can be cancelled, retried and cleared, the queue reports an overall
percent and tells listeners about changes (``add_listener``), and an export already
running in the foreground can be handed over (``adopt``) and finish in the background.
Only one job renders at a time; queued jobs wait while an adopted one runs.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import uuid
import weakref
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..storage.half_characters import AS_JSON
from ..projects.studio_project import studio_data_root
from .studio_render import RenderJob, RenderSettings, run_render_job
from .render_lifecycle import RenderRun, TERMINAL, join_workers
from .render_queue_recovery import acquire_lease, recover_record, restart_blocker, safe_percent, validate_record


QUEUE_SCHEMA_VERSION = 1
ACTIVE_STATUSES = frozenset({"Queued", "Rendering", "Cancelling", "Pausing"})
HELD_STATUSES = frozenset({"Waiting", "Paused"})
FINISHED_STATUSES = TERMINAL | {"Interrupted"}
QUEUE_STATUSES = ACTIVE_STATUSES | HELD_STATUSES | FINISHED_STATUSES | {"Recoverable"}
PROGRESS_SAVE_INTERVAL_S = 1.0   # progress is kept in memory; the file gets it at most this often


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass(frozen=True, slots=True, init=False)
class RenderSnapshot:
    """Canonical bytes of the detached export document, also used for its revision.

    The export page has already detached the snapshot before hashing it.
    Queue entries retain the bytes, never the caller's mutable graph.
    """
    encoded: bytes = field(repr=False)

    def __init__(self, data):
        encoded = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        object.__setattr__(self, "encoded", encoded.encode("utf-8", AS_JSON))


def _context_snapshot(value):
    """Each-level copy of live render notes while the encoder is reporting progress."""
    if isinstance(value, dict):
        result = value.copy()
        for key, child in result.items():
            if isinstance(child, (dict, list, tuple)):
                result[key] = _context_snapshot(child)
        return result
    if isinstance(value, (list, tuple)):
        items = tuple(value)
        copied = [_context_snapshot(child) for child in items]
        return tuple(copied) if isinstance(value, tuple) else copied
    return value


def _queue_entry(job, *, status="Queued"):
    from copy import deepcopy
    snapshot = getattr(job, "_render_snapshot", None)
    if snapshot is None and job.export_project_data is not None:
        snapshot = RenderSnapshot(job.export_project_data)
    # Do not even traverse Qt callbacks, receipts or the multi-MB project.
    slim = replace(job, preview_callback=None, preview_url="", completion_metadata={},
                   completion_preview_path="", export_project_data=None,
                   export_context=_context_snapshot(job.export_context))
    # The clip graphs are plain data: one C copy each instead of a walk per clip.
    from ..projects.project_snapshot import copy_json_value
    memo = {id(graph): copy_json_value(graph) for graph in (slim.video_graph, slim.direct_video_graph, slim.audio_graph)
            if graph is not None}
    frozen = deepcopy(slim, memo)
    if "source_versions" in frozen.export_context:
        from .render_queue_recovery import execution_checksum
        if frozen.settings.incremental:
            frozen.export_context["execution_version"] = 2
        frozen.export_context["execution_checksum"] = execution_checksum(frozen)
    return QueuedRenderJob(frozen, status=status, _snapshot=snapshot)


def _compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8", AS_JSON)


@dataclass
class QueuedRenderJob:
    job: RenderJob
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "Queued"
    progress: dict[str, str] = field(default_factory=dict)
    error: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    restart_error: str = ""
    _snapshot: RenderSnapshot | None = field(default=None, repr=False, compare=False)

    _cancel_pending: bool = field(default=False, repr=False, compare=False)

    def _envelope(self) -> dict:
        # Completion UI receipts are ephemeral, never part of the queue contract.
        # Checkpoints stream the owned graphs directly. Only callers asking
        # for a public copy need to clone them.
        job = vars(replace(self.job, export_project_data=None, preview_callback=None, completion_metadata={},
                           export_context=_context_snapshot(self.job.export_context)))
        job.pop('completion_preview_path', None)
        job.pop('completion_metadata', None)
        job.pop('preview_callback', None)
        settings = asdict(self.job.settings)
        if not settings.get('incremental'):
            settings.pop('incremental', None)
        if settings.get('output_kind','video')=='video':
            # Ordinary video queue entries keep their existing wire shape.
            settings.pop('output_kind',None);settings.pop('audio_bit_depth',None)
        if job.get('audio_graph') is None:job.pop('audio_graph',None)
        return {
            "id": self.id,
            "status": self.status,
            "progress": dict(self.progress),
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "job": {
                **job,
                "settings": settings,
            },
        }

    def to_dict(self) -> dict:
        from copy import deepcopy
        result = deepcopy(self._envelope())
        if self._snapshot is not None:
            result["job"]["export_project_data"] = json.loads(self._snapshot.encoded)
        elif self.job.export_project_data is not None:
            from ..projects.project_snapshot import copy_json_value
            result["job"]["export_project_data"] = copy_json_value(self.job.export_project_data)
        return result

    def write_json(self, stream):
        # Keep the v1 wire format. Each prefix is an object encoded by json.dumps,
        # with only its closing brace removed. Never search/replace user text.
        row = self._envelope()
        job = row.pop("job")
        job.pop("export_project_data")
        stream.write(_compact(row)[:-1] + b',"job":' + _compact(job)[:-1] + b',"export_project_data":')
        stream.write(self._snapshot.encoded if self._snapshot else _compact(self.job.export_project_data))
        stream.write(b"}}")

    @classmethod
    def from_dict(cls, payload: dict) -> "QueuedRenderJob":
        job_payload = dict(payload["job"])
        job_payload["settings"] = RenderSettings(**dict(job_payload.get("settings", {})))
        status = str(payload.get("status") or "Failed")
        if status not in QUEUE_STATUSES:
            raise ValueError(f"未知任务状态 {status!r}")
        return cls(
            id=str(payload.get("id") or uuid.uuid4().hex),
            job=RenderJob(**job_payload),
            status=status,
            progress={str(k): str(v) for k, v in dict(payload.get("progress", {})).items()},
            error=str(payload.get("error") or ""),
            created_at=str(payload.get("created_at") or _now()),
            updated_at=str(payload.get("updated_at") or _now()),
        )


class RenderQueueStore:
    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path) if path else studio_data_root() / "render-queue.json"
        self._lock = threading.RLock()
        self.mirror = self.path.with_suffix(self.path.suffix + ".recovery")
        self._saved_states = None
        self.recovery_notice = ""

    def _cancel_path(self, key):
        import hashlib
        name = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.path.with_name(self.path.name + "." + name + ".cancel")

    def mark_cancelled(self, item):
        # A small, durable intent survives a crash before the worker drains.
        # No re-encoding or rewriting the project's queue snapshot on click.
        from ..storage.atomic_files import write_bytes_atomic
        with self._lock:
            intent = b"pause\n" if item.status == "Pausing" else b"cancel\n"
            write_bytes_atomic(self._cancel_path(item.id), intent)

    def load(self, *, recover: bool = True) -> list[QueuedRenderJob]:
        if not recover or not (self.path.is_file() or self.mirror.is_file()):
            return self.read(recover=False)
        # Standalone readers must not reclaim the current worker's records.
        lease = acquire_lease(self.path)
        try:
            return self.read(recover=lease is not None)
        finally:
            if lease is not None:
                lease.close()

    @staticmethod
    def _records(path):
        payload = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(payload, dict) or not isinstance(payload.get("jobs"), list):
            raise ValueError("队列文件格式损坏")
        if payload.get("schema_version") != QUEUE_SCHEMA_VERSION:
            raise ValueError("无法识别队列版本")
        return payload["jobs"]

    def read(self, *, recover: bool) -> list[QueuedRenderJob]:
        with self._lock:
            if not self.path.is_file() and not self.mirror.is_file():
                return []
            dirty = damaged = False
            try:
                records = self._records(self.path)
            except (FileNotFoundError, ValueError, RecursionError) as exc:
                damaged = True
                try:
                    records = self._records(self.mirror)
                    self.recovery_notice = "队列文件缺失或损坏，已从上次备份找回清单。请核对后继续。"
                except (OSError, ValueError, RecursionError):
                    records = [{"error": str(exc)}]
            jobs = []
            seen = set()
            for record in records:
                try:
                    if not isinstance(record, dict) or not record.get("status"):
                        raise ValueError("缺少导出状态")
                    item = QueuedRenderJob.from_dict(record)
                    if not record.get("id"):
                        dirty = True
                    validate_record(item.job)
                    if item.id in seen:
                        raise ValueError("任务编号重复")
                    # The small intent may be newer than the last full checkpoint.
                    # Observers still see a live worker until the lease is released.
                    if self._cancel_path(item.id).is_file():
                        item._cancel_pending = True
                        if item.status in {"Rendering", "Pausing", "Cancelling", "Queued"}:
                            intent = self._cancel_path(item.id).read_bytes()
                            item.status = "Pausing" if intent == b"pause\n" else "Cancelling"
                        dirty = True
                    if recover:
                        before = (item.status, item.error)
                        recover_record(item, self.path.parent)
                        if before != (item.status, item.error):
                            dirty = True
                            item.updated_at = _now()
                except (ValueError, TypeError, KeyError, OverflowError, AttributeError, IndexError, RecursionError) as exc:
                    reason = record.get("error") if isinstance(record, dict) else ""
                    item = QueuedRenderJob(RenderJob("", "", "损坏的导出记录"), status="Failed",
                                           error=f"记录损坏，已保留原队列：{reason or exc}",
                                           restart_error="缺少有效导出参数")
                    damaged = True
                seen.add(item.id)
                jobs.append(item)
            if recover and (dirty or damaged):
                if damaged and self.path.is_file():
                    import shutil
                    shutil.copyfile(self.path, self.path.with_suffix(f".{uuid.uuid4().hex}.bak"))
                self.save(jobs)
            return jobs

    def save(self, jobs: list[QueuedRenderJob]) -> None:
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, name = tempfile.mkstemp(
                prefix=".render-queue.", suffix=".tmp", dir=str(self.path.parent)
            )
            temporary = Path(name)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(b'{"schema_version":' + _compact(QUEUE_SCHEMA_VERSION) + b',"jobs":[')
                    for index, item in enumerate(jobs):
                        if index:
                            stream.write(b",")
                        item.write_json(stream)
                    stream.write(b"]}\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                from ..storage.atomic_files import replace_atomic
                replace_atomic(temporary, self.path)
                # A second independent file only on structural changes. The
                # one-second progress writes must not duplicate large graphs.
                states = tuple((item.id, item.status, item.updated_at if item.status == 'Failed' else '')
                               for item in jobs)
                if states != self._saved_states:
                    import shutil
                    try:
                        with self.path.open('rb') as source, temporary.open('xb') as target:
                            shutil.copyfileobj(source, target, length=1024**2)
                            target.flush()
                            os.fsync(target.fileno())
                        replace_atomic(temporary, self.mirror)
                        self._saved_states = states
                    except OSError as exc:
                        self._saved_states = None
                        logging.getLogger(__name__).warning("队列备份暂未更新：%s", exc)
                for item in jobs:
                    if item._cancel_pending and item.status not in {"Rendering", "Cancelling", "Pausing"}:
                        try:
                            self._cancel_path(item.id).unlink(missing_ok=True)
                            item._cancel_pending = False
                        except OSError:
                            logging.getLogger(__name__).warning("取消标记将在下次保存后清理")
            finally:
                try:
                    temporary.unlink()
                except OSError:
                    pass


class StudioRenderQueue:
    def __init__(
        self,
        ffmpeg_path: str | os.PathLike[str],
        *,
        store: RenderQueueStore | None = None,
        runner: Callable = run_render_job,
    ) -> None:
        self.ffmpeg_path = str(Path(ffmpeg_path).resolve())
        self.store = store or RenderQueueStore()
        self.runner = runner
        self._condition = threading.Condition()
        self._stop = threading.Event()
        self._current_run: RenderRun | None = None
        self._thread: threading.Thread | None = None
        self._lease = None
        self.refresh_owner()
        self._on_success: dict[str, Callable] = {}
        self._current_id = ""
        self._adopted: dict[str, RenderRun] = {}
        self._progress_meters: dict[str, object] = {}
        self._delivery_meters = {}
        self._started: dict[str, float] = {}
        self._last_progress_save = 0.0
        self._worker_save_pending = False
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------ listeners and summaries

    @property
    def read_only(self):
        return self._lease is None

    def _require_owner(self):
        if self.read_only:
            raise RuntimeError("另一个窗口正在管理此队列。请在该窗口处理，或关闭它后重新打开队列。")

    def refresh_owner(self):
        with self._condition:
            if self.read_only:
                lease = acquire_lease(self.store.path)
                try:
                    jobs = self.store.read(recover=lease is not None)
                    # Reacquiring a lease also needs fresh, immutable snapshots.
                    for item in jobs:
                        if item.job.export_project_data is not None:
                            item._snapshot = RenderSnapshot(item.job.export_project_data)
                            item.job.export_project_data = None
                    if lease is not None:
                        jobs = self._with_interrupted(jobs)
                    self._jobs = jobs
                except Exception:
                    if lease:
                        lease.close()
                    raise
                self._lease = lease

    def _with_interrupted(self, jobs):
        """Exports that ran on their own page in a program that was killed (``export_running_note``)."""
        from .export_running_note import interrupted_runs
        found, notes = interrupted_runs({str((item.job.export_context or {}).get('job_id')) for item in jobs},
                                        folder=self.store.path.parent / 'render-queue-work' / 'running')
        for item in found:
            recover_record(item, self.store.path.parent)
            item.updated_at = _now()
            if item.job.export_project_data is not None:
                item._snapshot = RenderSnapshot(item.job.export_project_data)
                item.job.export_project_data = None
        if found:
            jobs = [*jobs, *found]
            self.store.save(jobs)
        for note in notes:
            note.unlink(missing_ok=True)
        return jobs

    def retain_failure(self, job, error):
        """Keep a foreground failure recoverable without automatically running it."""
        identity = job.export_context.get('job_id')
        if not job.settings.incremental or not identity:
            return False
        item = _queue_entry(job, status="Failed")
        item.error = error
        recover_record(item, self.store.path.parent)
        with self._condition:
            self._require_owner()
            if any(row.job.export_context.get('job_id') == identity for row in self._jobs):
                return False  # Adopted exports already have an owner.
            self.store.save([*self._jobs, item])
            self._jobs.append(item)
        self._notify()
        return True

    def _require_unique_output(self, job, *, exclude=None):
        target = os.path.normcase(os.path.abspath(job.output_path))
        if any(item is not exclude and item.status in ACTIVE_STATUSES
               and os.path.normcase(os.path.abspath(item.job.output_path)) == target for item in self._jobs):
            raise FileExistsError("队列里已有同名的输出：" + job.output_path)

    def add_listener(self, callback: Callable[[], None]) -> None:
        """``callback()`` after any change, on whichever thread made it (UI: relay to the GUI thread)."""
        with self._condition:
            if callback not in self._listeners:
                self._listeners.append(callback)

    def remove_listener(self, callback: Callable[[], None]) -> None:
        with self._condition:
            if callback in self._listeners:
                self._listeners.remove(callback)

    def _notify(self) -> None:
        with self._condition:
            listeners = list(self._listeners)
        for callback in listeners:
            try:
                callback()
            except Exception:
                logging.getLogger(__name__).exception("Render queue listener failed")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def try_summaries(self) -> list[dict] | None:
        """Defer a GUI refresh when a worker holds the queue during disk I/O."""
        if not self._condition.acquire(blocking=False):
            return None
        try:
            return self.summaries()
        finally:
            self._condition.release()

    def summaries(self) -> list[dict]:
        """What a queue panel shows, without copying each job's frozen project."""
        from .picture_notices import frame_count
        from .export_delivery_status import summary_fields
        now = time.monotonic()
        with self._condition:
            rows = []
            for item in self._jobs:
                progress = dict(item.progress)
                started = self._started.get(item.id)
                run = self._current_run if self._current_id == item.id else self._adopted.get(item.id)
                rows.append({
                    "id": item.id, "status": item.status, "error": item.error,
                    **summary_fields(item), "clearable": self._clearable(item),
                    "state": run.state if run else item.status,
                    "output_path": item.job.output_path,
                    **({"film_sha256": progress.get("film_sha256", "")}
                       if item.status == "Completed" and item.job.export_context.get("output_collection_id") else {}),
                    "output_kind": getattr(item.job.settings, "output_kind", "video") or "video",
                    "percent": safe_percent(progress.get("overall_percent")),
                    "stage": progress.get("stage", ""),
                    "elapsed_seconds": (now - started) if started is not None and item.status == "Rendering" else None,
                    "picture_fallback_frames": frame_count(progress.get("picture_fallback_frames")),
                    "puppet_fallback_frames": frame_count(progress.get("puppet_fallback_frames")),
                    "hdr_8bit": progress.get("hdr_8bit") == "1",
                    "fallbacks": [line for line in str(progress.get("fallbacks") or "").splitlines() if line],
                    "retry_cpu": item.status == "Failed" and bool(_software_retry(item.job)),
                    "adopted": item.id in self._adopted,
                    "restart_error": item.restart_error, "media_path": item.job.media_path,
                    "project_path": str(item.job.export_context.get("project_path") or ""),
                    "created_at": item.created_at, "updated_at": item.updated_at,
                })
            return rows

    def unfinished_count(self) -> int:
        with self._condition:
            return sum(item.status in ACTIVE_STATUSES for item in self._jobs)

    # ------------------------------------------------------------ editing the queue

    def _commit_edit(self, item, **changes):
        # Publish a user edit to the worker only once the checkpoint succeeds.
        updated = replace(item, updated_at=_now(), **changes)
        jobs = [updated if row is item else row for row in self._jobs]
        self.store.save(jobs)
        self._jobs = jobs

    def _move(self, job_id, offset):
        with self._condition:
            self._require_owner()
            indices = [i for i, item in enumerate(self._jobs) if item.status in HELD_STATUSES | {"Queued"}]
            pos = next((n for n, i in enumerate(indices) if self._jobs[i].id == job_id), None)
            if pos is None or not 0 <= pos + offset < len(indices):
                return False
            a, b = indices[pos], indices[pos + offset]
            jobs = list(self._jobs)
            jobs[a], jobs[b] = jobs[b], jobs[a]
            self.store.save(jobs)
            self._jobs = jobs
            self._condition.notify_all()
        self._notify()
        return True

    def move_up(self, job_id):
        return self._move(job_id, -1)

    def move_down(self, job_id):
        return self._move(job_id, 1)

    def _stop_item(self, item, status):
        run = self._current_run if item.id == self._current_id else self._adopted.get(item.id)
        if run is None or not run.cancel():
            return False
        item.status, item.updated_at = status, _now()
        item._cancel_pending = True
        try:
            self.store.mark_cancelled(item)
        except (OSError, AttributeError):
            self._save_worker_status()
        return True

    def cancel(self, job_id: str) -> bool:
        """A waiting job is dropped; the running one stops safely (no file is published)."""
        with self._condition:
            self._require_owner()
            item = next((job for job in self._jobs if job.id == job_id), None)
            if item is None or item.status in FINISHED_STATUSES | {"Cancelling"}:
                return False
            if item.status == "Queued" or item.status in HELD_STATUSES:
                self._commit_edit(item, status="Cancelled", error="")
                self._on_success.pop(item.id, None)
            elif not self._stop_item(item, "Cancelling"):
                return False
            self._condition.notify_all()
        self._notify()
        return True

    def pause(self, job_id: str) -> bool:
        with self._condition:
            self._require_owner()
            item = next((job for job in self._jobs if job.id == job_id), None)
            if item is None or item.status not in {"Queued", "Rendering"}:
                return False
            if item.status == "Queued":
                self._commit_edit(item, status="Paused")
            elif not self._stop_item(item, "Pausing"):
                return False
            self._condition.notify_all()
        self._notify()
        return True

    def _checked_request(self, item, *, software=False):
        blocker = restart_blocker(item, self.store.path.parent) if self.runner is run_render_job else ""
        if blocker:
            return None, blocker
        job = item.job
        if software:
            job = _software_retry(job) or job
        context = dict(job.export_context)
        for key in ("failure", "last_progress", "media_progress", "active_stage", "listed_failure"):
            context.pop(key, None)
        from .export_checkpoints import recovery_ass
        job = replace(job, ass_path=recovery_ass(job), overwrite_existing=False,
                      export_context=context, completion_metadata={})
        if "source_versions" in context:
            from .render_queue_recovery import execution_checksum
            context["execution_checksum"] = execution_checksum(job)
        return job, ""

    def resume_waiting(self) -> bool:
        """Explicitly restart the old backlog, never user-paused or interrupted work."""
        with self._condition:
            self._require_owner()
            waiting = [item for item in self._jobs if item.status == "Waiting"]
        if not waiting:
            return False
        checked = {item.id: (item, *self._checked_request(item)) for item in waiting}
        with self._condition:
            self._require_owner()
            if self._stop.is_set():
                return False
            active = {os.path.normcase(os.path.abspath(item.job.output_path))
                      for item in self._jobs if item.status in ACTIVE_STATUSES}
            jobs = list(self._jobs)
            ready = changed = False
            for i, item in enumerate(jobs):
                old, request, blocker = checked.get(item.id, (None, None, ""))
                if old is not item or item.status != "Waiting":
                    continue
                target = os.path.normcase(os.path.abspath(item.job.output_path))
                if target in active:
                    blocker = "队列中已有同名输出，请从工程另选文件名。"
                if blocker:
                    jobs[i] = replace(item, status="Failed", error=blocker, restart_error=blocker, updated_at=_now())
                else:
                    active.add(target)
                    jobs[i] = replace(item, job=request,
                                      status="Queued", updated_at=_now())
                    ready = True
                changed = True
            if not changed:
                return False
            self.store.save(jobs)
            self._jobs = jobs
            if ready:
                self._ensure_worker_locked()
                self._condition.notify_all()
        self._notify()
        return ready

    def resume(self, job_id: str) -> bool:
        """Resume with the original encoder, even if a CPU fallback was offered."""
        return self.retry(job_id, keep_encoder=True)

    def retry(self, job_id: str, *, keep_encoder=False) -> bool:
        with self._condition:
            self._require_owner()
            item = next((job for job in self._jobs if job.id == job_id), None)
            if item is None or item.status not in ({"Failed", "Cancelled", "Interrupted"} | HELD_STATUSES):
                return False
            self._require_unique_output(item.job, exclude=item)
            original_status = item.status
        # Opening media, hashing the ASS and materializing a long project
        # must not exclude progress/cancel for another running export.
        job, blocker = self._checked_request(item, software=original_status == "Failed" and not keep_encoder)
        with self._condition:
            self._require_owner()
            if self._stop.is_set() or not any(row is item for row in self._jobs) or item.status != original_status:
                return False
            self._require_unique_output(item.job, exclude=item)
            if blocker:
                self._commit_edit(item, status="Failed", error=blocker, restart_error=blocker)
            else:
                self._commit_edit(item, job=job, status="Queued", error="", restart_error="", progress={})
                self._ensure_worker_locked()
                self._condition.notify_all()
        self._notify()
        return not blocker

    def remove(self, job_id: str) -> bool:
        """Forget a finished job (its output file stays where it is)."""
        with self._condition:
            self._require_owner()
            before = len(self._jobs)
            removing = next((job for job in self._jobs if job.id == job_id), None)
            remaining = [job for job in self._jobs if not (job.id == job_id and job.status in FINISHED_STATUSES | HELD_STATUSES)]
            changed = len(remaining) != before
            if changed:
                self.store.save(remaining)
                self._jobs = remaining
                self._on_success.pop(job_id, None)
        if changed:
            from .export_checkpoints import discard_pending
            discard_pending(removing.job)
            self._notify()
        return changed

    @staticmethod
    def _clearable(item):
        if item.status not in TERMINAL:
            return False
        if item.status == 'Completed' or not item.job.settings.incremental:
            return True
        return not (safe_percent(item.progress.get('completed_segments')) or item.progress.get('audio_ready') == '1')

    def clear_finished(self) -> int:
        with self._condition:
            self._require_owner()
            before = len(self._jobs)
            # A history cleanup must not throw away recoverable, undelivered work.
            discarded = [item for item in self._jobs if self._clearable(item)]
            ids = {item.id for item in discarded}
            remaining = [item for item in self._jobs if item.id not in ids]
            removed = before - len(remaining)
            if removed:
                self.store.save(remaining)
                self._jobs = remaining
        if removed:
            from .export_checkpoints import discard_pending
            for item in discarded:
                if item.status != "Completed":
                    discard_pending(item.job)
            self._notify()
        return removed

    # ------------------------------------------------------------ a foreground export handed over

    def adopt(self, job: RenderJob, cancel: threading.Event, *, duration_seconds: float | None = None,
              raster: bool = False, advanced: bool = False, progress: dict | None = None,
              on_success: Callable | None = None, run: RenderRun | None = None) -> "AdoptedRender":
        """List an export that is already running elsewhere; it reports through the handle.

        The job keeps its own worker thread; while it runs no queued job starts.
        """
        queued = _queue_entry(job, status="Rendering")
        run = run or RenderRun(cancel)
        if run.event is not cancel:
            raise ValueError("handoff requires the worker's cancellation token")
        with self._condition:
            self._require_owner()
            self._require_unique_output(job)
            self._jobs.append(queued)
            self._adopted[queued.id] = run
            self._started[queued.id] = time.monotonic()
            self._progress_meters[queued.id] = _meter(duration_seconds if duration_seconds is not None
                                                      else job.duration_seconds, raster=raster, advanced=advanced)
            if on_success is not None:
                self._on_success[queued.id] = on_success
            try:
                # Include the first progress in this checkpoint, not a second fsync.
                if progress:
                    self._update_progress(queued, progress)
                self.store.save(self._jobs)
                self._last_progress_save = time.monotonic()
            except Exception:
                self._jobs.remove(queued)
                self._adopted.pop(queued.id, None)
                self._started.pop(queued.id, None)
                self._progress_meters.pop(queued.id, None)
                self._delivery_meters.pop(queued.id, None)
                self._on_success.pop(queued.id, None)
                raise
            run.start(background=True)
        handle = AdoptedRender(self, queued.id, job.completion_metadata, context=job.export_context)
        self._notify()
        return handle

    def _report_publication(self, job_id):
        # The file is already committed. Relay the save before exposing
        # Completed to listeners, without running GUI callbacks under our lock.
        with self._condition:
            callback = self._on_success.pop(job_id, None)
        if callback is not None:
            try:
                callback()
            except Exception:
                logging.getLogger(__name__).exception("Render completion listener failed")

    def _adopted_finished(self, job_id: str, status: str, error: str = "", receipt=None, failure=None) -> None:
        if status == "Completed":
            with self._condition:
                owner = self._adopted.get(job_id)
                if owner is None:
                    return
                owner.reclaim()
            self._report_publication(job_id)
        with self._condition:
            item = next((job for job in self._jobs if job.id == job_id), None)
            run = self._adopted.pop(job_id, None)
            if run is None:
                return  # Duplicate or stale signal from a previous attempt.
            self._progress_meters.pop(job_id, None)
            self._delivery_meters.pop(job_id, None)
            self._started.pop(job_id, None)
            if item is None:
                return
            self._record_outcome(item, run, status, error)
            if item.status != "Paused":
                self._on_success.pop(job_id, None)
            if failure:
                item.job.export_context["failure"] = dict(failure)
            if status == "Completed":
                from .picture_notices import progress_fields
                item.progress = dict(item.progress, overall_percent="100", **progress_fields(receipt or {}))
                if item.job.export_context.get("output_collection_id"):
                    item.progress["film_sha256"] = (receipt or {}).get("film_sha256", "")
            self._save_worker_status()
            if self._worker_save_pending and not self._stop.is_set():
                self._ensure_worker_locked()
            self._release_if_stopped()
            self._condition.notify_all()
        self._notify()

    def completed_output_snapshot(self, job_id):
        """One immutable queue snapshot. Never traverse other projects for review."""
        with self._condition:
            for item in self._jobs:
                if item.id == job_id and item.status == "Completed" and item._snapshot is not None:
                    fields = ("output_collection_id", "project_path", "project_revision", "output_review")
                    return (item._snapshot, item.job.output_path,
                            {k: item.job.export_context.get(k) for k in fields})
        return None

    def jobs(self) -> list[QueuedRenderJob]:
        with self._condition:
            return [QueuedRenderJob.from_dict(item.to_dict()) for item in self._jobs]

    @staticmethod
    def _record_outcome(item, run, status, error):
        pausing = item.status == "Pausing"
        item.status, item.error, item.updated_at = run.finish(status), error, _now()
        # Keep the frozen job available for an explicit restart, never
        # automatically replay an incomplete export on the next launch.
        if item.status == "Cancelled" and (pausing or run.interrupted):
            item.status, item.error = ("Paused" if pausing else "Interrupted"), ""
            item.job.export_context.pop("failure", None)
        if item.status in {"Paused", "Interrupted", "Failed", "Cancelled"}:
            from .render_queue_recovery import describe_interruption
            describe_interruption(item)

    def enqueue(self, job: RenderJob, *, on_success: Callable | None = None) -> QueuedRenderJob:
        queued = self._submit(job, on_success)
        return QueuedRenderJob.from_dict(queued.to_dict())

    def enqueue_id(self, job: RenderJob, *, on_success: Callable | None = None) -> str:
        """UI needs only the ID, not another full decoded copy of the snapshot."""
        return self._submit(job, on_success).id

    def _submit(self, job, on_success):
        queued = _queue_entry(job)
        with self._condition:
            self._require_owner()
            self._require_unique_output(job)
            self.store.save([*self._jobs, queued])
            self._jobs.append(queued)
            if on_success is not None:
                self._on_success[queued.id] = on_success
            self._ensure_worker_locked()
            self._condition.notify_all()
        self._notify()
        return queued

    def position(self, job_id: str) -> int:
        """1 for the job rendering or next, 2 behind it ... 0 when finished or unknown."""
        with self._condition:
            waiting = [job.id for job in self._jobs if job.status in ACTIVE_STATUSES - {"Queued"}]
            waiting.extend(job.id for job in self._jobs if job.status == "Queued")
        return waiting.index(job_id) + 1 if job_id in waiting else 0

    def start(self) -> None:
        with self._condition:
            self._require_owner()
            self._ensure_worker_locked()
            self._condition.notify_all()

    def stop(self, *, cancel_current: bool = False, timeout: float = 5.0,
             interrupted: bool = False) -> None:
        deadline = time.monotonic() + timeout
        workers = self._request_stop(cancel_current=cancel_current, interrupted=interrupted)
        join_workers(workers, deadline)
        self._release_if_stopped()

    def _release_if_stopped(self):
        with self._condition:
            if self._stop.is_set() and not self.running and not self._adopted and self._lease is not None:
                if self._worker_save_pending:
                    self._save_worker_status()
                self._lease.close()
                self._lease = None

    def _request_stop(self, *, cancel_current, interrupted):
        with self._condition:
            self._stop.set()
            workers = [self._thread]
            if self._current_run:
                self._current_run.cancel(interrupted=interrupted)
            if cancel_current:
                for run in self._adopted.values():
                    run.cancel(interrupted=interrupted)
                    workers.append(run.worker)
            self._condition.notify_all()
            return workers

    def _ensure_worker_locked(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._work, daemon=True, name="studio-render-queue"
        )
        self._thread.start()

    def _save_worker_status(self):
        """Keep rendering if the queue file is busy. The next tick retries the latest state."""
        try:
            self.store.save(self._jobs)
            self._worker_save_pending = False
        except (OSError, ValueError, TypeError) as exc:
            if not self._worker_save_pending:
                logging.getLogger(__name__).warning("导出队列状态暂未存盘，下次重试：%s", exc)
            self._worker_save_pending = True

    def _update_progress(self, queued, payload):
        progress = {str(key): str(value) for key, value in dict(payload or {}).items()}
        progress.pop("film_sha256", None)  # only the publication receipt can set this field
        if progress.get("notice"):
            if progress.get("recovery_reason"):
                queued.progress["recovery_reason"] = progress["recovery_reason"]
            # What it had to do differently stays with the job; other remarks are for the live page.
            if progress.get("fallback"):
                said = str(queued.progress.get("fallbacks") or "").splitlines()
                if progress["notice"] not in said:
                    queued.progress = dict(queued.progress, fallbacks="\n".join([*said, progress["notice"]]))
            return
        if queued.progress.get("fallbacks"):
            progress["fallbacks"] = queued.progress["fallbacks"]
        from .export_delivery_status import DeliveryMeter, PERSIST
        for key in PERSIST:
            if key in queued.progress and key not in progress:
                progress[key] = queued.progress[key]
        if queued.id in self._started:
            if queued.id not in self._delivery_meters:
                self._delivery_meters[queued.id] = DeliveryMeter(self._started[queued.id])
            self._delivery_meters[queued.id].update(queued.job, progress, time.monotonic())
        meter = self._progress_meters.get(queued.id)
        if meter is not None:
            try:
                progress["overall_percent"] = f"{meter.update(progress)[0]:.1f}"
            except (TypeError, ValueError):
                pass
        queued.progress = progress
        queued.updated_at = _now()
        return True

    def _persist_progress(self, queued: QueuedRenderJob, payload: dict[str, str], run: RenderRun) -> None:
        with self._condition:
            if run.state != "Background" or queued.status != "Rendering" or run is not (
                    self._current_run if queued.id == self._current_id else self._adopted.get(queued.id)):
                return
            if not self._update_progress(queued, payload):
                return
            now = time.monotonic()
            if now - self._last_progress_save >= PROGRESS_SAVE_INTERVAL_S:
                # Rendering reports many times a second; the file only has to survive a crash.
                self._last_progress_save = now
                self._save_worker_status()
        self._notify()

    def _work(self) -> None:
        while not self._stop.is_set():
            with self._condition:
                if self._stop.is_set():
                    break
                queued = None if self._adopted else next(
                    (item for item in self._jobs if item.status == "Queued"), None)
                if queued is None:
                    if self._worker_save_pending:
                        self._save_worker_status()
                    self._condition.wait(timeout=1.0)
                    continue
                queued.status = "Rendering"
                queued.error = ""
                queued.updated_at = _now()
                run = self._current_run = RenderRun(threading.Event(), threading.current_thread())
                self._current_id = queued.id
                queued.job.export_context["queue_job_id"] = queued.id
                self._started[queued.id] = time.monotonic()
                self._progress_meters[queued.id] = _meter_for(queued.job, has_snapshot=queued._snapshot is not None)
                self._save_worker_status()
            self._notify()
            from .export_steps import ExportSteps, export_steps
            from .export_watch import ExportWatch
            tell = lambda payload, item=queued, owner=run: self._persist_progress(item, payload, owner)
            steps = ExportSteps(tell)

            # The encoder may finish sending progress after a retry has started.
            # Its callback borrows this attempt only, never the next loop's tell.
            def progress(payload, current=weakref.ref(steps), notify=weakref.ref(tell)):
                live, send = current(), notify()
                if live is not None and send is not None:
                    send(live.observe(payload))

            watch = ExportWatch(steps, threading.current_thread(), queued.job.output_path, run=run).start()
            try:
                queued.job.completion_metadata['requested_started_monotonic'] = time.monotonic()
                if queued._snapshot is not None:
                    queued.job.export_project_data = json.loads(queued._snapshot.encoded)
                runner = self.runner
                advanced = False
                if queued.job.export_project_data and runner is run_render_job:
                    from ..projects.studio_project import SubtitleProject
                    from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
                    project = SubtitleProject.from_dict(queued.job.export_project_data)
                    start = (queued.job.start_seconds or 0)*1000
                    end = start+(queued.job.duration_seconds or 0)*1000
                    if queued.job.export_context.get('advanced_display') or project_requires_advanced(project,start_ms=start,end_ms=end):
                        advanced = True
                        runner = lambda ffmpeg, job, **kwargs: AdvancedRendererBackend().render(project,ffmpeg,job,**kwargs)
                if self.runner is run_render_job and queued.job.export_context.get('studio_engine_v2'):
                    from functools import partial
                    from .smart_render import render_studio_job
                    runner = partial(render_studio_job, runner=runner, advanced=advanced)
                run.start(background=True)
                if run.event.is_set():
                    raise InterruptedError("render cancelled")
                with export_steps(steps):
                    runner(
                        self.ffmpeg_path,
                        queued.job,
                        progress=progress,
                        cancelled=run,
                    )
            except Exception as exc:
                from .cuda_drain import DrainTimeout
                cancelled_cleanly = run.event.is_set() and not isinstance(exc, DrainTimeout)
                status, error = ("Cancelled", "") if cancelled_cleanly else ("Failed", str(exc))
            else:
                status, error = "Completed", ""
            finally:
                watch.close()
            run.reclaim()
            if status == "Completed":
                self._report_publication(queued.id)
            project = runner = None         # this thread waits here for the next job, perhaps for hours
            if queued._snapshot is not None:
                queued.job.export_project_data = None
            with self._condition:
                self._record_outcome(queued, run, status, error)
                if status == "Completed":
                    from .picture_notices import progress_fields
                    queued.progress = dict(queued.progress, overall_percent="100", **progress_fields(queued.job.completion_metadata))
                    if queued.job.export_context.get("output_collection_id"):
                        queued.progress["film_sha256"] = queued.job.completion_metadata.get("film_sha256", "")
                self._current_run = None
                self._current_id = ""
                self._progress_meters.pop(queued.id, None)
                self._delivery_meters.pop(queued.id, None)
                self._started.pop(queued.id, None)
                self._save_worker_status()
                if queued.status != "Paused":
                    self._on_success.pop(queued.id, None)
            self._notify()
            # The queue, not this idle thread's last progress handler, owns the
            # frozen snapshot until a user removes the row or requests a retry.
            del watch, steps, tell, run, queued

        # A bounded shutdown may have returned before the last worker
        # reported its outcome. Release ownership only after the last write.
        with self._condition:
            self._thread = None
            self._release_if_stopped()


class AdoptedRender:
    """The handle a handed-over foreground export reports through (any thread)."""

    def __init__(self, queue: StudioRenderQueue, job_id: str, receipt=None, context=None) -> None:
        self.queue, self.id, self.receipt, self.context = queue, job_id, receipt, context

    def progress(self, payload: dict) -> None:
        with self.queue._condition:
            item = next((job for job in self.queue._jobs if job.id == self.id), None)
            run = self.queue._adopted.get(self.id)
        if item is not None and run is not None:
            self.queue._persist_progress(item, payload, run)

    def succeeded(self) -> None:
        self.queue._adopted_finished(self.id, "Completed", receipt=self.receipt)

    def failed(self, error: str) -> None:
        self.queue._adopted_finished(self.id, "Failed", str(error), failure=(self.context or {}).get("failure"))

    def cancelled(self) -> None:
        self.queue._adopted_finished(self.id, "Cancelled")

    def deliver(self, kind: str, payload=None) -> None:
        """The export page's worker events (progress / success / cancelled / failure)."""
        if kind == "progress":
            self.progress(dict(payload or {}))
        elif kind == "success":
            self.succeeded()
        elif kind == "cancelled":
            self.cancelled()
        elif kind == "failure":
            self.failed(str(payload or "").split("\n\n", 1)[0])  # the stack is already in the trace


def _software_retry(job: RenderJob) -> RenderJob | None:
    """The same export with the processor's encoder, when the graphics card's encoder failed or hung."""
    failure = (job.export_context or {}).get("failure") or {}
    encoder = str(failure.get("encoder") or "")
    if not failure.get("retry_cpu") or job.settings.encoder not in {"auto", encoder}:
        return None
    from dataclasses import replace
    from .studio_render import render_fallback_job
    found = render_fallback_job(replace(job, settings=replace(job.settings, encoder=encoder)), RuntimeError(encoder))
    return found[0] if found else None


def _meter(duration_seconds, *, raster=False, advanced=False):
    from .export_progress import ExportProgress
    return ExportProgress(float(duration_seconds or 0.0) or 1.0, raster=raster, advanced=advanced)


def _meter_for(job: RenderJob, *, has_snapshot=False):
    """An overall-percent meter shaped like the job's stages (approximate for queued jobs)."""
    plan = job.export_context.get('queue_progress_plan')
    if isinstance(plan, dict):
        from .export_progress import ExportProgress
        return ExportProgress(float(job.duration_seconds or 0) or 1.,
                              **{k: bool(plan.get(k)) for k in ('raster', 'advanced', 'static_advanced')})
    raster = bool(job.video_graph) and not getattr(job.settings, "output_kind", "video") == "audio"
    return _meter(job.duration_seconds, raster=raster, advanced=bool((has_snapshot or job.export_project_data) and raster))


_QUEUE: StudioRenderQueue | None = None
_QUEUE_LOCK = threading.Lock()
_CREATED_CALLBACKS: list[Callable[[StudioRenderQueue], None]] = []
_PAGE_WORKERS: set[RenderRun] = set()
_PAGE_LOCK = threading.Lock()


def install_render_shutdown(app):
    if not getattr(app, "_render_shutdown_installed", False):
        app.aboutToQuit.connect(shutdown_renders)
        app._render_shutdown_installed = True


def track_page_worker(run, active=True):
    # A page can be destroyed before the worker reports its outcome.
    with _PAGE_LOCK:
        if active:
            _PAGE_WORKERS.add(run)
        else:
            _PAGE_WORKERS.discard(run)


def shutdown_renders():
    from .studio_render import cancel_encoder_scans
    deadline = time.monotonic() + 5.
    scans = cancel_encoder_scans()
    # Stop dequeueing before marking an interrupted attempt resumable.
    queue = existing_render_queue()
    workers = queue._request_stop(cancel_current=True, interrupted=True) if queue is not None else []
    with _PAGE_LOCK:
        runs = list(_PAGE_WORKERS)
    for run in runs:
        run.cancel(interrupted=True)
        workers.append(run.worker)
    join_workers([*workers, *scans], deadline)
    if any(scan.is_alive() for scan in scans):
        logging.getLogger(__name__).error("Encoder discovery exceeded the render shutdown deadline")
    if queue is not None:
        queue._release_if_stopped()


def on_queue_created(callback: Callable[[StudioRenderQueue], None]) -> None:
    """``callback(queue)`` each time the app's queue is made, on the thread that made it."""
    if callback not in _CREATED_CALLBACKS:
        _CREATED_CALLBACKS.append(callback)


def get_render_queue(ffmpeg_path: str | os.PathLike[str], *, start: bool = True) -> StudioRenderQueue:
    """The app's one queue. ``start=False`` lists last session's jobs without resuming them."""
    global _QUEUE
    resolved = str(Path(ffmpeg_path).resolve())
    created = None
    with _QUEUE_LOCK:
        if _QUEUE is None:
            _QUEUE = created = StudioRenderQueue(resolved)
        elif _QUEUE.ffmpeg_path != resolved:
            if _QUEUE.unfinished_count():
                raise RuntimeError("请等现有压制任务结束后再切换 FFmpeg。")
            _QUEUE.ffmpeg_path = resolved
        queue = _QUEUE
    if created is not None:
        # Before it starts, so a watcher sees which jobs were already listed.
        for callback in list(_CREATED_CALLBACKS):
            try:
                callback(created)
            except Exception:
                logging.getLogger(__name__).exception("Render queue watcher failed")
    if start:
        queue.start()
    return queue


def existing_render_queue() -> StudioRenderQueue | None:
    return _QUEUE
