"""Start, end and length of one sentence, typed or stepped, from the proofread page (2026-12-22)."""
from __future__ import annotations

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QVBoxLayout

from ..design.dialog_dress import attach
from ..design.interface_zoom import px
from ..i18n import tr
from ..projects.project_range import clock_text, parse_clock
from . import proofread_structure as structure

SUBJECTS = {"start": "移动起点", "end": "移动终点", "both": "移动整条"}


def _clock(text):
    try:
        return parse_clock(text)
    except ValueError:
        return None


def build(page, cue_id):
    """The window, or None (and the page says why)."""
    times = structure.times_of(page, cue_id)
    if times is None:
        return None
    from ..studio.timing_parts import NudgeBar, TimeField
    first, last, whole = times
    dialog = QDialog(page)
    dialog.setObjectName("ExactCaptionTiming")
    dialog.setWindowTitle(tr("精确字幕时间"))
    column = QVBoxLayout(dialog)
    column.setContentsMargins(11, 4, 11, 11)
    column.setSpacing(12)
    row = QHBoxLayout()
    row.setSpacing(10)
    start = TimeField("开始", clock_text(first), "ExactCaptionStart", dialog)
    end = TimeField("结束", clock_text(last), "ExactCaptionEnd", dialog)
    length = TimeField("时长", clock_text(last - first), "ExactCaptionDuration", dialog)
    for field in (start, end, length):
        row.addWidget(field)
    column.addLayout(row)
    nudge = NudgeBar(dialog)
    nudge.set_steps((-100, -10, -1, 1, 10, 100), tr("毫秒"))
    column.addWidget(nudge)
    note = QLabel(dialog)
    note.setWordWrap(True)
    column.addWidget(note)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("完成"))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("取消"))
    column.addWidget(buttons)
    state = dict(subject="start")

    def read():
        a, b = _clock(start.edit.text()), _clock(end.edit.text())
        return (a, b) if a is not None and b is not None and 0 <= a < b and (not whole or b <= whole) else None

    def show_times(a, b):
        start.edit.setText(clock_text(a))
        end.edit.setText(clock_text(b))
        length.edit.setText(clock_text(b - a))
        note.setText("")

    def typed(_field=None):
        now = read()
        if now is None:
            note.setText(tr("时间必须在工程内，且终点晚于起点"))
        else:
            show_times(*now)

    def typed_length():
        a, span = _clock(start.edit.text()), _clock(length.edit.text())
        if a is not None and span:
            end.edit.setText(clock_text(a + span))
        typed()

    def move(amount):
        now = read()
        if now is None:
            typed()
            return
        a, b = now
        a, b = a + amount * (state["subject"] != "end"), b + amount * (state["subject"] != "start")
        if 0 <= a < b and (not whole or b <= whole):
            show_times(a, b)

    def choose(subject, field=None):
        state["subject"] = subject
        field = field or (end if subject == "end" else start)
        for one in (start, end, length):
            one.choose(one is field or subject == "both" and one is not length)
        nudge.subject.setText(tr(SUBJECTS[subject]))

    def apply():
        now = read()
        if now is None:
            typed()
            return
        if now == (first, last) or structure.set_times(page, cue_id, *now):
            dialog.accept()
        else:
            note.setText(page.status_label.text())

    start.chosen.connect(lambda: choose("start"))
    end.chosen.connect(lambda: choose("end"))
    length.chosen.connect(lambda: choose("end", length))        # a longer sentence ends later
    for field in (start, end, length):
        field.nudged.connect(lambda turn: move(10 * turn))
    start.edit.editingFinished.connect(typed)
    end.edit.editingFinished.connect(typed)
    length.edit.editingFinished.connect(typed_length)
    nudge.moved.connect(move)
    nudge.turned.connect(lambda: choose({"start": "end", "end": "both", "both": "start"}[state["subject"]]))
    buttons.accepted.connect(apply)
    buttons.rejected.connect(dialog.reject)
    dialog.click_away = apply
    choose("start")
    dialog.setFixedWidth(px(540))
    return dialog


def ask_times(page, cue_id):
    dialog = build(page, cue_id)
    if dialog is None:
        return
    place = page.list.rect_of(cue_id)
    if place is not None:
        place = place.toRect()
        attach(dialog, QRect(page.list.mapToGlobal(place.topLeft()), place.size()), "below")
    dialog.exec()
    dialog.deleteLater()


__all__ = ['ask_times', 'build']
