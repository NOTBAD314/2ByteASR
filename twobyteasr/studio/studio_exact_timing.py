"""Millisecond timing edits on the currently selected Studio cue.

2026-12-18 (user): the caption on the timeline follows every step while the window is open, and a click
beside the window finishes it. One undo step at the end.
"""
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QVBoxLayout

from ..app.ui_zoom import px as _px
from ..design.dialog_dress import attach
from ..i18n import tr
from ..projects.project_range import clock_text, parse_clock
from ..timeline.caption_frame_time import project_frame_rate
from ..timeline.studio_edit_sequence import map_timing_to_source, timeline_duration_ms
from ..timeline.timeline_cue_gesture import CueInterval
from .studio_cue_table import _speaker_color
from .timing_parts import CompareStrip, NudgeBar, StripCue, TimeField, above_timeline

_SUBJECTS = {'start': '移动起点', 'end': '移动终点', 'both': '移动整条'}


def _clock(text):
    try:
        return parse_clock(text)
    except ValueError:
        return None


def show(page):
    project = page.project
    cue_id = page.selected_cue_id
    timeline = page.timeline
    cue = timeline._timeline_cue_by_id.get(cue_id)
    stored = page._cue_lookup.get(cue_id)
    if project is None or cue is None or stored is None:
        page._show_studio_hint(tr("请先选中一条字幕"))
        return
    if cue.speaker_id in timeline.locked_speakers:
        page._show_studio_hint(tr("轨道已锁定，请先解锁"))
        return

    duration_ms = timeline_duration_ms(project)
    frame_rate = project_frame_rate(project)
    original = cue.start_ms, cue.end_ms
    dialog = QDialog(page)
    dialog.setObjectName("ExactCaptionTiming")
    dialog.setWindowTitle(tr("精确字幕时间"))
    column = QVBoxLayout(dialog)
    column.setContentsMargins(11, 4, 11, 11)
    column.setSpacing(12)
    row = QHBoxLayout()
    row.setSpacing(10)
    start = TimeField("开始", clock_text(original[0]), "ExactCaptionStart", dialog)
    end = TimeField("结束", clock_text(original[1]), "ExactCaptionEnd", dialog)
    length = TimeField("时长", clock_text(original[1] - original[0]), "ExactCaptionDuration", dialog)
    for field in (start, end, length):
        field.setToolTip(tr("编辑与 SRT 使用毫秒。ASS 按百分之一秒，视频按帧显示。"))
        row.addWidget(field)
    column.addLayout(row)
    nudge = NudgeBar(dialog)
    column.addWidget(nudge)
    strip = CompareStrip(70, dialog)
    column.addWidget(strip)
    note = QLabel(dialog)
    note.setWordWrap(True)
    column.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("完成"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
    by_frame = None
    if frame_rate:
        by_frame = buttons.addButton(tr("按影片帧移动"), QDialogButtonBox.ButtonRole.ActionRole)
        by_frame.setAutoDefault(False)
    column.addWidget(buttons)

    state = dict(subject='start', frames=False, over=False)
    neighbours = [other for other in timeline._timeline_cue_by_id.values()
                  if other.speaker_id == cue.speaker_id and other.id != cue_id]
    before = max((other for other in neighbours if other.start_ms < original[0]), key=lambda other: other.start_ms, default=None)
    after = min((other for other in neighbours if other.start_ms >= original[1]), key=lambda other: other.start_ms, default=None)
    color = _speaker_color(project, cue.speaker_id).name()
    reach = max(700, original[1] - original[0])
    view = max(0, original[0] - reach), original[1] + reach
    beside = [other for other in (before, after)
              if other is not None and other.end_ms > view[0] and other.start_ms < view[1]]

    def say(problem=''):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        note.setText(problem or tr("时间轴上的字幕会跟着动。点旁边的空白就算完成。"))
        note.setStyleSheet(f'background:transparent; color:{theme.danger if problem else theme.text_secondary};')

    def read_times():
        first, last = _clock(start.edit.text()), _clock(end.edit.text())
        if first is None or last is None or not 0 <= first < last <= duration_ms:
            return None
        return first, last

    def rehearse():
        """The strip and the timeline show the times as they stand now."""
        times = read_times()
        if times is None:
            say(tr("时间必须在工程内，且终点晚于起点"))
            return
        if state['over']:
            return                              # a field losing the keyboard as the window goes
        say()
        strip.show_cues([StripCue(other.start_ms, other.end_ms, other.text, color) for other in beside]
                        + [StripCue(*original, cue.text, color, times)], view)
        timeline.rehearse_timing({cue_id: CueInterval(*times, cue.speaker_id)} if times != original else None)

    def set_times(first, last):
        start.edit.setText(clock_text(first))
        end.edit.setText(clock_text(last))
        length.edit.setText(clock_text(last - first))
        rehearse()

    def typed_edge():
        times = read_times()
        if times is not None:
            length.edit.setText(clock_text(times[1] - times[0]))
        rehearse()

    def typed_length():
        first, span = _clock(start.edit.text()), _clock(length.edit.text())
        if first is not None and span and first + span <= duration_ms:
            set_times(first, first + span)
        else:
            say(tr("请检查字幕开始时间及持续时间"))

    def move(amount):
        times = read_times()
        if times is None:
            say(tr("时间必须在工程内，且终点晚于起点"))
            return
        first, last = times
        if state['frames']:
            edge = last if state['subject'] == 'end' else first
            amount = round((round(edge * frame_rate / 1000) + amount) * 1000 / frame_rate) - edge
        new_first = first if state['subject'] == 'end' else first + amount
        new_last = last if state['subject'] == 'start' else last + amount
        if 0 <= new_first < new_last <= duration_ms:
            set_times(new_first, new_last)

    def choose(subject, field=None):
        state['subject'] = subject
        field = field or (end if subject == 'end' else start)
        for one in (start, end, length):
            one.choose(one is field or subject == 'both' and one is not length)
        nudge.subject.setText(tr(_SUBJECTS[subject]))

    def use_frames(on):
        state['frames'] = on
        nudge.set_steps((-10, -5, -1, 1, 5, 10) if on else (-100, -10, -1, 1, 10, 100), tr("帧") if on else tr("毫秒"))
        if by_frame is not None:
            by_frame.setText(tr("按毫秒移动") if on else tr("按影片帧移动"))

    start.chosen.connect(lambda: choose('start'))
    end.chosen.connect(lambda: choose('end'))
    length.chosen.connect(lambda: choose('end', length))        # a longer caption ends later
    for field in (start, end, length):
        field.nudged.connect(lambda turn: move(turn if state['frames'] else 10 * turn))
    start.edit.editingFinished.connect(typed_edge)
    end.edit.editingFinished.connect(typed_edge)
    length.edit.editingFinished.connect(typed_length)
    nudge.moved.connect(move)
    nudge.turned.connect(lambda: choose({'start': 'end', 'end': 'both', 'both': 'start'}[state['subject']]))
    if by_frame is not None:
        by_frame.clicked.connect(lambda: use_frames(not state['frames']))

    def over(*_args):
        state['over'] = True
        timeline.rehearse_timing(None)

    def apply():
        times = read_times()
        if times is None:
            say(tr("时间必须在工程内，且终点晚于起点"))
            return
        if times == original:
            dialog.accept()
            return
        if page.project is not project or page._cue_lookup.get(cue_id) is not stored:
            say(tr("字幕已变更，请重新打开精确时间"))
            return
        mapped = map_timing_to_source(project, stored, *times)
        if mapped is None or mapped[0] < 0 or mapped[1] <= mapped[0]:
            say(tr("时间范围无法映射回原字幕"))
            return
        over()
        page.cue_controller.set_timing(cue_id, *mapped)
        dialog.accept()

    buttons.accepted.connect(apply)
    buttons.rejected.connect(dialog.reject)
    dialog.finished.connect(over)
    dialog.click_away = apply
    choose('start')
    use_frames(False)
    rehearse()
    if timeline._active_cue_rect(cue_id).isEmpty():
        timeline.reveal_cue(cue_id)
    dialog.setFixedWidth(_px(540))
    attach(dialog, above_timeline(timeline, timeline._active_cue_rect(cue_id)), 'above')
    start.edit.setFocus()
    start.edit.deselect()
    try:
        dialog.exec()
    finally:
        over()
