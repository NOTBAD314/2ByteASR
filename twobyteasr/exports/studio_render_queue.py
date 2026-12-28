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
from copy import deepcopy
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ..storage.half_characters import AS_JSON
from ..projects.studio_project import studio_data_root
from .studio_render import RenderJob, RenderSettings, run_render_job


QUEUE_SCHEMA_VERSION = 1
QUEUE_STATUSES = {"Queued", "Rendering", "Completed", "Failed", "Cancelled"}
FINISHED_STATUSES = frozenset({"Completed", "Failed", "Cancelled"})
PROGRESS_SAVE_INTERVAL_S = 1.0   # progress is kept in memory; the file gets it at most this often


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _apart(value):
    """A copy of what a job notes about itself, while the thread that renders it may add to it.

    Walking the original then fails with "dictionary changed size during iteration".
    ``copy`` takes each level in one go."""
    if isinstance(value, dict):
        return {key: _apart(item) for key, item in value.copy().items()}
    if type(value) in (list, tuple):
        return type(value)([_apart(item) for item in tuple(value)])
    return value


def _frozen(job: RenderJob) -> RenderJob:
    """The job without what belongs to the page or to one run (callbacks, receipts): never kept in the queue."""
    return replace(job, preview_callback=None, preview_url='', completion_metadata={},
                   completion_preview_path='', export_context=_apart(job.export_context))


@dataclass
class QueuedRenderJob:
    job: RenderJob
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    status: str = "Queued"
    progress: dict[str, str] = field(default_factory=dict)
    error: str = ""
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict:
        # Completion UI receipts are ephemeral, never part of the queue contract.
        job = asdict(replace(self.job, completion_metadata={}, preview_callback=None,
                             export_context=_apart(self.job.export_context)))
        job.pop('completion_preview_path', None)
        job.pop('completion_metadata', None)
        job.pop('preview_callback', None)
        settings=asdict(self.job.settings)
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

    @classmethod
    def from_dict(cls, payload: dict) -> "QueuedRenderJob":
        job_payload = dict(payload["job"])
        job_payload["settings"] = RenderSettings(**dict(job_payload.get("settings", {})))
        status = str(payload.get("status") or "Queued")
        if status not in QUEUE_STATUSES:
            status = "Failed"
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

    def load(self, *, recover: bool = True) -> list[QueuedRenderJob]:
        with self._lock:
            if not self.path.is_file():
                return []
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8-sig"))
                if int(payload.get("schema_version", 0)) != QUEUE_SCHEMA_VERSION:
                    raise ValueError("unsupported render queue schema")
                jobs = [QueuedRenderJob.from_dict(item) for item in payload.get("jobs", [])]
            except (OSError, ValueError, TypeError, KeyError) as exc:
                raise RuntimeError(f"could not read render queue: {exc}") from exc
            changed = False
            if recover:
                for item in jobs:
                    if item.status == "Rendering":
                        item.status = "Queued"
                        item.error = "Recovered after an interrupted application session"
                        item.updated_at = _now()
                        changed = True
            if changed:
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
                with os.fdopen(descriptor, "w", encoding="utf-8", errors=AS_JSON, newline="\n") as stream:
                    json.dump(
                        {
                            "schema_version": QUEUE_SCHEMA_VERSION,
                            "jobs": [item.to_dict() for item in jobs],
                        },
                        stream,
                        ensure_ascii=False,
                        indent=2,
                    )
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                from ..storage.atomic_files import replace_atomic
                replace_atomic(temporary, self.path)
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
        self._cancel_current = threading.Event()
        self._thread: threading.Thread | None = None
        self._jobs = self.store.load(recover=True)
        self._on_success: dict[str, Callable] = {}
        self._current_id = ""
        self._adopted: dict[str, threading.Event] = {}     # id -> the foreground run's cancel event
        self._progress_meters: dict[str, object] = {}
        self._started: dict[str, float] = {}
        self._last_progress_save = 0.0
        self._worker_save_pending = False
        self._listeners: list[Callable[[], None]] = []

    # ------------------------------------------------------------ listeners and summaries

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

    def summaries(self) -> list[dict]:
        """What a queue panel shows, without copying each job's frozen project."""
        from .picture_notices import frame_count
        now = time.monotonic()
        with self._condition:
            rows = []
            for item in self._jobs:
                progress = dict(item.progress)
                started = self._started.get(item.id)
                rows.append({
                    "id": item.id, "status": item.status, "error": item.error,
                    "output_path": item.job.output_path,
                    "output_kind": getattr(item.job.settings, "output_kind", "video") or "video",
                    "percent": float(progress.get("overall_percent") or 0.0),
                    "stage": progress.get("stage", ""),
                    "elapsed_seconds": (now - started) if started is not None and item.status == "Rendering" else None,
                    "picture_fallback_frames": frame_count(progress.get("picture_fallback_frames")),
                    "puppet_fallback_frames": frame_count(progress.get("puppet_fallback_frames")),
                    "hdr_8bit": progress.get("hdr_8bit") == "1",
                    "fallbacks": [line for line in str(progress.get("fallbacks") or "").splitlines() if line],
                    "retry_cpu": item.status == "Failed" and bool(_software_retry(item.job)),
                    "adopted": item.id in self._adopted,
                    "created_at": item.created_at, "updated_at": item.updated_at,
                })
            return rows

    def unfinished_count(self) -> int:
        with self._condition:
            return sum(item.status in {"Queued", "Rendering"} for item in self._jobs)

    # ------------------------------------------------------------ editing the queue

    def cancel(self, job_id: str) -> bool:
        """A waiting job is dropped; the running one stops safely (no file is published)."""
        with self._condition:
            item = next((job for job in self._jobs if job.id == job_id), None)
            if item is None or item.status in FINISHED_STATUSES:
                return False
            if item.status == "Queued":
                item.status, item.error, item.updated_at = "Cancelled", "", _now()
                self._on_success.pop(item.id, None)
                self.store.save(self._jobs)
            elif item.id in self._adopted:
                self._adopted[item.id].set()
            elif item.id == self._current_id:
                self._cancel_current.set()
            self._condition.notify_all()
        self._notify()
        return True

    def retry(self, job_id: str) -> bool:
        with self._condition:
            item = next((job for job in self._jobs if job.id == job_id), None)
            if item is None or item.status not in {"Failed", "Cancelled"}:
                return False
            # 2026-12-12: a graphics card that failed or hung once would only do it again.
            item.job = _software_retry(item.job) or item.job
            (item.job.export_context or {}).pop("failure", None)
            item.status, item.error, item.progress, item.updated_at = "Queued", "", {}, _now()
            self.store.save(self._jobs)
            self._ensure_worker_locked()
            self._condition.notify_all()
        self._notify()
        return True

    def remove(self, job_id: str) -> bool:
        """Forget a finished job (its output file stays where it is)."""
        with self._condition:
            before = len(self._jobs)
            self._jobs = [job for job in self._jobs if not (job.id == job_id and job.status in FINISHED_STATUSES)]
            changed = len(self._jobs) != before
            if changed:
                self.store.save(self._jobs)
        if changed:
            self._notify()
        return changed

    def clear_finished(self) -> int:
        with self._condition:
            before = len(self._jobs)
            self._jobs = [job for job in self._jobs if job.status not in FINISHED_STATUSES]
            removed = before - len(self._jobs)
            if removed:
                self.store.save(self._jobs)
        if removed:
            self._notify()
        return removed

    def _add_locked(self, queued: QueuedRenderJob) -> None:
        """List a new job. When the queue file cannot be written the caller is told, and it is not listed either."""
        self._jobs.append(queued)
        try:
            self.store.save(self._jobs)
        except BaseException:
            self._jobs.pop()
            raise

    # ------------------------------------------------------------ a foreground export handed over

    def adopt(self, job: RenderJob, cancel: threading.Event, *, duration_seconds: float | None = None,
              raster: bool = False, advanced: bool = False, progress: dict | None = None,
              on_success: Callable | None = None) -> "AdoptedRender":
        """List an export that is already running elsewhere; it reports through the handle.

        The job keeps its own worker thread; while it runs no queued job starts.
        """
        queued = QueuedRenderJob(job=deepcopy(_frozen(job)), status="Rendering")
        with self._condition:
            self._add_locked(queued)
            self._adopted[queued.id] = cancel
            self._started[queued.id] = time.monotonic()
            self._progress_meters[queued.id] = _meter(duration_seconds if duration_seconds is not None
                                                      else job.duration_seconds, raster=raster, advanced=advanced)
            if on_success is not None:
                self._on_success[queued.id] = on_success
        handle = AdoptedRender(self, queued.id, job.completion_metadata, context=job.export_context)
        if progress:
            handle.progress(progress)
        self._notify()
        return handle

    def _adopted_finished(self, job_id: str, status: str, error: str = "", receipt=None, failure=None) -> None:
        with self._condition:
            item = next((job for job in self._jobs if job.id == job_id), None)
            self._adopted.pop(job_id, None)
            self._progress_meters.pop(job_id, None)
            self._started.pop(job_id, None)
            callback = self._on_success.pop(job_id, None)
            if item is None:
                return
            item.status, item.error, item.updated_at = status, error, _now()
            if failure:
                item.job.export_context["failure"] = dict(failure)
            if status == "Completed":
                from .picture_notices import progress_fields
                item.progress = dict(item.progress, overall_percent="100", **progress_fields(receipt or {}))
            self._save_worker_status()
            if self._worker_save_pending:
                self._ensure_worker_locked()
            self._condition.notify_all()
        self._notify()
        if callback is not None and status == "Completed":
            try:
                callback()
            except Exception:
                logging.getLogger(__name__).exception("Render completion listener failed")

    def jobs(self) -> list[QueuedRenderJob]:
        with self._condition:
            return [QueuedRenderJob.from_dict(item.to_dict()) for item in self._jobs]

    def enqueue(self, job: RenderJob, *, on_success: Callable | None = None) -> QueuedRenderJob:
        # QObject-bound preview callbacks cannot be deep-copied or persisted.
        queued = QueuedRenderJob(job=deepcopy(_frozen(job)))
        with self._condition:
            self._add_locked(queued)
            if on_success is not None:
                self._on_success[queued.id] = on_success
            self._ensure_worker_locked()
            self._condition.notify_all()
        self._notify()
        return QueuedRenderJob.from_dict(queued.to_dict())

    def position(self, job_id: str) -> int:
        """1 for the job rendering or next, 2 behind it ... 0 when finished or unknown."""
        with self._condition:
            waiting = [job.id for job in self._jobs if job.status in {"Queued", "Rendering"}]
        return waiting.index(job_id) + 1 if job_id in waiting else 0

    def start(self) -> None:
        with self._condition:
            self._ensure_worker_locked()
            self._condition.notify_all()

    def stop(self, *, cancel_current: bool = False, timeout: float = 5.0) -> None:
        self._stop.set()
        if cancel_current:
            self._cancel_current.set()
        with self._condition:
            self._condition.notify_all()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=timeout)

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
        except OSError as exc:
            if not self._worker_save_pending:
                logging.getLogger(__name__).warning("导出队列状态暂未存盘，下次重试：%s", exc)
            self._worker_save_pending = True

    def _persist_progress(self, queued: QueuedRenderJob, payload: dict[str, str]) -> None:
        with self._condition:
            progress = {str(key): str(value) for key, value in dict(payload or {}).items()}
            if progress.get("notice"):
                # What it had to do differently stays with the job; other remarks are for the live page.
                if progress.get("fallback"):
                    said = str(queued.progress.get("fallbacks") or "").splitlines()
                    if progress["notice"] not in said:
                        queued.progress = dict(queued.progress, fallbacks="\n".join([*said, progress["notice"]]))
                return
            if queued.progress.get("fallbacks"):
                progress["fallbacks"] = queued.progress["fallbacks"]
            meter = self._progress_meters.get(queued.id)
            if meter is not None:
                try:
                    progress["overall_percent"] = f"{meter.update(progress)[0]:.1f}"
                except (TypeError, ValueError):
                    pass
            queued.progress = progress
            queued.updated_at = _now()
            now = time.monotonic()
            if now - self._last_progress_save >= PROGRESS_SAVE_INTERVAL_S:
                # Rendering reports many times a second; the file only has to survive a crash.
                self._last_progress_save = now
                self._save_worker_status()
        self._notify()

    def _work(self) -> None:
        while not self._stop.is_set():
            with self._condition:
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
                self._cancel_current.clear()
                self._current_id = queued.id
                queued.job.export_context["queue_job_id"] = queued.id
                self._started[queued.id] = time.monotonic()
                self._progress_meters[queued.id] = _meter_for(queued.job)
                self._save_worker_status()
            self._notify()
            try:
                queued.job.completion_metadata['requested_started_monotonic'] = time.monotonic()
                runner = self.runner
                if queued.job.export_project_data and runner is run_render_job:
                    from ..projects.studio_project import SubtitleProject
                    from ..rendering.advanced_renderer import AdvancedRendererBackend, project_requires_advanced
                    project = SubtitleProject.from_dict(queued.job.export_project_data)
                    start = (queued.job.start_seconds or 0)*1000
                    end = start+(queued.job.duration_seconds or 0)*1000
                    if project_requires_advanced(project,start_ms=start,end_ms=end):
                        runner = lambda ffmpeg, job, **kwargs: AdvancedRendererBackend().render(project,ffmpeg,job,**kwargs)
                runner(
                    self.ffmpeg_path,
                    queued.job,
                    progress=lambda payload: self._persist_progress(queued, payload),
                    cancelled=lambda: self._stop.is_set() or self._cancel_current.is_set(),
                )
            except InterruptedError:
                queued.status = "Cancelled"
                queued.error = ""
            except Exception as exc:
                queued.status = "Cancelled" if self._cancel_current.is_set() else "Failed"
                queued.error = "" if queued.status == "Cancelled" else str(exc)
            else:
                queued.status = "Completed"
                queued.error = ""
                from .picture_notices import progress_fields
                queued.progress = dict(queued.progress, overall_percent="100", **progress_fields(queued.job.completion_metadata))
            queued.updated_at = _now()
            with self._condition:
                self._current_id = ""
                self._progress_meters.pop(queued.id, None)
                self._started.pop(queued.id, None)
                self._save_worker_status()
                callback = self._on_success.pop(queued.id, None)
            self._notify()
            if callback is not None and queued.status == "Completed":
                try:
                    callback()
                except Exception:
                    logging.getLogger(__name__).exception("Render completion listener failed")


class AdoptedRender:
    """The handle a handed-over foreground export reports through (any thread)."""

    def __init__(self, queue: StudioRenderQueue, job_id: str, receipt=None, context=None) -> None:
        self.queue, self.id, self.receipt, self.context = queue, job_id, receipt, context

    def progress(self, payload: dict) -> None:
        with self.queue._condition:
            item = next((job for job in self.queue._jobs if job.id == self.id), None)
        if item is not None and item.status == "Rendering":
            self.queue._persist_progress(item, payload)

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
    from .studio_render import render_fallback_job
    found = render_fallback_job(replace(job, settings=replace(job.settings, encoder=encoder)), RuntimeError(encoder))
    return found[0] if found else None


def _meter(duration_seconds, *, raster=False, advanced=False):
    from .export_progress import ExportProgress
    return ExportProgress(float(duration_seconds or 0.0) or 1.0, raster=raster, advanced=advanced)


def _meter_for(job: RenderJob):
    """An overall-percent meter shaped like the job's stages (approximate for queued jobs)."""
    raster = bool(job.video_graph) and not getattr(job.settings, "output_kind", "video") == "audio"
    return _meter(job.duration_seconds, raster=raster, advanced=bool(job.export_project_data and raster))


_QUEUE: StudioRenderQueue | None = None
_QUEUE_LOCK = threading.Lock()
_CREATED_CALLBACKS: list[Callable[[StudioRenderQueue], None]] = []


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
        if _QUEUE is None or _QUEUE.ffmpeg_path != resolved:
            if _QUEUE is not None:
                _QUEUE.stop(timeout=1.0)
            _QUEUE = created = StudioRenderQueue(resolved)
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
