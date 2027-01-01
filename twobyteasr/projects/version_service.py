"""Studio integration. Freeze on Qt, resolve and archive off the event loop."""
import logging
import os
import time
from collections import OrderedDict, deque
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from queue import SimpleQueue
from threading import BoundedSemaphore, Condition, current_thread, main_thread

from .version_vault import Vault, AUTO, FORMAL, mirror

_writer = ThreadPoolExecutor(1, "project-version")
_replica = ThreadPoolExecutor(1, "version-mirror")
_slots = BoundedSemaphore(5)
alerts = SimpleQueue()
active = False


def failure(error):
    logging.getLogger(__name__).warning("版本备份失败: %s",error)
    alerts.put(str(error))


def _deliver(vault, key, folder):
    """Only an acknowledged external commit releases the persistent prune hold."""
    try:
        if vault.options()['external'] != folder:
            return
        mirror(vault, key, folder)
    except Exception as error:
        failure(f"本机版本已保护，外部备份未完成：{error}")


def retry_mirrors(vault):
    folder = vault.options()['external']
    if not folder:
        return
    for key, target in vault.pending_mirrors().items():
        # Changing a destination does not authorize sending old work elsewhere.
        if target == folder:
            _deliver(vault, key, folder)


def schedule_retry(vault):
    return _replica.submit(retry_mirrors, vault)


def _native_queue():
    return (os.environ.get("TWOBYTEASR_MEDIA_RUNTIME") == "1"
            or os.environ.get("TWOBYTEASR_NATIVE_TIMELINE") == "1")


class _CutTitle(str):
    """Mark an automatic cut without relying on translated display text."""


_PUBLISHED_WAIT_SECONDS = 2.0


class _SnapshotQueue:
    """Ordinary work shares the original five reservations.

    Only the newest *waiting* cut in an uninterrupted burst can be replaced.
    A save, manual snapshot or different editor is a barrier. Keep one drain
    on the executor so superseded captures cannot accumulate as work items.
    """

    def __init__(self):
        self.lock = Condition()
        self.publishers = deque()
        self.reserve = BoundedSemaphore(1)
        self.worker = None
        self.pending = OrderedDict()
        self.tail = None
        self.running = False

    def barrier(self):
        with self.lock:
            self.tail = None

    def release(self, slots):
        with self.lock:
            slots.release()
            self.lock.notify_all()

    def _reserve(self, published):
        """Called under the condition. A published file is already durable.

        Background save threads wait in admission order, without holding the
        queue lock. Never block Qt or the consumer itself. One extra place is
        reserved exclusively for a synchronous or timed-out publication.
        """
        slots = _slots
        if not self.publishers and slots.acquire(blocking=False):
            return slots
        if not published:
            return None
        if current_thread() not in (main_thread(), self.worker):
            if len(self.publishers) >= 5:
                return None
            token = object()
            self.publishers.append(token)
            try:
                if self.lock.wait_for(
                    lambda: self.publishers[0] is token and slots.acquire(blocking=False),
                    timeout=_PUBLISHED_WAIT_SECONDS,
                ):
                    return slots
                if self.publishers[0] is not token:
                    return None
            finally:
                self.publishers.remove(token)
                self.lock.notify_all()
        elif self.publishers:
            return None
        return self.reserve if self.reserve.acquire(blocking=False) else None

    def submit(self, run, cut, published):
        future = Future()
        future.add_done_callback(self._cancel)
        previous = drain = None
        with self.lock:
            # Even an unsuccessful admission ends the preceding burst.
            # In particular a later cut cannot jump over a published save.
            tail, self.tail = self.tail, None
            if cut is not None and tail is not None and self.pending[tail][0] == cut:
                previous = self.pending.pop(tail)
                slots = previous[2]
            else:
                slots = self._reserve(published)
                if slots is None:
                    return None
            self.pending[future] = cut, run, slots
            self.tail = future if cut is not None else None
            if not self.running:
                try:
                    drain = _writer.submit(self._drain)
                except Exception:
                    self.pending.pop(future)
                    self.tail = None
                    self.release(slots)
                    raise
                self.running = True
        if drain is not None:
            drain.add_done_callback(self._stopped)
        if previous is not None:
            # Invoke user callbacks and release the obsolete frozen ticket
            # outside the lock. Its slot moved to the new, independent future.
            tail.cancel()
            tail.set_running_or_notify_cancel()
        return future

    def _stopped(self, drain):
        if not drain.cancelled():
            return
        # An executor shutdown can cancel the single scheduled drain before
        # it starts. Release the captures and notify progress observers too.
        with self.lock:
            retired, self.pending = self.pending, OrderedDict()
            self.tail = None
            self.running = False
        for future, (_, _, slots) in retired.items():
            self.release(slots)
            future.cancel()
            future.set_running_or_notify_cancel()
        if retired:
            failure("后台版本写入已取消，尚未开始的快照未建立")

    def _cancel(self, future):
        if future.cancelled():
            with self.lock:
                removed = self.pending.pop(future, None)
                if self.tail is future:
                    self.tail = None
            if removed is not None:
                self.release(removed[2])
                # No executor will pick up this item to wake wait()/as_completed().
                future.set_running_or_notify_cancel()

    def _drain(self):
        while True:
            with self.lock:
                if not self.pending:
                    self.running = False
                    self.worker = None
                    return
                self.worker = current_thread()
                future, (_, run, slots) = self.pending.popitem(last=False)
                if self.tail is future:
                    self.tail = None
            if not future.set_running_or_notify_cancel():
                self.release(slots)
                continue
            try:
                result = run()
            except BaseException as error:
                self.release(slots)
                future.set_exception(error)
            else:
                self.release(slots)
                future.set_result(result)


_snapshots = _SnapshotQueue()


def enqueue(work, *, progress=None, _cut=None, _published=False):
    def run():
        try:
            vault = Vault()
            if progress:
                progress("正在保存版本…")
            key = work(vault)
            if progress:
                progress("正在写入本机保护副本…")
            vault.safeguard(key)
            if progress:
                # Discard is irreversible once recovery points are removed.
                # Verify shared blocks as well as the newly inserted rows.
                progress("正在验证两份本机版本…")
                vault.read(key)
                vault.standby().read(key)
            policy = vault.options()
            folder = vault.pending_mirrors().get(key)
            if folder:
                try:
                    _replica.submit(_deliver, vault, key, folder)
                except RuntimeError as error:
                    failure(f"外部备份仍在等待：{error}")
            if progress:
                progress("正在核对版本和磁盘占用…")
            if vault.prune(policy) > policy["mib"] * 1048576:
                failure("版本库文件超过容量目标，请在磁盘空间中检查空闲页和受保护版本")
            return key
        except Exception as error:
            failure(error)
            raise

    if _native_queue() or _snapshots.running or _snapshots.publishers:
        try:
            future = _snapshots.submit(run, _cut, _published)
        except Exception as error:
            failure(f"文件已保存，但版本备份未能启动：{error}" if _published else error)
            return None
        if future is None:
            failure("文件已保存，但版本备份队列已满，请稍后创建手动版本" if _published
                    else "备份队列已满，本次快照未建立")
        return future

    if not _slots.acquire(blocking=False):
        failure("备份队列已满，本次快照未建立")
        return None
    try:
        future = _writer.submit(run)
    except RuntimeError as error:
        _slots.release()
        failure(error)
        return None
    # Cancelling a queued future skips run(), so release the slot on completion.
    future.add_done_callback(lambda _future, slots=_slots: _snapshots.release(slots))
    return future


def after_save(source,prefix,frame,recovery):
    if active:
        kind = AUTO if recovery else FORMAL
        # Publication already succeeded. Backup errors are a separate
        # notification and must not turn the save receipt into a failure.
        future = enqueue(lambda v: v.archive(prefix + frame, source, kind), _published=True)
        if _native_queue():
            return future


_FREEZE_RETRY_SECONDS = 0.6


def _freeze_cut(page, project, session, path):
    """Back off only if the Rust writer explicitly refused an immutable ticket.

    No nested Qt events, no waiting for the vault, no retry on an ambiguous
    acknowledgement. If the ticket channel stays full the caller cancels the
    cut before it changes history.
    """
    from .unified_background import capture_background
    from .unified_document import attached

    client = session.client
    revision = client.revision
    head = session.head
    deadline = time.monotonic() + _FREEZE_RETRY_SECONDS
    delay = 0.012
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("工程快照写入繁忙")
        try:
            # Explicit within also disables the session's lost-worker replay.
            return capture_background(page, project, revision, storage=True, freeze_timeout=remaining)
        except RuntimeError as error:
            # WorkerBusy and WorkerLost both inherit RuntimeError. Even the
            # same text from a transport exception is not a negative receipt.
            if type(error) is not RuntimeError or error.args != ("snapshot queue full; retry after saving",):
                raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("工程快照写入繁忙") from error
            time.sleep(min(delay, remaining))
            if time.monotonic() >= deadline:
                raise RuntimeError("工程快照写入繁忙") from error
            delay = min(0.048, delay * 2)
        if (page.project is not project or getattr(page, "project_path", None) != path
                or attached(project) is not session or session.client is not client
                or session.head != head or client.revision != revision):
            raise RuntimeError("等待备份时工程已变化")


def snapshot(page,title,important=False,kind="快照",*,progress=None):
    if not getattr(page,"_versions_enabled",False):
        return None
    automatic_cut = isinstance(title, _CutTitle) and not important and kind == "快照" and progress is None
    if not automatic_cut:
        _snapshots.barrier()
    try:
        from .unified_background import capture_background
        from .unified_document import attached
        project = page.project
        session = attached(project) if project is not None else None
        if not session:
            _snapshots.barrier()
            return None
        path = getattr(page, 'project_path', None)
        cut = None
        if automatic_cut:
            frozen = _freeze_cut(page, project, session, path)
            cut = (id(frozen.stamp.session), frozen.project_id, path)
            title = str(title)
        else:
            frozen = capture_background(page, project, session.client.revision, storage=True,
                                        freeze_timeout=0.15 if progress else None)
        future = enqueue(lambda v: v.capture(frozen, path or v.root / frozen.project_id, title, important, kind),
                         progress=progress, _cut=cut)
    except Exception as error:
        _snapshots.barrier()
        failure(error)
        if automatic_cut:
            raise ValueError(f"未能保留剪辑前的版本，请稍后重试。{error}") from error
        return None
    if automatic_cut and future is None:
        # No adjacent edit to replace. Refuse before the history transaction,
        # just like an invalid cut, rather than waiting on disk from Qt.
        raise ValueError("暂时无法保留剪辑前的版本，请等当前备份完成再试。")
    return future


# A stable ID also works for existing QUndoCommands whose text is translated.
_OPERATIONS = {
    "convert_script": {"ConvertChineseScriptCommand", "caption.convert_script"},
    "replace": {"ReplaceCuesCommand", "BatchReplaceTextCommand", "SpliceCuesCommand",
                "ReplaceRangeCuesCommand", "ImportSubtitlesCommand", "RestoreRecognitionSource",
                "ApplySafeFixesCommand", "RefineCuesCommand", "MatchScriptCommand", "RealignWordsCommand",
                "WritePunctuationCommand", "ManagedSplice", "_FullBatch", "CleanupCuesCommand"},
    "translate": {"ApplyTranslationSnapshotCommand", "BilingualPlan", "TranslationLayoutCommand"},
    "recognize": {"StageResultCommand", "HeardCaptions", "_MergeCaptions", "RecoverSpeakersCommand"},
    "delete": {"DeleteTrackCommand", "DeleteSubtitleTracksCommand", "MergeSpeakerCommand"},
    "cut": {"ClipEditCommand", "RoughCutApplyCommand", "SnapCutsToPausesCommand", "RazorSplice",
            "ReviewCommand", "MediaGraphCommand", "CompositeMediaCommand"},
}
_BY_ID = {identifier: op for op, names in _OPERATIONS.items() for identifier in names}
_RISKY = frozenset(_OPERATIONS) | {"reset", "merge", "batch", "ripple", "remove", "macro", "translation",
                                  "recognition", "overwrite", "bulk", "delete_track"}


def command_risk(command, *, operation=""):
    """Classify unlocalized metadata. Do not touch captions or run a planner for this check."""
    meta = command if isinstance(command, dict) else getattr(command, "__dict__", {})
    name = type(command).__name__
    command_id = str(meta.get("command_id") or getattr(command, "command_id", "") or name)
    kind = operation or meta.get("operation_type") or meta.get("op") or getattr(command, "operation_type", "")
    inherited = next((_BY_ID[base.__name__] for base in type(command).__mro__ if base.__name__ in _BY_ID), None)
    kind = str(kind or _BY_ID.get(command_id) or inherited or command_id).lower()
    count = getattr(command, "affected_cue_count", meta.get("affected_cue_count", 0))
    count = max(0, count) if type(count) is int else 0
    for key in ("affected_cue_ids", "cue_ids", "changes", "ids", "removed_ids"):
        group = meta.get(key)
        if isinstance(group, (tuple, list, set, frozenset, dict)):
            count = max(count, len(group))
    if name in {"BatchTimingCommand", "SetCuesFieldsCommand", "SetCuesAppearanceCommand",
                "EditCueIntervalsCommand", "SetCuesPresentationCommand", "ManagedIntervals"}:
        count = max(count, len(meta.get("after") or ()))
    flagged = any(meta.get(k) or getattr(command, k, False)
                  for k in ("risk_flags", "destructive", "high_risk", "requires_snapshot"))
    return dict(command_id=command_id, operation=kind, affected_cues=count,
                protect=bool(flagged or count > 1 or kind in _RISKY or inherited or command_id in _BY_ID))


def _timeline_cut(command, operation):
    # W9's linked Ctrl+K calls before_command(operation="cut") with op=split.
    # ClipEditCommand alone also covers moving tracks and detaching sound.
    if isinstance(command, dict):
        if any(command.get(k) for k in ("risk_flags", "destructive", "high_risk", "requires_snapshot")):
            return False
        return (command.get("op") == "ripple" and operation == "ripple"
                or command.get("op") == "split" and operation in {"split", "cut"})
    if type(command).__name__ == "RazorSplice":
        from ..timeline.razor_splice import RazorSplice
        return type(command) is RazorSplice
    return False


def before_command(page, command, *, operation="", label=None):
    if not getattr(page, "_versions_enabled", False):
        return
    risk = command_risk(command, operation=operation)
    if risk["protect"]:
        if label is None:
            text = getattr(command, "text", None)
            label = text() if callable(text) else risk["command_id"]
        title = f"{label}前"
        if _native_queue() and _timeline_cut(command, risk["operation"]):
            title = _CutTitle(title)
        return snapshot(page, title)


def keep_discarded(page, progress=None):
    """Return a future, False if capture failed, or None when versioning is disabled."""
    if getattr(page, "_versions_enabled", False) is not True:
        return None
    # The automatic recovery file is about to be withdrawn. A concurrent
    # snapshot or a corrected system clock must never prune its replacement.
    future = snapshot(page, "按「不保存」时的修改", important=True, progress=progress)
    return future if future is not None else False


def install(page):
    global active
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QToolTip
    from .version_browser import show_center
    from ..system.studio_mode import writer_home
    if not writer_home():
        return
    active = page._versions_enabled = True
    action = QAction("版本历史与恢复中心…",page.save_button)
    action.triggered.connect(lambda:show_center(page))
    page.save_button.addAction(action)
    timer = page._version_timer = QTimer(page)

    def tick():
        if page.project and not page.undo_stack.isClean():
            snapshot(page,"定时快照 · "+page.undo_stack.undoText())
    timer.timeout.connect(tick)
    try:
        timer.start(Vault().options()["minutes"]*60000)
    except Exception as error:
        failure(error)
    notice = page._version_notice = QTimer(page)
    def notify():
        if not alerts.empty() and page.isVisible():
            button = page.save_button
            QToolTip.showText(button.mapToGlobal(button.rect().bottomLeft()),
                              "备份提醒 · "+alerts.get(),button)
    notice.timeout.connect(notify)
    notice.start(1800)


def discover():
    """Find autosaves that survived an exit before the catalog transaction committed."""
    from .studio_project import _local_autosaves
    from .version_vault import inspect_file
    from ..storage.studio_checkpoint import MAGIC
    vault = Vault()
    try:
        rows = vault.startup_rows()
    except Exception as error:
        failure(f"保护副本补写失败，已暂停回收。请检查磁盘空间和备份库：{error}")
        return True
    if any(r.get("fallback") for r in rows):
        return True
    reviewed = vault.options()["reviewed"]
    places = {_local_autosaves()}
    import json
    imported = False
    known = {}
    for r in rows:
        if r["kind"]==AUTO:
            identity = json.loads(r["info"]).get("autosave_key")
            if identity:
                known[identity] = max(known.get(identity,0), r["stamp"])
    for folder in places:
        try:
            for path in folder.glob("*.2byteproj"):
                try:
                    if path.is_symlink() or path.stat().st_mtime <= reviewed:
                        continue
                    with path.open("rb") as stream:
                        if stream.read(8)!=MAGIC:
                            continue
                    if known.get(path.stem.split(".")[0],0)<path.stat().st_mtime:
                        key=inspect_file(vault,path,automatic=True)
                        if key:
                            imported = True
                            vault.safeguard(key)
                except Exception as error:
                    failure(error)
        except OSError as error:
            failure(error)
    schedule_retry(vault)
    latest = {}
    for row in (vault.list() if imported else rows):
        latest.setdefault((row["source"],row["pid"]),row)
    return any(r["kind"]!=FORMAL and r["stamp"]>reviewed for r in latest.values())


def startup(window):
    from ..system.studio_mode import writer_home
    if not writer_home():
        return
    from PySide6.QtCore import QTimer
    from .version_browser import show_center
    result = _replica.submit(discover)
    poll = QTimer(window)
    def finished():
        if not result.done():
            return
        poll.stop()
        poll.deleteLater()
        try:
            if result.result():
                show_center(window,startup=True)
        except Exception as error:
            failure(error)
    poll.timeout.connect(finished)
    poll.start(150)


def opened(page,path):
    _snapshots.barrier()
    if not path:
        return
    path = Path(path)
    from .unified_document import attached
    from .unified_background import capture_background
    if not attached(page.project):
        return
    try:
        frozen = capture_background(page,page.project,attached(page.project).client.revision,storage=True)
        def work(v):
            from ..storage.studio_checkpoint import MAGIC
            with path.open("rb") as f:
                if f.read(8)==MAGIC:
                    raw = MAGIC + f.read()
                    return v.archive(raw,path,FORMAL,"打开时的正式文件",when=os.fstat(f.fileno()).st_mtime)
            return v.capture(frozen,path,"工程格式升级前",True,"旧版导入")
        enqueue(work)
    except Exception as error:
        failure(error)
