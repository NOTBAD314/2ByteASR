"""Version history and recovery. Viewing never binds a document or opens media."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import time

from PySide6.QtCore import Qt,QTimer
from PySide6.QtWidgets import (QDialog,QLabel,QHBoxLayout,QVBoxLayout,QPushButton,
    QComboBox,QTreeWidget,QTreeWidgetItem,QPlainTextEdit,QSplitter,QFileDialog,
    QInputDialog,QFormLayout,QSpinBox,QDialogButtonBox,QLineEdit)

from .version_vault import Vault,compare,restore,external_vault,inspect_file
from .version_service import snapshot

_reader = ThreadPoolExecutor(2,"version-preview")


def show_center(page,startup=False):
    dialog = Center(page,startup)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.show()
    return dialog


def stamp(row):
    return datetime.fromtimestamp(row["stamp"]).strftime("%Y-%m-%d  %H:%M:%S")


def preview(data):
    from .studio_project import _named_documents
    path = data["media"].get("path","")
    lines = [path or "未指定源媒体"]
    if path and not Path(path).is_file():
        lines.append("找不到源媒体，可恢复工程后重新定位。")
    if _named_documents(data):
        lines.append("此工程引用独立附件，恢复后请核对绘图、嵌套和代码素材。")
    rows = []
    for field,name in (("video_tracks","视频"),("audio_tracks","音频"),("cues","字幕")):
        for r in data[field]:
            if field=="cues":
                text = f'{r["start_ms"]/1000:.3f} – {r["end_ms"]/1000:.3f}  {r["speaker_id"]}  {r["text"]}'
            else:
                text = f'{r["name"]} · {len(r["clips"])} 个片段'
            rows.append((name+"  "+text[:90],(field,r["id"])))
            lines.append(name+"  "+text)
    return "\n".join(lines),rows


class Center(QDialog):
    def __init__(self,page,startup=False):
        super().__init__(page)
        self.page = page
        self.vault = Vault()
        self.studio = getattr(page,"_versions_enabled",False) and getattr(page,"project",None) is not None
        self.setWindowTitle("兔白字幕 · 版本历史与恢复中心")
        self.resize(1110,680)
        self.opened_at=int(time.time())
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(12)
        title = QLabel("发现待检查的工程版本" if startup else "版本历史与恢复中心")
        title.setStyleSheet("font-size:21px;font-weight:600")
        layout.addWidget(title)
        layout.addWidget(QLabel("只读预览。所有恢复都会新建文件，原工程与当前编辑保持不变。"))
        def bar():
            row = QHBoxLayout()
            layout.addLayout(row)
            return row
        def button(row,text,fn):
            b=QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda: self.guard(fn))
            row.addWidget(b)
            return b
        top=bar()
        self.location=QComboBox()
        self.location.addItems(["本机备份","外部备份"])
        self.location.activated.connect(lambda:self.guard(self.switch))
        top.addWidget(self.location)
        self.projects=QComboBox()
        self.projects.setMinimumWidth(230)
        self.projects.activated.connect(self.populate)
        top.addWidget(self.projects,1)
        button(top,"刷新",self.refresh)
        button(top,"检查损坏文件…",self.inspect)
        button(top,"备份设置",self.settings)
        self.space_button = button(top, "磁盘空间…", self.disk_space)
        if self.studio:
            button(top,"＋ 重要版本",self.create)
        split=QSplitter(Qt.Orientation.Vertical)
        self.table=QTreeWidget()
        self.table.setHeaderLabels(["时间","来源","版本名称 / 操作","字幕","视频片段","音轨","时长","内容大小","状态"])
        self.table.setRootIsDecorated(False)
        self.table.setStyleSheet("QTreeWidget::item { min-height: 28px; }")
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.table.setAlternatingRowColors(True)
        for i,w in enumerate((156,77,133,46,65,40,68,87,65)):
            self.table.setColumnWidth(i,w)
        self.table.currentItemChanged.connect(self.selected)
        split.addWidget(self.table)
        self.detail=QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setPlaceholderText("选中版本后预览字幕、时间和轨道")
        split.addWidget(self.detail)
        split.setSizes([235,215])
        layout.addWidget(split,1)
        diff=bar()
        diff.addWidget(QLabel("与此版本对比"))
        self.other=QComboBox()
        diff.addWidget(self.other,1)
        button(diff,"查看差异",self.diff)
        button(diff,"预览",self.selected)
        button(diff,"切换重要标记",self.pin)
        if self.studio:
            parts=bar()
            self.parts=QComboBox()
            self.parts.setMinimumContentsLength(30)
            self.parts.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            parts.addWidget(self.parts,1)
            button(parts,"将所选字幕或轨道合入当前工程副本…",self.partial)
        bottom=bar()
        self.status=QLabel()
        self.status.setWordWrap(True)
        bottom.addWidget(self.status,1)
        if startup:
            button(bottom,"已检查",self.reviewed)
        button(bottom,"导出恢复副本…",lambda:self.save(False,False))
        button(bottom,"另存为新工程…",lambda:self.save(True,False))
        button(bottom,"恢复并打开副本…",lambda:self.save(False,True))
        self.serial=0
        self.guard(self.refresh)

    def guard(self,fn):
        try:
            fn()
        except Exception as exc:
            self.status.setText("操作未完成 · "+str(exc)[:125])
            self.status.setToolTip(str(exc))

    def run(self,work,done,preview_only=False):
        serial=self.serial
        self.status.setText("正在读取并校验…" if preview_only else "正在处理…")
        future=_reader.submit(work)
        poll=QTimer(self)
        def check():
            if not future.done():
                return
            poll.stop()
            poll.deleteLater()
            if preview_only and serial!=self.serial:
                return
            self.status.clear()
            if preview_only and future.exception() and self.table.currentItem():
                self.table.currentItem().setText(8,"检查失败")
            self.guard(lambda:done(future.result()))
        poll.timeout.connect(check)
        poll.start(50)

    def switch(self):
        try:
            self.vault=external_vault(Vault().options()["external"]) if self.location.currentIndex() else Vault()
        except Exception:
            self.location.setCurrentIndex(int(self.vault.file!=Vault().file))
            raise
        self.refresh()

    def refresh(self):
        old=self.projects.currentData()
        self.rows=self.vault.available()
        self.projects.clear()
        names={}
        for r in self.rows:
            key=(r["source"],r["pid"])
            if key not in names:
                names[key]=len(names)
                self.projects.addItem(f'{Path(key[0]).stem}   ·   {key[1][:8]}   ·   {key[0]}',key)
        if old is None and self.studio and getattr(self.page,"project_path",None):
            import os
            old=(os.path.normcase(os.path.abspath(self.page.project_path)),self.page.project.project_id)
        if old in names:
            self.projects.setCurrentIndex(names[old])
        self.populate()

    def populate(self,*_):
        self.serial+=1
        self.table.clear()
        self.other.clear()
        self.detail.clear()
        if self.studio:
            self.parts.clear()
        for r in self.rows:
            if (r["source"],r["pid"])!=self.projects.currentData():
                continue
            d=json.loads(r["info"])
            label=("★ " if r["pinned"] else "")+r["title"]
            t=int(d["duration"] or 0)//1000
            item=QTreeWidgetItem([stamp(r),r["kind"],label,str(d["cues"]),str(d["clips"]),str(d["audio"]),
                f"{t//3600}:{t//60%60:02d}:{t%60:02d}",f'{d["size"]/1024:.1f} KB',"待校验"])
            item.setData(0,Qt.ItemDataRole.UserRole,r)
            item.setToolTip(2,label+" · "+d["head"])
            item.setToolTip(7,"此版本引用的压缩数据量。共享数据和两份库的实际占用见“磁盘空间”。")
            self.table.addTopLevelItem(item)
            self.other.addItem(stamp(r)+" · "+label,r["id"])
        if self.table.topLevelItemCount():
            self.table.setCurrentItem(self.table.topLevelItem(0))
        else:
            self.status.setText("此位置暂无版本")

    def row(self):
        if not self.table.currentItem():
            raise ValueError("请先选择版本")
        return self.table.currentItem().data(0,Qt.ItemDataRole.UserRole)

    def selected(self,*_):
        if not self.table.currentItem():
            return
        self.serial+=1
        self.detail.clear()
        if self.studio:
            self.parts.clear()
        key=self.row()["id"]
        pos=self.table.currentIndex().row()
        self.other.setCurrentIndex(pos+1 if pos+1<self.other.count() else max(0,pos-1))
        vault=self.vault
        def show(result):
            text,parts,fallback=result
            self.table.currentItem().setText(8,"保护副本" if fallback else "已校验")
            self.detail.setPlainText(text)
            if self.studio:
                for name,value in parts:
                    self.parts.addItem(name,value)
            self.status.setText("只读预览 · "+str(len(parts))+" 项")
        def read():
            _,data,fallback=vault.recover(key)
            return (*preview(data),fallback)
        self.run(read,show,True)

    def diff(self):
        a,b=self.other.currentData(),self.row()["id"]
        if not a or a==b:
            raise ValueError("请选择两个不同版本")
        self.serial+=1
        vault=self.vault
        def show(rows):
            def describe(row):
                category,path,*values=row
                if path.startswith("字幕/"):
                    path=path.split("/")[1]
                return f"{category}   {path}    "+"  →  ".join(map(str,values))
            self.detail.setPlainText("对比版本 → 当前选中版本\n"+"\n".join(map(describe,rows)))
            self.status.setText(f"共 {len(rows)} 处差异")
        self.run(lambda:compare(vault.recover(a)[1],vault.recover(b)[1]),show,True)

    def pin(self):
        row=self.row()
        self.vault.protect(row["id"],not row["pinned"])
        self.refresh()

    def create(self):
        name,ok=QInputDialog.getText(self,"重要版本","版本名称")
        if ok and name.strip():
            future=snapshot(self.page,name.strip(),True,"手动")
            if not future:
                raise ValueError("当前工程无法创建快照")
            self.location.setCurrentIndex(0)
            self.run(future.result,lambda _:self.switch())

    def inspect(self):
        path,_=QFileDialog.getOpenFileName(self,"只读检查工程或自动保存文件")
        if path:
            self.location.setCurrentIndex(0)
            from .version_service import enqueue
            task = enqueue(lambda vault: inspect_file(vault, path))
            if task is None:
                raise ValueError("备份队列已满，请稍后再试")
            self.run(task.result, lambda _: self.switch())

    def partial(self):
        if not self.parts.currentData() or self.vault.file!=Vault().file:
            raise ValueError("请从本机预览选择要合入的项目")
        self.save(True,False,self.parts.currentData())

    def save(self,fork,opened,part=None):
        row=self.row()
        target,_=QFileDialog.getSaveFileName(self,"选择新文件 · 不会覆盖现有工程",
            str(Path(row["source"]).stem+" · 恢复.2byteproj"),"工程 (*.2byteproj)")
        if not target:
            return
        target=Path(target).with_suffix(".2byteproj")
        vault=self.vault
        future=None
        if part:
            future=snapshot(self.page,"局部恢复前",True,"手动")
            if not future:
                raise ValueError("未能保护当前编辑，已取消")
        def work():
            args=dict(base=future.result(),field=part[0],item=part[1]) if part else {}
            return restore(vault,row["id"],target,fork=fork,**args)
        def done(path):
            self.status.setText("已生成 "+path.name)
            if opened:
                self.accept()
                (self.page.open_project if hasattr(self.page,"open_project") else self.page.open_studio_project)(str(path))
        self.run(work,done)

    def reviewed(self):
        Vault().options(dict(reviewed=self.opened_at))
        self.accept()

    def disk_space(self):
        from .version_space_ui import DiskSpaceDialog
        dialog = DiskSpaceDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()
        return dialog

    def settings(self):
        v=Vault()
        opts=v.options()
        dlg=QDialog(self)
        dlg.setWindowTitle("版本备份设置")
        layout=QFormLayout(dlg)
        local=QLineEdit(str(v.root.parent))
        local.setReadOnly(True)
        browse=QPushButton("本机位置…")
        browse.clicked.connect(lambda:local.setText(QFileDialog.getExistingDirectory(dlg) or local.text()))
        layout.addRow(browse,local)
        layout.addRow(QLabel("备份保存在所选位置的 ProjectVersions。切换后旧库保留在原处。"))
        controls={}
        for k,label in (("minutes","快照间隔（分钟）"),("count","每个工程保留数"),("days","每天至少一版（天）"),("mib","本机容量目标（MiB）")):
            controls[k]=spin=QSpinBox()
            spin.setRange(1,30000 if k=="minutes" else 1000000)
            spin.setValue(opts[k])
            layout.addRow(label,spin)
        folder=QLineEdit(opts["external"])
        choose=QPushButton("外部位置…")
        choose.clicked.connect(lambda:folder.setText(QFileDialog.getExistingDirectory(dlg) or folder.text()))
        layout.addRow(choose,folder)
        layout.addRow(QLabel("容量目标包括主库和保护副本。重要版本、每日代表版本、最新和待复制版本可超出目标。"))
        layout.addRow(QLabel("留空关闭外部备份。已指定磁盘的旧版本只会重试原盘上的原文件夹。"))
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Ok|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addRow(buttons)
        if dlg.exec():
            if folder.text():
                external_vault(folder.text())
            opts=dict(external=folder.text(),**{k:s.value() for k,s in controls.items()})
            if Path(local.text())!=v.root.parent:
                from .version_vault import change_home
                change_home(local.text(),opts)
                self.location.setCurrentIndex(0)
                self.switch()
            else:
                v.options(opts)
            if opts["external"]:
                from .version_service import schedule_retry
                schedule_retry(Vault())
            if self.studio:
                self.page._version_timer.start(opts["minutes"]*60000)
