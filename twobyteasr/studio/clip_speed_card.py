"""The 「速度」 card of the 视频 page: the speed or the length of the chosen clips.

What is typed is a draft: the card first says what it would do (the new length, how far the rest moves, which locked
tracks stay behind), and 「应用变速」 or Enter writes it as one undo step (``timeline.clip_speed_batch``). A speed that
versions up to 1.3.3 would quietly turn into eight times cannot be written; the card says why and offers what can.
"""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication, QComboBox, QHBoxLayout, QLineEdit, QPushButton, QWidget
from shiboken6 import isValid

from ..i18n import bind_text, tr
from ..projects.project_range import clock_text, parse_clock
from ..timeline import clip_speed_batch as batch
from ..timeline.clip_speed_batch import EACH, OLD_SPEED_LIMIT, SPEED, TOTAL

QUICK = ('0.5', '1.5', '2', '4', '8')


def short_clock(ms):
    """00:05.000, with hours only where there are any."""
    text = clock_text(abs(int(ms)))
    return text[3:] if text.startswith('00:') else text


def speed_text(speed):
    return f'{float(speed):.3f}'.rstrip('0').rstrip('.')


class SpeedCard(QObject):
    def __init__(self, page, layout):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard, SegmentedControl, UnitField, soft_label
        from .mask_draft_kit import Switch
        from .video_motion_list import TrimmedSpin
        self.page, self._updating = page, False
        self._ask = None            # (SPEED, text) or (EACH / TOTAL, milliseconds or None when it cannot be read)
        self._only = None           # the draft is for these of the chosen clips
        self._made = None           # the plan of the draft
        self._seen = None           # what the draft was typed for
        self._shown = 0.            # the speed the field shows by itself

        self.restore = self._button('恢复原速', 'clip_speed_restore', 'ghost', self.restore_speed)
        bind_text(self.restore, '选中的片段都回到 1 倍（一步撤销）', property='toolTip')
        self.card = FoldCard('速度', expanded=False, trailing=self.restore)
        self.card.setObjectName('videoSpeedCard')
        self.card.setProperty('summaryWhenOpen', True)
        body = self.card.body_layout
        body.setSpacing(8)

        self.speed = TrimmedSpin()
        self.speed.setObjectName('video_speed')
        self.speed.setRange(0., 100.)
        self.speed.setDecimals(3)
        self.speed.setSingleStep(.1)
        self.speed.setButtonSymbols(TrimmedSpin.ButtonSymbols.NoButtons)
        self.speed.setSpecialValueText('—')
        bind_text(self.speed, '倍速', property='accessibleName')
        bind_text(self.speed, '2 是快一倍，0.5 是慢一半。左右拖动或直接输入，按 Enter 应用', property='toolTip')
        self.speed.valueChanged.connect(lambda *_: self._speed_typed())
        self.speed.lineEdit().returnPressed.connect(lambda: self.apply())
        self.quick = []
        for value in QUICK:
            button = self._button('', 'studioButton', 'tint', lambda value=value: self.ask(SPEED, value))
            button.setText(f'{value}×')
            self.quick.append(button)
        quick = QWidget()
        line = QHBoxLayout(quick)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(4)
        for button in self.quick:
            line.addWidget(button)
        field = self._row('倍速', (UnitField(self.speed, unit='×', sample='100.0'), 1))
        body.addWidget(self._wrapped(field, quick, fill=True))      # the quick ones below the field in a narrow panel

        self.length = QLineEdit()
        self.length.setObjectName('video_speed_length')
        self.length.setPlaceholderText('—')
        self.length.setMinimumWidth(110)
        bind_text(self.length, '时长', property='accessibleName')
        bind_text(self.length, '变速后要多长：秒，或 时:分:秒.毫秒。按 Enter 应用', property='toolTip')
        self.length.textEdited.connect(lambda *_: self._length_typed())
        self.length.returnPressed.connect(lambda: self.apply())
        self.share = QComboBox()
        self.share.setObjectName('video_speed_share')
        for label, value in (('加起来', TOTAL), ('每个片段', EACH)):
            self.share.addItem(tr(label), value)
        self.share.activated.connect(lambda *_: self._share_picked())
        self.share_segments = SegmentedControl(self.share)
        bind_text(self.share_segments, '选了几个片段时：时长是它们加起来的，还是每个片段都这么长', property='toolTip')
        body.addWidget(self._row('时长', (self.length, 1), (self.share_segments, 1)))

        self.captions = Switch(text=str(tr('字幕跟着走')), size=12.5)
        self.captions.setObjectName('videoSpeedCaptions')
        bind_text(self.captions, '开着：片段里和后面的字幕逐字跟着声音。关掉：字幕留在原来的时间', property='toolTip')
        self.ripple = Switch(text=str(tr('后面跟着移动（波纹）')), size=12.5)
        self.ripple.setObjectName('videoSpeedRipple')
        bind_text(self.ripple, '开着：后面的片段、声音和标记跟着提前或延后。关掉：后面不动，变快就留下空白', property='toolTip')
        for switch in (self.captions, self.ripple):
            switch.setChecked(True)
            switch.toggled.connect(lambda *_: self._show())
        body.addWidget(self._wrapped(self.captions, self.ripple, spacing=16))

        # One sentence each, so that every one is translated as a whole.
        self.lines = {}
        for name in ('hint', 'length', 'after', 'captions', 'left_out', 'behind', 'slow', 'refused'):
            self.lines[name] = soft_label('')
            self.lines[name].setObjectName('clip_speed_refused' if name == 'refused' else 'softMeta')
            body.addWidget(self.lines[name])
        self.fix = self._button('', 'studioButton', 'tint', self._take_what_works)
        self.use = self._button('应用变速', 'clip_speed_apply', 'primary', self.apply)
        ends = QWidget()
        line = QHBoxLayout(ends)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        line.addWidget(self.fix)
        line.addStretch(1)
        line.addWidget(self.use)
        body.addWidget(ends)
        layout.addWidget(self.card)

        self.card.toggled.connect(lambda *_: self.refresh())
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.refresh())
        page.undo_stack.indexChanged.connect(lambda *_: self._stepped())

    def watch(self, timeline):
        """The timeline is made after the 视频 page."""
        for told in (timeline.selection_count_changed, timeline.segment_selection_changed, timeline.subtitle_lock_changed):
            told.connect(lambda *_: self.refresh())

    # ---- building blocks
    @staticmethod
    def _button(text, name, role, clicked):
        button = QPushButton()
        button.setObjectName(name)
        button.setProperty('softRole', role)
        button.setProperty('softSize', 'sm')
        button.setProperty('flexibleWidth', True)
        button.setAutoDefault(False)
        if text:
            bind_text(button, text)
        button.clicked.connect(lambda *_: clicked())
        return button

    @staticmethod
    def _row(title, *widgets):
        from ..design.soft_widgets import soft_label
        row = QWidget()
        line = QHBoxLayout(row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(6)
        name = soft_label(title, 'softMeta', wrap=False)
        name.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        name.setMinimumWidth(36)
        line.addWidget(name)
        for widget, stretch in widgets:
            line.addWidget(widget, stretch)
        return row

    @staticmethod
    def _wrapped(*widgets, spacing=6, fill=False):
        from ..design.soft_widgets import WrapLayout
        row = QWidget()
        line = WrapLayout(row, spacing=spacing, fill=fill, by_minimum=fill)
        for widget in widgets:
            line.addWidget(widget)
        policy = row.sizePolicy()
        policy.setHeightForWidth(True)
        row.setSizePolicy(policy)
        return row

    # ---- what is chosen
    def chosen(self):
        """IDs of the chosen clips: the one the 视频 page shows, with all others when it is one of them."""
        page = self.page
        if page.project is None:
            return set()
        several = set(page.timeline.selected_segment_ids)
        _track, clip = page._selected_video_clip()
        return several if clip is None or clip.id in several else {clip.id}

    def _rows(self):
        return batch.chosen_clips(self.page.project, self.chosen()) if self.page.project is not None else ([], ())

    def refresh(self, *_args):
        """Called with every change of the page. A draft stays as long as its clips do."""
        rows, locked = self._rows()
        seen = (tuple((clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.playback_rate) for _track, clip in rows), locked)
        if seen != self._seen:
            self._seen, self._ask, self._only = seen, None, None
        self._show()

    def _stepped(self):
        """After an edit, an undo or a redo. The page then loads the current caption again, and takes that for a choice of
        the caption: the clips whose speed was just changed would no longer be chosen, and this card would be gone."""
        page = self.page
        stack, timeline = page.undo_stack, page.timeline
        if not isValid(stack):          # a page that is taken down: its stack says so once more while it goes
            return
        if not any(getattr(stack.command(at), 'from_speed_card', False) for at in (stack.index() - 1, stack.index())):
            return
        track, clip = page._selected_video_clip()
        if clip is not None and self.card.is_expanded() and page.context_drawer.currentIndex() == page.video_transform_tab_index:
            chosen = track.id, clip.id, timeline.clip_selection()
            QTimer.singleShot(0, self, lambda: self._choose_again(*chosen))

    def _choose_again(self, track_id, clip_id, chosen, turns=4):
        page, timeline = self.page, self.page.timeline
        if page.project is None:
            return
        if timeline.selected_video_clip_id:         # the caption is loaded in one of the next turns of the event loop
            if turns and timeline.selected_video_clip_id == clip_id:
                QTimer.singleShot(0, self, lambda: self._choose_again(track_id, clip_id, chosen, turns - 1))
            return
        if not chosen.video_ids <= {clip.id for track in page.project.video_tracks for clip in track.clips}:
            return
        page._video_clip_selected(track_id, clip_id)
        timeline.selected_segment_id = clip_id
        timeline.selected_segment_ids, timeline.selected_audio_clip_ids = set(chosen.video_ids), set(chosen.audio_ids)
        timeline.selection_count_changed.emit(chosen.count)
        timeline.update()

    # ---- the draft
    def ask(self, mode, value, only=None):
        self._ask, self._only = (mode, value), only
        self._show()

    def _speed_typed(self):
        value = self.speed.value()
        # Enter and leaving the field report the shown number too: 1.333 for a clip at 4/3 is no wish to change it.
        if not self._updating and (self._ask is not None or value != self._shown):
            self._ask, self._only = (SPEED, speed_text(value)) if value > 0 else None, None
            self._show(keep=self.speed)

    def _length_typed(self):
        try:
            value = parse_clock(self.length.text().replace('：', ':'))
        except ValueError:
            value = None
        self._ask, self._only = (self._share(), value), None
        self._show(keep=self.length)

    def _share_picked(self):
        if self._ask is not None and self._ask[0] != SPEED:
            self._ask = (self._share(), self._ask[1])
        self._show()

    def _share(self):
        return self.share.currentData() if len(self._rows()[0]) > 1 else TOTAL

    def _plan(self, mode, value, only=None):
        return batch.plan(self.page.project, only or self.chosen(), mode, value,
                          ripple=self.ripple.isChecked(), captions=self.captions.isChecked())

    # ---- what the card shows
    def _say(self, name, text='', **arguments):
        line = self.lines[name]
        if text:
            bind_text(line, text, **arguments)
        line.setVisible(bool(text))

    def _show(self, keep=None):
        """``keep``: the field that is being typed in."""
        rows, locked = self._rows()
        clips = [clip for _track, clip in rows]
        lengths = [clip.timeline_out_ms - clip.timeline_in_ms for clip in clips]
        speeds = sorted({float(clip.playback_rate or 1.) for clip in clips})
        self._summary(clips, speeds, lengths)
        for control in (self.speed, self.length, self.share, self.captions, self.ripple, *self.quick):
            control.setEnabled(bool(clips))
        self.share_segments.setVisible(len(clips) > 1)
        self.restore.setEnabled(bool(clips) and speeds != [1.])
        if not self.card.is_expanded():
            return                                          # nothing below can be seen; opening it comes here again
        self._made, refused = None, None
        if self._ask is not None and clips:
            if self._ask[1] is None:
                refused = ValueError(str(tr('请输入时:分:秒.毫秒，例如 00:00:12.631。')))
            else:
                try:
                    self._made = self._plan(*self._ask, self._only)
                except ValueError as said:
                    refused = said
        self._fields(speeds, lengths, keep)
        self._words(clips, locked, refused)
        self._offer(clips, refused)
        self.use.setEnabled(self._made is not None and bool(self._made.changes))

    def _summary(self, clips, speeds, lengths):
        if not clips:
            self.card.set_summary('—')
        elif len(speeds) > 1:
            self.card.set_summary('{count} 个片段 · 速度不同', count=len(clips))
        elif len(clips) > 1:
            self.card.set_summary('{count} 个片段 · {speed}×', count=len(clips), speed=speed_text(speeds[0]))
        else:
            self.card.set_summary(f'{speed_text(speeds[0])}× · {short_clock(lengths[0])}')

    def _fields(self, speeds, lengths, keep):
        made, mode = self._made, self._share()
        speed = speeds[0] if len(speeds) == 1 else 0.
        length = sum(lengths) if mode == TOTAL else lengths[0] if len(set(lengths)) == 1 else None
        if made is not None and self._only is None:
            after = {change.clip_id: change.after for change in made.changes}
            now = {clip.id: clip.timeline_out_ms - clip.timeline_in_ms for _track, clip in self._rows()[0]}
            each = {after.get(clip_id, length) for clip_id, length in now.items()}
            film = sum(clip.source_out_ms - clip.source_in_ms for _track, clip in self._rows()[0])
            length = made.after if mode == TOTAL else each.pop() if len(each) == 1 else None
            speed = float(self._ask[1]) if self._ask[0] == SPEED else film / made.after if mode == TOTAL or len(now) == 1 else 0.
        elif self._ask is not None and self._only is None:
            # It cannot be done: what was asked stays in its field, the other one is not known.
            asked = self._ask[1]
            speed, length = (float(asked), None) if self._ask[0] == SPEED else (0., asked)
        self._updating = True
        try:
            if keep is not self.speed:
                self.speed.setValue(speed)
                self._shown = self.speed.value()
            if keep is not self.length:
                self.length.setText('' if length is None else clock_text(length))
        finally:
            self._updating = False

    def _words(self, clips, locked, refused):
        made, project = self._made, self.page.project
        changes = made.changes if made is not None else ()
        for name in self.lines:
            self._say(name)
        if locked:
            self._say('left_out', '{count} 个选中的片段在锁定的轨道上，不会改变', count=len(locked))
        fast = [clip for clip in clips if float(clip.playback_rate or 1.) > OLD_SPEED_LIMIT]
        if refused is not None:
            if isinstance(refused, batch.TooFastForOlderVersions):
                self._say('refused', '不能应用：1.3.3 和更早的版本最多认 8 倍，更快的片段会被它悄悄改成 8 倍，声音和画面对不上。'
                                     '这里最短可以到 {length}', length=short_clock(refused.least_ms))
            elif isinstance(refused, batch.NoRoom):
                self._say('refused', '不能应用：后面只空着 {room}，放慢需要 {need}。打开「波纹」就能放慢' if refused.ripple_helps
                          else '不能应用：后面只空着 {room}，放慢需要 {need}。先把同一轨道上后面的片段移开，或设短一点',
                          room=short_clock(refused.room_ms), need=short_clock(refused.need_ms))
            else:
                self._say('refused', str(refused))
        elif fast and not changes:
            self._say('refused', '{count} 个片段比 8 倍快：1.3.3 和更早的版本打开时会悄悄改成 8 倍，声音和画面对不上', count=len(fast))
        if not clips:
            self._say('hint', '先在时间轴上选中视频片段')
        elif not changes and refused is None and not fast:
            self._say('hint', '改倍速或时长，这里会先算出时间差；按「应用变速」才写进工程')
        if not changes:
            return
        delta = short_clock(made.delta)
        words = '时长 {before} → {after}，短了 {delta}' if made.delta < 0 else '时长 {before} → {after}，长了 {delta}' if made.delta else '时长不变'
        self._say('length', words, before=short_clock(made.before), after=short_clock(made.after), delta=delta)
        main = [change for change in changes if change.main]
        if not main:
            self._say('after', '叠加轨道上的片段只改自己，后面的片段不动')
        elif not made.ripple:
            self._say('after', '后面的内容不动，空出 {delta}' if made.delta < 0 else '后面的内容不动，占用后面的空位', delta=delta)
        elif made.moves_on:
            self._say('after', '后面的内容提前 {delta}' if made.moves_on < 0 else '后面的内容延后 {delta}', delta=short_clock(made.moves_on))
        if not made.captions:
            self._say('captions', '字幕留在原来的时间，会和变速后的声音错开')
        if behind := batch.stays_behind(project, made, page=self.page):
            self._say('behind', '锁定的轨道留在原位，会和变速后的画面错开：{names}', names=' / '.join(behind))
        if any(change.speed and change.speed < batch.OLD_SOUND_LIMIT for change in changes):
            self._say('slow', '慢于 0.125 倍时，1.3.3 和更早的版本放出来的声音会比画面快')

    def _offer(self, clips, refused):
        """The button beside 「应用变速」: what can be done instead."""
        self._instead, text, arguments = None, '', {}
        if isinstance(refused, batch.TooFastForOlderVersions):
            if self._ask[0] == SPEED:
                self._instead, text = (SPEED, str(OLD_SPEED_LIMIT), self._only), '改用 8 倍'
            else:
                self._instead, text, arguments = (self._ask[0], refused.least_ms, None), '改用 {length}', dict(length=short_clock(refused.least_ms))
        elif refused is None and not (self._made and self._made.changes):
            fast = {clip.id for clip in clips if float(clip.playback_rate or 1.) > OLD_SPEED_LIMIT}
            if fast:
                self._instead, text = (SPEED, str(OLD_SPEED_LIMIT), fast), '把它们改成 8 倍'
        if text:
            bind_text(self.fix, text, **arguments)
        self.fix.setVisible(self._instead is not None)

    def _take_what_works(self):
        if self._instead is not None:
            self.ask(*self._instead)

    # ---- writing it
    def apply(self):
        """The draft as one undo step; whether it was written."""
        if self._ask is None or self._ask[1] is None or self.page.project is None:
            return False
        return self._write(*self._ask, self._only, '改变片段速度' if self._ask[0] == SPEED else '设定片段时长')

    def restore_speed(self):
        if self.page.project is None or not self._rows()[0]:
            return False
        return self._write(SPEED, 1, None, '恢复原速')

    def _write(self, mode, value, only, label):
        page = self.page
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)       # many clips of a long film take seconds
        try:
            made = self._plan(mode, value, only)
            if not made.changes:
                QApplication.restoreOverrideCursor()
                return False
            command = batch.speed_command(page.project, made, page=page, label=label)
        except ValueError as said:
            QApplication.restoreOverrideCursor()
            if not self.card.is_expanded():
                self.card.set_expanded(True)
            self.ask(mode, value, only)
            if self._made is not None:                                  # only making it showed what is in the way
                self._made = None
                self._say('refused', str(said))
                self.use.setEnabled(False)
            page._show_studio_hint(str(said))
            return False
        try:
            self._ask, self._only = None, None
            command.from_speed_card = True
            page.undo_stack.push(command)
        finally:
            QApplication.restoreOverrideCursor()
        if not command.skipped_caption_speakers:                        # else the edit itself says which captions stayed
            text = '已变速：时长 {before} → {after}' if len(made.changes) == 1 else '已变速 {count} 个片段：时长 {before} → {after}'
            page._show_studio_hint(tr(text, count=len(made.changes), before=short_clock(made.before), after=short_clock(made.after)))
        self.refresh()
        return True
