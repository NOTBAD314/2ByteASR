"""Job ownership and late-result guards for the independent production tools.

The legacy bridge keeps its approval plans. This module only dispatches its
explicit production operations, using the same access settings and GUI thread.
"""
from __future__ import annotations

import contextvars
import copy
import json
import dataclasses
import os
import re
import time
import uuid
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot

from . import mcp_common as common
from .mcp_bridge import BridgeError
from .production_cut import CUT_OPERATIONS
from .production_code import CODE_OPERATIONS
from .production_edits import EDIT_OPERATIONS
from .production_effects import EFFECT_READS
from .production_handoff import HANDOFF_OPERATIONS
from .production_chapters import CHAPTER_OPERATIONS
from .production_layers import LAYER_OPERATIONS
from .production_look import LOOK_OPERATIONS
from .production_puppet import PUPPET_OPERATIONS
from .production_sound import SOUND_OPERATIONS
from .revision_book import Seen

PROTOCOL = "native-production/1"
OPERATIONS = frozenset({
    "plan_huazi", "revise_huazi", "get_huazi_preview",
    "create_media_project", "open_project", "save_project", "start_recognition",
    "start_glossary_proofread", "start_sentence_refine", "cleanup_stutter",
    "detect_speech_pauses", "apply_pause_cuts", "export_video",
    "get_review_summary", "get_job", "cancel_job",
}) | LAYER_OPERATIONS | PUPPET_OPERATIONS | CUT_OPERATIONS | HANDOFF_OPERATIONS | CHAPTER_OPERATIONS | (
    EFFECT_READS | CODE_OPERATIONS | LOOK_OPERATIONS | SOUND_OPERATIONS | EDIT_OPERATIONS)       # each from the module of that name
ACTIVE = frozenset({"queued", "running", "cancelling"})
# What the page writes before every autosave (studio_ui._live_view_fields): where the person is looking. A job that
# finishes after an autosave must not be refused for it.
VIEW = frozenset({"zoom", "layout", "playhead_ms", "bilingual_mode", "follow_playhead", "timeline_snap_enabled",
                  "timeline_view", "last_selected_cue", "scroll_ms", "timeline_tool", "timeline_track_heights"})
DRAGS = ("_clip_drag", "_group_drag", "_drag", "_razor_drag", "_transition_drag")       # of the timeline
DEFERRED = object()


def fingerprint(project, besides=()) -> str:
    """What the film is, as one text to compare: without where the person is looking, and without the undo history,
    which every step makes longer (18 MB after 60 cuts in an hour) and which says nothing the revision does not.
    ``besides``: more keys of ``studio_state`` to leave out."""
    from ..projects.document_read import EDIT_JOURNAL_KEY
    from ..recognition.recognition_input import project_content_revision
    from ..timeline.studio_edit_sequence import persist_sequence

    def plain(value):
        if dataclasses.is_dataclass(value):
            return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
        if isinstance(value, Mapping):
            return {key: plain(item) for key, item in value.items()}
        return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value
    persist_sequence(project)
    state = project.studio_state
    film = {field.name: plain(getattr(project, field.name)) for field in dataclasses.fields(project) if field.name != "studio_state"}
    film["studio_state"] = {key: plain(state[key]) for key in list(state) if key not in VIEW and key not in (EDIT_JOURNAL_KEY, "review_risks", *besides)}
    return project_content_revision(film)


def safe_message(value) -> str:
    """Keep diagnostics useful without echoing credentials in provider errors."""
    text = str(value)
    text = re.sub(r"(?i)(bearer\s+)[^\s,;]+", r"\1[redacted]", text)
    text = re.sub(r"(?i)((?:api[_-]?key|access_token|token|secret)[\s\"']*[:=][\s\"']*)[^\s\"'&,;]+",
                  r"\1[redacted]", text)
    text = re.sub(r"\bsk-[A-Za-z0-9_-]{10,}", "[redacted]", text)
    return text[:2000]


def error_info(exc) -> dict:
    from ..recognition.service import CancelledError
    message = safe_message(exc)
    if isinstance(exc, BridgeError):
        code = exc.code
    elif isinstance(exc, CancelledError):
        code = "cancelled"
    elif isinstance(exc, (TimeoutError,)):
        code = "timeout"
    else:
        lower = message.lower()
        if any(word in lower for word in ("unauthorized", "authentication", "401", "403")):
            code = "authentication_failed"
        elif any(word in lower for word in ("insufficient_quota", "insufficient balance", "余额不足")):
            code = "insufficient_balance"
        elif any(word in lower for word in ("429", "rate limit", "限流")):
            code = "rate_limited"
        elif "timeout" in lower or "timed out" in lower:
            code = "timeout"
        elif isinstance(exc, ConnectionError):
            code = "network_error"
        else:
            code = "execution_failed"
    return {"code": code, "message": message}


class _JobThread(QThread):
    result_ready = Signal(str, object)
    failed = Signal(str, object)
    progress_changed = Signal(str, object)

    def __init__(self, job_id, work, token, parent):
        super().__init__(parent)
        self.job_id, self.work, self.token = job_id, work, token
        self.context = contextvars.copy_context()

    def run(self):
        try:
            self.token.raise_if_cancelled()
            result = self.context.run(self.work, self.token,
                                      lambda value: self.progress_changed.emit(self.job_id, value))
            self.result_ready.emit(self.job_id, result)
        except Exception as exc:  # delivered to the GUI, never silently retried
            self.failed.emit(self.job_id, exc)


class ProductionCore(QObject):
    def __init__(self, bridge, *, journal_path=None):
        super().__init__(bridge)
        self.bridge, self.window = bridge, bridge.window
        self.jobs = {}
        self.job_payloads = {}
        self.cancel_callbacks = {}
        self._workers = {}
        self._apply_callbacks = {}
        self._cancel_summaries = {}
        self._tokens = {}
        self._closed = False
        self.journal_path = Path(journal_path or common.settings_root() / "mcp" / "production-jobs.json")
        self._load_jobs()

    def _load_jobs(self):
        if not self.journal_path.exists():
            return
        try:
            payload = json.loads(self.journal_path.read_text(encoding="utf-8"))
            if payload.get("protocol") != PROTOCOL or not isinstance(payload.get("jobs"), dict):
                raise ValueError("unsupported job journal")
            self.jobs = payload["jobs"]
            changed = False
            for job in self.jobs.values():
                if job.get("status") in ACTIVE:
                    job.update(status="interrupted", message="程序已重启；先核对原生结果，不自动重新执行。",
                               error={"code": "interrupted", "message": "原任务结果需要核对"})
                    changed = True
                    if job.get("kind") in ("glossary_proofread", "sentence_refine"):
                        job.setdefault("result", {}).setdefault("cancellation", {
                            "request_state": "unknown", "result_received": False,
                            "applied": False, "retry_safe": False})
            if changed:
                self._persist()
        except (OSError, ValueError, TypeError) as exc:
            raise BridgeError("job_history_unavailable", "无法读取制作任务记录，原文件保留，请检查：" + str(self.journal_path)) from exc

    def _persist(self):
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.journal_path.with_name(self.journal_path.name + ".tmp")
        temporary.write_text(json.dumps({"protocol": PROTOCOL, "jobs": self.jobs},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, self.journal_path)

    def require_access(self, permission=None):
        if self._closed or not self.bridge.settings.get("enabled"):
            raise BridgeError("unauthorized", "MCP 访问未开启或已撤销；请查看应用设置 → 外部 AI（MCP）。")
        if permission and not self.bridge.settings.get(permission):
            raise BridgeError("not_permitted", f"应用设置 → 外部 AI（MCP）未允许 {permission}。")

    def require_idle(self, exclude_job_id=None):
        if any(job.get("status") in ACTIVE and job_id != exclude_job_id for job_id, job in self.jobs.items()):
            raise BridgeError("busy", "已有 MCP 制作任务运行中；请先查询或取消原任务。")
        if getattr(self.window, "_run_in_progress", False):
            raise BridgeError("busy", "原生识别任务正在运行。")
        review = getattr(self.window, "glossary_proofread_page", None)
        if review is not None and callable(getattr(review, "checks_running", None)) and review.checks_running():
            raise BridgeError("busy", "原生校对页正在检查，请等待当前任务结束。")
        for owner in (self.window, self.bridge._page(), review):
            if owner is None:
                continue
            for name in ("worker", "_worker", "pipeline_worker", "_refine_worker", "_glossary_worker"):
                worker = getattr(owner, name, None)
                running = getattr(worker, "isRunning", None)
                if callable(running) and running():
                    raise BridgeError("busy", "原生任务正在运行；请等待当前任务结束。")

    def require_project(self, project_id, revision, permission="allow_edits", idle=True):
        self.require_access(permission)
        page, project = self.bridge._project()
        if not project_id or project.project_id != project_id:
            raise BridgeError("wrong_project", "当前工程与请求不一致。")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision != self.bridge.revision:
            raise BridgeError("stale_revision", f"工程已变化：现在是 revision {self.bridge.revision}，请求里是 {revision}。"
                              "先用 get_cut_context 重新读字幕和时间轴，改过什么看 list_edits，再用新的 revision。")
        if idle:
            self.require_idle()
        timeline = getattr(page, "timeline", None)
        if permission == "allow_edits" and any(getattr(timeline, name, None) for name in DRAGS):
            # a new track would move the lanes under a pointer that stands still
            raise BridgeError("busy", "用户正在时间轴上拖动，这时写入会让他松手时落到别处。等几秒，重新读 revision 再试一次")
        return page, project

    def require_known(self, project_id, revision, permission="allow_edits", idle=True):
        """``require_project`` for a write that compares what it goes by itself (``refuse_clashes``): the user may have
        edited since the AI read ``revision``. Also gives what the AI knows, a ``revision_book.Seen``."""
        book = self.bridge.book
        seen = book.known(project_id, revision)
        page, project = self.require_project(project_id, self.bridge.revision if seen is not None else revision, permission, idle)
        rows = book.look(project)
        seen = seen or book.enter(Seen(project_id, revision, rows))
        seen.catch_up(rows, self.bridge.revision)
        return page, project, seen

    @staticmethod
    def refuse_clashes(clashes):
        if clashes:
            raise BridgeError("changed_by_user", "你读过以后用户改了这里，没有写入：" + "；".join(clashes) + "。用户的改动要留着："
                              "先用 inspect_timeline_layers（给 start_s、end_s）重新读这一段，字幕和单独的声音用 get_cut_context，"
                              "再用新的 revision 决定还要不要改。")

    def meanwhile(self, seen, project) -> dict:
        """For the answer of a write that went through: what the user changed and the AI has not read yet."""
        told = seen.news(project) or ["工程动过，但片段和字幕没有变"] * (seen.at != self.bridge.revision)
        return {"changed_meanwhile": told} if told else {}

    def snapshot(self, page, project):
        return {"project_id": project.project_id, "revision": self.bridge.revision,
                "project_path": str(getattr(page.session, "project_path", "") or ""),
                "project_fingerprint": fingerprint(project)}

    def check_snapshot(self, snapshot):
        self.require_access()
        page, project = self.require_project(snapshot["project_id"], snapshot["revision"], permission=None, idle=False)
        current = self.snapshot(page, project)
        if any(current[key] != snapshot.get(key) for key in ("project_path", "project_fingerprint")):
            raise BridgeError("stale_project", "工程内容或路径已变化；保留任务结果，请重新核对。")
        return page, project

    def new_job(self, kind, snapshot):
        self.require_access()
        self.require_idle()
        job = {"job_id": uuid.uuid4().hex, "kind": kind, "status": "running", **snapshot,
               "created_at": time.time(), "updated_at": time.time(), "progress": {},
               "result": {}, "error": None, "message": ""}
        self.jobs[job["job_id"]] = job
        self._persist()
        return job

    def public_job(self, job):
        return {"protocol": PROTOCOL, **copy.deepcopy(job)}

    def update_job(self, job, **fields):
        job.update(fields, updated_at=time.time())
        self._persist()
        return self.public_job(job)

    def finish_job(self, job, result, status="completed"):
        # A cancelled request may finish native I/O; preserve its output evidence.
        if job.get("status") == "cancelling":
            status = "cancelled"
        self.cancel_callbacks.pop(job["job_id"], None)
        left = {}
        if status == "completed" and isinstance(result, dict) and "project_fingerprint" in result:
            # What the job wrote moved the project on: the next call needs the revision it left, not where it started.
            left = {key: result[key] for key in ("project_id", "revision", "project_path", "project_fingerprint")}
            if job.get("revision") not in (None, left["revision"]):
                left["started_at_revision"] = job["revision"]
        return self.update_job(job, **left, status=status, result=result, error=None)

    def fail_job(self, job, exc):
        error = error_info(exc)
        status = "cancelled" if error["code"] == "cancelled" or job.get("status") == "cancelling" else "failed"
        self.cancel_callbacks.pop(job["job_id"], None)
        if status == "cancelled" and job.get("kind") in ("glossary_proofread", "sentence_refine"):
            job.setdefault("result", {}).setdefault("cancellation", {
                "request_state": "unknown", "result_received": False,
                "applied": False, "retry_safe": False})
        return self.update_job(job, status=status, error=error, message=error["message"])

    def get_owned_job(self, job_id, kind=None):
        job = self.jobs.get(str(job_id))
        if job is None or (kind and job.get("kind") != kind):
            raise BridgeError("unknown_job", "找不到此 MCP 制作任务。")
        return job

    def run_job(self, kind, snapshot, work, apply=None, *, check_before_apply=True,
                existing_job=None, summarize_cancelled=None):
        from ..recognition.service import CancellationToken
        if existing_job is None:
            job = self.new_job(kind, snapshot)
        else:
            job = existing_job
            if (self.jobs.get(job.get("job_id")) is not job or job.get("kind") != kind
                    or job.get("status") != "running"):
                raise BridgeError("invalid_job", "无法继续不属于本操作的任务。")
            self.require_access()
            self.require_idle(exclude_job_id=job["job_id"])
            self.update_job(job, **snapshot)
        job_id = job["job_id"]
        token = CancellationToken()
        worker = _JobThread(job_id, work, token, self)
        self._tokens[job_id] = token
        self._workers[job_id] = worker
        self._apply_callbacks[job_id] = (apply, check_before_apply)
        self._cancel_summaries[job_id] = summarize_cancelled
        self.cancel_callbacks[job_id] = token.cancel
        worker.result_ready.connect(self._job_done)
        worker.failed.connect(self._job_failed)
        worker.progress_changed.connect(self._job_progress)
        worker.finished.connect(worker.deleteLater)
        worker.start()
        return self.public_job(job)

    @Slot(str, object)
    def _job_done(self, job_id, result):
        job = self.jobs[job_id]
        callback, check = self._apply_callbacks.pop(job_id)
        summarize_cancelled = self._cancel_summaries.pop(job_id, None)
        try:
            if job.get("status") == "cancelling" or self._closed:
                self.job_payloads[job_id] = result
                summary = {}
                try:
                    if summarize_cancelled is not None:
                        summary = summarize_cancelled(result, job)
                    elif isinstance(result, dict):
                        summary = result
                    # Only persist the deliberately public JSON receipt, never a
                    # provider/native object repr that could contain credentials.
                    summary = json.loads(json.dumps(summary, ensure_ascii=False))
                    if not isinstance(summary, dict):
                        summary = {}
                except Exception as exc:
                    summary = {"summary_error": error_info(exc)}
                summary["cancellation"] = {"result_received": True, "applied": False, "retry_safe": False}
                self.finish_job(job, summary, status="cancelled")
                return
            if callback is not None:
                if check and job.get("project_id"):
                    self.check_snapshot(job)
                with self.bridge.own_write(job.get("revision")):
                    result = callback(result, job)
                if result is DEFERRED:
                    return
            self.finish_job(job, result)
        except Exception as exc:
            self.job_payloads.setdefault(job_id, result)
            self.fail_job(job, exc)
        finally:
            self._workers.pop(job_id, None)
            self._tokens.pop(job_id, None)

    @Slot(str, object)
    def _job_failed(self, job_id, exc):
        self._apply_callbacks.pop(job_id, None)
        self._cancel_summaries.pop(job_id, None)
        self._workers.pop(job_id, None)
        self._tokens.pop(job_id, None)
        self.fail_job(self.jobs[job_id], exc)

    @Slot(str, object)
    def _job_progress(self, job_id, value):
        job = self.jobs.get(job_id)
        if job and job.get("status") in ACTIVE:
            self.update_job(job, progress=value if isinstance(value, dict) else {"message": safe_message(value)})

    def op_get_job(self, job_id):
        self.require_access()
        return self.public_job(self.get_owned_job(job_id))

    def op_cancel_job(self, job_id):
        self.require_access()
        job = self.get_owned_job(job_id)
        if job.get("status") not in ACTIVE:
            return self.public_job(job)
        callback = self.cancel_callbacks.get(job_id)
        if callback is None:
            raise BridgeError("cancel_unavailable", "此任务没有可用的原生取消句柄；请查询原任务，不自动重发。")
        self.update_job(job, status="cancelling", message="已请求取消，等待原生任务确认。")
        callback()
        return self.public_job(job)

    def stop(self, reason=""):
        self._huazi = None
        self._closed = True
        for pending in getattr(self, "recognition_handoffs", {}).values():
            pending["valid"] = False
        for job_id, callback in list(self.cancel_callbacks.items()):
            job = self.jobs[job_id]
            if job.get("status") in ACTIVE:
                self.update_job(job, status="cancelling", message="MCP 访问已关闭，正在取消任务。")
                callback()

    def permissions_changed(self, previous, current):
        """Revocation also stops work already in flight, without changing settings."""
        access_changed = (not current.get("enabled") or previous.get("scope") != current.get("scope"))
        edits_revoked = previous.get("allow_edits") and not current.get("allow_edits")
        if access_changed or edits_revoked:
            self._huazi = None
            for pending in getattr(self, "recognition_handoffs", {}).values():
                pending["valid"] = False
        for job_id, callback in list(self.cancel_callbacks.items()):
            job = self.jobs[job_id]
            kind = job["kind"]
            export_revoked = (kind == "export_video" and (not current.get("allow_export")
                              or previous.get("export_dir") != current.get("export_dir")))
            text_revoked = (previous.get("allow_glossary") and not current.get("allow_glossary")
                            and kind in ("glossary_proofread", "stutter_cleanup", "recognition"))
            write_revoked = edits_revoked and kind not in ("detect_speech_pauses", "export_video", "render_preview")
            if job.get("status") in ACTIVE and (access_changed or export_revoked or text_revoked or write_revoked):
                self.update_job(job, status="cancelling", message="原生MCP权限或范围已变化，正在取消任务。")
                callback()

    _last_write = None                      # the last call that changed the project, and its answer

    def dispatch(self, method, **params):
        if method not in OPERATIONS:
            raise BridgeError("unknown_method", method)
        self.require_access()
        call = (method, json.dumps(params, sort_keys=True, default=repr)) if params.get("revision") is not None else None
        last, answer = self._last_write or (None, {})
        if (call and call == last and answer["revision"] == self.bridge.revision
                and answer.get("project_id") == getattr(getattr(self.bridge._page(), "project", None), "project_id", None)):
            # a client that waited too long sends a call once more: it is written, and nothing happened since
            return {**copy.deepcopy(answer), "already_written": True}
        with self.bridge.own_write(params.get("revision")) if call else nullcontext():
            answer = getattr(self, "op_" + method)(**params)
        if isinstance(answer, dict) and "revision" in answer:
            self.bridge.gave(answer.get("project_id"), answer["revision"])
            if call and answer.get("undoable") is True and answer["revision"] != params["revision"]:
                self._last_write = call, copy.deepcopy(answer)
        return answer


def production_service_type():
    from .production_code import CodeOperations
    from .production_cut import CutOperations
    from .production_edits import EditOperations
    from .production_effects import EffectOperations
    from .production_handoff import HandoffOperations
    from .production_chapters import ChapterOperations
    from .production_layers import LayerOperations
    from .production_look import LookOperations
    from .production_media import MediaOperations
    from .production_puppet import PuppetOperations
    from .production_recognition import RecognitionOperations
    from .production_sound import SoundOperations
    from .production_text import TextOperations

    from .production_huazi import HuaziOperations

    class ProductionService(LookOperations, CodeOperations, SoundOperations, EditOperations, EffectOperations, HuaziOperations,
                            ChapterOperations, CutOperations, HandoffOperations, LayerOperations, PuppetOperations, MediaOperations, RecognitionOperations, TextOperations,
                            ProductionCore):
        pass

    return ProductionService


def make_production_service(bridge):
    return production_service_type()(bridge)
