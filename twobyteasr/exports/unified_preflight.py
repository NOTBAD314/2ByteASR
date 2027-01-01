"""Revision-pinned export checks for the full Studio. Only the GUI owns the client."""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import perf_counter

from PySide6.QtCore import QObject, QTimer

from ..i18n import bind_text
from ..projects.project_range import range_points, range_problem
from ..projects.unified_background import BackgroundRevision, capture_background
from ..projects.unified_document import attached
from .subtitle_text_options import punctuation_override


# Where the editor is looking. Every recovery point writes these beside the film; no export reads them.
VIEW_ONLY = frozenset((
    'last_selected_cue', 'playhead_ms', 'zoom', 'timeline_view', 'scroll_ms', 'follow_playhead',
    'timeline_snap_enabled', 'timeline_tool', 'timeline_track_heights', 'layout',
))


def _differs(before, after, name=''):
    """``CaptionField`` compares by identity, so every new capture looked like a change and the press was dropped."""
    if before == after:
        return False
    from ..projects.studio_revisions import thaw_json
    before, after = thaw_json(before), thaw_json(after)
    if name == 'studio_state':
        before, after = ({key: value for key, value in (state or {}).items() if key not in VIEW_ONLY}
                         for state in (before, after))
    return before != after


@dataclass(frozen=True)
class Layout:
    revision: tuple
    points: tuple
    start: int
    end: int
    burn: bool
    punctuation: str | None
    width: int
    height: int


@dataclass(frozen=True)
class Checked:
    revision: BackgroundRevision
    source: object
    preview: object
    issues: tuple
    advanced: bool
    seconds: float
    subtitle_revision: object = None


def prepare(revision, layout, progress, cancelled):
    """All mutable objects below are detached from the editor and the ticket."""
    from ..projects.studio_revisions import EDIT_JOURNAL_KEY, _qc_fields
    from ..projects.studio_project import SubtitleProject
    from ..rendering.advanced_renderer import project_requires_advanced
    from .export_issues import export_issues
    from .export_timeline import export_project_snapshot, output_canvas
    from .render_snapshot import render_snapshot

    started = perf_counter()

    def stage(text):
        if cancelled():
            raise InterruptedError()
        progress(text)

    stage('正在核对工程版本、素材和轨道…')
    frozen = revision.resolve()  # ticket.read + verification against the pinned Studio fields
    stage('正在读取字幕、样式和识别证据…')
    # Keep evidence and attachment fields. Undo/redo history is not render data.
    frozen = replace(frozen, edit_history=(),
                     studio_state=_qc_fields(frozen.studio_state, EDIT_JOURNAL_KEY))
    project = SubtitleProject.from_dict(frozen.to_payload(), owned=True)
    stage('正在检查导出范围和字幕内容…')
    issues = export_issues(project, start_ms=layout.points[0], end_ms=layout.points[1])
    if layout.points != (layout.start, layout.end):
        scoped = export_issues(project, start_ms=layout.start, end_ms=layout.end)
        issues = tuple(dict.fromkeys((*issues, *scoped)))
    stage('正在准备字幕排版和渲染方式…')
    # Preserve the authored canvas for ExportRequest.build. Only the preview
    # uses the selected dimensions now (the encoder may choose portrait output).
    source = export_project_snapshot(project, start_ms=layout.start, end_ms=layout.end,
                                     render_only=True, burn=layout.burn, punctuation_mode=layout.punctuation,
                                     check_integrity=not any(item.blocking for item in issues))
    from .export_request import submission_versions

    def check_cancelled():
        if cancelled():
            raise InterruptedError()

    # This is the disposable preflight copy, never the editor's document.
    source._export_input_versions = submission_versions(source, layout.start, layout.end, check_cancelled)
    preview = output_canvas(render_snapshot(source, cues=source.cues), layout.width, layout.height)
    advanced = project_requires_advanced(preview)
    # Preserve the already verified, immutable full caption data for the
    # separate subtitle-files preview. The video snapshot may be range-cut.
    return Checked(revision, source, preview, issues, advanced, perf_counter() - started, frozen)


def _worker(revision, layout, cancel, messages):
    try:
        result = prepare(revision, layout, messages.put, cancel.is_set)
    except Exception as exc:
        result = exc.with_traceback(None)
    messages.put(result)


class Preflight(QObject):
    """One active worker, one latest requested layout. No QWidget escapes the GUI."""
    def __init__(self, workspace):
        super().__init__(workspace)
        self.key = self.checked = self.error = self.active = None
        self.pending = False
        self.rechecks = 0
        self._recaptured = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._poll)

    @property
    def ready(self):
        return self.checked is not None and not any(issue.blocking for issue in self.checked.issues)

    def stop(self):
        self.timer.stop()
        if self.active:
            self.active[1].set()
        self.checked = self.active = self.key = None
        self._recaptured = None
        self.pending = False

    def _key(self, settings):
        w = self.parent()
        p = w.project
        session = attached(p)
        state = getattr(p, '_studio_state_runtime', None)
        revision = (id(p), id(session), getattr(session, 'head', None),
                    getattr(getattr(session, 'client', None), 'revision', None),
                    getattr(state, 'revision', 0), getattr(state, 'commit_count', 0))
        return Layout(revision, range_points(p), w.in_ms, w.out_ms, w.burn_captions.isChecked(),
                      punctuation_override(p, w.burn_plain.isChecked()),
                      settings.width or p.media.width, settings.height or p.media.height)

    def select(self, settings):
        w = self.parent()
        key = self._key(settings)
        if key != self.key:
            if self.active:
                self.active[1].set()
            self.key, self.pending = key, True
            self.rechecks = 0
            self._recaptured = None
            self.checked = self.error = None
            w._preflight_issues = ()
            w._output_layout_project = None
            w.output_layout_preview.hide()
            w.output_layout_preview.clear_view()
            w._plan_preview.stop()
            self._status('正在准备工程预检…')
            # Let the first layout and preference restoration finish together.
            self.timer.start(16)
        self._buttons()
        return self.checked

    def _status(self, message):
        w = self.parent()
        bind_text(w.delivery_summary, message)
        bind_text(w.summary, message)
        if w.page.subtitles is not None:
            w.page.subtitles.clear_preview()
            bind_text(w.subtitle_export_status, message)
        bind_text(w.renderer_badge, '预检失败' if self.error else '正在预检')
        for button in self._issue_buttons():
            bind_text(button, '查看预检错误' if self.error else '正在检查…')

    def _issue_buttons(self):
        w = self.parent()
        yield w.subtitle_issues_button
        if w.page.subtitles is not None:
            yield w.page.subtitles.issues

    def _buttons(self):
        w = self.parent()
        enabled = self.ready and not range_problem(w.project)
        if w._queue_worker is not None and w._queue_worker.is_alive():
            enabled = False
        w.queue_button.setEnabled(enabled)
        w.export_button.setEnabled(enabled)
        if w.page.subtitles is not None:
            w.subtitle_export_button.setEnabled(self.ready and getattr(w, '_subtitle_task', None) is None)
        for button in self._issue_buttons():
            button.setEnabled(not self.pending)

    def _fail(self, error):
        self.checked, self.error, self.pending = None, error, False
        self._status('预检失败，请查看预检错误')
        self._buttons()
        self.parent()._export_trace('EXPORT_PREFLIGHT_FAILED', reason=str(error))

    def recheck_preview(self):
        """A changed editor stamp must never force a synchronous preview read."""
        w = self.parent()
        if not w._released and not self.pending:
            self.key = None
            w._target_changed()

    def _verify(self, result):
        """A first read of an unexposed field also invalidates SaveOwner's proof.

        Never accept a changed proof on the Rust revision number alone. Capture
        again and compare the immutable inputs, including evidence and aliases.
        On actual differences re-run the full worker with the fresh capture.
        """
        w = self.parent()
        project, previous = w.project, result.revision
        if w.parentWidget().project is not project or not previous.stamp.current(project):
            raise RuntimeError('工程版本已切换，请重新打开导出设置')
        if previous.current(project):
            return result
        fresh = capture_background(w.parentWidget(), project, self.key.revision[4])
        if (not isinstance(fresh, BackgroundRevision) or fresh.stamp != previous.stamp
                or not fresh.stamp.current(project)):
            raise RuntimeError('重新核对时工程版本已变化，请重新打开导出设置')
        # updated_at is generated by capture_background itself. The content
        # token identifies the owner's pin, not a field of the rendered film.
        changed = [field.name for field in fields(previous.snapshot)
                   if field.compare and field.name != 'updated_at'
                   and _differs(getattr(previous.snapshot, field.name), getattr(fresh.snapshot, field.name), field.name)]
        if (previous.proof is None) != (fresh.proof is None):
            changed.append('track_ownership')
        w._export_trace('EXPORT_PREFLIGHT_RECHECK', revision=fresh.stamp.revision,
                        changed_fields=changed, attempt=self.rechecks + 1)
        if not changed:
            return replace(result, revision=fresh)
        if self.rechecks >= 2:
            raise RuntimeError('工程内容持续变化，请待编辑完成后重新打开导出设置')
        self.rechecks += 1
        self.checked, self.pending, self._recaptured = None, True, fresh
        w._plan_preview.stop()
        self._status('工程内容有更新，正在重新核对…')
        self._buttons()
        self.timer.start(0)
        return None

    def _poll(self):
        w = self.parent()
        if w._released or self.key is None:
            return
        try:
            if self.active is None:
                if w.parentWidget().project is not w.project or attached(w.project) is None:
                    raise RuntimeError('工程已切换，请重新打开导出设置')
                revision, self._recaptured = self._recaptured, None
                if revision is None:
                    revision = capture_background(w.parentWidget(), w.project, self.key.revision[4])
                if not isinstance(revision, BackgroundRevision):
                    raise RuntimeError('未取得固定的 Rust 工程版本')
                cancel, messages = Event(), SimpleQueue()
                work = Thread(target=_worker, args=(revision, self.key, cancel, messages),
                              daemon=True, name='studio-export-preflight')
                work.start()
                self.active = self.key, cancel, messages
                w._export_trace('EXPORT_PREFLIGHT_STARTED', revision=revision.stamp.revision)
            key, cancel, messages = self.active
            while True:
                result = messages.get_nowait()
                if not isinstance(result, str):
                    break
                if not cancel.is_set():
                    self._status(result)
            self.active = None
            if cancel.is_set() or key != self.key:
                self.timer.start(0)
                return
            if key != self._key(w._render_settings(commit=False)):
                w._target_changed()
                return
            if isinstance(result, Exception):
                self._fail(result)
                return
            result = self._verify(result)
            if result is None:
                return
            self.checked, self.pending = result, False
            w._preflight_issues = result.issues
            w._target_changed()
            w._export_trace('EXPORT_PREFLIGHT_READY', revision=result.revision.stamp.revision,
                            seconds=result.seconds, issues=len(result.issues))
        except Empty:
            self.timer.start(25)
        except Exception as exc:
            self._fail(exc)

    def authorize(self, settings, *, final=True):
        """A queued click, keyboard command or programmatic call must pass the same gate."""
        w = self.parent()
        if w._released:
            return False
        if self._key(settings) != self.key:
            self.select(settings)
            return False
        if not self.ready:
            return False
        try:
            if final:
                self.checked = self._verify(self.checked)
                return self.ready
            if w.parentWidget().project is not w.project or not self.checked.revision.stamp.current(w.project):
                raise RuntimeError('工程已变化，请重新打开导出设置')
        except Exception as exc:
            self._fail(exc)
            return False
        return True
