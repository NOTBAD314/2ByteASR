"""Opt-in mix inspection in the standard Studio sound tools."""
from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, QSignalBlocker, QSize
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDoubleSpinBox, QFormLayout, QFrame,
                               QHBoxLayout, QLabel, QListView, QPushButton, QScrollArea,
                               QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from ..i18n import ui_literal
from ..projects.project_range import effective_range, range_points
from ..runtime_paths import get_runtime_paths
from ..timeline.studio_track_gain import audio_track_locked, show_track_gain
from .mix_quality import ROLES, diagnose, suggest_role
from .mix_quality_marks import BalanceOverview, RiskMarks, RiskRow, Risks
from .mix_quality_plan import PRESETS, Scheme, adopt, plan
from .mix_quality_preview import ComparisonPlayer, comparison
from .mix_quality_scan import freeze, measure
from .vocal_split_lanes import clock

# Large episode summaries can contain hundreds of thousands of time bins.
BACKGROUND_MS = 180_000


def _label(text='', style='splitSection', *, wrap=False):
    label = QLabel(ui_literal(text))
    label.setObjectName(style)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(wrap)
    if wrap:
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    return label


def _button(text, action, style=''):
    button = QPushButton(ui_literal(text))
    button.setObjectName(style)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(lambda: action())
    return button


def _row(parent, *widgets):
    row = QHBoxLayout()
    parent.addLayout(row)
    row.setSpacing(6)
    for widget in widgets:
        if widget is None:
            row.addStretch(1)
        else:
            row.addWidget(widget)
    return row


def _scroll(widget):
    box = QScrollArea()
    box.setWidget(widget)
    box.setWidgetResizable(True)
    box.setFrameShape(QFrame.Shape.NoFrame)
    box.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return box


class Setup(QWidget):
    def __init__(self, panel):
        super().__init__()
        self.panel = panel
        self.roles = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        self.preset = QComboBox()
        self.preset.setAccessibleName('混音方案')
        for name in PRESETS:
            self.preset.addItem(ui_literal(name), name)
        self.switch = _button('微调', self.toggle)
        line = _row(layout, _label('方案'), self.preset, self.switch)
        line.setStretch(1, 1)

        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        lanes = QWidget()
        column = QVBoxLayout(lanes)
        column.setContentsMargins(0, 0, 4, 0)
        column.setSpacing(8)
        column.addWidget(_label('指定每条音轨的用途'))
        self.role_rows = QVBoxLayout()
        self.role_rows.setSpacing(6)
        column.addLayout(self.role_rows)
        column.addStretch(1)
        column.addWidget(_label('不确定时选「只检查」。锁定轨和已有自动包络的轨道不改，手动关键帧始终保留。',
                                'splitMuted', wrap=True))
        self.pages.addWidget(_scroll(lanes))

        settings = QWidget()
        form = QFormLayout(settings)
        form.setContentsMargins(0, 0, 9, 0)
        form.setVerticalSpacing(6)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.values = {}
        for key, label, low, high, suffix, step in (
            ('lift','人声增减',-6.,6.,' dB',.5), ('balance','说话人平衡',0,100,' %',5),
            ('depth','背景最多压低',0.,18.,' dB',.5), ('fade','剪点淡化',0,30,' ms',1),
            ('attack','压低用时',15,400,' ms',5), ('hold','短停顿保持',100,1500,' ms',10),
            ('release','恢复用时',100,2500,' ms',10), ('threshold','开口门槛',-55.,-18.,' dB',1.),
            ('target','响度建议',-30.,-10.,' LUFS',1.),
        ):
            edit = QDoubleSpinBox() if isinstance(step, float) else QSpinBox()
            if isinstance(edit, QDoubleSpinBox):
                edit.setDecimals(1)
            edit.setRange(low, high)
            edit.setSingleStep(step)
            edit.setSuffix(suffix)
            edit.setAccessibleName(label)
            edit.setKeyboardTracking(False)
            edit.valueChanged.connect(panel.settings_changed)
            self.values[key] = edit
            form.addRow(_label(label, 'splitLaneDetail'), edit)
        form.addRow(_button('恢复本方案默认值', self.load))
        self.pages.addWidget(_scroll(settings))
        self.preset.currentIndexChanged.connect(self.load)
        self.refresh_lanes()
        self.load()

    def load(self):
        scheme = PRESETS[self.preset.currentData()]
        for key, widget in self.values.items():
            with QSignalBlocker(widget):
                widget.setValue(getattr(scheme, key))
        self.panel.settings_changed()

    def choice(self):
        return Scheme(**{k: widget.value() for k, widget in self.values.items()})

    def toggle(self):
        index = 1-self.pages.currentIndex()
        self.pages.setCurrentIndex(index)
        self.switch.setText(ui_literal('音轨' if index else '微调'))

    def refresh_lanes(self):
        project = self.panel.dialog.project
        old = self.selection()
        while self.role_rows.count():
            item = self.role_rows.takeAt(0).widget()
            item.hide()
            item.deleteLater()
        self.roles = {}
        for lane in project.audio_tracks:
            key = lane.id
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.setSpacing(5)
            locked = audio_track_locked(project, key)
            name = f'{key} · {lane.name}' if lane.name and lane.name != key else key
            short = ('锁 · ' if locked else '') + name
            button = _button('', lambda k=key: self.panel.fader(k))
            button.setText(button.fontMetrics().elidedText(short, Qt.TextElideMode.ElideRight, 112))
            button.setEnabled(not locked)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            button.setToolTip(name + (' · 已锁定' if locked else ' · 调整轨道音量'))
            button.setAccessibleName(button.toolTip())
            layout.addWidget(button, 1)
            choice = self.roles[key] = QComboBox()
            choice.setAccessibleName(name+' 的用途')
            for role, title in ROLES.items():
                choice.addItem(ui_literal(title), role)
            choice.setCurrentIndex(choice.findData(old.get(key, suggest_role(project, lane))))
            choice.currentIndexChanged.connect(self.panel.roles_changed)
            layout.addWidget(choice)
            self.role_rows.addWidget(row)

    def selection(self):
        return {k: combo.currentData() for k, combo in self.roles.items()}


class MixQualityPage(QWidget):
    def __init__(self, dialog):
        super().__init__()
        self.setObjectName('splitPage')
        self.dialog, self.page = dialog, dialog.page
        self.report = self.cache = self.proposal = self.preview_key = self.last_edit = None
        self.owned = {}
        self.player = ComparisonPlayer(self)
        self.player.failed.connect(lambda text: dialog.say(text, error=True))
        self.player.playing_changed.connect(self.play_state)
        self.player.moved.connect(self.position)
        self.model = Risks(self)
        self.markers = None
        self.refresh_timer = QTimer(self, interval=140, singleShot=True)
        self.refresh_timer.timeout.connect(lambda: dialog.checked(self.propose))
        self.bind_timer = QTimer(self, interval=350)
        self.bind_timer.timeout.connect(self.check_owner)
        self.bind_timer.start()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 15, 18, 14)
        layout.setSpacing(16)
        self.setup = Setup(self)
        self.setup.setMinimumWidth(239)
        self.setup.setMaximumWidth(325)
        layout.addWidget(self.setup, 2)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.VLine)
        layout.addWidget(rule)
        content = QVBoxLayout()
        content.setSpacing(7)
        layout.addLayout(content, 5)
        self.check = _button('检查混音', lambda: dialog.checked(self.inspect), 'splitMain')
        self.count = _label('先检查，再决定是否调整')
        self.count.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.meter = _button('工程响度', self.loudness)
        _row(content, self.count, self.meter, self.check).setStretch(0, 1)
        self.level = _label('按当前可听的音轨检查，不会修改工程。', 'splitLaneDetail', wrap=True)
        content.addWidget(self.level)
        self.overview = BalanceOverview()
        content.addWidget(self.overview)
        self.list = QListView()
        self.list.setAccessibleName('混音检查结果')
        self.list.setModel(self.model)
        self.list.setItemDelegate(RiskRow(self.list))
        self.list.setUniformItemSizes(True)
        self.list.setMouseTracking(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.list.setMinimumHeight(102)
        self.list.selectionModel().currentChanged.connect(self.selected)
        self.list.doubleClicked.connect(lambda _: self.listen('A'))
        self.list.clicked.connect(lambda index: self.jump(index.row()))
        self.center = QStackedWidget()
        self.blank = _label('选好人声、游戏、配乐或音效轨后，点击「检查混音」。\n同一条原声里的人声和背景需要先分轨。',
                            'splitMuted', wrap=True)
        self.blank.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.center.addWidget(self.blank)
        self.center.addWidget(self.list)
        content.addWidget(self.center, 1)
        self.detail = _label('点击结果跳到时间轴，双击听原声。', 'splitSection', wrap=True)
        self.help = _label('根据响度和声道关系提示风险，是否听得清请亲自试听。', 'splitMuted', wrap=True)
        content.addWidget(self.detail)
        content.addWidget(self.help)
        self.original = _button('A 原声', lambda: self.listen('A'))
        self.processed = _button('B 处理后', lambda: self.listen('B'))
        self.halt = _button('停止', self.player.pause)
        self.halt.setEnabled(False)
        self.mono = QPushButton(ui_literal('单声道'))
        self.mono.setCheckable(True)
        self.mono.toggled.connect(self.fold)
        self.mono.setToolTip('试听时将左右声道平均，检查声音会不会消失。不改工程和导出格式。')
        self.position_text = _label('', 'splitLaneDetail')
        self.locate = _button('定位', lambda: self.jump(self.list.currentIndex().row()))
        _row(content, self.original, self.processed, self.halt, self.mono, self.position_text, None, self.locate)
        self.region = QComboBox()
        self.region.setAccessibleName('混音采用范围')
        for text, data in [('这处问题', 'here'), ('入点到出点', 'io'), ('整部片', 'all')]:
            self.region.addItem(ui_literal(text), data)
        self.region.currentIndexChanged.connect(self.settings_changed)
        self.apply = _button('采用这段', lambda: dialog.checked(self.commit), 'splitMain')
        self.revert = _button('撤销混音', lambda: dialog.checked(self.undo_redo))
        self.revert.setEnabled(False)
        _row(content, self.region, None, self.revert, self.apply)
        self.controls(False)

    def sizeHint(self):
        return QSize(830, 410)

    def controls(self, ready):
        self.original.setEnabled(ready)
        self.mono.setEnabled(ready)
        self.processed.setEnabled(ready and bool(self.proposal and self.proposal.curves))
        self.locate.setEnabled(ready and bool(self.model.rowCount()))
        self.apply.setEnabled(self.processed.isEnabled())
        self.region.setEnabled(ready)

    def fader(self, key):
        self.player.pause()
        self.dialog.checked(lambda: show_track_gain(self.page, key))

    def loudness(self):
        from .project_loudness_panel import show_project_loudness
        self.player.pause()
        self.dialog.checked(lambda: show_project_loudness(self.page))

    def check_owner(self):
        if self.page.project is not self.dialog.project:
            self.dialog.reject()

    def stop(self):
        self.refresh_timer.stop()
        self.preview_key = None
        self.player.release()

    def close_session(self):
        self.bind_timer.stop()
        self.stop()
        if self.markers is not None:
            self.markers.dispose()
            self.markers = None
        self.report = self.cache = self.proposal = self.last_edit = None
        self.owned.clear()

    def changed(self):
        """A visual edit must not discard sound evidence or restart audio work."""
        self.history_state()
        if self.report is not None:
            try:
                unchanged = freeze(self.dialog.project).identity == self.cache.snapshot.identity
            except (ValueError, OSError):
                unchanged = False
            if unchanged:
                self.region.model().item(1).setEnabled(any(x is not None for x in range_points(self.dialog.project)))
                if self.region.currentData() == 'io' and self.dialog.job is None:
                    self.settings_changed()
                return
            self.clear('工程已编辑。再次检查只会重算受影响的区段。')
        self.setup.refresh_lanes()

    def clear(self, message):
        self.stop()
        self.report = self.proposal = None
        self.controls(False)
        self.model.replace()
        self.overview.show_report(None)
        self.center.setCurrentIndex(0)
        self.count.setText(ui_literal('等待检查'))
        self.level.setText(ui_literal(message))
        self.blank.setText(ui_literal('指定音轨用途后，点击「检查混音」。'))
        self.detail.clear()
        self.help.setText('响度和声道关系只作参考，是否听得清请亲自试听。')

    def current(self, stamp):
        if self.page.project is not self.dialog.project or freeze(self.page.project).identity != stamp:
            self.clear('工程或素材有变化。')
            raise ValueError('工程或素材已改变，请重新检查')

    def inspect(self):
        self.clear('分析不改变工程，可以随时取消。')
        frozen = freeze(self.dialog.project)
        root = get_runtime_paths().cache_root / 'mix-quality'
        old = self.cache
        roles = self.setup.selection()

        def run(control):
            data = measure(frozen, control, root, old)
            control.check()
            control.progress(99, '正在整理需要复听的时段…')
            return diagnose(data, roles)
        self.dialog.start_job(run, self._analyzed)

    def _analyzed(self, report):
        self.current(report.measured.snapshot.identity)
        self.cache = report.measured
        self.publish(report)

    def roles_changed(self):
        if self.report is None:
            return
        if self.cache.snapshot.duration < BACKGROUND_MS:
            self.dialog.checked(self.publish)
        else:
            data, roles = self.cache, self.setup.selection()
            self.clear('按新的音轨用途整理检查结果。')
            self.dialog.start_job(lambda control: diagnose(data, roles), self._analyzed)

    def publish(self, report=None):
        self.stop()
        self.report = report or diagnose(self.cache, self.setup.selection())
        self.model.replace(self.report)
        self.overview.show_report(self.report)
        count = self.model.rowCount()
        self.count.setText(ui_literal(f'{count} 处值得复听' if count else '未发现明显风险'))
        self.check.setText(ui_literal('更新检查'))
        m = self.report.measured
        loud = f'{m.integrated:.1f} LUFS' if m.integrated is not None else '太短或太轻，无法估计响度'
        peak = f' · 最高 {m.true_peak:+.1f} dBTP' if m.true_peak is not None else ''
        margin = self.report.margin_db
        balance = (f' · 人声比背景{"低" if margin<0 else "高"} {abs(margin):.1f} dB' if margin is not None else '')
        text = f'原声 {loud}{peak}{balance}'
        self.level.setText(ui_literal(text))
        self.level.setToolTip(text + '\n按 48 kHz 立体声、发声时段的相对音量估计。导出后请复测。')
        view = getattr(self.page, 'timeline', None)
        if self.markers is None and hasattr(view, 'RULER_HEIGHT'):
            self.markers = RiskMarks(view, self.model, self.select_mark)
        self.center.setCurrentIndex(int(bool(count)))
        self.blank.setText(ui_literal('没有检测到明显异常，仍可按方案对比声音。'))
        with QSignalBlocker(self.region):
            self.region.model().item(0).setEnabled(bool(count))
            has_range = any(x is not None for x in range_points(self.dialog.project))
            self.region.model().item(1).setEnabled(has_range)
            self.region.setCurrentIndex(0 if count else (1 if has_range else 2))
        if count:
            with QSignalBlocker(self.list.selectionModel()):
                self.list.setCurrentIndex(self.model.index(0))
        self.describe()
        self.propose()

    def selected_risk(self):
        row = self.list.currentIndex().row()
        if 0 <= row < len(self.model.rows):
            return self.model.rows[row]
        return None

    def describe(self):
        risk = self.selected_risk()
        if risk:
            details = f'{clock(risk.start)} – {clock(risk.end)}  ·  {self.model.lanes(risk)}'
            self.detail.setToolTip(details)
            self.detail.setText(self.detail.fontMetrics().elidedText(
                details, Qt.TextElideMode.ElideRight, max(360, self.detail.width()-10)))
            self.help.setText(ui_literal(f'{risk.reason} {risk.advice}'))
        else:
            self.detail.setText(ui_literal('声学提示只能帮忙定位，不能替代听感。'))
            self.help.setText(ui_literal(' '.join(self.report.notices) or '可以切换方案并调整人声、背景和剪点。'))
        if self.markers is not None:
            self.markers.active = self.list.currentIndex().row()
            self.markers.update()

    def selected(self, index, _old):
        if index.isValid() and self.report:
            self.stop()
            self.describe()
            self.settings_changed()

    def select_mark(self, row):
        if self.dialog.job is not None or not self.report:
            return
        self.list.setCurrentIndex(self.model.index(row))
        self.jump(row)
        self.dialog.raise_()

    def jump(self, row):
        if not 0 <= row < len(self.model.rows) or self.page.project is not self.dialog.project:
            return
        self.player.pause()
        at = self.model.rows[row].start
        if hasattr(self.page, '_seek'):
            self.page._seek(at/1000., accurate=True)
        timeline = getattr(self.page, 'timeline', None)
        if hasattr(timeline, 'reveal_playhead'):
            timeline.reveal_playhead(at, force=True)

    def settings_changed(self):
        if self.report:
            self.stop()
            self.proposal = None
            self.controls(True)
            self.refresh_timer.start()

    def scope(self, scheme):
        length = self.cache.snapshot.duration
        mode = self.region.currentData()
        if mode == 'io':
            return effective_range(self.dialog.project)
        risk = self.selected_risk()
        if mode == 'here' and risk:
            return max(0, risk.start-250), min(length, risk.end+scheme.hold+scheme.release+50)
        return 0, length

    def propose(self, listen_after=None):
        if not self.report or self.dialog.job is not None:
            return
        self.refresh_timer.stop()
        scheme = self.setup.choice()
        from ..timeline.audio_keyframes import track_curve
        owned = {lane: curve for lane, curve in self.owned.items()
                 if track_curve(self.dialog.project, lane, 'duck') == curve} if self.history_state() == 'undo' else {}
        report = self.report
        region = self.scope(scheme)
        if self.cache.snapshot.duration >= BACKGROUND_MS:
            self.proposal = None
            self.controls(True)

            def run(control):
                control.check()
                control.progress(15, '正在准备音量曲线…')
                return plan(report, scheme, region, owned=owned)

            def ready(item):
                if self.report is not report or region != self.scope(scheme):
                    raise ValueError('工程或区间已变化，未采用旧方案')
                self._show_plan(item, scheme)
                if listen_after:
                    self.listen(listen_after)
            self.dialog.start_job(run, ready)
            return
        self._show_plan(plan(report, scheme, region, owned=owned), scheme)

    def _show_plan(self, item, scheme):
        self.proposal = item
        self.apply.setText(ui_literal('整片采用' if self.region.currentData() == 'all' else '采用这段'))
        self.controls(True)
        a, b = item.region
        self.overview.region = item.region
        self.overview.update()
        info = [f'{clock(a)} – {clock(b)}', f'拟调整 {len(item.curves)} 轨' if item.curves else '这段无需自动调整']
        if not self.cache.updated:
            info.append('沿用上次测量')
        notes = [f'{name} {gain:+.1f} dB' for (key, name), gain in item.voices.items() if key in item.curves]
        notes.extend(f'{key} 最多降 {depth:g} dB' for key, depth in item.duck.items() if depth and key in item.curves)
        if item.fades:
            notes.append(f'淡化 {len(item.fades)} 个剪点')
        if item.trim:
            notes.append(f'峰值预留 {item.trim:.1f} dB')
        if item.advice and item.advice['available']:
            delta = item.advice['gain_db']
            limited = '（受峰值限制）' if item.advice['peak_limited'] else ''
            move = '调高' if delta > 0 else '调低'
            advice = ('当前响度合适' if abs(delta)<.5 and not limited
                      else f'当前整片建议{move} {abs(delta):.1f} dB{limited}')
        else:
            advice = '响度不足以给出整片建议'
        self.meter.setToolTip(f'{advice}。目标 {scheme.target:g} LUFS，打开工程响度工具单独调整总音量。')
        long = ' · '.join(info+notes+[advice]+list(item.warnings))
        self.apply.setToolTip(long)
        self.dialog.status.setToolTip(long)
        second = ' · '.join(notes[:2]) if notes else ' '.join(item.warnings)
        if item.warnings and (not item.curves or item.limited):
            second = ' '.join(item.warnings)
        line = self.dialog.status.fontMetrics().elidedText(second, Qt.TextElideMode.ElideRight,
                                                           max(600, self.dialog.width()-85))
        self.dialog.say(ui_literal(' · '.join(info+[advice])) + ('\n'+line if line else ''))

    def listen(self, side):
        self.dialog.checked(lambda: self._listen(side))

    def _listen(self, side):
        from .legacy_source_monitor import _pause_project
        if self.dialog.job or not self.report:
            return
        if self.refresh_timer.isActive() or self.proposal is None:
            self.propose(listen_after=side)
        item = self.proposal
        if not item or (side == 'B' and not item.curves):
            return
        snap = self.cache.snapshot
        self.current(snap.identity)
        risk = self.selected_risk()
        at = risk.start if risk else getattr(getattr(self.page, 'timeline', None), 'playhead_ms', 0)
        if self.region.currentData() == 'io' and not item.region[0] <= at < item.region[1]:
            at = item.region[0]
        key = (id(item), int(at))

        def play():
            _pause_project(self.page)
            monitor = getattr(self.page, 'source_monitor', None)
            if monitor is not None:
                monitor.pause()
            self.dialog.audition.pause()
            self.player.choose(side)

        if key == self.preview_key and self.player.pair:
            play()
            return
        self.stop()
        root = get_runtime_paths().cache_root / 'mix-quality'

        def run(control):
            return comparison(snap, item, at, root, control)

        def ready(pair):
            try:
                self.current(snap.identity)
                if self.proposal is not item:
                    raise ValueError('试听方案已变化，请重试')
            except BaseException:
                pair.close()
                raise
            self.player.take(pair)
            self.preview_key = key
            self.dialog.say('正在对照同一段声音，可以随时切换 A / B。工程未改变。')
            play()
        self.dialog.start_job(run, ready)

    def fold(self, checked):
        self.player.mono = checked
        self.mono.setText(ui_literal('已合为单声道' if checked else '单声道'))

    def play_state(self, on):
        self.halt.setEnabled(on)
        if not on:
            self.position_text.clear()
            self.overview.cursor = None
            self.overview.update()

    def position(self, ms):
        if self.player.playing and self.player.pair:
            self.position_text.setText(self.player.side+' · '+clock(self.player.pair.start+ms))
            self.overview.cursor = self.player.pair.start+ms
            self.overview.update()

    def commit(self):
        if not self.report or not self.proposal or self.dialog.job:
            return
        proposal = self.proposal
        if self.scope(self.setup.choice()) != proposal.region:
            self.settings_changed()
            raise ValueError('入点或出点有变化，请先复听')
        self.stop()
        stack = self.page.undo_stack
        adopt(self.dialog.project, stack, proposal)
        slot = stack.index()-1
        self.owned = {**proposal.previous, **proposal.combined()}
        self.last_edit = (slot, stack.command(slot)) if slot >= 0 else None
        self.changed()
        self.dialog.say(f'已调整 {len(proposal.curves)} 条音轨。可一次撤销，导出前请复测工程响度。')

    def history_state(self):
        stack = self.page.undo_stack
        slot, command = self.last_edit or (-1, None)
        valid = (0 <= slot < stack.count() and stack.command(slot) is command
                 and stack.index() in (slot, slot+1))
        redo = valid and stack.index() == slot
        self.revert.setEnabled(valid)
        self.revert.setText(ui_literal('恢复混音' if redo else '撤销混音'))
        return ('redo' if redo else 'undo') if valid else None

    def undo_redo(self):
        action = self.history_state()
        if not action:
            raise ValueError('已有后续编辑，请在工程历史中确认')
        stack = self.page.undo_stack
        previous = stack.index()
        self.stop()
        if action == 'redo':
            stack.redo()
        else:
            stack.undo()
        self.changed()
        if stack.index() == previous:
            raise ValueError('工程历史没有移动，请核对当前状态')
        self.dialog.say('已恢复混音' if action == 'redo' else '已撤销本次混音')
