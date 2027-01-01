"""One engine for --batch and the desktop. Durable stage transitions precede work."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import threading
import time
import uuid

from ..recognition.service import CancellationToken, CancelledError
from ..recognition.task_journal import FileLease, TaskBusy
from . import native_asr, native_export, postprocess
from .profile import automation_root
from .publication import discard_incomplete_stage, finish_publication, staging
from .queue_store import TERMINAL, artifacts_valid, content_hash, file_stamp, resource_key
from .report import item_report, reason, write_report


class BatchControl(CancellationToken):
    """Pause at safe boundaries. Cancellation reaches in-flight native workers as well."""

    def __init__(self):
        super().__init__()
        self.paused = threading.Event()

    def pause(self):
        self.paused.set()

    def resume(self):
        self.paused.clear()

    def is_set(self):
        return self.is_cancelled

    def check(self):
        self.raise_if_cancelled()
        while self.paused.is_set():
            self.wait(.1)


@contextmanager
def _slot(path, control):
    while True:
        control.check()
        try:
            lease = FileLease(path).acquire()
            break
        except TaskBusy:
            control.wait(.1)
    try:
        yield
    finally:
        lease.close()


def _complete(item, formats):
    return all(artifacts_valid(item, k) for k in ("project", *formats))


class BatchRunner:
    def __init__(self, store, *, control=None, emit=None):
        self.store = store
        self.control = control or BatchControl()
        self.emit = emit or (lambda event: None)
        self._event_lock = threading.Lock()
        self.budget_blocked = threading.Event()

    def event(self, kind, **values):
        with self._event_lock:
            self.emit(dict(event=kind, queue_id=self.store.id, **values))

    def _state(self, item, state, **detail):
        item.state = state
        if hasattr(item, "_started"):
            item.elapsed_seconds = round(item._previous + time.monotonic() - item._started, 3)
        self.store.save(item)
        self.event("item", **item_report(item), **detail)

    def _progress(self, item):
        last = [0.]

        def progress(label, done=0, total=0):
            stamp = time.monotonic()
            if stamp - last[0] > .2 or (total and done == total):
                last[0] = stamp
                self.event("progress", index=item.index, state=item.state, label=reason(label),
                           completed=done, total=total)
        return progress

    def _stages(self, item, input_stamp):
        store, control = self.store, self.control
        progress = self._progress(item)
        heavy = automation_root() / "recognition-or-render.lock"
        discard_incomplete_stage(store, item)
        finish_publication(store, item)
        for key, files in item.receipts.items():
            if any(Path(path).exists() and file_stamp(Path(path)) != stamp for path, stamp in files.items()):
                raise ValueError(f"{key} 已在队列外修改，保留文件，请另建队列")
        if not artifacts_valid(item, "project"):
            if store.profile.translation == "text-ai" and store.max_cost_usd is not None:
                raise native_asr.BudgetExceeded("预算熔断。无法保证文字 AI 的美元费用上限，未发送字幕")
            if item.raw_project:
                if file_stamp(Path(item.raw_project)) != item.raw_stamp:
                    raise ValueError("识别工程已改动，保留原件，请另建队列")
            else:
                with _slot(heavy, control):
                    item.job_id = item.job_id or uuid.uuid4().hex
                    self._state(item, "recognizing")
                    control.raise_if_cancelled()
                    self._unchanged(item, input_stamp)
                    path = native_asr.recognize(store, item, control, progress)
                    self._unchanged(item, input_stamp)
                    item.raw_project, item.raw_stamp = str(path), file_stamp(path)
                    store.save(item)
            with _slot(heavy, control):
                self._state(item, "postprocessing")
                control.raise_if_cancelled()
                with staging(store, item, "project", control) as stage:
                    postprocess.postprocess(store, item, stage, control, progress)
                    self._unchanged(item, input_stamp)
        for kind in store.profile.exports:
            if artifacts_valid(item, kind):
                continue
            control.check()
            self._state(item, "exporting", target=kind)
            control.check()
            self._unchanged(item, input_stamp)
            with staging(store, item, kind, control) as stage:
                if kind == "video":
                    with _slot(heavy, control):
                        native_export.export(store, item, kind, stage, control, progress)
                else:
                    native_export.export(store, item, kind, stage, control, progress)
                self._unchanged(item, input_stamp)
        if not _complete(item, store.profile.exports):
            raise RuntimeError("输出清单不完整，请继续队列补齐")

    @staticmethod
    def _unchanged(item, stamp):
        if file_stamp(Path(item.source)) != stamp:
            raise ValueError("运行中素材发生变化，停止发布，请另建队列")

    def _process(self, item):
        store, control = self.store, self.control
        if control.is_cancelled:
            return
        if item.superseded or (item.state in TERMINAL and _complete(item, store.profile.exports)
                and (not item.reused_source or self._reuse_exists(item))):
            self.event("item", **item_report(item), restored=True)
            return
        if item.state == "skipped":
            item.outputs, item.receipts, item.skip_reason, item.reused_source = {}, {}, "", ""
        item._started, item._previous = time.monotonic(), item.elapsed_seconds
        final = "failed"
        item.error, item.failed_stage = "", ""
        try:
            control.check()
            if resource_key(store.profile) != store.resource_key:
                raise ValueError("系列或导出预设已改变，请恢复原预设或另建队列")
            source = Path(item.source)
            stamp = file_stamp(source)
            if store.watch and not item.job_id and item.input_stamp and item.input_stamp != stamp:
                item.skip_reason = "入队后文件继续写入，等待重新稳定后再加入"
                item.superseded = True
                final = "skipped"
                return
            self.event("progress", index=item.index, state="pending", label="核对素材", completed=0, total=0)
            digest = content_hash(source, control.check)
            if item.digest and item.digest != digest:
                raise ValueError("素材内容已变更，不沿用旧断点，请另建队列")
            item.digest, item.input_stamp = digest, stamp
            if not item.planned:
                with self._event_lock:
                    store.replan(item)
            store.save(item)
            # Identical inputs in concurrent queues cannot both miss the completion receipt.
            with _slot(store.cache_key(item).with_suffix(".lock"), control):
                if not item.raw_project and not item.publishing and not item.outputs:
                    prior = store.previous(item, control.check)
                    if prior:
                        item.paid_pending = False
                        for key in ("outputs", "receipts", "cue_count", "low_confidence",
                                    "needs_review", "review_cue_id", "engine", "fallbacks"):
                            setattr(item, key, getattr(prior, key))
                        item.skip_reason = "内容、配方与已完成的输出清单一致"
                        item.reused_source = prior.source
                        final = "skipped"
                        return
                for retry in range(store.profile.retries + 1):
                    control.check()
                    item.attempts += 1
                    try:
                        self._stages(item, stamp)
                        break
                    except (CancelledError, native_asr.BudgetExceeded):
                        raise
                    except Exception as exc:
                        control.raise_if_cancelled()
                        if retry >= store.profile.retries or item.paid_pending:
                            raise
                        self.event("retry", index=item.index, error=reason(exc), attempt=item.attempts + 1)
                        control.wait(min(.5 * 2 ** retry, 5))
                final = "done"
                item.state = final
                store.save(item)
                try:
                    store.remember(item)
                except OSError as exc:
                    item.notes.append("跨队列去重登记失败 " + reason(exc))
        except Exception as exc:
            item.failed_stage = item.state
            if control.is_cancelled or isinstance(exc, CancelledError):
                final, item.error = "pending", "已取消，保留完成的阶段"
            else:
                if isinstance(exc, native_asr.BudgetExceeded):
                    self.budget_blocked.set()
                item.error = reason(exc) or type(exc).__name__
        finally:
            self._state(item, final)

    def _reuse_exists(self, item):
        try:
            return content_hash(Path(item.reused_source), self.control.check) == item.digest
        except (OSError, ValueError, CancelledError):
            return False

    def _process_items(self, items):
        if self.store.profile.max_concurrency == 1:
            for item in items:
                if self.control.is_cancelled:
                    break
                self._process(item)
        else:
            with ThreadPoolExecutor(max_workers=self.store.profile.max_concurrency,
                                    thread_name_prefix="batch-item") as pool:
                for _ in pool.map(self._process, items):
                    pass

    def run(self, *, only=None, watcher=None, max_cost_usd=None):
        """An optional watcher yields stable paths. An empty poll never starts an old failure again."""
        with self.store.lease():
            # Another process may have tightened this queue's cap since the panel opened.
            self.store = type(self.store).open(self.store.directory)
            if self.store.profile.translation == "hy-mt3" and not self.store.local_model:
                from ..local_models.local_translation import chosen
                from .queue_store import local_model_key
                self.store.local_model = local_model_key(chosen())
                if self.store.local_model:
                    self.store.save_spec()
            if max_cost_usd is not None:
                import math
                if not math.isfinite(max_cost_usd) or max_cost_usd < 0:
                    raise ValueError("费用上限应为非负有限数值")
                limit = self.store.max_cost_usd
                self.store.max_cost_usd = min(limit, max_cost_usd) if limit is not None else max_cost_usd
                self.store.save_spec()
            items = self.store.items()
            if only is not None:
                items = [item for item in items if item.index == only]
                if not items:
                    raise ValueError("队列中没有指定的条目")
            self.event("queue", directory=str(self.store.directory), total=len(items))
            try:
                self._process_items(items)
                if watcher is not None and not self.budget_blocked.is_set():
                    write_report(self.store)
                    for paths in watcher:
                        self.control.check()
                        added = self.store.append(paths, self.control.check)
                        self._process_items(added)
                        write_report(self.store)
                        if self.budget_blocked.is_set():
                            break
            except CancelledError:
                self.control.cancel()
            finally:
                report = write_report(self.store, cancelled=self.control.is_cancelled)
                self.event("report", path=str(self.store.directory / "batch-report.json"),
                           counts=report["counts"], cancelled=self.control.is_cancelled,
                           budget_blocked=self.budget_blocked.is_set())
            return report
