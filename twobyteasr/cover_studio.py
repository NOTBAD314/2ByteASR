"""Studio entry: freeze the existing full-frame route, then edit static assets."""
from pathlib import Path
import tempfile
import time

from PySide6.QtCore import QObject, QSettings
from PySide6.QtWidgets import QFileDialog, QMenu, QToolButton

from .cover_document import CoverDocument
from .cover_editor import CoverEditor, CoverJob


class StudioCoverController(QObject):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.settings = QSettings('2ByteASR', '2ByteASR')
        self.editor = None
        self.local_editor = None
        self.busy = False
        self.last_receipt = None

    def show_editor(self, document=None, *, local=False):
        import os
        local = local or os.environ.get('TWOBYTEASR_ACCEPTANCE_SCENARIO') == 'cover-editor'
        if local and self.editor is not None and not isinstance(self.editor,CoverEditor):
            if self.local_editor is None:
                self.local_editor=CoverEditor(document,self.page.window())
                self.local_editor.destroyed.connect(lambda:setattr(self,'local_editor',None))
            self.local_editor.show();self.local_editor.raise_();self.local_editor.activateWindow()
            return self.local_editor
        if self.editor is not None:
            if document is not None and not isinstance(self.editor,CoverEditor):
                self.editor.new_frame(document)
            self.editor.show()
            self.editor.raise_()
            self.editor.activateWindow()
            return self.editor
        if local:
            editor = CoverEditor(document, self.page.window())
        else:
            from .cover_workbench import CoverWorkbench
            editor = CoverWorkbench(document, self.page.window())
        self.editor = editor
        editor.destroyed.connect(self._editor_closed)
        editor.show()
        return editor

    def _editor_closed(self):
        self.editor = None

    def create(self):
        if self.busy:
            self.page.save_state.setText('正在准备已冻结的高清底图…')
            return
        if (self.page.project is None or not getattr(self.page.project, 'media', None)
                or not str(getattr(self.page.project.media, 'path', '')).strip()):
            self.from_image()
            return
        # Capture before opening any chooser or waiting for a video seek ACK.
        from .export_timeline import export_project_snapshot
        from .video_export import capture_video_graph
        started = time.perf_counter()
        project = export_project_snapshot(self.page.project)
        graph = capture_video_graph(self.page.project)
        milliseconds = int(self.page.timeline.playhead_ms)
        subtitles = str(self.settings.value('cover/subtitles', 'true')).lower() not in ('false', '0')
        source_path = str(getattr(self.page, 'project_path', '') or '')
        self.page.video.set_paused(True)
        self.busy = True
        self.page.save_state.setText('正在制作封面：后台读取高清底图…')
        job = CoverJob(self)
        def work():
            from .frame_export import save_project_frame
            with tempfile.TemporaryDirectory(prefix='2byte-cover-frame-') as directory:
                receipt = save_project_frame(project, graph, milliseconds, directory, '封面底图',
                    subtitles=subtitles, ffmpeg=Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin/ffmpeg.exe')
                data = Path(receipt['path']).read_bytes()
            document = CoverDocument(width=receipt['width'], height=receipt['height'])
            document.source = dict(project_id=project.project_id, project_path=source_path,
                                   milliseconds=milliseconds, subtitles=subtitles,
                                   captured_at=document.created_at, decode=receipt['decode'])
            document.add_image(data, '冻结当前帧.png', (document.width, document.height), background=True)
            return document, receipt
        def complete(result):
            self.busy = False
            job.deleteLater()
            document, receipt = result
            receipt['open_elapsed_seconds'] = time.perf_counter()-started
            self.last_receipt = receipt
            self.show_editor(document)
            self.page.save_state.setText('封面底图已冻结；字幕如已包含，则为图片像素。')
        def failed(message):
            self.busy = False
            job.deleteLater()
            self.page.save_state.setText('制作封面失败：'+message+'；可重试或从本地图片新建。')
        job.finished.connect(complete)
        job.failed.connect(failed)
        job.start(work)

    def from_image(self):
        from .cover_render import image_filter,load_image_file
        path,_=QFileDialog.getOpenFileName(self.page,'从图片制作封面',str(self.settings.value('cover/image_directory','')),image_filter())
        if not path:return
        try:
            data,image=load_image_file(path)
            document=CoverDocument(width=image.width(),height=image.height())
            document.add_image(data,Path(path).name,(image.width(),image.height()),background=True)
            self.show_editor(document)
        except (ValueError,OSError) as exc:self.page.save_state.setText('读取封面底图失败：'+str(exc))

    def open_document(self):
        path, _ = QFileDialog.getOpenFileName(self.page, '打开封面工程',
            str(self.settings.value('cover/xcf_directory', '')), '封面 (*.xcf *.psd *.2bytecover)')
        if path:
            editor = self.show_editor()
            if isinstance(editor,CoverEditor):editor.open_document(path)
            else:
                from PySide6.QtCore import QTimer
                def open_ready():
                    from shiboken6 import isValid
                    if not isValid(editor) or editor.session.dead:return
                    if not editor.session.is_ready:QTimer.singleShot(100,open_ready)
                    else:editor.open_document(path,confirmed=True)
                open_ready()


def install_cover_button(page, layout):
    controller = StudioCoverController(page)
    page.cover_controller = controller
    button = QToolButton()
    button.setText('制作封面')
    button.setToolTip('冻结当前工程帧，进入本地 GIMP；离线编辑、XCF 模板、图片与 PSD 导出')
    button.setPopupMode(QToolButton.MenuButtonPopup)
    button.clicked.connect(controller.create)
    menu = QMenu(button)
    subtitles = menu.addAction('底图包含软件字幕（文字将成为像素）')
    subtitles.setCheckable(True)
    subtitles.setChecked(str(controller.settings.value('cover/subtitles', 'true')).lower() not in ('false', '0'))
    subtitles.toggled.connect(lambda checked: controller.settings.setValue('cover/subtitles', checked))
    menu.addSeparator()
    menu.addAction('从本地图片新建封面…', controller.from_image)
    menu.addAction('打开可编辑封面工程…', controller.open_document)
    menu.addAction('旧封面轻量编辑…', lambda:controller.show_editor(local=True))
    button.setMenu(menu)
    layout.addWidget(button)
    page.make_cover_button = button
