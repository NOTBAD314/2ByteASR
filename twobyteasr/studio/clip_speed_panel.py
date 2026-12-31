'''Clip speed and pitch inspector. Editing a field only changes the local draft.'''
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import re

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSlider, QSpinBox, QVBoxLayout, QWidget,
)

from ..design.soft_widgets import FoldCard
from ..i18n import tr
from ..timeline import clip_speed
from ..timeline.studio_clip_edit import ClipEditCommand, video_track_locked


@dataclass(frozen=True)
class _Target:
    track: str
    clip: str
    source: int
    duration: int
    start: int
    rate: float
    pitch: tuple
    locked: bool
    source_identity: tuple


def _targets(page):
    '''Video IDs only. A selected linked soundtrack is not a second edit.'''
    t, project = page.timeline, page.project
    ids = set(t.selected_segment_ids)
    if not ids and t.selected_video_clip_id:
        ids.add(t.selected_video_clip_id)
    if project is None or getattr(t, 'project', project) is not project or not ids:
        return ()
    found = []
    for track in project.video_tracks:
        for clip in track.clips:
            if clip.id not in ids:
                continue
            data = (clip.effects or {}).get('playbackPitchV1') or {}
            pitch = (data.get('mode', 'preserve'), data.get('cents', 0), bool(data.get('formant')))
            found.append(_Target(track.id, clip.id, clip.source_out_ms - clip.source_in_ms,
                                 clip.timeline_out_ms - clip.timeline_in_ms, clip.timeline_in_ms,
                                 clip.playback_rate, pitch, video_track_locked(project, track),
                                 (getattr(clip, 'asset_id', ''), clip.source_in_ms)))
            ids.remove(clip.id)
            if not ids:
                return tuple(found)
    return ()  # Never silently apply part of an obsolete selection.


def _audio_selection(page, command):
    """Resolve explicit sound IDs, never the track header, focus or playhead.

    A click on a linked pair publishes both IDs. Keep the existing picture
    path only if *every* selected sound follows a selected picture.
    """
    from ..timeline.studio_track_gain import audio_track_locked

    t, p = page.timeline, page.project
    ids = set(getattr(t, 'selected_audio_clip_ids', ()))
    header = getattr(t, 'selected_track_header', None)
    if header and header[0] == 'audio':
        # Clicking a track header clears sound IDs but can retain a video ID.
        return (), tr('请点选音频片段，不能对整条音轨应用变速。')
    if not ids:
        return None
    if (p is None or getattr(t, 'project', p) is not p or getattr(t, 'selected_track_header', None)
            or getattr(t, 'selected_gap', None) or getattr(t, 'selected_transition_id', None)):
        return (), tr('请在时间轴选择独立音频片段。')
    videos = set(t.selected_segment_ids)
    linked = {g.id for g in p.av_track_groups if g.linked}
    matches = [(track, clip) for track in p.audio_tracks for clip in track.clips if clip.id in ids]
    if len(matches) != len(ids) or {c.id for _, c in matches} != ids:
        return (), tr('音频片段已变化，请重新选择。')
    owners = [clip.linked_video_clip_id if track.stream_ordinal >= 0 or clip.link_group_id in linked
              else '' for track, clip in matches]
    if videos or t.selected_video_clip_id:
        if videos and all(key and key in videos for key in owners):
            return None
        return (), tr('独立音频和视频不能一起变速，请分开选择。')
    if any(owners):
        return (), tr('这段声音跟随视频，请选择关联视频，或先分离音频。')
    if getattr(t, 'selected_ids', ()):
        return (), tr('请单独选择音频片段，不要同时选择字幕。')
    if len({track.id for track, _ in matches}) != 1:
        return (), tr('请选择同一音轨上的音频片段。')
    if audio_track_locked(p, matches[0][0].id):
        return (), tr('音轨已锁定，请先解锁。')
    targets = []
    for track, clip in matches:
        pitch = (getattr(clip, 'effects', None) or {}).get('playbackPitchV1') or {}
        targets.append(_Target(track.id, clip.id, clip.source_out_ms - clip.source_in_ms,
                               clip.timeline_out_ms - clip.timeline_in_ms, clip.timeline_in_ms,
                               clip.playback_rate, (pitch.get('mode', 'preserve'), pitch.get('cents', 0),
                                                    bool(pitch.get('formant'))), False,
                               (clip.asset_id, clip.stream_index, clip.source_in_ms,
                                clip.linked_video_clip_id, clip.link_group_id)))
    targets = tuple(targets)
    supported = getattr(clip_speed, 'audio_timing_supported', None)
    if not callable(supported) or not callable(command):
        return targets, tr('未接入独立音频变速核心，无法应用。')
    try:
        if supported(p, [(c.track, c.clip) for c in targets]) is True:
            return targets, ''
    except (ValueError, RuntimeError, KeyError, TypeError, AttributeError):
        return targets, tr('无法确认音频变速支持，请重新选择。')
    return targets, tr('当前选区不支持独立音频变速。')


def _bindings(project, targets, audio):
    """Freeze the actual source, even when relink or undo reuses every clip ID."""
    if not targets:
        return ()
    from ..media.audio_streams import asset_streams

    wanted = {t.source_identity[0] for t in targets}
    sources = tuple(
        (a.asset_id, a.canonical_source, a.fingerprint, a.duration_ms,
         (a.audio_metadata or {}).get('has_audio'),
         tuple((s['ordinal'], s['index'], s['decodable']) for s in asset_streams(a)))
        for a in getattr(project, 'media_pool', ()) if a.asset_id in wanted
    )
    if audio:
        return sources
    ids = {t.clip for t in targets}
    tracks = {t.track for t in targets}
    lanes = tuple(
        (lane.id, lane.linked_video_track_id, lane.stream_ordinal,
         tuple((c.id, c.linked_video_clip_id, c.asset_id, c.stream_index, c.link_group_id)
               for c in lane.clips if c.linked_video_clip_id in ids))
        for lane in getattr(project, 'audio_tracks', ())
        if lane.linked_video_track_id in tracks
    )
    return sources, lanes


def _parse_duration(text):
    fields = text.strip().split(':')
    if (len(fields) > 3 or not re.fullmatch(r'[0-9]{1,8}(?:[.][0-9]{1,3})?', fields[-1])
            or any(not re.fullmatch('[0-9]{1,6}', x) for x in fields[:-1])
            or any(Decimal(x) >= 60 for x in fields[1:])):
        raise ValueError(tr('输入秒数或 时:分:秒.毫秒，最多 3 位小数。'))
    total = 0
    for part in fields:
        total = total * 60 + int(Decimal(part) * 1000)
    if total <= 0:
        raise ValueError(tr('目标时长必须大于零。'))
    return total


def _parse_rate(text):
    try:
        value = Decimal(text.strip())
    except InvalidOperation:
        value = Decimal('NaN')
    if not value.is_finite() or not clip_speed.SLOWEST <= value <= clip_speed.FASTEST:
        raise ValueError(tr('请输入 0.125 至 8 倍，未应用。'))
    return value


def _text(widget, value):
    previous = widget.blockSignals(True)
    try:
        widget.setText(value)
    finally:
        widget.blockSignals(previous)


class _RateSlider(QSlider):
    def wheelEvent(self, event):
        step = 1 if event.modifiers() & Qt.ShiftModifier else 10
        if event.angleDelta().y():
            self.setValue(self.value() + (step if event.angleDelta().y() > 0 else -step))
            event.accept()
        else:
            event.ignore()


def _button(text, callback):
    button = QPushButton(tr(text))
    button.setObjectName('studioButton')
    button.setProperty('softSize', 'sm')
    button.setProperty('flexibleWidth', True)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


def _note():
    label = QLabel()
    label.setWordWrap(True)
    label.setObjectName('softMeta')
    return label


class ClipSpeedCard(FoldCard):
    def __init__(self, page):
        super().__init__('片段变速与音高', summary='选择视频或独立音频', expanded=False)
        self.page = page
        self._built = self._busy = False
        self._signature = None
        self._watching = False
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self.refresh)
        self.toggled.connect(self._expand)
        self._audio_count = 0
        self._audio_timer = QTimer(self)
        self._audio_timer.setSingleShot(True)
        self._audio_timer.timeout.connect(self._sync_audio_context)

    def audio_selection_changed(self, *_):
        # Timeline selection is published in stages. Wait until cue cancellation
        # and the restored media IDs agree, without moving keyboard focus.
        t = self.page.timeline
        if getattr(t, '_marquee_origin', None) is None and (self._audio_count or t.selected_audio_clip_ids):
            self._audio_timer.start(0)

    def _sync_audio_context(self):
        from ..i18n import bind_text
        t = self.page.timeline
        count = len(t.selected_audio_clip_ids) if not t.selected_segment_ids else 0
        previous, self._audio_count = self._audio_count, count
        if self.page.selected_cue_id or t.selected_video_clip_id or not self.page.project:
            return
        # Cancelling a subtitle selection does not on its own unhide the
        # video controls. Only synchronise the existing inspector, not its tab.
        if bool(previous) != bool(count):
            self.page._refresh_video_transform_panel()
        if count:
            bind_text(self.page.video_transform_selection_label, '已选 {n} 段音频', n=count)
            self.request_refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self._watch()
        self.refresh()

    def _watch(self):
        # The workspace creates the inspector before it constructs the timeline.
        t = getattr(self.page, 'timeline', None)
        if self._watching or t is None:
            return
        self._watching = True
        for signal in (t.video_clip_selected, t.segment_selection_changed, t.selection_count_changed):
            signal.connect(self._selection_changed)
        stack = self.page.undo_stack
        getattr(stack, 'inspectorIndexChanged', stack.indexChanged).connect(self.request_refresh)

    def _selection_key(self):
        t = self.page.timeline
        return (t.selected_video_clip_id, frozenset(t.selected_segment_ids),
                frozenset(getattr(t, 'selected_audio_clip_ids', ())))

    def _selection_changed(self, *_):
        # Retire the draft now, not at the queued refresh: A -> B -> A
        # before the next GUI turn must not resurrect the first draft.
        if self._signature is not None and self._selection_key() != self._bound_selection:
            self.page.timeline._selection_binding = object()
            self._signature = None
        self.request_refresh()

    def request_refresh(self, *_):
        if self.isVisible() and getattr(self.page.timeline, '_marquee_origin', None) is None:
            self._refresh_timer.start(0)  # selection signals can describe intermediate states

    def _expand(self, opened):
        if opened:
            self._watch()
            if not self._built:
                self._build()
                self._built = True
            self.refresh()

    def _build(self):
        # Built on demand, after Studio installs the scroll-area wheel filters.
        body = self.body_layout
        body.setSpacing(8)
        self.scope = _note()
        body.addWidget(self.scope)
        self.state = _note()
        body.addWidget(self.state)
        self.curve_mode = QComboBox()
        self.curve_mode.setAccessibleName(tr('分段变速'))
        self.curve_mode.addItem(tr('统一倍率或每段时长'), '')
        self.curve_mode.currentIndexChanged.connect(self._preview)
        body.addWidget(self.curve_mode)
        self.fixed_controls = QWidget()
        fixed = QVBoxLayout(self.fixed_controls)
        fixed.setContentsMargins(0, 0, 0, 0)
        fixed.setSpacing(8)
        body.addWidget(self.fixed_controls)
        row = QHBoxLayout()
        self.rate = QLineEdit()
        self.rate.setAccessibleName(tr('片段速度'))
        self.rate.setMaxLength(32)
        self.rate.setToolTip(tr('输入 0.125 到 8 之间的倍数，可用小数。'))
        self.rate.setPlaceholderText('0.125 – 8')
        self.rate.textChanged.connect(self._rate_changed)
        self.slider = _RateSlider(Qt.Horizontal)
        self.slider.setRange(125, 8000)
        self.slider.setSingleStep(10)
        self.slider.setPageStep(100)
        self.slider.setAccessibleName(tr('片段速度'))
        self.slider.setToolTip(tr('滚轮微调 0.01 倍，按住 Shift 微调 0.001 倍'))
        self.slider.valueChanged.connect(lambda v: self.rate.setText(f'{v/1000:g}'))
        row.addWidget(self.slider, 2)
        row.addWidget(self.rate, 1)
        row.addWidget(QLabel('×'))
        fixed.addLayout(row)
        self.presets = {}
        grid = QGridLayout()
        for i, rate in enumerate((.125, .25, .5, .75, 1., 1.25, 1.5, 1.75, 2., 3., 4., 8.)):
            b = _button('原速' if rate == 1 else f'{rate:g}×',
                        lambda checked=False, r=rate: self._preset(r))
            self.presets[rate] = b
            grid.addWidget(b, i//4, i%4)
        fixed.addLayout(grid)
        row = QHBoxLayout()
        self.duration_label = QLabel()
        self.duration = QLineEdit()
        self.duration.setMaxLength(24)
        self.duration.setPlaceholderText('00:00:00.000')
        self.duration.setAccessibleName(tr('目标时长'))
        self.duration.textChanged.connect(self._duration_changed)
        row.addWidget(self.duration_label)
        row.addWidget(self.duration, 1)
        row.addWidget(QLabel(tr('秒')))
        fixed.addLayout(row)
        self.curve_controls = QWidget()
        row = QHBoxLayout(self.curve_controls)
        row.setContentsMargins(0, 0, 0, 0)
        self.initial_rate = QLineEdit('0.5')
        self.final_rate = QLineEdit('2')
        for caption, value in (('起点 ×', self.initial_rate), ('终点 ×', self.final_rate)):
            row.addWidget(QLabel(tr(caption)))
            value.setAccessibleName(tr(caption))
            value.setMaxLength(16)
            value.textChanged.connect(self._preview)
            row.addWidget(value, 1)
        body.addWidget(self.curve_controls)
        self.curve_note = _note()
        self.curve_note.setText(tr('按曲线计算剪点位置，段内保持固定速度。选中的主轨片段须首尾相接，并开启波纹。'))
        body.addWidget(self.curve_note)
        self.preview = _note()
        body.addWidget(self.preview)
        row = QHBoxLayout()
        self.pitch = QComboBox()
        self.pitch.setAccessibleName(tr('音高'))
        for title, value in [('保持音高','preserve'), ('自然变调','natural'), ('自定义音高','custom')]:
            self.pitch.addItem(tr(title), value)
        self.pitch.currentIndexChanged.connect(self._preview)
        self.reset_pitch = _button('重置音高', self._reset_pitch)
        row.addWidget(self.pitch, 1)
        row.addWidget(self.reset_pitch)
        body.addLayout(row)
        row = QHBoxLayout()
        self.semitones, self.cents = QSpinBox(), QSpinBox()
        for spin, limit, unit in ((self.semitones,12,'半音'), (self.cents,99,'音分')):
            spin.setRange(-limit,limit)
            spin.setSuffix(' '+tr(unit))
            spin.setAccessibleName(tr(unit))
            spin.valueChanged.connect(self._preview)
            row.addWidget(spin, 1)
        body.addLayout(row)
        self.formant = QCheckBox(tr('保持共振峰'))
        self.ripple = QCheckBox(tr('波纹移动后续片段'))
        self.follow = QCheckBox(tr('字幕跟随变速'))
        for option in (self.formant, self.ripple, self.follow):
            option.toggled.connect(self._preview)
        body.addWidget(self.formant)
        row = QHBoxLayout()
        row.addWidget(self.ripple)
        row.addWidget(self.follow)
        body.addLayout(row)
        self._confirmed_sounds = set()
        self._pending_sound = None
        self.status = _note()
        body.addWidget(self.status)
        self.confirm_sound = QCheckBox(tr('确认这段是独立配乐，保留原位'))
        self.confirm_sound.hide()
        self.confirm_sound.toggled.connect(self._confirm_changed)
        body.addWidget(self.confirm_sound)
        self.apply_button = _button('应用到片段', self._apply)
        self.apply_button.setProperty('softRole', 'tint')
        body.addWidget(self.apply_button)

    def _snapshot(self):
        command = getattr(clip_speed, 'clip_timing_command', None)
        audio = _audio_selection(self.page, command)
        targets, error = audio if audio is not None else (_targets(self.page), '')
        binding = _bindings(self.page.project, targets, audio is not None)
        context = (id(self.page.project), getattr(self.page.timeline, '_selection_binding', None),
                   getattr(getattr(self.page, 'session', None), 'generation', None))
        return context, targets, command, audio is not None, error, binding

    def refresh(self, force=False):
        if self._busy or getattr(self.page, 'timeline', None) is None:
            return
        if not self.is_expanded() or not self._built:
            t = self.page.timeline
            count = len(t.selected_segment_ids) or int(bool(t.selected_video_clip_id))
            sounds = len(getattr(t, 'selected_audio_clip_ids', ()))
            if count:
                self.set_summary('{count} 段视频', count=count)
            elif sounds:
                self.set_summary('{count} 段音频', count=sounds)
            else:
                self.set_summary('选择视频或独立音频')
            return
        signature = self._snapshot()
        if not force and signature == self._signature:
            return
        self._signature = signature
        self._bound_selection = self._selection_key()
        _, targets, command, self._audio, error, _ = signature
        self._targets = targets
        self._v1 = callable(command)
        self._busy = True
        try:
            rates = {c.rate for c in targets}
            pitches = {c.pitch for c in targets}
            lengths = {c.duration for c in targets}
            shown = f'{targets[0].rate:.8g}' if len(rates)==1 else ''
            self.rate.setText(shown)
            self.rate.setPlaceholderText(tr('多种倍速') if len(rates)>1 else '0.125 – 8')
            self.duration_label.setText(tr('每段目标') if len(targets)>1 else tr('目标时长'))
            self.duration.setText(f'{targets[0].duration/1000:.3f}' if len(lengths)==1 else '')
            self._set_slider(targets[0].rate if shown else 1.)
            mixed = self.pitch.findData('keep')
            if len(pitches) > 1 and mixed < 0:
                self.pitch.addItem(tr('保留各段原有音高设置'), 'keep')
            elif len(pitches) <= 1 and mixed >= 0:
                self.pitch.removeItem(mixed)
            mode, offset, formant = targets[0].pitch if len(pitches)==1 else ('keep' if pitches else '',0,False)
            self.pitch.setPlaceholderText(tr('选择音高模式'))
            self.pitch.setCurrentIndex(self.pitch.findData(mode))
            self.semitones.setValue(int(offset/100))
            self.cents.setValue(offset-int(offset/100)*100)
            self.formant.setChecked(formant)
            self.ripple.setText(tr('仅本音轨后续片段跟随' if self._audio else '波纹移动后续片段'))
            from ..timeline.studio_media_pool import primary_video_track_id
            main = primary_video_track_id(self.page.project) if targets and not self._audio else None
            primary = bool(main) and all(c.track == main for c in targets)
            self.ripple.setChecked(primary)
            self.ripple.setVisible(primary or self._audio)
            self.ripple.setToolTip(tr('独立音频仅移动同轨后段。主轨开启时移动后续画面，跨过片段的独立配乐留在原处。关闭时保留后段位置，重叠则取消整笔编辑。'))
            self.follow.setChecked(primary)
            self.curve_mode.setVisible(primary and self._v1)
            self.curve_mode.setCurrentIndex(0)
            while self.curve_mode.count() > 1:
                self.curve_mode.removeItem(1)
            if len(targets) == 1:
                self.curve_mode.addItem(tr('片内连续 · 线性曲线'), 'continuous-linear')
                self.curve_mode.addItem(tr('片内连续 · 平滑曲线'), 'continuous-smooth')
                self.curve_note.setText(tr('生成独立的无损 MOV 并替换所选片段，原片保留在素材池。声音保持音高，可另设音分。文件可能较大。'))
            else:
                self.curve_mode.addItem(tr('按剪点分段 · 线性曲线'), 'linear')
                self.curve_mode.addItem(tr('按剪点分段 · 平滑曲线'), 'smooth')
                self.curve_note.setText(tr('按曲线计算剪点位置，段内保持固定速度。选中的主轨片段须首尾相接，并开启波纹。'))
            self._intent = None
            self._blocked = ''
            if error:
                self._blocked = error
            elif not targets:
                self._blocked = tr('请选择视频或独立音频片段。')
            elif any(c.locked for c in targets):
                self._blocked = tr('选区包含锁定的视频轨，请先解锁。')
            elif not self._v1 and len(targets)>1:
                self._blocked = tr('未接入批量变速核心，请只选择一段视频。')
            elif any(c.source <= 0 or c.duration <= 0 for c in targets):
                self._blocked = tr('片段没有有效的源时长。')
            for control in (self.rate, self.slider, *self.presets.values()):
                control.setEnabled(not self._blocked)
            for control in (self.duration, self.pitch, self.reset_pitch, self.ripple):
                control.setEnabled(self._v1 and not self._blocked)
            self.follow.setVisible(primary)
            self.follow.setEnabled(primary and self._v1 and not self._blocked)
            self.ripple.setEnabled((primary or self._audio) and self._v1 and not self._blocked)
            self.scope.setText(tr('手动音量点会跟随片段，自动闪避保留在画面时间。' if self._audio
                                  else '应用后会改变工程和成片，可撤销。'))
            if primary and len(targets) == 1:
                self.scope.setText(tr('应用后会改变成片。按住 Ctrl 多选相邻主轨片段，可按剪点分段变速。'))
                from ..timeline.continuous_clock import recorded_window
                asset_id, begin = targets[0].source_identity
                asset = next((a for a in getattr(self.page.project, 'media_pool', ())
                              if a.asset_id == asset_id), None)
                window = recorded_window(asset, begin, begin + targets[0].source)
                if window is not None:
                    lo = float(window.source(0)) / 1000
                    hi = float(window.source(targets[0].source)) / 1000
                    self.scope.setText(tr('连续变速素材，原片区间 {lo}–{hi} 秒。当前 1× 保留已生成的曲线，再次变速会叠加。',
                                          lo=f'{lo:.3f}', hi=f'{hi:.3f}'))
            if targets and not primary and not self._audio:
                self.scope.setText(tr('副轨只调整片段本身，后续片段和字幕留在原处。'))
            if self._audio and targets:
                title = tr('{track} · 已选 {n} 段音频', track=targets[0].track, n=len(targets))
            elif self._audio:
                title = tr('音频选区')
            else:
                title = tr('已选 {n} 段视频', n=len(targets))
            self.state.setText(title + (f' · {targets[0].rate:g}×' if shown else ''))
        finally:
            self._busy = False
        self._preview()

    def _confirm_changed(self, checked):
        if self._pending_sound is not None:
            self.apply_button.setEnabled(checked)

    def _clear_confirmations(self):
        self._confirmed_sounds.clear()
        self._pending_sound = None
        self.confirm_sound.setChecked(False)
        self.confirm_sound.hide()

    def _set_slider(self, rate):
        previous = self.slider.blockSignals(True)
        try:
            if clip_speed.SLOWEST <= rate <= clip_speed.FASTEST:
                self.slider.setValue(round(rate*1000))
        finally:
            self.slider.blockSignals(previous)

    def _preset(self, rate):
        _text(self.rate, f'{rate:g}')
        self._rate_changed()

    def _rate_changed(self):
        if not self._busy:
            self._intent = 'rate'
            self._preview()

    def _duration_changed(self):
        if not self._busy:
            self._intent = 'duration'
            self._preview()

    def _reset_pitch(self):
        self._busy = True
        try:
            self.pitch.setCurrentIndex(0)
            self.semitones.setValue(0)
            self.cents.setValue(0)
            self.formant.setChecked(False)
        finally:
            self._busy = False
        self._preview()

    def _draft(self):
        rate = duration = curve = None
        continuous = str(self.curve_mode.currentData()).startswith('continuous-')
        if self.curve_mode.currentData():
            from ..timeline.retime_curve import durations_at_cuts
            targets = sorted(self._targets, key=lambda item: item.start)
            if not self.ripple.isChecked():
                raise ValueError(tr('请开启波纹移动后续片段。'))
            if len({c.track for c in targets}) != 1 or any(
                    left.start + left.duration != right.start for left, right in zip(targets, targets[1:])):
                raise ValueError(tr('请选择首尾相接的主轨片段。'))
            curve = (str(_parse_rate(self.initial_rate.text())), str(_parse_rate(self.final_rate.text())),
                     self.curve_mode.currentData().removeprefix('continuous-'))
            if continuous:
                from ..timeline.continuous_clock import ContinuousClock
                if len(targets) != 1:
                    raise ValueError(tr('请选择一段主轨视频。'))
                lengths = [ContinuousClock(targets[0].source, *curve).duration]
            else:
                lengths = durations_at_cuts([c.source for c in targets], *curve)
        elif self._intent == 'rate':
            number = _parse_rate(self.rate.text())
            rate = float(number)
            self._set_slider(rate)
            lengths = [max(1,round(Fraction(c.source)/Fraction(number))) for c in self._targets]
            _text(self.duration, f'{lengths[0]/1000:.3f}' if len(set(lengths))==1 else '')
        elif self._intent == 'duration':
            duration = _parse_duration(self.duration.text())
            rates = [Fraction(c.source,duration) for c in self._targets]
            if any(not clip_speed.SLOWEST <= r <= clip_speed.FASTEST for r in rates):
                raise ValueError(tr('目标时长会使片段超出 0.125 至 8 倍。'))
            _text(self.rate, f'{float(rates[0]):.6g}' if len(set(rates))==1 else '')
            self._set_slider(float(rates[0]) if len(set(rates))==1 else 1.)
            lengths = [duration]*len(rates)
        else:
            lengths = [c.duration for c in self._targets]
        old = sum(c.duration for c in self._targets)
        new = sum(lengths)
        self.preview.setText(tr('片段合计 {old} → {new} 秒（{delta} 秒）',
            old=f'{old/1000:.3f}', new=f'{new/1000:.3f}', delta=f'{(new-old)/1000:+.3f}'))
        if continuous:
            self.preview.setText(self.preview.text() + '\n' + f'{curve[0]}× → {curve[1]}×')
        elif curve:
            rates = ' → '.join(f'{c.source / length:.3f}×' for c, length in zip(targets[:5], lengths[:5]))
            self.preview.setText(self.preview.text() + '\n' + rates + (' …' if len(targets) > 5 else ''))
        if not self._v1:
            return rate is not None and rate != self._targets[0].rate, dict(rate=rate)
        mode = self.pitch.currentData()
        if not mode:
            raise ValueError(tr('音高设置不同，请先选择要统一的模式。'))
        cents = self.semitones.value()*100+self.cents.value() if mode=='custom' else 0
        if abs(cents)>1200:
            raise ValueError(tr('音高合计不能超过正负 1200 音分。'))
        formant = bool(cents) and self.formant.isChecked()
        desired = ('preserve' if mode=='custom' and not cents else mode, cents, formant)
        changed = any((mode != 'keep' and c.pitch != desired) or (rate is not None and c.rate!=rate)
                      or (duration is not None and c.duration!=duration) for c in self._targets)
        if curve:
            changed = changed or any(c.duration != t for c, t in zip(targets, lengths))
        options = dict(rate=rate, duration_ms=duration, preserve_pitch=mode!='natural',
                       pitch_cents=cents, formant=formant, ripple=self.ripple.isChecked(),
                       follow_captions=not self._audio and self.follow.isChecked())
        if continuous:
            if mode not in ('preserve', 'custom'):
                raise ValueError(tr('片内连续曲线支持保持音高或自定义音高。'))
            options['continuous_curve'] = curve
            changed = True
        elif curve:
            options['speed_curve'] = curve
        if mode == 'keep':
            options['keep_pitch'] = True
        return changed, options

    def _preview(self, *_):
        if self._busy or not self._built or not self._signature:
            return
        self._clear_confirmations()
        self.apply_button.setEnabled(False)
        self.preview.clear()
        curve = bool(self.curve_mode.currentData())
        self.fixed_controls.setVisible(not curve)
        self.curve_controls.setVisible(curve)
        self.curve_note.setVisible(curve)
        self.curve_mode.setEnabled(not self._blocked)
        for control in (self.rate, self.slider, *self.presets.values(), self.duration):
            control.setEnabled(not self._blocked and not curve and (control is not self.duration or self._v1))
        custom = self._v1 and not self._blocked and self.pitch.currentData() == 'custom'
        self.semitones.setVisible(bool(custom))
        self.cents.setVisible(bool(custom))
        self.formant.setVisible(bool(custom))
        self.semitones.setEnabled(bool(custom))
        self.cents.setEnabled(bool(custom))
        self.formant.setEnabled(bool(custom and self.semitones.value()*100+self.cents.value()))
        if self._blocked:
            self.status.setText(self._blocked)
            return
        try:
            changed, _ = self._draft()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.status.setText('' if self._v1 else tr('当前仅支持单段倍速。目标时长、音高和跟随选项需要新版核心。'))
        self.apply_button.setEnabled(changed)

    def _show_result(self):
        from PySide6.QtWidgets import QScrollArea
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            QTimer.singleShot(0, self, lambda: area.ensureWidgetVisible(self.apply_button, 6, 10))

    def _apply(self):
        if self._busy or self._blocked:
            return
        if self._signature != self._snapshot():
            self.refresh(force=True)
            self.status.setText(tr('片段或选区已变化，请重新确认。'))
            return
        self._busy = True
        try:
            changed, options = self._draft()
            if not changed:
                return
            project = self.page.project
            locked = set(project.studio_state.get('locked_speakers', ()))
            locked.update(self.page.timeline.locked_speakers)
            options['locked_speakers'] = tuple(sorted(locked))
            keys = [(c.track,c.clip) for c in self._targets]
            if self._v1:
                if self._audio:
                    options['follow_envelopes'] = True
                if self._pending_sound is not None:
                    if not self.confirm_sound.isChecked():
                        return
                    self._confirmed_sounds.add(self._pending_sound)
                if self._confirmed_sounds:
                    options['confirmed_sounds'] = frozenset(self._confirmed_sounds)
                from ..timeline.continuous_edit import NeedMedia
                try:
                    cmd = self._signature[2](project, keys, **options)
                except NeedMedia as pending:
                    from .continuous_take import prepare
                    original = self._signature
                    ready = prepare(self, pending.take)
                    if ready is None:
                        self.status.setText(tr('已取消，工程未改变。'))
                        return
                    if original != self._snapshot() or project is not self.page.project:
                        raise ValueError(tr('选区已变化，变速素材已另存，工程未改变。'))
                    cmd = original[2](project, keys, prepared=ready, **options)
                if not self._audio and isinstance(cmd, ClipEditCommand):
                    cmd.retain_linked_selection(self.page.timeline)
            elif not self._audio:
                cmd = clip_speed.clip_speed_command(project, *keys[0], **options)
            else:
                return
            self.page.undo_stack.push(cmd)
        except clip_speed.retime_audio.ConfirmIndependentSound as exc:
            self._pending_sound = exc.identity
            self.confirm_sound.setChecked(False)
            self.confirm_sound.show()
            self.status.setText(str(exc))
            self._show_result()
            self.apply_button.setEnabled(False)
            return
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            self._clear_confirmations()
            self.status.setText(str(exc))
            self._show_result()
            return
        finally:
            self._busy = False
        self.refresh(force=True)
