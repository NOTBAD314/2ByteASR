"""Local cover entry: a runtime is only launched after an explicit choice."""
from pathlib import Path

from PySide6.QtCore import Qt, QSettings, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from .cover_document import CoverDocument
from .cover_gimp_runtime import DOWNLOAD_URL, discover_runtimes, inspect_runtime


class CoverWorkbench(QDialog):
    def __init__(self, document=None, parent=None):
        super().__init__(parent, Qt.Window)
        self.setWindowTitle('制作封面 · 选择编辑方式')
        self.resize(820, 610)
        self.setMinimumSize(640, 480)
        self.settings = QSettings('2ByteASR', '2ByteASR')
        self.original = (document or CoverDocument()).snapshot()
        self.has_document = document is not None
        self.pending_path = None
        self.runtime = None
        self.gimp = None
        self.gimp_windows = []
        self.local_editors = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        self.preview = QLabel()
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(320, 160)
        layout.addWidget(self.preview, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.status)
        self.installations = QComboBox()
        self.installations.currentIndexChanged.connect(self.select_detected)
        layout.addWidget(self.installations)
        options = QHBoxLayout()
        self.workspace = QComboBox()
        self.workspace.addItem('封面精简工作区', 'cover')
        self.workspace.addItem('完整工具 / 默认工作区', 'full')
        self.workspace.setCurrentIndex(max(0, self.workspace.findData(self.settings.value('cover/gimp_workspace', 'cover'))))
        options.addWidget(self.workspace)
        self.choose_button = QPushButton('选择已安装位置…')
        self.choose_button.clicked.connect(self.choose_path)
        options.addWidget(self.choose_button)
        self.download_button = QPushButton('下载 GIMP')
        self.download_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(DOWNLOAD_URL)))
        options.addWidget(self.download_button)
        layout.addLayout(options)
        actions = QHBoxLayout()
        self.gimp_button = QPushButton('使用 GIMP 编辑')
        self.gimp_button.clicked.connect(self.use_gimp)
        actions.addWidget(self.gimp_button)
        self.local_button = QPushButton('使用本地简易编辑')
        self.local_button.clicked.connect(self.use_local)
        actions.addWidget(self.local_button)
        self.save_frame_button = QPushButton('保存当前帧…')
        self.save_frame_button.clicked.connect(self.save_frame)
        actions.addWidget(self.save_frame_button)
        back = QPushButton('返回 Studio')
        back.clicked.connect(self.hide)
        actions.addWidget(back)
        layout.addLayout(actions)
        self.note = QLabel('GIMP 将在独立窗口中编辑。首次下载/安装由你决定；安装后的日常编辑无需联网。\n'
                           'XCF 保留可编辑文字，PNG/JPEG 用于发布；PSD 交换版会栅格化文字和部分效果。')
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        from .studio_theme import apply_secondary_surface_theme
        apply_secondary_surface_theme(self)
        self.refresh_runtime()
        self.refresh_preview()
        preferred = self.local_button if self.settings.value('cover/editor') == 'local' else self.gimp_button
        preferred.setDefault(True)

    def refresh_runtime(self):
        self.workspace.setCurrentIndex(max(0, self.workspace.findData(self.settings.value('cover/gimp_workspace', 'cover'))))
        configured = str(self.settings.value('cover/gimp_path', '')).strip()
        self.runtime = None
        self.installations.blockSignals(True)
        self.installations.clear()
        problem = ''
        if configured:
            try:
                self.runtime = inspect_runtime(configured)
            except (OSError, ValueError) as exc:
                problem = str(exc)
        detected = discover_runtimes()
        if self.runtime:
            detected = [self.runtime] + [r for r in detected if r.root != self.runtime.root]
        for runtime in detected:
            self.installations.addItem(f'GIMP {runtime.version} · {runtime.executable}', runtime)
        self.installations.blockSignals(False)
        self.installations.setVisible(bool(detected))
        if self.runtime:
            self.runtime_state = 'configured'
            self.status.setText(f'已配置且可用 · GIMP {self.runtime.version}\n{self.runtime.executable}')
        elif configured:
            # Do not silently replace a stale configured path with a detected one.
            self.runtime_state = 'unavailable'
            self.installations.setCurrentIndex(-1)
            self.status.setText(f'已配置位置不可用：{configured}\n{problem}。请选择已安装位置，或使用本地简易编辑。')
        elif detected:
            self.runtime = detected[0]
            self.runtime_state = 'detected'
            self.status.setText('检测到兼容安装，尚未选择使用。点击“使用 GIMP 编辑”后才会保存选择并启动。')
        else:
            self.runtime_state = 'unavailable'
            self.status.setText('尚未找到兼容 GIMP。可下载、选择已安装位置，或直接使用本地简易编辑。')
        self.gimp_button.setEnabled(self.runtime is not None)

    def select_detected(self, index):
        if index < 0:
            self.runtime = None
            self.gimp_button.setEnabled(False)
            return
        self.runtime = self.installations.itemData(index)
        self.runtime_state = 'detected'
        self.gimp_button.setEnabled(True)
        self.status.setText('已选中兼容安装；点击“使用 GIMP 编辑”后保存选择并启动。')

    def choose_path(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择 GIMP 安装中的 bin/gimp-3.exe',
            str(self.settings.value('cover/gimp_path', '')), 'GIMP 3 (gimp-3.exe)')
        if not path:
            return
        try:
            runtime = inspect_runtime(path)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc) + '；可重新选择，或使用本地简易编辑。')
            return
        self.settings.setValue('cover/gimp_path', str(runtime.executable))
        self.settings.sync()
        self.refresh_runtime()

    def use_gimp(self):
        if self.runtime is None:
            return
        try:
            runtime = inspect_runtime(self.runtime.executable)
        except (OSError, ValueError) as exc:
            self.refresh_runtime()
            self.status.setText('GIMP 位置已失效：' + str(exc) + '；请选择新位置。')
            return
        self.settings.setValue('cover/gimp_path', str(runtime.executable))
        self.settings.setValue('cover/editor', 'gimp')
        self.settings.setValue('cover/gimp_workspace', self.workspace.currentData())
        self.settings.sync()
        try:
            from .cover_gimp_workbench import CoverWorkbench as GimpWorkbench
            if self.gimp is None or self.gimp.session.dead or self.gimp.session.runtime.root != runtime.root:
                if self.gimp is not None:
                    self.gimp.hide()
                self.gimp = GimpWorkbench(self.original if self.has_document else None, self.parentWidget(),
                                          runtime=runtime, initial_path=self.pending_path)
                # Changing runtime must not discard another window's unsaved
                # quick-title input or close its native documents.
                self.gimp_windows.append(self.gimp)
            elif not self.gimp.session.is_ready:
                self.status.setText('GIMP 仍在连接中，请等待桥接就绪后再打开新封面。')
                self.gimp.show()
                return
            elif self.pending_path:
                self.gimp.open_document(self.pending_path, confirmed=True)
            elif self.has_document:
                self.gimp.new_frame(self.original)
            else:
                self.gimp.present()
            if self.gimp.session.dead:
                self.status.setText(self.gimp.status.text() + ' 可重新选择位置或使用本地简易编辑。')
                return
            if self.gimp.session.mode != self.workspace.currentData():
                self.gimp.set_workspace(self.workspace.currentData())
            self.gimp.show()
            self.pending_path = None
            self.has_document = False
            self.hide()
        except (OSError, ValueError, RuntimeError) as exc:
            self.status.setText('无法打开 GIMP：' + str(exc) + '；可重新选择位置或使用本地简易编辑。')

    def use_local(self):
        if self.pending_path and Path(self.pending_path).suffix.lower() == '.xcf':
            self.status.setText('本地简易编辑不支持 XCF；原件保持不变。请选择 GIMP 打开，或从 Studio 当前帧新建。')
            return
        from .cover_editor import CoverEditor
        editor = CoverEditor(self.original, self.parentWidget())
        self.local_editors.append(editor)
        editor.destroyed.connect(lambda: self.local_editors.remove(editor) if editor in self.local_editors else None)
        if self.pending_path:
            editor.open_document(self.pending_path)
        self.settings.setValue('cover/editor', 'local')
        self.settings.sync()
        self.pending_path = None
        editor.show()
        self.hide()
        return editor

    def new_frame(self, document):
        self.original = document.snapshot()
        self.has_document = True
        self.pending_path = None
        self.refresh_preview()
        self.refresh_runtime()

    def open_document(self, path, **_):
        self.pending_path = str(path)
        self.has_document = False
        self.save_frame_button.setEnabled(False)
        self.preview.setText('打开封面 · ' + Path(path).name)
        self.status.setText('待打开：' + str(path) + '\n请选择编辑方式；原件不会被自动覆盖。')

    def refresh_preview(self):
        self.frame = None
        layer = self.original.layer(self.original.background_id)
        if layer:
            self.frame = self.original.assets.get(layer.asset)
        self.save_frame_button.setEnabled(bool(self.frame))
        if self.frame:
            pixmap = QPixmap()
            pixmap.loadFromData(self.frame)
            self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.preview.setText('选择编辑方式后，可打开封面、选择模板或添加本地图片')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.pending_path:
            self.preview.setText('打开封面 · ' + Path(self.pending_path).name)
        else:
            self.refresh_preview()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_runtime()
        if self.pending_path:
            self.status.setText('待打开：' + self.pending_path + '\n请选择编辑方式；原件不会被自动覆盖。')

    def save_frame(self):
        if not self.frame:
            return
        path, _ = QFileDialog.getSaveFileName(self, '保存当前帧',
            str(Path(str(self.settings.value('cover/export_directory', ''))) / '当前帧.png'), 'PNG 图片 (*.png)')
        if path:
            from .cover_psd import atomic_bytes
            if not path.lower().endswith('.png'):
                path += '.png'
            try:
                from PySide6.QtCore import QBuffer, QIODevice
                from .cover_render import read_image_bytes
                buffer = QBuffer()
                buffer.open(QIODevice.WriteOnly)
                if not read_image_bytes(self.frame).save(buffer, 'PNG'):
                    raise OSError('无法编码当前帧')
                atomic_bytes(path, bytes(buffer.data()))
                self.settings.setValue('cover/export_directory', str(Path(path).parent))
                self.status.setText('当前帧已保存：' + path)
            except (OSError, ValueError) as exc:
                self.status.setText('保存失败，可重试：' + str(exc))


__all__ = ['CoverWorkbench']
