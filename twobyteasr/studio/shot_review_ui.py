"""Transient, source-timed shot review. Analysis never edits a project."""
from __future__ import annotations
from bisect import bisect_left, bisect_right
import threading
import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QHBoxLayout, QHeaderView, QLabel,
                               QProgressBar, QPushButton, QTableView, QVBoxLayout)
from ..design.main_ui_dialogs import SpringDialog, DialogSurface
from ..design.studio_theme import apply_secondary_surface_theme
from ..design.presentation import button_role
from ..i18n import tr
from ..media.shot_detection import scan_source
from ..timeline import shot_review
from .shot_overlay import set_events

KINDS = {'cut': ('切镜', '#31b9b4'), 'black': ('黑场', '#9098a9'),
         'flash': ('闪帧', '#eea745'), 'residual': ('残帧风险', '#ef6679')}


def _time(ms):
    seconds, ms = divmod(round(ms), 1000)
    minutes, seconds = divmod(seconds, 60)
    return f'{minutes:02d}:{seconds:02d}.{ms:03d}'


class _Rows(QAbstractTableModel):
    items = ()

    def reset_rows(self, rows):
        self.beginResetModel()
        self.items = tuple(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return 4

    def headerData(self, section, orientation, role):
        if role == Qt.DisplayRole and orientation == Qt.Horizontal:
            return tr(('时间轴', '类型', '轨道', '检查结果')[section])

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        name, color = KINDS[item.kind]
        if role == Qt.ForegroundRole and index.column() == 1:
            return QColor(color)
        if role == Qt.ToolTipRole:
            return item.reason or item.label
        if role == Qt.DisplayRole:
            frames = f' · {item.frame_count} 帧' if item.kind != 'cut' and item.frame_count else ''
            return (_time(item.time_ms), tr(name)+frames, item.track_id, item.reason or item.label)[index.column()]


def _options():
    from ..app.onboarding import load_state
    value = load_state().get('shot_detection')
    return value if isinstance(value,dict) else {}


def _remember(key, checked):
    from ..app.onboarding import load_state, save_state
    save_state(dict(load_state(), shot_detection={**_options(),key:bool(checked)}))


class ShotReview(SpringDialog):
    arrived = Signal(int,object)
    reported = Signal(int,int,str)
    verified = Signal(int,object,object)

    def __init__(self, page):
        super().__init__(page, backdrop=False)
        self.page = page
        self.project = page.project
        self.targets = self.events = self.times = ()
        self.turn = 0
        self.stop = None
        self.verifying = False
        self._stops = set()
        stops = self._stops
        self.destroyed.connect(lambda *_: [stop.set() for stop in stops])
        self.last_stats = {}
        self.setWindowTitle(tr('镜头检测'))
        self.setObjectName('shotReview')
        self.setModal(False)
        self.resize(806, 550)
        self.setMinimumSize(638, 420)
        apply_secondary_surface_theme(self)
        frame = QVBoxLayout(self)
        frame.setContentsMargins(0,0,0,0)
        surface = DialogSurface(self,title=tr('镜头检测'),close_callback=self.reject)
        frame.addWidget(surface)
        main = surface.body_layout
        main.setSpacing(12)
        header = QHBoxLayout()
        self.summary = QLabel(tr('扫描时间轴上的视频，检查已有剪点前后 1–3 帧。'))
        self.summary.setTextFormat(Qt.PlainText)
        self.summary.setWordWrap(True)
        header.addWidget(self.summary,1)
        self.scan = button_role(QPushButton(tr('开始检测')), 'primary')
        self.scan.clicked.connect(self.start_or_cancel)
        header.addWidget(self.scan)
        main.addLayout(header)
        self.meter = QProgressBar()
        self.meter.setRange(0,1000)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(5)
        self.meter.hide()
        main.addWidget(self.meter)
        line = QHBoxLayout()
        main.addLayout(line)
        self.risks = QCheckBox(tr('只看风险'))
        self.risks.toggled.connect(self.filter_rows)
        line.addWidget(self.risks)
        line.addStretch()
        for name, step in [('上一个',-1),('下一个',1)]:
            nav = button_role(QPushButton(tr(name)), 'secondary')
            nav.clicked.connect(lambda _, s=step:self.jump(s))
            line.addWidget(nav)
        self.rows = _Rows(self)
        self.table = QTableView()
        self.table.setModel(self.rows)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(35)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.Fixed)
        for col,width in enumerate((119,151,70)):
            self.table.setColumnWidth(col,width)
        head.setStretchLastSection(True)
        self.table.selectionModel().selectionChanged.connect(self._selection)
        self.table.clicked.connect(self.locate)
        main.addWidget(self.table,1)
        self.note = QLabel(tr('检测只添加临时标记。闪光、黑场或转场可能是有意保留的画面。'))
        self.note.setWordWrap(True)
        self.note.setTextFormat(Qt.PlainText)
        main.addWidget(self.note)
        line = QHBoxLayout()
        main.addLayout(line)
        prefs = _options()
        def option(key, title, default):
            box = QCheckBox(tr(title))
            box.setChecked(bool(prefs.get(key, default)))
            box.toggled.connect(lambda value: _remember(key,value))
            line.addWidget(box)
            return box
        self.show_marks = option('visible','时间轴标记',True)
        self.snap = option('snap','吸附切点',True)
        self.auto_scan = option('auto','导入后自动检测',False)
        self.auto_scan.setToolTip(tr('添加视频到时间轴后自动检测。关闭窗口不会中止检测，可从这里取消。'))
        self.show_marks.toggled.connect(self.overlay)
        self.snap.toggled.connect(self.overlay)
        line.addStretch()
        self.apply = button_role(QPushButton(tr('对齐剪点')), 'primary')
        self.apply.setEnabled(False)
        self.apply.clicked.connect(self.commit)
        line.addWidget(self.apply)
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.arrived.connect(self._receive)
        self.reported.connect(self._progress)
        self.verified.connect(self._apply_verified)
        self.recheck = QTimer(self, singleShot=True, interval=65)
        self.recheck.timeout.connect(self._edited)
        stack = page.undo_stack
        getattr(stack,'documentIndexChanged',stack.indexChanged).connect(self._schedule_check)

    def _schedule_check(self, *_):
        if self.targets:
            self.recheck.start()

    def overlay(self):
        self.snap.setEnabled(self.show_marks.isChecked())
        if self.project is self.page.project:
            set_events(self.page.timeline,self.events,visible=self.show_marks.isChecked(),snap=self.snap.isChecked())

    def _edited(self, *_):
        if self.targets and (self.page.project is not self.project or
                             self.targets != shot_review.snapshot_targets(self.project)):
            self.reset_scan()
            self.summary.setText(tr('时间轴已改变。重新检测可复用未变更素材的缓存。'))

    def reset_scan(self):
        self.turn += 1
        if self.stop is not None:
            self.stop.set()
        self._stops.clear()
        self.stop = None
        self.verifying = False
        self.scan.setEnabled(True)
        self.table.setEnabled(True)
        self.meter.hide()
        self.targets = self.events = self.times = ()
        self.filter_rows()
        self.overlay()
        self.scan.setText(tr('重新检测'))

    def start_or_cancel(self):
        self.page._shot_auto_ticket = None
        if self.stop is not None:
            self.reset_scan()
            self.summary.setText(tr('已取消检测。工程没有改动。'))
            return
        if self.project is not self.page.project:
            return
        self.reset_scan()
        targets = self.targets = shot_review.snapshot_targets(self.project)
        paths = tuple(dict.fromkeys(str(t.path) for t in targets if t.path))
        if not paths:
            self.summary.setText(tr('请先在时间轴上添加视频。'))
            return
        turn = self.turn
        stop = self.stop = threading.Event()
        self._stops.add(stop)
        self.scan.setText(tr('取消检测'))
        self.summary.setText(tr('正在读取素材信息…'))
        self.meter.setValue(0)
        self.meter.show()
        self.note.setText(tr('可以关闭窗口继续剪辑。切换工程或变更剪点会丢弃过期结果。'))
        def work():
            results,errors = {},[]
            last = 0.
            try:
                for i,path in enumerate(paths):
                    def progress(part):
                        nonlocal last
                        now = time.monotonic()
                        if now-last > .12 and not stop.is_set():
                            last = now
                            self.reported.emit(turn, int(1000*(i+part)/len(paths)),
                                tr('正在检测第 {n} / {total} 个素材',n=i+1,total=len(paths)))
                    try:
                        results[path] = scan_source(path,cancelled=stop.is_set,progress=progress)
                    except InterruptedError:
                        return
                    except Exception as exc:
                        errors.append(str(exc)[:180])
                    if stop.is_set():
                        return
                events = shot_review.project_events(targets,results) if results else ()
                payload = (tuple(sorted(events,key=lambda x:x.time_ms)),errors,
                           sum(bool(v.cache_hit) for v in results.values()))
            except Exception as exc:
                payload = ((),[str(exc)[:200]],0)
            if not stop.is_set():
                try: self.arrived.emit(turn,payload)
                except RuntimeError: pass
        threading.Thread(target=work,name='studio-shot-review',daemon=True).start()

    def _progress(self, turn, value, label):
        if turn == self.turn and self.stop is not None:
            self.meter.setValue(value)
            self.summary.setText(label+f' · {value//10}%')

    def _receive(self, turn, payload):
        if turn != self.turn or self.stop is None:
            return
        self._edited()
        if turn != self.turn:
            return
        self.stop = None
        self._stops.clear()
        self.meter.hide()
        self.scan.setText(tr('重新检测'))
        self.events,errors,hits = payload
        counts = {kind:sum(e.kind==kind for e in self.events) for kind in KINDS}
        self.last_stats = dict(counts=counts,cache_hits=hits,errors=errors)
        summary = tr('切镜 {cut}    黑场 {black}    闪帧 {flash}    残帧风险 {residual}', **counts)
        self.summary.setText(summary)
        self.note.setText(tr('点击结果定位，选择可修正的行后确认。每次操作均可一步撤销。') if not errors else
                          tr('{count} 个素材未完成检测。',count=len(errors))+errors[0])
        self.filter_rows()
        self.overlay()
        if not self.isVisible():
            self.page._show_studio_hint(summary if not errors else self.note.text())

    def filter_rows(self):
        self.rows.reset_rows(e for e in self.events if not self.risks.isChecked() or e.kind!='cut')
        self.times = tuple(e.time_ms for e in self.rows.items)
        self.apply.setEnabled(False)

    def locate(self, index):
        if index.isValid():
            self.page._seek(self.rows.items[index.row()].time_ms/1000.)

    def jump(self, direction):
        if self.times:
            now = self.page.timeline.playhead_ms
            n = bisect_right(self.times,now) if direction > 0 else bisect_left(self.times,now)-1
            index = self.rows.index(n%len(self.times),0)
            self.table.selectRow(index.row())
            self.table.scrollTo(index)
            self.locate(index)

    def _selected(self):
        return [self.rows.items[i.row()] for i in self.table.selectionModel().selectedRows()]

    def _selection(self,*_):
        items = self._selected()
        actions = {e.action for e in items}
        self.apply.setEnabled(not self.verifying and bool(items) and actions in ({'trim'},{'split'}))
        self.apply.setText(tr('在此切割') if actions == {'split'} else tr('对齐剪点'))
        if items:
            first = items[0]
            detail = first.reason or first.label
            if len(items) == 1 and first.action == 'trim':
                destination = first.trim_ms if first.trim_ms is not None else first.time_ms
                detail += tr('    剪点 {old} → {new}，总时长不变', old=_time(first.edge_ms), new=_time(destination))
            elif len(items) > 1:
                detail = (tr('已选 {n} 处，将作为一次操作提交。', n=len(items)) if self.apply.isEnabled()
                          else tr('请选择同一类可执行的操作，提示项仅供检查。'))
            self.note.setText(detail)

    def commit(self):
        selected = self._selected()
        if not selected or not self.apply.isEnabled() or self.page.project is not self.project:
            return
        owners = {(e.track_id, ident) for e in selected for ident in (e.clip_id, e.neighbor_id) if ident}
        paths = {t.path for t in self.targets if (t.track_id,t.clip_id) in owners}
        turn = self.turn
        self.verifying = True
        self.apply.setEnabled(False)
        self.scan.setEnabled(False)
        self.table.setEnabled(False)
        self.note.setText(tr('正在核对素材与相邻片段…'))
        def verify():
            from ..media.shot_cache import source_stamp
            try:
                stamps = {path:source_stamp(path) for path in paths}
            except Exception as exc:
                stamps = str(exc)
            try: self.verified.emit(turn, selected, stamps)
            except RuntimeError: pass
        threading.Thread(target=verify, name='shot-source-check',daemon=True).start()

    def _apply_verified(self, turn, selected, stamps):
        if turn != self.turn or self.project is not self.page.project:
            return
        self.verifying = False
        self.scan.setEnabled(True)
        self.table.setEnabled(True)
        self._selection()
        try:
            if isinstance(stamps,str):
                raise ValueError(tr('无法核对素材，请重新检测。')+stamps[:160])
            command = shot_review.build_review_command(self.project,self.targets,selected,page=self.page,
                                                       checked_stamps=stamps)
            self.page.undo_stack.push(command)
        except (ValueError,RuntimeError,OSError) as exc:
            self.note.setText(str(exc))
            return
        self.reset_scan()
        self.summary.setText(tr('已更新剪辑，可按 Ctrl+Z 一步撤销。'))
        self.note.setText(tr('重新检测可按最新剪点显示风险，未变更的素材会复用缓存。'))

    def done(self, result):
        if self.verifying:
            self.reset_scan()
        super().done(result)

def dispose(page):
    page._shot_auto_ticket = None
    dialog = getattr(page,'_shot_review',None)
    if dialog is not None:
        page._shot_review = None
        dialog.reset_scan()
        dialog.close()
        dialog.deleteLater()


def _dialog(page):
    current = getattr(page,'_shot_review',None)
    if current is not None and current.project is not page.project:
        dispose(page)
        current = None
    if current is None:
        current = page._shot_review = ShotReview(page)
    return current


def open_shot_review(page):
    if getattr(page,'project',None) is None:
        page._show_studio_hint(tr('请先打开工程。'))
        return
    dialog = _dialog(page)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog


def media_added(page):
    if not _options().get('auto',False):
        return
    project = page.project
    ticket = page._shot_auto_ticket = object()
    def begin():
        if getattr(page, '_shot_auto_ticket', None) is not ticket:
            return
        page._shot_auto_ticket = None
        if project is not None and page.project is project and not getattr(page,'_close_requested',False) and _options().get('auto'):
            dialog = _dialog(page)
            if dialog.stop is None and not dialog.verifying:
                dialog.start_or_cancel()
    QTimer.singleShot(500,page,begin)
