"""Studio entry: freeze the existing full-frame route, then edit static assets."""
from pathlib import Path
import os
import sys
import tempfile
import time

from PySide6.QtCore import QEvent, QObject, QSettings, Qt, QTimer
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QMenu, QToolButton, QWidget

from .cover_document import CoverDocument

from ..i18n import bind_text
from ..projects.project_display_name import display_project_name

from ..i18n import tr


def __getattr__(name):
    """Load editor types on the first actual preparation, preserving public aliases."""
    if name in {"CoverEditor", "CoverJob"}:
        from .cover_editor import CoverEditor, CoverJob
        globals().update(CoverEditor=CoverEditor, CoverJob=CoverJob)
        return globals()[name]
    if name == "CoverRenderer":
        from .cover_render import CoverRenderer
        globals()[name] = CoverRenderer
        return CoverRenderer
    raise AttributeError(name)


class StudioCoverController(QObject):
    _WORKSPACE_INPUT = frozenset({
        QEvent.Close, QEvent.KeyPress, QEvent.KeyRelease, QEvent.Shortcut, QEvent.ShortcutOverride,
        QEvent.MouseButtonPress, QEvent.MouseButtonRelease, QEvent.MouseButtonDblClick,
        QEvent.ContextMenu, QEvent.Wheel, QEvent.TouchBegin, QEvent.DragEnter, QEvent.Drop,
    })

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.settings = QSettings('2ByteASR', '2ByteASR')
        self.editor = None
        self.local_editor = None
        self.editors = []
        self.busy = False
        self.last_receipt = None
        self._capture_generation = 0
        self._update_editor = None
        self._idle_editor = None
        self._preparing_editor = None
        self._prepare_timer = QTimer(self)
        self._prepare_timer.setSingleShot(True)
        self._prepare_timer.timeout.connect(self.prewarm_editor)
        self._blank_open_queued = False
        self._blank_project = None
        self._blank_fallback = QTimer(self)
        self._blank_fallback.setSingleShot(True)
        self._blank_fallback.timeout.connect(self._open_queued_blank)

    def show_editor(self, document=None, *, local=False, preview=None, after_first_paint=None):
        # Keep an edited cover intact when another screenshot or template opens.
        if self.editor is not None and document is None:
            self.editor.show()
            self.editor.raise_()
            self.editor.activateWindow()
            return self.editor
        editor, self._idle_editor = self._idle_editor, None
        if editor is None and self._preparing_editor is not None:
            editor, self._preparing_editor = self._preparing_editor, None
            editor.finish_preparation()
            self._configure_editor(editor)
        if editor is None:
            editor = self._build_editor(document if preview is None else None)
            if preview is not None:
                editor.view.renderer.adopt(preview)
                editor.session.reset(document)
                editor._autosave.stop()
        else:
            document = document or CoverDocument()
            editor.last_export = ''
            editor.frame_document = document.snapshot() if document.source.get('captured_at') else None
            if preview is not None:
                editor.view.renderer.adopt(preview)
            editor.session.reset(document, clean=not document.layers)
            editor._autosave.stop()
            editor.view.fit_canvas()
            bind_text(editor.status, '封面编辑只影响独立封面工程。')
        if preview is not None and document.source.get('captured_at') and editor.frame_document is None:
            editor.frame_document = document.snapshot()
        project = getattr(self.page, 'project', None)
        project_id = getattr(project, 'project_id', None)
        project_path = getattr(self.page, 'project_path', None)

        def export_name():
            current = getattr(self.page, 'project', None)
            if project_id is None:
                return ''
            if getattr(current, 'project_id', None) == project_id:
                return display_project_name(path=getattr(self.page, 'project_path', None), project=current)
            return display_project_name(path=project_path, project=project)

        editor.project_export_name = export_name
        self.editor = editor
        self.local_editor = editor
        if os.name == 'nt' and not self.editors:
            from ..design.app_events import listen
            listen(self, self._WORKSPACE_INPUT, self._cover_input_event)
        self.editors.append(editor)
        if after_first_paint is not None:
            editor.view.after_first_paint = lambda: after_first_paint(editor)
        editor.show()
        return editor

    def prewarm_editor(self):
        if (self._idle_editor is not None or self.editor is not None
                or getattr(self.page, '_close_requested', False)):
            return
        if self._blank_open_queued and (not self.page.isVisible()
                or getattr(self.page, 'project', None) is not self._blank_project):
            self._open_queued_blank()
        requested = self._blank_open_queued and not self._blank_fallback.isActive()
        if not requested and self._preparation_busy():
            self._prepare_timer.start(250)
            return
        if self._preparing_editor is None:
            self._preparing_editor = sys.modules[__name__].CoverEditor(None, self.page.window(), prepare_in_slices=True)
        self._advance_editor_preparation()

    def _preparation_busy(self):
        from ..playback.playback_gc_budget import input_collection_deferred

        readiness = getattr(self.page, '_readiness', None)
        video = getattr(self.page, 'video', None)
        return (getattr(readiness, 'active', False) or not getattr(video, '_paused', True)
                or getattr(video, '_buffered_play_pending', False)
                or getattr(video, '_startup_play_requested', False)
                or QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or QApplication.activePopupWidget() is not None
                or QApplication.activeModalWidget() is not None or input_collection_deferred())

    def _advance_editor_preparation(self):
        editor = self._preparing_editor
        if editor is None:
            return
        if getattr(self.page, '_close_requested', False):
            self._preparing_editor = None
            editor.deleteLater()
        elif editor.advance_preparation():
            self._preparing_editor = None
            self._configure_editor(editor)
            editor.ensurePolished()
            editor.winId()
            self._idle_editor = editor
            if self._blank_open_queued:
                self._open_queued_blank()
        else:
            self._prepare_timer.start(1)

    def _build_editor(self, document):
        editor = sys.modules[__name__].CoverEditor(document, self.page.window())
        self._configure_editor(editor)
        return editor

    def _configure_editor(self, editor):
        editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        if os.name == 'nt':
            # WindowModal disables/re-enables the entire Studio widget tree on
            # each show/hide. The cover owns input without that broadcast.
            editor.setWindowModality(Qt.NonModal)
        editor.add_frame_action('换一帧画面', lambda:self.begin_frame_update(editor),
                                '先收起封面窗口；在播放器里找好画面，再点“制作封面 → 当前截图”换上，标题和贴图保留。')
        editor.closed.connect(lambda: self._editor_closed(editor))

    def _editor_closed(self,editor):
        if editor in self.editors:self.editors.remove(editor)
        if self.editor is editor:self.editor=None
        if self.local_editor is editor:self.local_editor=None
        if self._update_editor is editor:self._update_editor=None
        if os.name == 'nt' and not self.editors:
            from ..design.app_events import unlisten
            unlisten(self)
        editor.project_export_name = None
        editor.view.after_first_paint = None
        if self._idle_editor is None:
            self._idle_editor = editor
        else:
            editor.deleteLater()

    def _visible_editor(self):
        return next((editor for editor in reversed(self.editors) if editor.isVisible()), None)

    def blocks_workspace_input(self):
        return os.name == 'nt' and self._visible_editor() is not None

    def _cover_input_event(self, watched, event):
        editor = self._visible_editor()
        if editor is None:
            return False
        owner = self.page.window()
        kind = event.type()
        receiver = watched
        if kind == QEvent.Shortcut:
            while receiver is not None and not isinstance(receiver, QWidget):
                receiver = receiver.parent()
        if isinstance(receiver, QWindow):
            if receiver is not owner.windowHandle():
                return False
        elif not isinstance(receiver, QWidget) or receiver.window() is not owner:
            return False
        if kind == QEvent.Close and receiver not in (owner, owner.windowHandle()):
            return False
        if kind in (QEvent.Close, QEvent.MouseButtonPress, QEvent.KeyPress):
            editor.raise_()
            editor.activateWindow()
        if kind == QEvent.Close:
            event.ignore()
        else:
            event.accept()
        return True

    def begin_frame_update(self, editor):
        self._update_editor=editor
        editor.hide()
        bind_text(self.page.save_state, '请定位新画面，再点“制作封面 → 当前截图”更新此封面的底图。')

    def new_cover(self):
        return self.show_editor(CoverDocument())

    def open_blank_from_menu(self):
        if not self.page.isVisible():
            return self.new_cover()
        if self._blank_open_queued:
            return
        from ..playback.playback_gc_budget import note_gui_interaction
        note_gui_interaction()
        self._blank_open_queued = True
        self._blank_project = getattr(self.page, 'project', None)
        self.page.save_state.installEventFilter(self)
        bind_text(self.page.save_state, '正在打开封面编辑器…')
        self._blank_fallback.start(40)

    def eventFilter(self, watched, event):
        if watched is self.page.save_state and event.type() == QEvent.Paint and self._blank_open_queued:
            watched.removeEventFilter(self)
            self._blank_fallback.stop()
            QTimer.singleShot(0, self, self._open_queued_blank)
        return super().eventFilter(watched, event)

    def _open_queued_blank(self):
        self.page.save_state.removeEventFilter(self)
        self._blank_fallback.stop()
        if not self._blank_open_queued:
            return
        project = self._blank_project
        if not self.page.isVisible() or getattr(self.page, 'project', None) is not project:
            self._blank_open_queued = False
            self._blank_project = None
            return
        if self._idle_editor is None and self.editor is None:
            if self._preparing_editor is None:
                self.prewarm_editor()
            elif self._prepare_timer.remainingTime() > 1:
                self._prepare_timer.start(1)
            return
        self._blank_open_queued = False
        self._blank_project = None

        def ready(editor):
            if (self.editor is editor and getattr(self.page, 'project', None) is project
                    and self.page.save_state.text() == tr('正在打开封面编辑器…')):
                bind_text(self.page.save_state, '封面编辑器已打开。')

        self.show_editor(CoverDocument(), after_first_paint=ready)

    def select_template(self):
        if self._update_editor is not None:
            self._update_editor.show()
            self._update_editor=None
        if getattr(self.page,'project',None) is not None and getattr(self.page.project,'media',None):
            return self.create(choose_template=True)
        return self._pick_template(None)

    def _pick_template(self, frame, preview=None):
        from .cover_local_library import LocalCoverLibrary
        from .cover_templates_ui import TemplatePicker
        picker = TemplatePicker(LocalCoverLibrary(), self.settings, self.page, local=True,
                                has_frame=frame is not None, frame=frame, defer_preview=True)
        try:
            if picker.exec() != QDialog.Accepted:
                return
            editor = self.show_editor(frame if frame is not None else CoverDocument(), preview=preview)
            if not picker.selected.get('blank'):
                editor.apply_template(picker.selected, replace=picker.replace.isChecked(), texts=picker.selected_texts,
                                      loaded_document=picker.selected_document)
        finally:
            picker.deleteLater()

    def create(self, *, choose_template=False):
        if self.busy:
            bind_text(self.page.save_state, '正在准备已冻结的高清底图…')
            return
        if (self.page.project is None or not getattr(self.page.project, 'media', None)
                or not str(getattr(self.page.project.media, 'path', '')).strip()):
            bind_text(self.page.save_state, '当前没有可截图的视频；可选择“新建封面”或“选择模板”。')
            if choose_template:self._pick_template(None)
            return
        # Take an immutable revision at the click. Expanding it into the
        # renderer's document and compiling the frame belong to the worker.
        from ..exports.export_timeline import export_project_snapshot
        from ..exports.video_export import capture_video_graph
        started = time.perf_counter()
        milliseconds = int(self.page.timeline.playhead_ms)
        subtitles = str(self.settings.value('cover/subtitles', 'true')).lower() not in ('false', '0')
        self._capture_generation += 1
        generation=self._capture_generation
        source_project=self.page.project
        target=self._update_editor if not choose_template else None
        document_id=target.session.document.id if target is not None else None
        source_path = str(getattr(self.page, 'project_path', '') or '')
        self.busy = True
        bind_text(self.page.save_state, '正在制作封面：后台读取高清底图…')
        store = getattr(self.page, '_revision_store', None)
        try:
            revision = store.persistence if store is not None and store.project is source_project else None
            project = export_project_snapshot(source_project) if revision is None else None
            graph = capture_video_graph(source_project) if revision is None else None
            self.page.video.set_paused(True)
        except Exception as exc:
            self.busy = False
            bind_text(self.page.save_state, '制作封面失败：{value0}', value0=str(exc))
            return
        job = sys.modules[__name__].CoverJob(self)
        def work():
            from ..exports.frame_export import save_project_frame
            from ..system.platform_media import ffmpeg_tool
            if revision is not None:
                from ..projects.studio_project import SubtitleProject
                owner = SubtitleProject.from_dict(revision.to_payload(), owned=True)
                frame_project = export_project_snapshot(owner)
                frame_graph = capture_video_graph(owner)
            else:
                frame_project, frame_graph = project, graph
            with tempfile.TemporaryDirectory(prefix='2byte-cover-frame-') as directory:
                receipt = save_project_frame(frame_project, frame_graph, milliseconds, directory, '封面底图',
                    subtitles=subtitles, require_video_frame=True,
                    ffmpeg=ffmpeg_tool(root=Path(__file__).resolve().parents[2]))
                data = Path(receipt['path']).read_bytes()
            document = CoverDocument(width=receipt['width'], height=receipt['height'])
            document.source = dict(project_id=frame_project.project_id, project_path=source_path,
                                   milliseconds=milliseconds, subtitles=subtitles,
                                   captured_at=document.created_at, decode=receipt['decode'])
            document.add_image(data, '冻结当前帧.png', (document.width, document.height), background=True)
            return document, receipt, sys.modules[__name__].CoverRenderer(preview=True).prepare(document)
        def complete(result):
            self.busy = False
            job.deleteLater()
            if generation!=self._capture_generation or self.page.project is not source_project:
                bind_text(self.page.save_state, '工程已切换，已丢弃旧取帧结果。')
                return
            document, receipt, preview = result
            receipt['open_elapsed_seconds'] = time.perf_counter()-started
            self.last_receipt = receipt
            if choose_template:
                self._pick_template(document, preview)
            elif target is not None:
                if target not in self.editors or target.session.document.id!=document_id:
                    bind_text(self.page.save_state, '封面已关闭或切换，已丢弃旧取帧结果。')
                    return
                target.use_frozen_frame(document)
                target.show();target.raise_()
                self._update_editor=None
            else:
                self.show_editor(document, preview=preview)
            bind_text(self.page.save_state, '封面底图已冻结；字幕如已包含，则为图片像素。')
        def failed(message):
            self.busy = False
            job.deleteLater()
            if generation!=self._capture_generation or self.page.project is not source_project:return
            bind_text(self.page.save_state, '制作封面失败：{value0}；可重试或从本地图片新建。', value0=message)
            if target in self.editors:target.show()
            if choose_template:self._pick_template(None)
        job.finished.connect(complete, Qt.ConnectionType.QueuedConnection)
        job.failed.connect(failed, Qt.ConnectionType.QueuedConnection)
        job.start(work)

    def from_image(self):
        from .cover_render import image_filter,load_image_file
        path,_=QFileDialog.getOpenFileName(self.page,tr('从图片制作封面'),str(self.settings.value('cover/image_directory','')),image_filter())
        if not path:return
        try:
            data,image=load_image_file(path)
            document=CoverDocument(width=image.width(),height=image.height())
            document.add_image(data,Path(path).name,(image.width(),image.height()),background=True)
            self.show_editor(document)
        except (ValueError,OSError) as exc:bind_text(self.page.save_state, '读取封面底图失败：{value0}', value0=str(exc))

    def open_document(self):
        path, _ = QFileDialog.getOpenFileName(self.page, tr('打开封面工程'),
            str(self.settings.value('cover/project_directory', '')), '封面 (*.psd *.2bytecover)')
        if path:
            editor = self.new_cover()
            editor.open_document(path)


def install_cover_button(page, layout):
    controller = StudioCoverController(page)
    page.cover_controller = controller
    if os.name == 'nt':
        from .cover_action_menu import CoverMenuButton

        button = CoverMenuButton(page)
        button.setPopupMode(QToolButton.InstantPopup)
        menu = button.menu()
    else:
        button = QToolButton()
        menu = QMenu(button)
        from ..design.tool_menu import set_click_menu
        set_click_menu(button, menu)
    bind_text(button, '制作封面')
    bind_text(button, '本地封面编辑：当前截图、新建封面或选择模板', property='toolTip')
    button.setObjectName('rangeAction')
    from ..design.themed_icons import install_themed_icon
    install_themed_icon(button, 'fa5s.image', 'secondary')
    button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    button.setProperty('menuOnly', True)
    menu.addAction('当前截图', controller.create)
    menu.addAction('新建封面', controller.open_blank_from_menu)
    menu.addAction('选择模板', controller.select_template)
    layout.addWidget(button)
    page.make_cover_button = button
