"""Qt entry points for cover editing tools that do not require Studio or a network."""
import sys
from pathlib import Path

from PySide6.QtCore import QRect, QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QCursor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from .cover_blend_styles import pil_image
from .cover_matting import MODEL_LINKS, create_foreground, discover_models, extract_subject, png_bytes
from .cover_render import read_image_bytes
from .cover_widgets import style_tool_dialog


def _select(editor,layer_id):
    editor.session.selected = {layer_id}
    editor.view.sync_document()
    editor.refresh()


def models_for(editor, directory=None, *, preferred=True):
    from ..runtime_paths import get_runtime_paths
    root = get_runtime_paths().model_root
    choice = directory if directory is not None else editor.settings.value('cover/matting_directory','')
    directories = [Path(choice)] if choice else []
    models = discover_models([*directories,root/'cover',root/'matting',root,Path.home()/'.u2net'])
    if preferred:
        key = editor.settings.value('cover/matting_model','')
        if key:
            models.sort(key=lambda model:str(model.path)!=key)
    return models


class ModelDialog(QDialog):
    def __init__(self,editor):
        super().__init__(editor)
        style_tool_dialog(self,'coverModelDialog')
        self.setWindowTitle('本地抠图模型')
        self.editor = editor
        self.directory = str(editor.settings.value('cover/matting_directory',''))
        layout = QVBoxLayout(self)
        info = QLabel('可直接离线使用内置抠图。要启用 AI，将可信 ONNX 权重放入模型目录，\n并确保本机 Python 环境含 onnxruntime；不联网推理，不自动安装。')
        layout.addWidget(info)
        self.path = QLabel()
        self.path.setWordWrap(True)
        layout.addWidget(self.path)
        choose = QPushButton('选择权重所在目录…')
        choose.clicked.connect(self.browse)
        layout.addWidget(choose)
        self.listing = QComboBox()
        self.listing.setMinimumContentsLength(20)
        self.listing.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        layout.addWidget(self.listing)
        layout.addWidget(QLabel('下载指引（打开浏览器） · 使用前确认各模型许可，尤其是 RMBG 商用条款。'))
        links = QHBoxLayout()
        layout.addLayout(links)
        for name,url in MODEL_LINKS.items():
            link = QPushButton(name+' ↗')
            link.clicked.connect(lambda _,url=url:QDesktopServices.openUrl(QUrl(url)))
            links.addWidget(link)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText('应用')
        buttons.button(QDialogButtonBox.Cancel).setText('取消')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.reload()

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self,'选择本机模型目录',self.directory)
        if folder:
            self.directory = folder
            self.reload()

    def reload(self):
        self.path.setText(self.directory or '自动探测：应用模型目录、cover / matting 子目录及 .u2net')
        self.listing.clear()
        self.listing.addItem('自动选择可用模型，否则使用内置回退','')
        for model in models_for(self.editor,self.directory,preferred=False):
            self.listing.addItem(model.family+' · '+str(model.path),str(model.path))
        self.listing.setCurrentIndex(max(0,self.listing.findData(self.editor.settings.value('cover/matting_model',''))))


def matte(editor,source):
    document = editor.session.document
    asset,source_id,generation = source.asset,source.id,editor.session.document_generation
    if asset not in document.assets:
        editor.status.setText('图层素材缺失，请先重新定位图片。')
        return
    data,models = document.assets[asset],models_for(editor)
    def process():
        result,method = extract_subject(pil_image(read_image_bytes(data)),models)
        return png_bytes(result),method
    def finished(result):
        current = editor.session.document.layer(source_id)
        if generation!=editor.session.document_generation or current is None or current.asset!=asset:
            editor.status.setText('源图已更换，未插入旧前景。')
            return
        png,method = result
        created = []
        editor.session.edit('抠出主体置顶压字',lambda doc:created.append(create_foreground(doc,source_id,png).id))
        _select(editor,created[0])
        editor.status.setText('主体已置顶，底图保留 · '+method)
    return editor.run_job('本机抠图',process,finished)


def select_video(editor,filename=None):
    from .cover_frame_picker import FramePicker, full_frame, sample_frames
    if not filename:
        filename,_ = QFileDialog.getOpenFileName(editor,'从本机视频选帧',editor.directory('frame_directory'),
                    '本地视频 (*.mp4 *.mov *.mkv *.avi *.webm *.m4v *.ts *.m2ts *.flv *.wmv);;所有文件 (*)')
    if not filename:
        return
    generation = editor.session.document_generation
    path = Path(filename)
    try:
        stat = path.stat()
    except OSError:
        editor.status.setText('无法读取该视频，底图保持不变。')
        return
    stamp = (stat.st_size,stat.st_mtime_ns)
    def picked(candidates):
        if generation!=editor.session.document_generation:
            return
        picker = FramePicker(path,candidates,editor)
        if picker.exec()!=QDialog.Accepted:
            return
        candidate = picker.current
        def decode():
            if (path.stat().st_size,path.stat().st_mtime_ns)!=stamp:
                raise ValueError('视频已更换，未覆盖底图')
            image = full_frame(path,candidate.pts)
            return png_bytes(image),image.size
        def insert(result):
            if generation!=editor.session.document_generation:
                return
            def update(doc):
                old = doc.layer(doc.background_id)
                if old and old.locked:
                    raise ValueError('底图已锁定，未替换')
                layer = doc.add_image(result[0],f'{path.stem} · {candidate.seconds:.3f}s',result[1],background=True)
                layer.style.pop('retouch',None)
                doc.source = dict(video_path=str(path),milliseconds=round(candidate.seconds*1000),pts=candidate.pts,decode='pyav')
            editor.session.edit('选帧 · 替换底图',update)
            _select(editor,editor.session.document.background_id)
            editor.settings.setValue('cover/frame_directory',str(path.parent))
            editor.status.setText(f'已使用 {candidate.seconds:.3f} 秒的原分辨率帧 · 其他图层保留')
        editor.run_job('读取原分辨率帧',decode,insert)
    return editor.run_job('本地选帧与清晰度评分',lambda:sample_frames(path),picked)


def _windows_screen_pixel(screen, point):
    import ctypes
    from ctypes import wintypes
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    user.GetDC.argtypes, user.GetDC.restype = [wintypes.HWND], wintypes.HDC
    user.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi.GetPixel.argtypes, gdi.GetPixel.restype = [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.DWORD
    origin = screen.geometry().topLeft()
    position = origin + (point-origin)*screen.devicePixelRatio()
    def read_pixel(owner, device, horizontal, vertical):
        if not device:
            return 0xffffffff
        try:
            return gdi.GetPixel(device,horizontal,vertical)
        finally:
            user.ReleaseDC(owner,device)

    value = read_pixel(None,user.GetDC(None),position.x(),position.y())
    if value==0xffffffff:
        user.WindowFromPoint.argtypes, user.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
        user.GetWindowDC.argtypes, user.GetWindowDC.restype = [wintypes.HWND], wintypes.HDC
        user.GetWindowRect.argtypes, user.GetWindowRect.restype = [wintypes.HWND,ctypes.POINTER(wintypes.RECT)], wintypes.BOOL
        location = wintypes.POINT(position.x(),position.y())
        handle = user.WindowFromPoint(location)
        bounds = wintypes.RECT()
        if handle and user.GetWindowRect(handle,ctypes.byref(bounds)):
            value = read_pixel(handle,user.GetWindowDC(handle),location.x-bounds.left,location.y-bounds.top)
    if value==0xffffffff:
        return QColor()
    return QColor(value&255,(value>>8)&255,(value>>16)&255)


def sample_screen(point):
    screen = QGuiApplication.screenAt(point)
    if screen is None:
        return QColor()
    if sys.platform=='win32':
        color = _windows_screen_pixel(screen,point)
        if color.isValid():
            return color
        widget = QApplication.widgetAt(point) or QApplication.topLevelAt(point)
        if widget is None:
            return QColor()
        window = widget.window()
        local = window.mapFromGlobal(point)
        pixmap = window.grab(QRect(local.x(),local.y(),1,1))
    else:
        local = point-screen.geometry().topLeft()
        pixmap = screen.grabWindow(0,local.x(),local.y(),1,1)
    return pixmap.toImage().pixelColor(0,0) if not pixmap.isNull() else QColor()


class ScreenDropper(QWidget):
    picked = Signal(QColor)
    unavailable = Signal()

    def __init__(self,parent):
        super().__init__(parent,Qt.Tool|Qt.FramelessWindowHint|Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFixedSize(1,1)
        self.move(parent.mapToGlobal(parent.rect().topLeft()))

    def start(self):
        self.show()
        self.activateWindow()
        self.grabMouse(QCursor(Qt.CrossCursor))
        self.grabKeyboard()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            color = sample_screen(event.globalPosition().toPoint())
            if color.isValid():
                self.picked.emit(color)
            else:
                self.unavailable.emit()
        self.close()

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape:
            self.close()

    def closeEvent(self,event):
        self.releaseKeyboard()
        self.releaseMouse()
        super().closeEvent(event)


def run_command(editor,key):
    if editor.busy:
        return
    editor.flush_text()
    layer = editor.selected_layer()
    if key=='pointer':
        editor.view.brush = editor.view.brush_drag = None
        editor.view.unsetCursor()
        editor.view.setFocus()
        editor.status.setText('移动工具')
    elif key=='models':
        dialog = ModelDialog(editor)
        if dialog.exec()==QDialog.Accepted:
            editor.settings.setValue('cover/matting_directory',dialog.directory)
            editor.settings.setValue('cover/matting_model',dialog.listing.currentData())
    elif key=='frames':
        select_video(editor)
    elif key=='matte':
        source = layer if layer and layer.kind=='image' else editor.session.document.layer(editor.session.document.background_id)
        if source and source.kind=='image':
            matte(editor,source)
        else:
            editor.status.setText('请导入底图，或选中一张要抠出主体的图片。')
    elif key=='eyedrop':
        dropper = ScreenDropper(editor)
        def picked(color):
            value = color.name()
            if layer and layer.kind=='text' and not layer.locked:
                def set_color(doc):
                    style = doc.layer(layer.id).style
                    style['color'] = value
                    if style.get('effects'):
                        style['effects'].setdefault('fill',{})['color'] = value
                editor.session.edit('屏幕吸管 · 文字填色',set_color)
                editor.status.setText('已应用到文字填色：'+value)
            else:
                QApplication.clipboard().setText(value)
                editor.status.setText('已复制屏幕颜色：'+value)
        dropper.picked.connect(picked)
        dropper.unavailable.connect(lambda:editor.status.setText('系统未提供该屏幕像素；未更改填色或剪贴板。'))
        editor.status.setText('点击任一屏幕像素取色，Esc / 右键取消。')
        QTimer.singleShot(0,dropper.start)
    elif layer is None or layer.locked or (key!='effects' and layer.kind!='image'):
        editor.status.setText('请先选中一个未锁定的'+('图层。' if key=='effects' else '图像图层。'))
    elif key in ('mosaic','smear'):
        editor.view.brush,editor.view.free_mode = key,False
        editor.view.setCursor(Qt.CrossCursor)
        editor.view.setFocus()
        editor.status.setText('拖动绘制；[ / ] 调笔刷，Esc 退出。分享隐私遮挡请导出扁平 PNG/JPEG，不要分享含原图的工程或 PSD。')
    elif key in ('filters','effects'):
        from .cover_style_panel import RecipeDialog
        dialog = RecipeDialog(editor,layer,key=='filters')
        if dialog.exec()==QDialog.Accepted:
            style,opacity = dialog.recipe()
            def apply(doc):
                target = doc.layer(layer.id)
                target.style,target.opacity = style,opacity
            editor.session.edit('图像调色' if key=='filters' else '图层混合与样式',apply)
