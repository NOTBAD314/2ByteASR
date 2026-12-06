"""Studio controls for local stem jobs and project-time mix automation."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from queue import Empty, SimpleQueue
from tempfile import TemporaryDirectory

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QGridLayout, QHBoxLayout,
                              QLabel, QProgressBar, QPushButton, QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from ..media import vocal_separation_service as stems
from ..media import vocal_studio_bridge as bridge
from ..playback.audio_ducking import DuckingSettings, ducking_curve
from ..playback.audio_graph import capture_lane_audio_graph
from ..runtime_paths import get_runtime_paths
from ..timeline.audio_keyframes import (GainCurve, Keyframe, edit_keyframe_command, lane_record,
                                        replace_curve_command, track_curve)
from ..timeline.studio_edit_sequence import sequence_of
from ..timeline.studio_media_pool import media_graph_duration_ms
from ..timeline.studio_track_gain import MAX_GAIN_DB, MIN_GAIN_DB, audio_track_locked


def _spin(minimum, maximum, value, suffix):
    widget = QDoubleSpinBox() if isinstance(value, float) else QSpinBox()
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def _row(*widgets):
    layout = QHBoxLayout()
    for widget in widgets:
        layout.addWidget(widget)
    return layout


class CurveEditor(QWidget):
    picked = Signal(object)
    moved = Signal(object, object)
    removed = Signal()

    def __init__(self):
        super().__init__()
        self.curve = GainCurve()
        self.extent = 1
        self.selected = self.drag = self.ghost = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(112)
        self.setAccessibleName('工程时钟 · 音量包络图')
        self.setToolTip('双击添加，拖动圆点修改，Delete 删除。也可以在下方精确输入。')

    def plot(self):
        return QRectF(self.rect()).adjusted(38, 9, -12, -17)

    def position(self, time_ms, db):
        rect = self.plot()
        return QPointF(rect.left() + time_ms / self.extent * rect.width(),
                       rect.top() + (MAX_GAIN_DB - db) / (MAX_GAIN_DB - MIN_GAIN_DB) * rect.height())

    def point_at(self, pos, interpolation='linear'):
        rect = self.plot()
        horizontal = max(0., min(1., (pos.x() - rect.left()) / rect.width()))
        vertical = max(0., min(1., (pos.y() - rect.top()) / rect.height()))
        return Keyframe(round(horizontal * self.extent), round(MAX_GAIN_DB + (MIN_GAIN_DB - MAX_GAIN_DB) * vertical, 1), interpolation)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.plot()
        palette = self.palette()
        painter.fillRect(self.rect(), palette.base())
        for level in (24, 0, -24, -48, -60):
            height = self.position(0, level).y()
            painter.setPen(QPen(palette.mid().color(), .7))
            painter.drawLine(QPointF(rect.left(), height), QPointF(rect.right(), height))
            painter.setPen(palette.text().color()); painter.drawText(QPointF(3, height + 4), f'{level:g}')
        painter.drawText(QPointF(rect.left(), self.height() - 2), '0 s')
        endpoint = f'{self.extent / 1000:g} s'
        painter.drawText(QPointF(rect.right() - painter.fontMetrics().horizontalAdvance(endpoint), self.height() - 2), endpoint)
        path = QPainterPath()
        width = max(1, int(rect.width()))
        for pixel in range(width + 1):
            time_ms = pixel * self.extent / width
            position = self.position(time_ms, self.curve.at(time_ms))
            if pixel: path.lineTo(position)
            else: path.moveTo(position)
        ink = palette.highlight().color()
        painter.setPen(QPen(ink, 2)); painter.drawPath(path)
        previous_pixel = -20
        for point in self.curve.points:
            position = self.position(point.time_ms, point.db)
            selected = point.time_ms == self.selected
            if position.x() - previous_pixel < 4 and not selected:
                continue
            painter.setBrush(palette.text() if selected else palette.base())
            painter.drawEllipse(position, 4, 4)
            previous_pixel = position.x()
        if self.ghost:
            painter.setBrush(ink); painter.drawEllipse(self.position(self.ghost.time_ms, self.ghost.db), 5, 5)
        painter.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        location = event.position()
        candidate = self.point_at(location)
        from bisect import bisect_left, bisect_right
        margin = max(1, round(self.extent * 9 / self.plot().width()))
        points = self.curve.points[bisect_left(self.curve.times, candidate.time_ms-margin):bisect_right(self.curve.times, candidate.time_ms+margin)]
        distance = lambda point: (self.position(point.time_ms, point.db) - location).manhattanLength()
        nearest = min(points, key=distance, default=None)
        self.drag = nearest if nearest and distance(nearest) <= 12 else None
        self.selected = self.drag.time_ms if self.drag else None
        self.picked.emit(self.drag or candidate); self.update()

    def mouseMoveEvent(self, event):
        if self.drag:
            self.ghost = self.point_at(event.position(), self.drag.interpolation); self.update()

    def mouseReleaseEvent(self, event):
        if self.drag and self.ghost and self.ghost != self.drag:
            self.moved.emit(self.drag.time_ms, self.ghost)
        self.drag = self.ghost = None; self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.selected is None:
            self.moved.emit(None, self.point_at(event.position()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Delete:
            self.removed.emit()
        else:
            super().keyPressEvent(event)


class MixDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page, self.project = page, page.project
        self.job = self.cancel_job = self.on_success = self.ready = None
        self.messages = SimpleQueue()
        self.setWindowTitle('人声分离与智能混音')
        self.resize(710, 540)
        self.tabs = QTabWidget()
        self.status = QLabel('所有处理均在本机执行，不下载权重。')
        self.status.setWordWrap(True)
        self.progress = QProgressBar(); self.progress.setRange(0, 100); self.progress.hide()
        self.stop = QPushButton('取消任务'); self.stop.setEnabled(False)
        close = QPushButton('关闭'); close.clicked.connect(self.reject)
        self.stop.clicked.connect(self.cancel_active)
        layout = QVBoxLayout(self); layout.addWidget(self.tabs); layout.addWidget(self.status); layout.addWidget(self.progress)
        footer = QHBoxLayout(); footer.addStretch(); footer.addWidget(self.stop); footer.addWidget(close); layout.addLayout(footer)
        self.split_tab(); self.mix_tab(); self.fill_lanes(); self.update_runtime()
        self.poller = QTimer(self, interval=90); self.poller.timeout.connect(self.collect)
        getattr(page.undo_stack, 'documentIndexChanged', page.undo_stack.indexChanged).connect(self.refresh_project)
        self.shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.shortcut.activated.connect(self.undo)
        self.destroyed.connect(self._cancel_on_destroy())

    def _cancel_on_destroy(self):
        control = self._control = []
        return lambda *_: control and control[0]()

    def duration(self):
        return max(1, media_graph_duration_ms(self.project))

    def split_tab(self):
        section = QWidget(); self.tabs.addTab(section, '人声分离')
        form = QFormLayout(section)
        self.source = QComboBox(); form.addRow('输入音轨', self.source)
        self.mode = QComboBox()
        for key, label in bridge.MODES.items(): self.mode.addItem(label, key)
        form.addRow('分离模式', self.mode)
        self.device = QComboBox(); self.device.addItem('沿用本机设置', 'auto'); self.device.addItem('CPU 兼容（短分段 128）', 'cpu')
        form.addRow('运算设备', self.device)
        self.scope = QComboBox(); self.scope.addItems(['全片', '指定区间（工程时间）']); form.addRow('作用范围', self.scope)
        sequence = sequence_of(self.project); duration = self.duration()
        self.start = _spin(0, duration, sequence.in_point_ms or 0, ' ms')
        self.end = _spin(0, duration, sequence.out_point_ms if sequence.out_point_ms is not None else duration, ' ms')
        self.scope.setCurrentIndex(int(sequence.in_point_ms is not None and sequence.out_point_ms is not None))
        form.addRow('起止位置', _row(self.start, self.end)); self.scope.currentIndexChanged.connect(self.scope_changed); self.scope_changed()
        self.runtime_label = QLabel(); self.runtime_label.setWordWrap(True); self.runtime_label.setTextFormat(Qt.TextFormat.PlainText)
        self.runtime_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse); form.addRow('本机状态', self.runtime_label)
        self.separate_button = QPushButton('开始分离'); self.bind_button = QPushButton('落入独立音轨'); self.bind_button.setEnabled(False)
        form.addRow(_row(self.separate_button, self.bind_button))
        note = QLabel('落轨后只在所选区间替代原声；每轨可独立静音、独奏或调节增益。Ctrl+Z 可整组撤销。'); note.setWordWrap(True); form.addRow(note)
        self.separate_button.clicked.connect(lambda: self.checked(self.start_split)); self.bind_button.clicked.connect(lambda: self.checked(self.start_bind))
        self.device.currentIndexChanged.connect(self.update_runtime); self.mode.currentIndexChanged.connect(self.runtime_details)
        for combo in (self.mode, self.device, self.source, self.scope): combo.currentIndexChanged.connect(self.invalidate_result)
        for spin in (self.start, self.end): spin.valueChanged.connect(self.invalidate_result)

    def scope_changed(self):
        selected = self.scope.currentIndex() == 1
        self.start.setEnabled(selected); self.end.setEnabled(selected)

    def invalidate_result(self):
        self.ready = None; self.bind_button.setEnabled(False)

    def update_runtime(self):
        config = {'device': 'cpu', 'segment': 128} if self.device.currentData() == 'cpu' else {}
        try:
            self.runtime = bridge.discover(config=config)
        except (OSError, ValueError) as error:
            self.runtime = None; self.runtime_label.setText(str(error))
        for index in range(self.mode.count()):
            available = self.runtime and self.mode.itemData(index) in self.runtime.engines
            self.mode.model().item(index).setEnabled(bool(available))
        if self.runtime and self.mode.currentData() not in self.runtime.engines and self.runtime.engines:
            self.mode.setCurrentIndex(self.mode.findData(next(iter(self.runtime.engines))))
        self.runtime_details()

    def runtime_details(self):
        runtime = self.runtime
        if runtime:
            mode = self.mode.currentData(); engine = runtime.engines.get(mode)
            status = runtime.reasons.get(mode) or ('本机 Vocal Studio · ' + str(len(runtime.engines)) + ' 种模式可用')
            self.runtime_label.setText(status + ('\n模型：' + str(runtime.models) if engine == 'vocal-studio' else ''))
            self.runtime_label.setToolTip('\n'.join([str(runtime.script), str(runtime.python), *runtime.reasons.values()]))
        self.separate_button.setEnabled(bool(runtime and self.mode.currentData() in runtime.engines and self.source.count()))

    def mix_tab(self):
        section = QWidget(); self.tabs.addTab(section, 'BGM 自动闪避与关键帧')
        layout = QVBoxLayout(section)
        self.dialogue, self.target = QComboBox(), QComboBox()
        layout.addLayout(_row(QLabel('对白轨'), self.dialogue, QLabel('调整音轨 / BGM'), self.target))
        settings = DuckingSettings()
        self.controls = {}; grid = QGridLayout()
        fields = [('threshold_db', '对白阈值', -100, 0, ' dBFS'), ('depth_db', '压低', 0, 60, ' dB'),
                  ('attack_ms', '压低用时', 0, 60000, ' ms'), ('hold_ms', '保持', 0, 60000, ' ms'),
                  ('release_ms', '恢复用时', 0, 60000, ' ms')]
        for index, (key, label, minimum, maximum, suffix) in enumerate(fields):
            widget = self.controls[key] = _spin(minimum, maximum, getattr(settings, key), suffix)
            grid.addWidget(QLabel(label), index // 3, index % 3 * 2); grid.addWidget(widget, index // 3, index % 3 * 2 + 1)
        layout.addLayout(grid)
        self.apply_duck = QPushButton('从对白生成闪避'); self.reset_duck = QPushButton('清除闪避')
        layout.addLayout(_row(self.apply_duck, self.reset_duck))
        self.kind = QComboBox(); self.kind.addItem('手动音量', 'manual'); self.kind.addItem('自动闪避', 'duck')
        layout.addLayout(_row(QLabel('编辑包络（两条增益相加）'), self.kind))
        self.editor = CurveEditor(); layout.addWidget(self.editor, 1)
        self.point_time = _spin(0, self.duration(), 0, ' ms'); self.point_db = _spin(MIN_GAIN_DB, MAX_GAIN_DB, 0., ' dB')
        self.interpolation = QComboBox()
        for key, label in [('linear', '线性'), ('smooth', '平滑'), ('hold', '保持')]: self.interpolation.addItem(label, key)
        layout.addLayout(_row(self.point_time, self.point_db, self.interpolation))
        self.add_point = QPushButton('添加关键帧'); self.change_point = QPushButton('更新选中点'); self.delete_point = QPushButton('删除选中点')
        layout.addLayout(_row(self.add_point, self.change_point, self.delete_point))
        help_text = QLabel('双击曲线区域添加，拖动圆点修改；也可输入时间和增益精确编辑。'); help_text.setWordWrap(True); layout.addWidget(help_text)
        self.kind.currentIndexChanged.connect(self.reload_editor)
        self.target.currentIndexChanged.connect(self.target_changed); self.dialogue.currentIndexChanged.connect(self.update_mix_actions)
        self.apply_duck.clicked.connect(lambda: self.checked(self.start_duck)); self.reset_duck.clicked.connect(lambda: self.checked(self.clear_duck))
        self.editor.picked.connect(self.fields); self.editor.moved.connect(self.edit_point); self.editor.removed.connect(self.remove_point)
        self.add_point.clicked.connect(lambda: self.edit_point(None, self.current_point()))
        self.change_point.clicked.connect(lambda: self.edit_point(self.editor.selected, self.current_point()))
        self.delete_point.clicked.connect(self.remove_point)

    def fill_lanes(self):
        assets = {asset.asset_id: asset for asset in self.project.media_pool}
        tracks = list(self.project.audio_tracks)
        roles = {track.id: {assets[clip.asset_id].audio_metadata.get('stem_role') for clip in track.clips if clip.asset_id in assets}
                 for track in tracks}
        vocal = next((key for key, values in roles.items() if 'vocal' in values), None)
        music = next((key for key, values in roles.items() if values & {'music', 'other'}), None)
        for combo, preferred in ((self.source, None), (self.dialogue, vocal), (self.target, music)):
            previous = combo.currentData(); combo.blockSignals(True); combo.clear()
            for track in tracks: combo.addItem(track.name or track.id, track.id)
            current = combo.findData(previous or preferred)
            if current < 0 and combo is self.target and len(tracks) > 1: current = 1
            if tracks: combo.setCurrentIndex(max(0, current))
            combo.blockSignals(False)
        self.target_changed()

    def target_changed(self):
        record = lane_record(self.project, self.target.currentData()).get('duck_settings', {})
        for key, widget in self.controls.items(): widget.setValue(record.get(key, getattr(DuckingSettings(), key)))
        self.reload_editor(); self.update_mix_actions()

    def update_mix_actions(self):
        target = self.target.currentData(); dialogue = self.dialogue.currentData()
        editable = bool(target and not audio_track_locked(self.project, target))
        self.apply_duck.setEnabled(editable and bool(dialogue and dialogue != target))
        self.apply_duck.setToolTip('请选不同的对白轨与 BGM，并解锁 BGM。' if not self.apply_duck.isEnabled() else '分析对白 RMS，替换目标轨的自动闪避包络。')
        self.reset_duck.setEnabled(editable and bool(track_curve(self.project, target, 'duck').points))
        self.add_point.setEnabled(editable); self.editor.setEnabled(editable)
        self.change_point.setEnabled(editable and self.editor.selected is not None); self.delete_point.setEnabled(self.change_point.isEnabled())

    def reload_editor(self):
        self.editor.curve = track_curve(self.project, self.target.currentData(), self.kind.currentData())
        self.editor.selected = None; self.editor.extent = max(self.duration(), max(self.editor.curve.times, default=0))
        self.point_time.setMaximum(self.editor.extent); self.editor.update(); self.update_mix_actions()

    def current_point(self):
        return Keyframe(self.point_time.value(), self.point_db.value(), self.interpolation.currentData())

    def fields(self, point):
        self.point_time.setValue(point.time_ms); self.point_db.setValue(point.db)
        self.interpolation.setCurrentIndex(self.interpolation.findData(point.interpolation)); self.update_mix_actions()

    def edit_point(self, previous, point):
        def apply():
            command = edit_keyframe_command(self.project, self.target.currentData(), kind=self.kind.currentData(), previous_ms=previous, point=point)
            self.page.undo_stack.push(command); self.editor.selected = point.time_ms; self.fields(point); self.editor.update()
        self.checked(apply)

    def remove_point(self):
        previous = self.editor.selected
        if previous is not None:
            self.checked(lambda: self.page.undo_stack.push(edit_keyframe_command(self.project, self.target.currentData(),
                                                                                kind=self.kind.currentData(), previous_ms=previous)))

    def clear_duck(self):
        self.page.undo_stack.push(replace_curve_command(self.project, self.target.currentData(), 'duck', GainCurve()))
        self.status.setText('已清除自动闪避，手动包络未改变。')

    def undo(self):
        if self.page.project is self.project and self.page.undo_stack.canUndo(): self.page.undo_stack.undo()

    def refresh_project(self):
        if self.page.project is not self.project:
            self.reject(); return
        duration = self.duration(); self.start.setMaximum(duration); self.end.setMaximum(duration)
        self.fill_lanes()

    def checked(self, action):
        try:
            if self.page.project is not self.project: raise ValueError('当前工程已切换，请重新打开面板')
            action()
        except Exception as error:
            self.status.setText(str(error) or type(error).__name__)

    def lane(self, track_id):
        layers = capture_lane_audio_graph(self.project, track_id)['segments']
        if not layers: raise ValueError('所选音轨没有可用的片段')
        return layers

    def region(self):
        if self.scope.currentIndex() == 0: return 0, self.duration()
        start, end = self.start.value(), self.end.value()
        if start >= end: raise ValueError('区间结束位置必须大于起点')
        return start, end

    def start_job(self, operation, success):
        if self.job is not None: raise ValueError('已有运行中的任务')
        messages = self.messages = SimpleQueue()
        self.job, self.cancel_job = stems.submit(operation, progress=lambda percent, text: messages.put((percent, text)))
        self._control[:] = [self.cancel_job]; self.on_success = success
        self.tabs.setEnabled(False); self.stop.setEnabled(True); self.progress.setValue(0); self.progress.show()
        self.status.setText('正在准备本地音频任务…'); self.poller.start()

    def collect(self):
        if self.page.project is not self.project:
            self.reject(); return
        try:
            while True:
                percent, text = self.messages.get_nowait(); self.progress.setValue(int(percent)); self.status.setText(text)
        except Empty: pass
        if self.job is None or not self.job.done(): return
        job, success = self.job, self.on_success
        self.poller.stop(); self._control.clear(); self.job = self.cancel_job = self.on_success = None
        self.tabs.setEnabled(True); self.stop.setEnabled(False); self.progress.hide()
        self.checked(lambda: success(job.result()))

    def cancel_active(self):
        if self.cancel_job:
            self.cancel_job(); self.on_success = lambda _result: self.status.setText('任务已取消，工程未改变。')
            self.stop.setEnabled(False); self.status.setText('正在停止任务…')

    def done(self, result):
        self.cancel_active(); self.poller.stop(); super().done(result)

    def start_split(self):
        self.invalidate_result()
        track_id = self.source.currentData(); layers = self.lane(track_id); signature = stems.lane_source_identity(layers)
        start, end = self.region(); mode = self.mode.currentData()
        service = stems.SeparationService(runtime=self.runtime)
        def finished(result):
            if signature != stems.lane_source_identity(self.lane(track_id)): raise ValueError('原音轨已改变，请重新分离')
            self.ready = (result, track_id, start, signature); self.bind_button.setEnabled(True)
            self.status.setText(f'{"已复用缓存" if result.cached else "分离完成"} · {result.engine} · {len(result.files)} 条音轨，{result.frames} 帧/轨。')
        self.start_job(lambda control: service.separate(layers=layers, mode=mode, start_ms=start, end_ms=end, control=control), finished)

    def start_bind(self):
        result, track_id, start, signature = self.ready
        path = self.page.project_path
        if not path: raise ValueError('请先保存工程，再落轨')
        if audio_track_locked(self.project, track_id): raise ValueError('请先解锁原音轨或关联的视频轨，再落轨')
        if signature != stems.lane_source_identity(self.lane(track_id)): raise ValueError('音轨已改变，请重新分离')
        def finished(persisted):
            if self.page.project_path != path or signature != stems.lane_source_identity(self.lane(track_id)):
                raise ValueError('落轨前工程已改变，未修改时间轴')
            self.page.undo_stack.push(stems.bind_stems_command(self.project, persisted, start_ms=start, source_lane=track_id))
            self.invalidate_result()
            for combo, role_set in ((self.dialogue, {'vocal'}), (self.target, {'music', 'other'})):
                asset_paths = {str(path) for role, path in persisted.files.items() if role in role_set}
                assets = {asset.asset_id for asset in self.project.media_pool if asset.canonical_source in asset_paths}
                lane = next((track.id for track in self.project.audio_tracks if any(clip.asset_id in assets for clip in track.clips)), None)
                if lane: combo.setCurrentIndex(combo.findData(lane))
            self.status.setText(f'已落入 {len(persisted.files)} 条独立音轨。Ctrl+Z 可整组撤销。')
        self.start_job(lambda control: stems.persist_stems(result, path, control), finished)

    def start_duck(self):
        import numpy as np
        dialogue, target = self.dialogue.currentData(), self.target.currentData()
        if not target or dialogue == target: raise ValueError('请选择不同的对白源和 BGM 音轨')
        settings = DuckingSettings(**{key: widget.value() for key, widget in self.controls.items()})
        layers = self.lane(dialogue); signature = stems.lane_source_identity(layers); duration = self.duration()
        before = track_curve(self.project, target, 'duck'); root = get_runtime_paths().cache_root / 'vocal-studio'
        def analyze(control):
            control.progress(5, '正在解码对白轨…'); root.mkdir(exist_ok=True, parents=True)
            with TemporaryDirectory(dir=root) as temporary:
                source, _ = stems.render_lane(layers, 0, duration, Path(temporary), control, dialogue=True)
                control.progress(80, '正在计算 RMS 与闪避曲线…'); control.check()
                with source.open('rb') as stream:
                    import mmap
                    with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as mapped:
                        curve = ducking_curve(np.frombuffer(mapped, dtype='<f4').reshape(-1, 2), 16000, settings)
                control.check(); return curve
        def finished(curve):
            if (self.duration() != duration or signature != stems.lane_source_identity(self.lane(dialogue))
                    or before != track_curve(self.project, target, 'duck')):
                raise ValueError('分析期间音轨已改变，未替换闪避曲线')
            self.page.undo_stack.push(replace_curve_command(self.project, target, 'duck', curve, settings=asdict(settings)))
            self.kind.setCurrentIndex(self.kind.findData('duck'))
            self.status.setText(f'已应用 {len(curve.points)} 个闪避关键帧。' if curve.points else '所选阈值下没有对白，BGM 不压低。')
        self.start_job(analyze, finished)


def open_panel(page, tab=0):
    if getattr(page, 'project', None) is None:
        page._show_studio_hint('请先打开工程'); return None
    current = getattr(page, '_vocal_mix_dialog', None)
    if current is None or not current.isVisible() or current.project is not page.project:
        if current is not None: current.reject()
        current = MixDialog(page); page._vocal_mix_dialog = current
        def release():
            if getattr(page, '_vocal_mix_dialog', None) is current: page._vocal_mix_dialog = None
            current.deleteLater()
        current.finished.connect(release)
    current.tabs.setCurrentIndex(tab); current.show(); current.raise_(); current.activateWindow()
    return current
