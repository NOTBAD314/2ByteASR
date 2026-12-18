"""Per-generation attachments. Only the active worker keeps pasted PNGs alive."""
import hashlib
import io
from pathlib import Path
import tempfile
import threading

from PySide6.QtCore import Qt, Signal, QEvent, QSize
from PySide6.QtGui import QIcon, QImage, QKeySequence, QPixmap
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QPushButton, QSizePolicy, QToolButton, QVBoxLayout,
)

from ..app import vision_settings_ui
from ..i18n import bind_text, tr


def checked_path(value):
    from PIL import Image, ImageOps
    path = Path(value).absolute()
    if str(path).startswith(('\\\\', '//')) or path.suffix.lower() not in {'.jpg','.jpeg','.png','.webp'} or not path.is_file():
        raise ValueError(tr('只接受本地 PNG、JPEG 或 WebP 静态图片。'))
    with path.open('rb') as stream:
        raw = stream.read(12*1024**2+1)
    if len(raw) > 12*1024**2:
        raise ValueError(tr('单张图片不能超过 12 MiB。'))
    try:
        with Image.open(io.BytesIO(raw),formats=['PNG','JPEG','WEBP']) as image:
            if getattr(image, 'is_animated', False):
                raise ValueError(tr('请将动画导出为一张静态图片。'))
            if image.width*image.height > 24_000_000:
                raise ValueError(tr('单张图片不能超过 2400 万像素。'))
            image.thumbnail((160,100))
            thumb = ImageOps.exif_transpose(image).convert('RGBA')
            preview = QImage(thumb.tobytes(), thumb.width, thumb.height, QImage.Format_RGBA8888).copy()
    except (Image.DecompressionBombError, OSError, SyntaxError) as exc:
        raise ValueError(tr('图片无法读取，请换一张有效图片。')) from exc
    return str(path), hashlib.sha256(raw).hexdigest(), preview


def _route(info):
    if info.get('enabled') and info.get('target') and info.get('model'):
        return (info.get('service'), info['model'], info['target'])


class VisionReferences(QFrame):
    checked = Signal(int,object,str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('visionReferenceDrop')
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._turn = 0
        self.checked.connect(self._checked)
        self._page = parent
        self._destination = self._project_id = None
        self._settings = {}
        self._reviewer = None
        self._judge_mode = 'auto'
        self._requested = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,5,0,5)
        layout.setSpacing(6)
        row = QHBoxLayout()
        self.choose = QPushButton(tr('＋ 参考图'))
        self.choose.setToolTip(tr('选择或拖入最多 3 张 PNG、JPEG、WebP。单张最多 12 MiB、2400 万像素。'))
        self.choose.clicked.connect(self.pick)
        self.purpose = QComboBox()
        for label, value in [('整体','overall'),('配色','palette'),('字形','typography'),('局部造型','shape')]:
            self.purpose.addItem(tr(label),value)
        self.purpose.setAccessibleName(tr('参考范围'))
        self.clear_button = QPushButton(tr('清空'))
        self.clear_button.clicked.connect(self.clear)
        self.configure = QPushButton(tr('模型设置'))
        self.configure.clicked.connect(self.open_settings)
        for button in (self.choose,self.configure,self.clear_button):
            button.setObjectName('studioButton')
            button.setProperty('softSize','sm')
            button.setProperty('softRole','tint')
        row.addWidget(self.choose)
        row.addWidget(self.purpose,1)
        row.addWidget(self.configure)
        layout.addLayout(row)
        thumbs = QHBoxLayout()
        self.slots_ui = []
        for i in range(3):
            tile = QToolButton()
            tile.setMinimumHeight(54)
            tile.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            tile.setIconSize(QSize(72,46))
            tile.setCursor(Qt.PointingHandCursor)
            tile.setStyleSheet('QToolButton {border:1px dashed #82768a;border-radius:8px;}'
                               'QToolButton:hover {border:1px solid #dd779e;background:rgba(231,110,152,28);}')
            tile.clicked.connect(lambda _, idx=i: self.remove(idx) if idx < len(self._paths) else self.pick())
            self.slots_ui.append(tile)
            thumbs.addWidget(tile,1)
        layout.addLayout(thumbs)
        self.attachments = QLabel()
        self.status = QLabel()
        for label in (self.attachments,self.status):
            label.setObjectName('softMeta')
            label.setWordWrap(True)
            label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.attachments)
        actions = QHBoxLayout()
        self.reader = QCheckBox(tr('读参考图'))
        self.judge = QCheckBox(tr('审成片'))
        self.reader.clicked.connect(lambda on:self._toggle('reader',on))
        self.judge.clicked.connect(lambda on:self._toggle('judge',on))
        actions.addWidget(self.reader)
        actions.addWidget(self.judge)
        actions.addStretch()
        actions.addWidget(self.clear_button)
        layout.addLayout(actions)
        layout.addWidget(self.status)
        self.clear()
        self.choose.setEnabled(False)
        self.installEventFilter(self)
        for child in [*self.slots_ui,self.choose,self.purpose,self.reader,self.judge,self.configure,self.clear_button]:
            child.installEventFilter(self)

    def watch_prompt(self, editor):
        editor.installEventFilter(self)
        editor.viewport().installEventFilter(self)

    def _clipboard(self):
        return QApplication.clipboard().mimeData()

    def eventFilter(self, watched, event):
        if self.isVisible():
            if event.type() == QEvent.KeyPress and event.matches(QKeySequence.Paste):
                mime = self._clipboard()
                if mime and mime.hasImage():
                    self.paste(mime)
                    return True
            if event.type() in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
                mime=event.mimeData()
                if mime.hasImage() or mime.hasUrls():
                    if event.type()==QEvent.Drop:
                        self.dropEvent(event)
                    else:
                        self.dragEnterEvent(event)
                    return True
        return super().eventFilter(watched,event)

    def _toggle(self, name, on):
        self._requested[name] = on
        self.refresh(self._settings)

    def open_settings(self):
        page = self._page
        if page is None:
            return
        opener = getattr(page.window(),'_open_ai_settings_dialog',None)
        if callable(opener):
            def refresh():
                from shiboken6 import isValid
                if isValid(self):
                    # Preserve an explicit per-panel opt-out, including on cancel.
                    self._requested={k:v for k,v in self._requested.items() if not v}
                    self.refresh(page.runtime_settings)
            opener(on_finished=refresh)
        else:
            page._open_ai_provider_settings()

    def refresh(self, settings):
        from ..caption_design import vision_review
        self._settings=settings
        models=settings.get('models',{})
        defaults={'reader':models.get('ai_design_reference_mode',models.get('ai_design_vision_mode','auto'))!='off',
                  'judge':models.get('ai_design_vision_mode','auto')!='off'}
        allow={key:self._requested.get(key,value) for key,value in defaults.items()}
        self._judge_mode = models.get('ai_design_vision_mode','auto')
        if self._judge_mode=='off':
            self._judge_mode='auto'
        probe=dict(settings,models=dict(models,ai_design_reference_mode='auto',ai_design_vision_mode=self._judge_mode))
        try:
            reading=vision_review.reference_status(probe)
        except (AttributeError, OSError, RuntimeError, ValueError):
            reading=dict(message=tr('请先配置读图模型。'))
        judging=vision_settings_ui.status(probe)
        for widget,info,key in ((self.reader,reading,'reader'),(self.judge,judging,'judge')):
            widget.setEnabled(bool(_route(info)))
            widget.setChecked(widget.isEnabled() and allow[key])
            widget.setToolTip(vision_settings_ui.destination(info) if widget.isEnabled()
                              else tr('请在模型设置中配置支持看图的服务。'))
        old=(self._destination,self._reviewer)
        route=_route(reading) if self.reader.isChecked() else None
        changed=self._destination!=route and bool(self.pending or self._paths)
        if changed:
            self.clear()
        self._destination=route
        self._reviewer=_route(judging) if self.judge.isChecked() else None
        self.choose.setEnabled(bool(route))
        self.purpose.setEnabled(bool(route))
        lookup=getattr(self._page,'ai_look_up_subject',None)
        online=lookup is None or lookup.isChecked()
        if route:
            source=tr('参考图优先，未选时用联网公开图片') if online else tr('仅发送所选参考图')
            note=tr('读图 1 次 · {model} · {origin}',model=vision_settings_ui.destination(reading),origin=source)
            if reading.get('hostname'):
                note+=' · '+reading['hostname']
            if reading.get('needs_probe'):
                note+=tr(' · 另发一张无隐私测试卡验证读图能力')
        else:
            note=tr('已关闭读图，不发送参考图。') if self.reader.isEnabled() else str(reading.get('message') or tr('请配置读图模型。'))
        if self._reviewer:
            note+='\n'+tr('成片最多 3 轮 · {model} · 仅中性底关键帧',model=vision_settings_ui.destination(judging))
        else:
            note+='\n'+tr('成片仅检查结构和像素。')
        note+=tr(' 不发送视频。')
        self.status.setText(note)
        self.status.setToolTip(note)
        self._tiles()
        if changed:
            self.attachments.setText(tr('读图目标变更，已清空参考图。'))
        return changed or (self.isVisible() and old!=(route,self._reviewer))

    def bind_project(self, project):
        if self._project_id != id(project):
            self.clear()
            self._project_id = id(project)

    def paths(self):
        return list(self._paths) if self.choose.isEnabled() else []

    def snapshot(self):
        if self.pending:
            raise ValueError(tr('正在检查参考图，请稍后再生成。'))
        return dict(ai_design_reference_images=self.paths(),
                    ai_design_reference_hashes=list(self._hashes),
                    ai_design_reference_purpose=self.purpose.currentData(),
                    ai_design_reference_mode='auto' if self._destination else 'off',
                    ai_design_reference_target=self._destination[2] if self._destination else '',
                    ai_design_vision_mode=self._judge_mode if self._reviewer else 'off',
                    ai_design_vision_target=self._reviewer[2] if self._reviewer else '')

    def keep_alive(self):
        return tuple(self._temporary.values())

    def clear(self):
        self._turn += 1
        self.pending = False
        self._paths, self._hashes, self._temporary, self._thumbs = [], [], {}, []
        self._tiles()

    def _tiles(self):
        for i,tile in enumerate(self.slots_ui):
            filled=i<len(self._paths)
            tile.setEnabled(self.choose.isEnabled() and not self.pending)
            tile.setIcon(QIcon(QPixmap.fromImage(self._thumbs[i])) if filled else QIcon())
            tile.setText('' if filled else '＋')
            tile.setToolTip(tr('移除参考图 {n}',n=i+1) if filled else tr('添加参考图'))
            tile.setAccessibleName(tile.toolTip())
        self.clear_button.setVisible(bool(self._paths or self.pending))
        self.attachments.setText(tr('正在本机检查图片…') if self.pending else
            tr('已选 {n}/3 · 点击缩略图移除',n=len(self._paths)) if self._paths else tr('拖入图片或 Ctrl+V 粘贴 · 最多 3 张'))

    def remove(self,index):
        if not self.pending and 0<=index<len(self._paths):
            self._temporary.pop(self._paths.pop(index),None)
            self._hashes.pop(index)
            self._thumbs.pop(index)
            self._tiles()

    def paste(self,mime):
        if not mime.hasImage():
            return False
        image=mime.imageData()
        if isinstance(image,QPixmap):
            image=image.toImage()
        if not isinstance(image,QImage) or image.isNull() or image.width()*image.height()>24_000_000:
            self.attachments.setText(tr('图片无效或超过 2400 万像素。'))
            return False
        return self._submit([],image)

    def add(self,paths):
        return self._submit(list(dict.fromkeys(str(Path(p).absolute()) for p in paths)),None)

    def _submit(self,paths,image):
        if not self.choose.isEnabled() or self.pending:
            return False
        if self._page is not None:
            self.bind_project(self._page.project)
        if len(set(paths+self._paths))+int(image is not None)>3:
            self.attachments.setText(tr('最多 3 张，请点击缩略图移除一张。'))
            return False
        if not paths and image is None:
            return False
        self._turn += 1
        turn=self._turn
        self.pending=True
        self._tiles()

        def read():
            try:
                if image is not None:
                    temp=tempfile.TemporaryDirectory(prefix='2byte-reference-',ignore_cleanup_errors=True)
                    path=Path(temp.name)/'paste.png'
                    rgb=image.convertToFormat(QImage.Format_RGBA8888)
                    clean=QImage(rgb.constBits(),rgb.width(),rgb.height(),rgb.bytesPerLine(),rgb.format())
                    if not clean.save(str(path),'PNG'):
                        raise OSError()
                    result=[(*checked_path(path),temp)]
                else:
                    result=[checked_path(p) for p in paths]
                error=''
            except (OSError, ValueError, SyntaxError, RuntimeError,TypeError) as exc:
                result,error=[],str(exc) if isinstance(exc,ValueError) else tr('无法读取图片。')
            try:
                self.checked.emit(turn,result,error)
            except RuntimeError:
                pass
        threading.Thread(target=read,name='design-reference-hash',daemon=True).start()
        return True

    def _checked(self,turn,result,error):
        if turn!=self._turn:
            return
        self.pending=False
        for item in result:
            path,digest,thumb=item[:3]
            if path in self._paths:
                self.remove(self._paths.index(path))
            self._paths.append(path)
            self._hashes.append(digest)
            self._thumbs.append(thumb)
            if len(item)>3:
                self._temporary[path]=item[3]
        self._tiles()
        if error:
            self.attachments.setText(error)

    def pick(self):
        paths,_ = QFileDialog.getOpenFileNames(self,tr('选择参考图'),'',tr('图片 (*.png *.jpg *.jpeg *.webp)'))
        if paths:
            self.add(paths)

    def dragEnterEvent(self,event):
        mime=event.mimeData()
        urls=mime.urls()
        if self.choose.isEnabled() and ((urls and all(url.isLocalFile() for url in urls)) or mime.hasImage()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self,event):
        mime=event.mimeData()
        urls=mime.urls()
        if (self.add([u.toLocalFile() for u in urls]) if urls and all(u.isLocalFile() for u in urls) else self.paste(mime)):
            event.acceptProposedAction()
        else:
            event.ignore()


def install(page,layout):
    refs=page.ai_vision_refs=VisionReferences(page)
    refs.watch_prompt(page.ai_prompt)
    bind_text(page.ai_look_up_subject,'联网查主题外观')
    bind_text(page.ai_look_up_subject,'用主题名搜索资料。开启读图后优先分析所选参考图，未选时可分析公开图片。'
              '关闭联网搜索不影响已选参考图，关闭读图即可禁止发送参考图。',property='toolTip')
    layout.insertWidget(layout.indexOf(page.ai_prompt)+1,refs)

    def refresh():
        precise=page.ai_design_detail.currentData()=='precision'
        refs.setVisible(precise)
        if precise:
            refs.bind_project(page.project)
            refs.refresh(page.runtime_settings)
        else:
            refs.clear()
    page.ai_design_detail.currentIndexChanged.connect(refresh)
    page.ai_effect_scope.currentIndexChanged.connect(refresh)
    page.ai_look_up_subject.toggled.connect(refresh)
    refresh()
