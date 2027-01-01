"""Immutable save capture, asynchronous requests and legacy synchronous helper.

The GUI pins immutable fields and the Rust head. The writer handles projection,
materialization, JSON serialization, backup and fsync on its own thread.
"""
from __future__ import annotations

import errno
import threading
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEvent, QEventLoop, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication

from ..i18n import tr
from .studio_project import SubtitleProject, _utc_now, save_project, save_project_revision
from .studio_revisions import (
    RenderCueDTO, RenderStyleDTO, SpeakerDTO, StudioRevisionStore, freeze_json,
)
from ..diagnostics.text_work import TextWork, measured


def install_compatible_copy(page):
    from PySide6.QtGui import QAction
    action = QAction(tr('保存并另存旧版兼容副本…'), page.save_button)
    action.setObjectName('studioCompatibleCopy')
    action.triggered.connect(lambda: _request_compatible_copy(page, action))
    page.save_button.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
    page.save_button.addAction(action)


def _request_compatible_copy(page, action):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from ..design.studio_theme import studio_message_box
    from .project_disk import check_version, write_lock
    from .studio_project import require_private_output
    from .unified_storage import save_compatible_copy

    def report(error):
        if error:
            studio_message_box(page, QMessageBox.Icon.Warning, tr('没有另存兼容副本'), str(error))
        else:
            studio_message_box(page, QMessageBox.Icon.Information, tr('已另存兼容副本'),
                               tr('已写入本次保存的版本。后续编辑仍保留在当前项目。') + '\n' + str(target))

    project, source = page.project, page.session.project_path
    if project is None or not source:
        report(tr('请先保存当前工程。'))
        return
    source = Path(source)
    from ..system.studio_mode import daily
    title = tr('保存并另存旧版兼容副本') if daily() else tr('保存并另存旧版兼容副本（请选择试用目录中的新文件）')
    name, _ = QFileDialog.getSaveFileName(page, title,
        str(source.with_name(source.stem + ' · 兼容副本.2byteproj')), '2ByteASR Project (*.2byteproj)')
    if not name:
        return
    target = Path(name).with_suffix('.2byteproj')
    try:
        require_private_output(target)
        if target.exists():
            raise FileExistsError(tr('请为兼容副本选择新文件名。'))
        if page.project is not project:
            raise ValueError(tr('工程已经切换，请重试。'))
    except (OSError, ValueError) as exc:
        report(exc)
        return

    def saved(path, error):
        if error or not path or page.project is not project:
            report(error or tr('工程已经切换，请重试。'))
            return
        version = project._studio_disk_version
        action.setEnabled(False)
        result = []
        def work():
            try:
                with write_lock(path):
                    check_version(path, version)
                    save_compatible_copy(path, target)
                result.append(None)
            except Exception as exc:
                result.append(exc)
        timer = QTimer(page)
        def done():
            if result:
                timer.stop()
                timer.deleteLater()
                action.setEnabled(True)
                report(result[0])
        timer.timeout.connect(done)
        thread = threading.Thread(target=work, name='studio-compatible-copy', daemon=False)
        try:
            thread.start()
        except RuntimeError as exc:
            result.append(exc)
        timer.start(40)
    page.save(on_finished=saved)


@measured('save_snapshot')
def capture_manual_save(page, project, generation):
    from .unified_document import pin
    return pin(project, _capture_projection(page, project, generation))


def _check_capture(page, project):
    if getattr(page, '_caption_split_session', None) is not None:
        raise RuntimeError('请先确认或取消当前字幕切割草稿')
    if getattr(page, '_scrub_active', False) and getattr(getattr(page, 'style_controller', None), '_scrub_stamp', None):
        raise RuntimeError('请先结束样式拖动，再保存工程')
    # A compatibility macro can yield between two commands. Its runtime transaction
    # has ended, but Rust can still refuse the whole edit when the macro closes.
    stack = getattr(page, 'undo_stack', None)
    if stack is None:
        stack = getattr(getattr(page, 'session', None), 'undo_stack', None)
    if stack is None and (reference := vars(project).get('_studio_history_ref')):
        stack = reference()
    if getattr(stack, '_staged', None) is not None and getattr(stack, 'recording', False):
        raise RuntimeError("不能在编辑事务提交前保存工程或创建恢复点")
    runtime = getattr(project, "_studio_state_runtime", None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError("不能在媒体编辑事务提交前保存工程")


def _capture_projection(page, project, generation):
    """Freeze the exact committed state, including legacy direct assignments."""
    _check_capture(page, project)
    # Full project.validate() deep-copies all ASR and caption metadata.
    # Validate the detached snapshot on the writer, never the GUI-owned tree.
    store = getattr(page, "_revision_store", None)
    if store is None or store.project is not project:
        store = page._revision_store = StudioRevisionStore(project)
    owner = vars(project).get('_formal_owner')
    if owner is not None:owner.watched_change()
    if owner is not None and owner.snapshot is not None:
        return replace(owner.pin(project), generation=int(generation), updated_at=_utc_now())
    # Autosaves trust an evidence row object they have seen; a formal save
    # compares every row's content (also catches a row changed in place).
    revision = store.refresh_persistence(generation, deep=True)
    # Importers and compatibility callers may modify these records without
    # emitting a StateDelta. An explicit Save must include those changes too.
    return replace(
        revision,
        updated_at=_utc_now(),
        cues=store.manual_save_cues(),
        speakers=tuple(SpeakerDTO.capture(speaker) for speaker in project.speakers),
        styles=tuple(RenderStyleDTO.capture(style) for style in project.styles),
        effects=freeze_json(project.effects),
        style_recipes=freeze_json(project.style_recipes),
    )


class _CloseGuard(QObject):
    def __init__(self, page, window):
        super().__init__()
        self.page = page
        self.window = window

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Close and watched in (self.page, self.window):
            event.ignore()
            return True
        return False


@contextmanager
def manual_save_scope(page):
    """Keep reentrant Save/Open/Close requests out of the nested event loop."""
    page._manual_save_in_progress = True
    autosave_timer = page._autosave_timer
    previously_blocked = autosave_timer.blockSignals(True)
    from ..playback.playback_gc_budget import gui_collection_window
    work=TextWork('project.save')
    try:
        with gui_collection_window('manual_save',max_seconds=3),work.activate():
            yield
    finally:
        autosave_timer.blockSignals(previously_blocked)
        page._manual_save_in_progress = False
        page._last_save_work=work.finish()


def cancel_navigation_after_save(page):
    if page is not None:
        page._navigation_after_manual_save = None


def defer_navigation_until_saved(page, callback):
    """Keep one latest navigation, resumed after the complete save controller.

    No loading card starts until the asynchronous queue is idle. The latest
    continuation is queued once and re-enters the normal dirty-state guard.
    """
    from .persistence_queue import queue_for
    queue = queue_for(page)
    if not queue.busy:
        return False
    queue_navigation_after_save(page, callback)
    return True


def queue_navigation_after_save(page, callback):
    from .persistence_queue import queue_for
    queue = queue_for(page)
    session = page.session
    page._navigation_after_manual_save = (session.project, session.generation, callback)
    if not getattr(page, '_manual_save_navigation_connected', False):
        def dispatch():
            from shiboken6 import isValid
            if not isValid(page) or getattr(page, '_close_requested', False):
                page._navigation_after_manual_save = None
                return
            if queue.busy:
                return
            pending = getattr(page, '_navigation_after_manual_save', None)
            page._navigation_after_manual_save = None
            if pending is not None and page.session.project is pending[0] and page.session.generation == pending[1]:
                pending[2]()
        queue.idle.connect(dispatch, Qt.ConnectionType.QueuedConnection)
        page._manual_save_navigation_connected = True


def _conflict_choice(page, path):
    from PySide6.QtWidgets import QPushButton
    from ..design.soft_message import SoftMessage, soft_question
    box = SoftMessage(page, tr("工程文件已更改"),
                      tr("当前修改仍在工作台。可以另存副本，或重新加载磁盘上已保存的工程。"),
                      tone="warning", accept_text=tr("另存副本"), reject_text=tr("取消"))
    box.setObjectName("studioSaveConflict")
    reload_button = QPushButton(tr("重新加载磁盘版本"))
    reload_button.setObjectName("softMessageSecondary")
    reload_button.setEnabled(Path(path).is_file())
    reload_button.setAutoDefault(False)
    reload_button.clicked.connect(lambda: box.done(2))
    box.card.footer_layout.insertWidget(1, reload_button)
    box.adjustSize()
    try:
        choice = box.exec()
    finally:
        box.deleteLater()
    if choice == 2:
        if soft_question(page, tr("重新加载磁盘版本？"),
                         tr("将放弃当前所有未保存的修改和编辑草稿，清空本窗口的撤销记录。此操作无法撤销。"),
                         accept_text=tr("放弃修改并重新加载"), reject_text=tr("取消"), destructive=True):
            return "reload"
    return "copy" if choice == 1 else "cancel"


def _reload_token(controller):
    page, session = controller.page, controller.session
    return (id(session.project), session.generation, session.project_path, session.undo_stack.index(),
            getattr(page, '_autosave_generation', 0))


def _reload_disk(controller, token):
    from .project_dirty_guard import nested_navigation_pending
    from ..i18n import bind_text
    page = controller.page
    if (token != _reload_token(controller) or getattr(page, '_save_conflict', None) != token[:2]
            or nested_navigation_pending(page) or getattr(page, '_nested_work_path', None)
            or getattr(getattr(page, '_persistence_queue', None), 'busy', False)
            or getattr(getattr(page, '_readiness', None), 'active', False)):
        bind_text(page.save_state, '工程状态已变化，请稍后重新选择保存方式')
        return
    cancel_navigation_after_save(page)
    if page.isVisible() and QApplication.platformName() != 'offscreen':
        from ..studio.studio_readiness import StudioReadiness
        gate = getattr(page, '_readiness', None)
        if gate is None:
            gate = page._readiness = StudioReadiness(page)
        gate.on_ready = None
        gate.begin(token[2], skip_dirty_guard=True, disk_reload=token)
    else:
        previous_view = page._project_view_state
        try:
            for _ in controller._open_project_steps(token[2], single_shot_fn=QTimer.singleShot,
                                                    skip_dirty_guard=True, disk_reload=token):
                pass
        except (OSError, RuntimeError) as error:
            if token[:2] != _reload_token(controller)[:2]:
                raise
            page._project_view_state = previous_view
            page._project_opening_path = ''
            bind_text(page.save_state, '重新加载失败，当前修改已保留')
            page.save_state.setToolTip(str(error))


def show_save_conflict(page):
    from ..i18n import bind_text
    bind_text(page.save_state, '保存冲突 Ctrl+S')
    detail = tr('磁盘文件已更改，按 Ctrl+S 另存副本或重新加载')
    if getattr(page, '_recovered_autosave_pending', False):
        detail = f"{tr('已恢复自动保存（尚未保存）')}\n{detail}"
    page.save_state.setToolTip(detail)


def _why_not_saved(error):
    from ..storage.durable import CannotSave
    code = getattr(error, 'winerror', None)
    if code in (39, 112) or getattr(error, 'errno', None) == errno.ENOSPC:
        return '磁盘已满，没有保存。修改仍在内存中，清出空间后按 Ctrl+S'
    if code in (32, 33) or (isinstance(error, CannotSave) and error.reason == 'busy'):
        return '文件占用，未保存。稍后按 Ctrl+S 重试'
    if isinstance(error, PermissionError):
        return '这个文件夹不能写入，没有保存。修改仍在内存中，可按 Ctrl+S 重试'
    return '保存失败，修改仍在内存中，可按 Ctrl+S 重试'


def request_formal_save(controller, *, save_project_fn, message_box_fn, on_finished=None, interactive=True,
                        destination=None):
    """Capture the requested version on GUI, then acknowledge durable completion.

    ``destination``: a new file the user chose. The project goes on in it once it is written."""
    from ..diagnostics.save_trace import SaveTrace
    from ..playback.playback_gc_budget import gui_collection_window
    from ..studio.text_edit_submission import save_operation_ids, record_text_save
    from .persistence_queue import SaveRequest, queue_for
    from PySide6.QtWidgets import QFileDialog
    from ..i18n import bind_text
    page = controller.page
    project = controller.session.project
    if project is None or getattr(page, '_save_capture_in_progress', False):
        return None
    if queue_for(page).switching_path:
        message = '正在另存工程，请等另存完成再保存'
        bind_text(page.save_state, message)
        if on_finished is not None:
            on_finished(None, RuntimeError(message))
        return None
    target = destination or controller.session.project_path
    choosing_path = destination is not None or target is None
    conflict = not choosing_path and getattr(page, '_save_conflict', None) == (id(project), controller.session.generation)
    if target is None or conflict:
        if not interactive:
            return None
        page._save_capture_in_progress = True
        try:
            if conflict and callable(getattr(page, 'open_project', None)):
                reload_token = _reload_token(controller)
                choice = _conflict_choice(page, target)
                if choice == "reload":
                    _reload_disk(controller, reload_token)
                    return None
                if choice != "copy" or reload_token != _reload_token(controller):
                    return None
            suggested = str(Path(target).with_name(Path(target).stem + ' - 副本.2byteproj')) if conflict else ''
            selected = _reload_token(controller)
            name, _ = QFileDialog.getSaveFileName(page, tr('另存工程副本' if conflict else '保存 Subtitle Project'), suggested, '2ByteASR Project (*.2byteproj)')
        finally:
            page._save_capture_in_progress = False
        if not name:
            return None
        if selected != _reload_token(controller):
            bind_text(page.save_state, '工程状态已变化，请稍后重新选择保存方式')
            return None
        target = Path(name)
        if target.suffix.lower() != '.2byteproj':
            target = target.with_suffix('.2byteproj')
        if conflict and target.resolve() == Path(controller.session.project_path).resolve():
            bind_text(page.save_state, '请为副本选择其他文件名，原工程已被更改')
            return None
        from .unified_document import attached
        if (conflict or attached(project) is not None) and target.exists():
            bind_text(page.save_state, '请使用尚未占用的副本文件名')
            return None
    target = Path(target)
    if target.suffix.lower() != '.2byteproj':
        target = target.with_suffix('.2byteproj')
    from .unified_document import check_destination
    try:
        check_destination(target)
    except PermissionError as exc:
        page.save_state.setText(str(exc))
        if on_finished is not None:
            on_finished(None,exc)
        elif interactive:
            from .save_refused import OldProject, offer_copy, waiting_navigation
            offer_copy(controller, OldProject(str(exc)), waiting_navigation(page))
        return None
    trace = SaveTrace()
    trace.start_gc()
    page._save_capture_in_progress = True
    token = None
    watcher = None
    try:
        with trace.activate(), trace.span('gui.editor_commit'):
            if interactive:
                editor = getattr(page, '_list_inline_editor', None)
                if editor is not None and editor.cue_id and not editor.commit_for_save():
                    if on_finished is not None:
                        on_finished(None, RuntimeError('列表字幕尚未提交，请先确认编辑内容'))
                    return None
                style = getattr(page, 'style_controller', None)
                if style is not None and not style.flush_pending_application():
                    return None
                panel = getattr(page, 'caption_transform_panel', None)
                if panel is not None:
                    panel.flush_commit()      # a move still waiting for its turn is part of this save
                settle = getattr(page, '_settle_panels', None)
                if settle is not None:
                    settle()                  # so is a colour the hand has just let go of
                if getattr(page, '_canvas_editor', None) is not None:
                    if getattr(page, '_caption_following', False):
                        token = page._commit_caption_for_manual_save()
                        if token is False:
                            return None
                    elif page._commit_canvas_inline_edit() is False:
                        return None
                timeline = getattr(page, 'timeline', None)
                if getattr(timeline, '_inline_editor', None) is not None:
                    timeline._commit_inline_edit()
                    if timeline._inline_editor is not None:
                        return None
                translation = getattr(page, 'translation_text', None)
                if callable(getattr(translation, 'commit', None)) and translation.commit() is False:
                    return None
            page._capture_studio_state()
        session_generation = controller.session.generation
        undo_index = controller.session.undo_stack.index()
        edit_generation = getattr(page, '_autosave_generation', 0)
        runtime = getattr(project, '_studio_state_runtime', None)
        revision_id = getattr(runtime, 'revision', 0)
        operation_ids = save_operation_ids(page, project, revision_id)
        watcher = observe_save_edits(runtime)
        new_edits = watcher.__enter__()
        from .unified_background import BackgroundRevision, capture_background
        with trace.activate(), trace.span('gui.snapshot'), gui_collection_window('save_capture', max_seconds=1):
            revision = capture_background(page, project, revision_id, storage=save_project_fn is save_project)
        from ..diagnostics.editor_diagnostics import record
        record('MANUAL_SAVE_SNAPSHOT', save_id=trace.save_id,
               duration_ms=trace.events[-1]['duration_ms'], revision=revision_id)
        bind_text(page.save_state, '正在后台保存工程…')
        request = SaveRequest('formal', revision, Path(target), trace,
                              exclusive=conflict or choosing_path, switch=conflict or choosing_path,
                              manual=interactive and on_finished is None,
                              writer=save_project_fn if save_project_fn is not save_project else None)

        def complete(outcome):
            watcher.__exit__(None, None, None)
            if outcome.superseded:
                if on_finished is not None:
                    on_finished(None, RuntimeError('保存请求已由较新版本合并，请按最新状态重试'))
                return
            if controller.session.project is not project or controller.session.generation != session_generation:
                if on_finished is not None:
                    on_finished(outcome.path, outcome.error)
                return
            error = outcome.error
            if error is not None:
                from .unified_background import UnpublishedMedia
                if isinstance(error, UnpublishedMedia):
                    controller.session.undo_stack.resetClean()
                page._formal_save_error = (id(project), session_generation, str(error))
                from .save_refused import offer_copy, waiting_navigation
                leave = waiting_navigation(page)
                page._schedule_autosave()
                from .persistence_queue import SaveConflictError
                if isinstance(error, SaveConflictError) and not choosing_path:
                    page._save_conflict = (id(project), session_generation)
                    # Undoing to the old clean index cannot restore another writer's disk version.
                    controller.session.undo_stack.resetClean()
                    show_save_conflict(page)
                else:
                    reason = _why_not_saved(error)
                    bind_text(page.save_state, reason)
                    page.save_state.setToolTip(f'{tr(reason)}\n{error}')
                record_text_save(operation_ids, kind='formal', revision=revision_id, generation=edit_generation, error=error)
                if token:
                    page._finish_caption_manual_save(token, error=error)
                from ..design.studio_theme import studio_message_box
                if message_box_fn is not None and message_box_fn is not studio_message_box:
                    from PySide6.QtWidgets import QMessageBox
                    message_box_fn(page, QMessageBox.Icon.Critical, '保存失败', str(error))
                elif interactive and on_finished is None and (leave is not None or not isinstance(error, SaveConflictError)):
                    offer_copy(controller, error, leave)    # the line above may be off the screen (Home, narrow bar)
            else:
                if conflict or destination is not None:
                    # This work is in the copy now. Its recovery point would come back over what the
                    # other program saved, the next time the original is opened.
                    from .project_dirty_guard import ProjectDirtyGuard
                    ProjectDirtyGuard(page)._discard_autosaves()
                controller.session.project_path = Path(outcome.path)
                project._studio_disk_version = outcome.disk_version
                from .project_disk import track_open
                track_open(project, outcome.path)
                page._save_conflict = None
                journal = getattr(page, '_timing_journal', None)
                if journal is not None:
                    journal.flush(wait=interactive, timeout=2.0)
                from .save_ownership import access
                with access(project):
                    project.updated_at = outcome.updated_at
                if outcome.refinement:
                    verified = outcome.refinement
                    task = getattr(page, '_refine_task', None)
                    if task is not None and task.task_id == verified['task_id']:
                        task.saved_output_ids = set(verified['output_ids'])
                    page._studio_trace('SentenceRefineSaved', **verified)
                page._formal_save_error = None
                readiness = getattr(page, '_readiness', None)
                if readiness is not None and readiness.ready:
                    readiness.path = str(Path(outcome.path).resolve())
                    readiness.loaded_file_identity = outcome.disk_version[1:5]
                owner = vars(project).get('_formal_owner')
                exposed_after_capture = False
                if isinstance(revision, BackgroundRevision):
                    exposed_after_capture = not revision.current(project)
                elif getattr(revision,'content_token',None) is not None and owner is not None:
                    exposed_after_capture = owner.legacy or (owner.studio_bound and owner.pin(project).content_token is not revision.content_token)
                newer = (controller.session.undo_stack.index() != undo_index or exposed_after_capture
                    or getattr(page, '_autosave_generation', 0) != edit_generation or new_edits[0])
                editor = getattr(page, '_list_inline_editor', None)
                newer = newer or (editor is not None and editor.has_pending_changes())
                if not interactive:
                    # A background completion cannot commit an IME candidate, close an
                    # inline editor, or clear the recovery deadline for its live draft.
                    draft = getattr(page, '_draft_recovery', None)
                    newer = (newer or (draft is not None and draft.snapshot() is not None)
                             or getattr(page, '_canvas_editor', None) is not None
                             or getattr(getattr(page, 'timeline', None), '_inline_editor', None) is not None
                             or getattr(getattr(page, 'translation_text', None), 'dirty', False))
                if newer:
                    stack = controller.session.undo_stack
                    if stack.cleanIndex() != undo_index:
                        # The file now holds the captured version. A clean point anywhere else
                        # stands for what the file used to hold: undoing back to it after Ctrl+S
                        # would close without asking and reopen the undone edit (2026-12-09).
                        stack.resetClean()
                    if page._autosave_deadline.dirty_since is None:
                        page._schedule_autosave()
                    bind_text(page.save_state, '已保存请求版本，仍有新的未保存修改')
                else:
                    controller.session.undo_stack.setClean()
                    page._recovered_autosave_pending = False
                    page._autosave_deadline.mark_succeeded()
                    page._autosave_timer.stop()
                    try:                                    # its translations are safe in the file now
                        from ..subtitle_rules.translation_jobs import project_saved
                        project_saved(project)
                    except Exception:
                        pass
                    draft = getattr(page, '_draft_recovery', None)
                    if draft is not None and draft.snapshot() is not None:
                        bind_text(page.save_state, '已保存工程，编辑草稿尚未确认')
                    else:
                        bind_text(page.save_state, '已保存')
                page.save_state.setToolTip('')
                record_text_save(operation_ids, kind='formal', revision=revision_id, generation=edit_generation)
                if token:
                    page._finish_caption_manual_save(token)
                try:      # 2026-11-20: the user's own extension scripts may listen; never fails the save
                    from ..app import extension_events
                    extension_events.emit('project_saved', path=str(outcome.path), project=project)
                except Exception:
                    pass
            record('MANUAL_SAVE_WRITE', save_id=trace.save_id, generation=revision.generation,
                   **(outcome.phases or {}), thread='studio-persistence')
            if on_finished is not None:
                on_finished(outcome.path, error)
            finished = getattr(page, 'manual_save_finished', None)
            if finished is not None:
                finished.emit()

        return queue_for(page).submit(request, complete)
    except Exception as error:
        if watcher is not None:
            watcher.__exit__(None, None, None)
        trace.stop_gc()
        page._schedule_autosave()
        bind_text(page.save_state, '保存准备失败，修改仍保留，可重试保存')
        page.save_state.setToolTip(str(error))
        if on_finished is not None:
            on_finished(None, error)
        elif interactive:
            from .save_refused import offer_copy, waiting_navigation
            offer_copy(controller, error, waiting_navigation(page))
        return None
    finally:
        page._save_capture_in_progress = False
        if watcher is None:
            trace.stop_gc()



@contextmanager
def observe_save_edits(runtime):
    """Ignore transient selection/analysis deltas; watch persisted mutations."""
    from .studio_runtime_state import DirtyDomain
    changed = [False]

    def consume(delta):
        if delta.dirty & DirtyDomain.AUTOSAVE:
            changed[0] = True

    if runtime is not None:
        runtime.subscribe(consume)
    try:
        yield changed
    finally:
        if runtime is not None:
            runtime.unsubscribe(consume)

@measured('save_wait')
def persist_with_progress(page, revision, path, *, save_project_fn=save_project):
    """Return the durable result synchronously while Qt timers/paint keep running."""
    app = QApplication.instance()
    if app is None:
        raise RuntimeError("正式保存需要运行中的界面")
    target = Path(path)
    result = {}
    finished = threading.Event()
    loop = QEventLoop()
    from ..app.busy_dialog import BusyDialog
    progress = BusyDialog(tr("正在保存工程…"), "", 0, 0, page.window())
    progress.setObjectName("studioManualSaveProgress")
    progress.setWindowTitle(tr("保存工程"))
    progress.setWindowModality(Qt.WindowModality.ApplicationModal)
    # Escape must not dismiss a durable write or let the dirty guard return
    # before its result is known.
    progress.setCancelButton(None)
    progress.setAutoClose(False)
    close_guard = _CloseGuard(page, page.window())
    from ..design.app_events import listen_types
    listen_types(close_guard, 'Close')
    pending_autosave = getattr(page, "_autosave_thread", None)
    write_lock = getattr(page, "_autosave_write_lock", None)

    def persist():
        if save_project_fn is save_project:
            saved, phases = save_project_revision(revision, target)
        else:
            # Preserve the existing injectable boundary without handing a
            # mutable GUI-owned project to a plugin or test writer.
            started = perf_counter()
            detached = SubtitleProject.from_dict(revision.to_payload())
            saved = save_project_fn(detached, target)
            phases = {"persist_ms": (perf_counter() - started) * 1000.0}
        result["path"] = Path(saved)
        result["phases"] = phases

    def work():
        try:
            # An older autosave must finish before the formal file's atomic
            # replacement; otherwise its later mtime could offer stale recovery.
            # This wait is on the writer thread, while Qt keeps processing events.
            if pending_autosave is not None and pending_autosave.is_alive():
                pending_autosave.join()
            if write_lock is None:
                persist()
            else:
                with write_lock:
                    persist()
        except BaseException as exc:
            result["error"] = exc
        finally:
            finished.set()

    def poll():
        if finished.is_set():
            loop.quit()

    timer = QTimer()
    timer.setInterval(16)
    timer.timeout.connect(poll)
    from contextvars import copy_context
    diagnostic_context = copy_context()
    worker = threading.Thread(target=lambda:diagnostic_context.run(work), name="studio-manual-save", daemon=False)
    try:
        # Application modality blocks input without recursively disabling and
        # restyling every widget in a large Studio page.
        progress.show()
        timer.start()
        worker.start()
        while not finished.is_set():
            loop.exec()
    finally:
        timer.stop()
        from ..design.app_events import unlisten
        unlisten(close_guard)
        progress.hide()
        progress.deleteLater()
    error = result.get("error")
    if error is not None:
        if isinstance(error, Exception):
            raise error
        raise RuntimeError(f"保存线程异常退出: {type(error).__name__}") from error
    from ..diagnostics.editor_diagnostics import record
    record("MANUAL_SAVE_WRITE", generation=revision.generation,
           **result["phases"], thread="studio-manual-save")
    return result["path"]

