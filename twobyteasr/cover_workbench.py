"""Application shell around the real Photopea editor, PSD templates and drafts."""
from __future__ import annotations
import json
import base64
from pathlib import Path
import time
import uuid

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QDialogButtonBox,QFileDialog,
    QFormLayout,QHBoxLayout,QInputDialog,QLabel,QLineEdit,QMenu,QMessageBox,QPushButton,QSpinBox,
    QToolBar,QToolButton,QVBoxLayout,QWidget)

from .cover_document import CoverDocument
from .cover_editor import CoverEditor,CoverJob
from .cover_library import CoverLibrary
from .cover_photopea import PhotopeaPane
from .cover_psd import atomic_bytes,encode_psd,psd_id,psd_metadata
from .cover_templates_ui import TemplatePicker

FIND_LAYER = 'function findLayer(ls,id){for(var i=0;i<ls.length;i++){var l=ls[i];if(l.id==id)return l;if(l.layers){var c=findLayer(l.layers,id);if(c)return c;}}return null;}'
LAYER_QUERY = '''(function(){var d=app.activeDocument,a=[];function scan(ls){for(var i=0;i<ls.length;i++){var l=ls[i];a.push({id:l.id,name:l.name,kind:l.kind,text:l.kind==LayerKind.TEXT?l.textItem.contents:""});if(l.layers)scan(l.layers);}}scan(d.layers);return {layers:a,width:d.width,height:d.height,history:d.historyStates.length};})()'''


class CoverWorkbench(QDialog):
    def __init__(self,document=None,parent=None):
        super().__init__(parent,Qt.Window)
        self.setWindowModality(Qt.ApplicationModal);self.setAttribute(Qt.WA_DeleteOnClose)
        self.setObjectName('coverWorkbench');self.resize(1440,900);self.setMinimumSize(800,550)
        self.settings=QSettings('2ByteASR','2ByteASR');self.library=CoverLibrary()
        self.original=(document or CoverDocument()).snapshot()
        self.document_id=uuid.uuid4().hex;self.filename='';self.last_psd=None
        self.dirty=True;self.busy=False;self.revision=0;self.template_id='';self.slots={}
        self.strategy='fill';self.focus=(.5,.5);self.metrics=[];self.jobs=set();self.layer_info=[]
        self.local_editor=None;self._closing=False;self._loading=True;self._placing=False;self._draft_revision=-1;self._first_open=True
        base=self.original.layer(self.original.background_id)
        self.frame=self.original.assets.get(base.asset) if base else None
        self.slots={'background':psd_id(base.id)} if base else {}
        texts=[l for l in self.original.layers if l.kind=='text']
        if texts:self.slots['title']=psd_id(texts[-1].id)
        layout=QVBoxLayout(self);layout.setContentsMargins(4,4,4,4);layout.setSpacing(3)
        self.toolbar=QToolBar();layout.addWidget(self.toolbar);self.actions={}
        def action(key,title,slot,shortcut=None):
            a=QAction(title,self);a.triggered.connect(slot)
            if shortcut:a.setShortcut(shortcut)
            self.toolbar.addAction(a);self.actions[key]=a;return a
        action('templates','模板',self.templates)
        action('frame','换入当前帧',self.replace_frame)
        action('open','打开 PSD',self.open_dialog)
        action('save','保存 PSD',self.save_dialog)
        action('export','导出图片',self.export_dialog)
        menu=QMenu(self)
        for title,slot in [('另存为 PSD…',lambda:self.save_dialog(save_as=True)),('添加图片 / 透明贴图…',self.add_image),
                           ('载入本地字体…',self.add_font),('当前封面保存为模板…',self.save_template_dialog),
                           ('更新此模板…',lambda:self.save_template_dialog(update=True)),('空白新建',self.new_document),
                           ('本地轻量编辑（离线 / 旧工程）',self.open_local),('重新加载 Photopea…',self.reload)]:
            menu.addAction(title,slot)
        more=QToolButton();more.setText('更多');more.setMenu(menu);more.setPopupMode(QToolButton.InstantPopup);self.toolbar.addWidget(more)
        self.quick=QLineEdit();self.quick.setPlaceholderText('模板主标题 · Enter 应用');self.quick.setMaximumWidth(300)
        self.quick.returnPressed.connect(self.change_title);self.toolbar.addWidget(self.quick)
        self.font_notice=QLabel();self.font_notice.setWordWrap(True);self.font_notice.hide();layout.addWidget(self.font_notice)
        self.recovery=QWidget();row=QHBoxLayout(self.recovery);row.setContentsMargins(6,2,6,2)
        row.addWidget(QLabel('发现未完成的本地草稿。恢复不会覆盖手动保存的 PSD。'),1)
        restore=QPushButton('恢复草稿');restore.clicked.connect(self.restore_draft);row.addWidget(restore)
        dismiss=QPushButton('忽略');dismiss.clicked.connect(self.dismiss_draft);row.addWidget(dismiss)
        layout.addWidget(self.recovery);self.recovery.setVisible(bool(self.library.draft()))
        self.host=QVBoxLayout();layout.addLayout(self.host,1)
        self.status=QLabel('正在连接 Photopea；可通过“更多”进入本地轻量编辑。');self.status.setWordWrap(True);layout.addWidget(self.status)
        self.setStyleSheet('QDialog#coverWorkbench {background:#202623;color:#d9e1dd;} QToolBar {background:#202623;border:0;spacing:4px;} '
            'QToolButton,QPushButton {min-height:26px;padding:2px 8px;background:#35473d;color:#dce6df;border:1px solid #506256;border-radius:3px;} '
            'QLabel {color:#bccfc0;} QLineEdit {min-height:26px;background:#17201a;color:#e1e9e3;}')
        self._view_fit=QTimer(self);self._view_fit.setSingleShot(True);self._view_fit.setInterval(300)
        self._view_fit.timeout.connect(self.fit_window)
        self._make_pane()
        self.autosave=QTimer(self);self.autosave.setSingleShot(True);self.autosave.setInterval(8000);self.autosave.timeout.connect(self.save_draft)
        QApplication.instance().installEventFilter(self)
        self.update_title()

    def _make_pane(self):
        self.pane=PhotopeaPane(self);self.host.addWidget(self.pane)
        self.pane.ready.connect(self.initialize)
        self.pane.state.connect(self.status.setText)
        self.pane.failed.connect(self.failed)
        self.pane.action.connect(lambda action:self.open_dialog() if action=='open' else self.save_dialog(save_as=action=='save-as'))
        self.pane.viewport_changed.connect(self._view_fit.start)

    def fit_window(self):
        if not self.isVisible() or self.pane.faulted:return
        if self.busy or self._loading or self._placing or self.pane.pending or self.pane.queue:
            self._view_fit.start();return
        def fitted(_):
            self.pane.reset_viewport_scroll()
            QTimer.singleShot(120,self.pane.reset_viewport_scroll)
        self.pane.command('app.UI.fitTheArea();',fitted,document=self.document_id,label='适应窗口')

    def initialize(self):
        from .font_metadata import resolve_local_face
        fonts={resolve_local_face('Source Han Sans SC',900,'Heavy')[0].file}
        for layer in self.original.layers:
            if layer.kind=='text':
                face,warning=resolve_local_face(layer.style.get('family',''),layer.style.get('weight',900),layer.style.get('font_style',''))
                if warning:self.status.setText(warning)
                fonts.add(face.file)
        def prepared(data):
            for filename in sorted(fonts):self.pane.open_bytes(Path(filename).read_bytes(),'',lambda _:None,font=True)
            self.open_bytes(data,filename=self.filename,slots=self.slots)
        if self.last_psd:prepared(self.last_psd)
        else:self.job('准备可编辑文档',lambda:encode_psd(self.original),prepared)

    def job(self,label,function,callback):
        if self.busy:return False
        self.busy=True;start=time.perf_counter();self.status.setText(label+'…')
        worker=CoverJob(self);self.jobs.add(worker)
        def clean():self.busy=False;self.jobs.discard(worker);worker.deleteLater()
        def success(value):
            clean();self.metrics.append(dict(action=label,seconds=time.perf_counter()-start))
            try:callback(value)
            except Exception as exc:self.failed(str(exc))
        def fail(message):clean();self.failed(message)
        worker.finished.connect(success);worker.failed.connect(fail);worker.start(function);return True

    def failed(self,message):
        self._closing=False;self._loading=False;self._placing=False
        self.status.setText(message+'；当前页面未刷新，未标记为已保存。')

    def available(self):
        if self.busy or self.pane.pending or self.pane.queue or self._loading or self._placing:
            self.status.setText('正在完成上一项操作，请稍候。');return False
        if self.pane.faulted:
            self.status.setText('页面连接已中断；使用“更多 → 重新加载”恢复最近快照，或进入本地编辑。');return False
        return True

    def open_bytes(self,data,*,filename='',slots=None,template='',after=None):
        self._loading=True;document=uuid.uuid4().hex
        def opened(_):
            self.document_id=document;self.filename=filename;self.template_id=template;self.slots=dict(slots or {})
            self.last_psd=data;self.dirty=not bool(filename)
            self._loading=False;self.revision+=1;self._draft_revision=-1
            def loaded():
                if after:after()
                elif self._first_open and not self.library.draft() and str(self.settings.value('cover/start_last_template','false')).lower()=='true':
                    key=str(self.settings.value('cover/last_template',''))
                    if key:
                        try:
                            entry=self.library.get(key)
                            if not entry.get('deleted'):QTimer.singleShot(50,lambda:self.apply_template(entry,True))
                        except (ValueError,OSError):pass
                self._first_open=False
            self.update_title()
            label=Path(filename).stem if filename else '封面草稿'
            self.pane.command('app.activeDocument.name='+json.dumps(label)+';app.UI.fitTheArea();',
                lambda _:self.refresh_layers(loaded),document=self.document_id,label='显示封面')
            self.status.setText('Photopea 已就绪 · 本地字体已载入 · PSD 保留图层；Photopea 需要联网。')
        self.pane.open_bytes(data,document,opened)

    def refresh_layers(self,after=None):
        def receive(value):
            self.layer_info=(value or {}).get('layers',[])
            for layer in self.layer_info:
                if layer['id']==self.slots.get('title'):self.quick.setText(layer.get('text','').replace('\r','\n'))
            if after:after()
        self.pane.query(LAYER_QUERY,receive,document=self.document_id)

    def update_title(self):
        self.setWindowTitle(('● ' if self.dirty else '')+(Path(self.filename).name if self.filename else '未命名封面')+' · Photopea / 2ByteASR')

    def mark_dirty(self):
        self.dirty=True;self.revision+=1;self.update_title();self.autosave.start()

    def eventFilter(self,watched,event):
        if isinstance(watched,QWidget) and (watched is self.pane.web or self.pane.web.isAncestorOf(watched)):
            if event.type() in (QEvent.MouseButtonRelease,QEvent.KeyRelease,QEvent.InputMethod) and not self._loading and self.pane.web.isEnabled():
                self.mark_dirty()
            if event.type() in (QEvent.DragEnter,QEvent.DragMove) and event.mimeData().hasUrls():
                event.acceptProposedAction();return True
            if event.type()==QEvent.Drop and event.mimeData().hasUrls():
                paths=[url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]
                if paths:QTimer.singleShot(0,lambda:self.drop_files(paths))
                event.acceptProposedAction();return True
        return super().eventFilter(watched,event)

    def drop_files(self,paths):
        if len(paths)==1 and Path(paths[0]).suffix.lower() in ('.psd','.2bytecover'):self.open_document(paths[0])
        else:
            remaining=list(paths)
            def next_image():
                if not remaining or not self.available():return
                path=Path(remaining.pop(0))
                try:data=path.read_bytes()
                except OSError as exc:self.failed(str(exc));return
                self.place_image(data,path.name,after=next_image)
            next_image()

    def directory(self,key):
        value=str(self.settings.value('cover/'+key,''))
        return value if value and Path(value).is_dir() else str(Path.home()/'Pictures')

    def maybe_discard(self,continuation):
        if not self.available():return False
        if not self.dirty:return True
        answer=QMessageBox.warning(self,'封面有未保存修改','保存 PSD 后继续？草稿不等于手动保存。',QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
        if answer==QMessageBox.Save:self.save_dialog(after=continuation);return False
        return answer==QMessageBox.Discard

    def open_dialog(self):
        if not self.maybe_discard(self.open_dialog):return
        path,_=QFileDialog.getOpenFileName(self,'打开 PSD 或旧封面',self.directory('psd_directory'),'封面 (*.psd *.2bytecover)')
        if path:self.open_document(path,confirmed=True)

    def open_document(self,path,confirmed=False):
        if not confirmed and not self.maybe_discard(lambda:self.open_document(path,True)):return
        def work():
            if Path(path).suffix.lower()=='.2bytecover':return encode_psd(CoverDocument.load(path)),[]
            data=Path(path).read_bytes();self.library.check_psd(data)
            metadata=psd_metadata(path);fonts=set()
            def scan(layers):
                for layer in layers:
                    text=layer.get('text') or {}
                    font=text.get('style',{}).get('font',{}).get('name')
                    if font:fonts.add(font)
                    for run in text.get('styleRuns',[]):
                        font=run.get('style',{}).get('font',{}).get('name')
                        if font:fonts.add(font)
                    scan(layer.get('children',[]))
            scan(metadata['layers']);return data,fonts
        def loaded(result):
            from .font_metadata import local_faces
            data,fonts=result;faces={face.postscript:face for face in local_faces()};missing=[]
            for name in fonts:
                face=faces.get(name)
                if face:self.pane.open_bytes(Path(face.file).read_bytes(),'',lambda _:None,font=True)
                else:missing.append(name)
            self.font_notice.setText('本机未找到字体：'+', '.join(missing)+'。Photopea 可能使用在线字体或替代字体；请核对画面，或通过“更多”载入原字体。')
            self.font_notice.setVisible(bool(missing))
            self.open_bytes(data,filename=str(path) if str(path).lower().endswith('.psd') else '')
        self.job('读取封面',work,loaded)

    def save_dialog(self,checked=False,*,save_as=False,after=None):
        if not self.available():return False
        path=self.filename
        if save_as or not path:
            path,_=QFileDialog.getSaveFileName(self,'保存可编辑 PSD',str(Path(self.directory('psd_directory'))/(Path(path).name if path else '我的封面.psd')),'Photoshop 文档 (*.psd)')
        if not path:self._closing=False;return False
        if not path.lower().endswith('.psd'):path+='.psd'
        return self.save_document(path,after)

    def save_document(self,path,after=None):
        revision=self.revision;document=self.document_id
        def received(data):
            def saved(_):
                if document!=self.document_id:return
                self.last_psd=data;self.filename=str(path);self.dirty=self.revision!=revision
                self.settings.setValue('cover/psd_directory',str(Path(path).parent));self.update_title()
                self.status.setText('PSD 已原子保存 · '+str(path))
                if after and not self.dirty:after()
            self.job('写入 PSD',lambda:atomic_bytes(path,data),saved)
        self.pane.export(document,'psd',received);return True

    def export_dialog(self):
        if not self.available():return
        path,kind=QFileDialog.getSaveFileName(self,'导出最终封面',str(Path(self.directory('export_directory'))/'封面.png'),'PNG (*.png);;JPEG (*.jpg)')
        if not path:return
        suffix='jpg' if 'JPEG' in kind else 'png'
        if Path(path).suffix.lower() not in ('.png','.jpg','.jpeg'):path+='.'+suffix
        self.export_document(path)

    def export_document(self,path):
        fmt='jpg' if Path(path).suffix.lower() in ('.jpg','.jpeg') else 'png'
        self.pane.export(self.document_id,fmt,lambda data:self.job('导出图片',lambda:atomic_bytes(path,data),
            lambda _: (self.settings.setValue('cover/export_directory',str(Path(path).parent)),self.status.setText('已导出 '+str(path)))))

    def add_font(self):
        if not self.available():return
        path,_=QFileDialog.getOpenFileName(self,'载入本地字体','','字体 (*.otf *.ttf)')
        if path:self.pane.open_bytes(Path(path).read_bytes(),'',lambda _:self.status.setText('字体已载入当前编辑会话。'),font=True)

    def add_image(self,path=None):
        if not self.available():return
        if not isinstance(path,str):
            path,_=QFileDialog.getOpenFileName(self,'添加图片 / 透明贴图',self.directory('image_directory'),'图片 (*.png *.jpg *.jpeg *.webp)')
        if path:self.place_image(Path(path).read_bytes(),Path(path).name)

    def replace_frame(self):
        if not self.available():return
        if not self.frame:self.status.setText('本次没有 Studio 冻结帧，可从“更多”添加图片。');return
        if not self.slots.get('background'):self.status.setText('请先在“保存为模板”中指定可替换底图槽位。');return
        self.place_image(self.frame,'当前冻结帧',replace=True)

    def place_image(self,data,name,replace=False,after=None):
        self._placing=True
        target=self.document_id
        slot=self.slots.get('background',0);strategy=self.strategy;fx,fy=self.focus
        # Official App.open(..., asSmart=true) preserves the original asset and
        # avoids Photopea's cross-document duplicate implementation. This data
        # URI is carried in a message body, never an address-bar/query parameter.
        mime='image/png' if data.startswith(b'\x89PNG') else 'image/jpeg'
        uri='data:'+mime+';base64,'+base64.b64encode(data).decode('ascii')
        started=time.monotonic()
        previous={layer['id'] for layer in self.layer_info}
        def finish_place(_):
            code=FIND_LAYER+'var d=app.activeDocument,old=findLayer(d.layers,'+str(slot)+');var l=d.activeLayer;l.allLocked=false;l.name='+json.dumps(name)+';'
            if replace:
                code+='var b=l.bounds,w=b[2].value-b[0].value,h=b[3].value-b[1].value,dw=d.width,dh=d.height;if(old&&w>0&&h>0&&dw>0&&dh>0){'
                code+='var s=Math.'+('min' if strategy=='fit' else 'max')+'(dw/w,dh/h);l.resize(s*100,s*100,AnchorPosition.TOPLEFT);var n=l.bounds;l.translate((dw-w*s)*'+str(fx)+'-n[0].value,(dh-h*s)*'+str(fy)+'-n[1].value);l.move(old,ElementPlacement.PLACEBEFORE);old.remove();'
            code+='var m=__HOST_DATA__;m.value={id:l.id'+(',w:w,h:h,dw:dw,dh:dh,s:s,before:b,after:n' if replace else '')+'};app.echoToOE(JSON.stringify(m));'
            if replace:code+='}else{var m=__HOST_ERROR__;m.error="图片边界或底图槽位无效，原底图保留";app.echoToOE(JSON.stringify(m));}'
            def placed(result):
                self.last_placement=result
                if replace:self.slots['background']=result['id']
                self._placing=False
                self.mark_dirty();self.refresh_layers(after)
            self.pane.command(code,placed,document=target,label='替换底图' if replace else '放置贴图')
        def check_loaded(value):
            if value and value.get('id') not in previous:finish_place(value)
            elif time.monotonic()-started>30:self.failed('放置素材超时，原图层仍保留')
            else:QTimer.singleShot(150,probe)
        def probe():self.pane.query('({id:app.activeDocument.activeLayer.id})',check_loaded,document=target)
        self.pane.command('app.open('+json.dumps(uri)+',null,true);',lambda _:QTimer.singleShot(100,probe),document=target,label='载入本地素材')

    def change_title(self):
        if not self.available():return
        key=self.slots.get('title')
        if not key:self.status.setText('请先指定主标题槽位，或直接使用 Photopea 文字工具。');return
        script=FIND_LAYER+'var l=findLayer(app.activeDocument.layers,'+str(key)+');if(l&&l.kind==LayerKind.TEXT){l.textItem.contents='+json.dumps(self.quick.text().replace('\n','\r'))+';}else{var m=__HOST_ERROR__;m.error="主标题槽位不是可编辑文字";app.echoToOE(JSON.stringify(m));}'
        self.pane.command(script,lambda _:self.mark_dirty(),document=self.document_id,label='修改主标题')

    def templates(self):
        if not self.available():return
        picker=TemplatePicker(self.library,self.settings,self)
        if picker.exec()!=QDialog.Accepted:return
        entry=picker.selected
        if entry.get('blank'):self.new_document();return
        if self.maybe_discard(lambda:self.apply_template(entry,picker.replace.isChecked())):self.apply_template(entry,picker.replace.isChecked())

    def apply_template(self,entry,replace=True):
        self.strategy=entry.get('strategy','fill');self.focus=entry.get('focus',[.5,.5])
        def loaded():
            self.library.mark_used(entry);self.settings.setValue('cover/last_template',entry['id'])
            if replace and self.frame and self.slots.get('background'):self.replace_frame()
            else:self.mark_dirty()
        self.open_bytes(self.library.asset(entry,'psd').read_bytes(),slots=entry.get('slots'),template=entry['id'],after=loaded)

    def save_template_dialog(self,checked=False,*,update=False):
        if not self.available():return
        if update and not self.template_id:self.status.setText('当前文档未关联模板，请先保存为新模板。');return
        self.refresh_layers(lambda:self._template_form(update))

    def _template_form(self,update):
        dialog=QDialog(self);dialog.setWindowTitle('更新模板母版' if update else '当前封面保存为模板');form=QFormLayout(dialog)
        name=QLineEdit(self.library.get(self.template_id)['name'] if update else '我的封面模板');form.addRow('名称',name)
        combos={}
        for role,label in [('background','可替换底图'),('title','主标题'),('subtitle','副标题')]:
            box=QComboBox();box.addItem('不指定',None)
            for layer in self.layer_info:
                if (role=='background' and layer['kind']!=2) or (role!='background' and layer['kind']==2):box.addItem(layer['name'],layer['id'])
            box.setCurrentIndex(max(0,box.findData(self.slots.get(role))));form.addRow(label,box);combos[role]=box
        strategy=QComboBox();strategy.addItem('填满，保留比例','fill');strategy.addItem('适应，完整显示','fit');strategy.setCurrentIndex(max(0,strategy.findData(self.strategy)));form.addRow('换底图策略',strategy)
        positions=[]
        for label,value in [('横向焦点',self.focus[0]),('纵向焦点',self.focus[1])]:
            box=QSpinBox();box.setRange(0,100);box.setValue(round(value*100));box.setSuffix('%');form.addRow(label,box);positions.append(box)
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);form.addRow(buttons)
        if dialog.exec()!=QDialog.Accepted:return
        self.slots={role:box.currentData() for role,box in combos.items() if box.currentData() is not None}
        self.strategy=strategy.currentData();self.focus=[box.value()/100 for box in positions]
        self.save_template(name.text(),key=self.template_id if update else None)

    def save_template(self,name,key=None):
        def psd_ready(data):
            def png_ready(png):
                def saved(entry):self.template_id=entry['id'];self.status.setText('模板已保存；当前文档与母版分开，草稿不会覆盖模板。')
                self.job('写入模板',lambda:self.library.save(name,data,png,slots=self.slots,strategy=self.strategy,focus=self.focus,key=key),saved)
            self.pane.export(self.document_id,'png',png_ready)
        self.pane.export(self.document_id,'psd',psd_ready)

    def save_draft(self):
        if not self.dirty or self._draft_revision==self.revision:return
        if not self.available():self.autosave.start(10000);return
        revision=self.revision
        def received(data):
            def saved(_):self.last_psd=data;self._draft_revision=revision;self.status.setText('自动草稿已保存 · 尚未手动保存 PSD。')
            self.job('保存草稿',lambda:self.library.save_draft(data,document=self.document_id,filename=self.filename,template=self.template_id,slots=self.slots),saved)
        self.pane.export(self.document_id,'psd',received)

    def restore_draft(self):
        if not self.available():return
        entry=self.library.draft()
        if not entry:return
        data=(self.library.root/entry['file']).read_bytes()
        if entry['kind']!='psd':
            self.job('读取本地草稿',lambda:encode_psd(CoverDocument.load(self.library.root/entry['file'])),lambda value:self._restore(value,entry))
        else:self._restore(data,entry)

    def _restore(self,data,entry):
        self.recovery.hide()
        self.open_bytes(data,slots=entry.get('slots'),template=entry.get('template',''),after=lambda:self.status.setText('已恢复草稿；请另存 PSD。这不是上次手动保存成功的文件。'))

    def dismiss_draft(self):self.library.dismiss_draft();self.recovery.hide()

    def new_document(self):
        if not self.maybe_discard(self.new_document):return
        self.job('新建空白封面',lambda:encode_psd(CoverDocument()),lambda data:self.open_bytes(data))

    def open_local(self):
        # Always retain the original Qt document. Advanced Photopea edits are
        # not flattened into it or advertised as losslessly convertible.
        if self.local_editor:self.local_editor.raise_();return
        self.local_editor=CoverEditor(self.original,self)
        self.local_editor.destroyed.connect(lambda:setattr(self,'local_editor',None))
        self.local_editor.show()
        self.local_editor.status.setText('本地轻量编辑：从本次原始底图/旧工程开始。Photopea 中的高级修改保留在原窗口。')

    def reload(self):
        if self.busy:return
        text='重新加载会恢复最近收到的 PSD/草稿；页面内尚未回传的修改可能丢失。继续？'
        if QMessageBox.warning(self,'重新连接 Photopea',text,QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)!=QMessageBox.Yes:return
        self.autosave.stop();self._view_fit.stop();old=self.pane;self.host.removeWidget(old);old.hide();old.deleteLater();self._loading=True;self._make_pane()

    def reject(self):self.close()

    def closeEvent(self,event):
        if self.busy or self.pane.pending or self._placing:
            self.status.setText('请等待文件操作完成后关闭。');event.ignore();return
        if self.dirty and not self._closing:
            choice=QMessageBox.warning(self,'封面尚未保存','保存 PSD 后关闭？自动草稿与手动保存分开。',QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel)
            if choice==QMessageBox.Cancel:event.ignore();return
            if choice==QMessageBox.Save:
                event.ignore();self.save_dialog(after=self._close_saved);return
        self.autosave.stop();self._view_fit.stop();QApplication.instance().removeEventFilter(self);self.settings.sync();event.accept()

    def _close_saved(self):self._closing=True;self.close()
