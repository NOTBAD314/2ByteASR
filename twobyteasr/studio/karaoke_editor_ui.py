"""「K 轴编辑」window (2026-12-09): karaoke timing for one caption.

Split the caption by character, kana (mora) or syllable; each unit's time comes
from measured word times (recognition words, or a lyrics alignment —
``studio_lyrics_alignment``'s local model can measure the caption again) and
can be dragged on the lane. The lane follows the Studio playhead, so
「播放本句」 previews the fill live. 保存 writes ``cue.transform["karaoke"]``
through one ``ReplaceCuesCommand`` (Ctrl+Z restores). When the caption's text
or length changed after timing, the window says so and offers 重新对齐.
"""
from __future__ import annotations

import copy
import threading

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from ..i18n import tr
from ..subtitle_rules import karaoke_timing as kt

SOURCE_LABELS = {"words": "识别逐字时间", "lyrics": "歌词对齐", "even": "按字数平均分配（没有逐字时间）",
                 "manual": "手动调整"}
HANDLE_PX = 6


def clock(ms: int) -> str:
    ms = max(0, int(ms))
    return f"{ms // 60_000:02d}:{ms // 1000 % 60:02d}.{ms % 1000 // 10:02d}"


class KaraokeLane(QWidget):
    """Units between draggable boundaries over the caption's length; fill follows the playhead."""

    changed = Signal()
    seek_requested = Signal(int)     # ms from the caption start

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("karaokeLane")
        self.setMinimumHeight(118)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.text = ""
        self.spans: list[list[int]] = []
        self.marks: list[int] = []
        self.duration = 1
        self.playhead: int | None = None
        self._drag: int | None = None

    def set_timing(self, timing: dict, duration_ms: int) -> None:
        self.text = timing["text"]
        self.spans = [list(span) for span in timing["spans"]]
        self.marks = list(timing["marks"])
        self.duration = max(1, int(duration_ms))
        self.update()

    def set_playhead(self, ms: int | None) -> None:
        if ms != self.playhead:
            self.playhead = ms
            self.update()

    def _area(self) -> QRectF:
        return QRectF(12, 30, max(10, self.width() - 24), self.height() - 52)

    def x_of(self, ms: float) -> float:
        area = self._area()
        return area.left() + area.width() * max(0.0, min(1.0, ms / self.duration))

    def ms_of(self, x: float) -> int:
        area = self._area()
        return int(round((x - area.left()) / max(1.0, area.width()) * self.duration))

    def _handle_at(self, x: float) -> int | None:
        best = min(range(len(self.marks)), key=lambda i: abs(self.x_of(self.marks[i]) - x), default=None)
        if best is not None and abs(self.x_of(self.marks[best]) - x) <= HANDLE_PX:
            return best
        return None

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        palette = self.palette()
        text_color = palette.windowText().color()
        area = self._area()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(127, 127, 127, 36))
        painter.drawRoundedRect(area, 6, 6)
        # Scale ticks every 500 ms.
        painter.setPen(QPen(QColor(127, 127, 127, 120), 1))
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() * 0.8))
        painter.setFont(small)
        step = 500 if self.duration <= 8000 else 1000
        for ms in range(0, self.duration + 1, step):
            x = self.x_of(ms)
            painter.drawLine(QPointF(x, area.bottom() + 2), QPointF(x, area.bottom() + (7 if ms % 1000 == 0 else 4)))
            if ms % 1000 == 0:
                painter.drawText(QRectF(x - 20, area.bottom() + 6, 40, 14), Qt.AlignmentFlag.AlignCenter, f"{ms / 1000:g}s")
        unit_font = QFont(self.font())
        unit_font.setPointSizeF(unit_font.pointSizeF() * 1.25)
        painter.setFont(unit_font)
        metrics = QFontMetricsF(unit_font)
        sung = QColor("#FFD166")
        for number, (a, b) in enumerate(self.spans):
            left, right = self.x_of(self.marks[number]), self.x_of(self.marks[number + 1])
            box = QRectF(left + 1, area.top() + 8, max(2.0, right - left - 2), area.height() - 16)
            path = QPainterPath()
            path.addRoundedRect(box, 4, 4)
            painter.fillPath(path, QColor(77, 159, 255, 70 if number % 2 == 0 else 46))
            if self.playhead is not None and self.playhead > self.marks[number]:
                done = min(1.0, (self.playhead - self.marks[number]) / max(1, self.marks[number + 1] - self.marks[number]))
                fill = QRectF(box.left(), box.top(), box.width() * done, box.height())
                painter.save()
                painter.setClipPath(path)
                painter.fillRect(fill, QColor(sung.red(), sung.green(), sung.blue(), 150))
                painter.restore()
            label = self.text[a:b].replace("\n", "⏎").strip() or "·"
            painter.setPen(text_color)
            shown = metrics.elidedText(label, Qt.TextElideMode.ElideRight, max(6.0, box.width() - 4))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, shown)
        # Boundaries.
        for index, mark in enumerate(self.marks):
            x = self.x_of(mark)
            painter.setPen(QPen(QColor("#e0779b") if index == self._drag else text_color, 2 if index == self._drag else 1))
            painter.drawLine(QPointF(x, area.top() + 2), QPointF(x, area.bottom() - 2))
            painter.setBrush(QColor("#e0779b") if index == self._drag else text_color)
            painter.drawEllipse(QPointF(x, area.top() + 2), 3, 3)
        if self.playhead is not None and 0 <= self.playhead <= self.duration:
            x = self.x_of(self.playhead)
            painter.setPen(QPen(QColor("#ff5c5c"), 2))
            painter.drawLine(QPointF(x, 6), QPointF(x, area.bottom()))
        painter.setPen(text_color)
        painter.setFont(small)
        painter.drawText(QRectF(12, 4, self.width() - 24, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         tr("拖动竖线调整每个字的时间；双击某个字从那里试听"))

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag = self._handle_at(event.position().x())
            self.update()

    def mouseMoveEvent(self, event):  # noqa: N802
        x = event.position().x()
        if self._drag is not None:
            self.marks = kt.drag(self.marks, self._drag, self.ms_of(x), self.duration)
            self.update()
            self.changed.emit()
        else:
            self.setCursor(Qt.CursorShape.SplitHCursor if self._handle_at(x) is not None else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):  # noqa: N802
        if self._drag is not None:
            self._drag = None
            self.update()
            self.changed.emit()

    def mouseDoubleClickEvent(self, event):  # noqa: N802
        ms = self.ms_of(event.position().x())
        for number in range(len(self.spans)):
            if self.marks[number] <= ms < self.marks[number + 1]:
                self.seek_requested.emit(self.marks[number])
                return
        self.seek_requested.emit(max(0, min(self.duration, ms)))


def lyrics_model_ready() -> bool:
    try:
        from .studio_lyrics_alignment import _model_dir
        return (_model_dir() / "model.safetensors").is_file()
    except Exception:  # noqa: BLE001
        return False


def measure_with_lyrics_model(page, cue, cancel: threading.Event) -> list[kt.WordTime]:
    """Word times of ``cue`` from the local lyrics model (Sylla-600M), through studio_lyrics_alignment."""
    from ..exports.audio_export import capture_audio_mix
    from ..playback.audio_engine import studio_ffmpeg_path
    from ..projects.studio_runtime_state import state_for
    from .studio_lyrics_alignment import LyricsRequest, _run_job
    project = page.project
    request = LyricsRequest(project, (cue.start_ms, cue.end_ms), state_for(project).playback_revision,
                            (cue.text,), False)
    rows = _run_job(request, capture_audio_mix(project), studio_ffmpeg_path(), cancel)
    if len(rows) != 1:
        raise ValueError("歌词回执与输入不一致")
    terms = list(kt._TERMS.finditer(cue.text.replace("’", "'")))
    words = rows[0].get("words") or ()
    if len(terms) != len(words):
        raise ValueError("歌词模型的分词和字幕文字对不上")
    return [kt.WordTime(t.start(), t.end(), int(w["start_ms"]), int(w["end_ms"])) for t, w in zip(terms, words)]


class KaraokeEditorDialog(QDialog):
    """Edit one caption's K axis; ``result`` is the timing to save, or None to remove it."""

    lyrics_done = Signal(object, str)

    def __init__(self, page, cue, parent=None):
        super().__init__(parent or (page if isinstance(page, QWidget) else None))
        self.page, self.cue = page, cue
        self.project = page.project
        self.setObjectName("karaokeEditor")
        self.setWindowTitle(tr("K 轴编辑"))
        self.setMinimumWidth(640)
        self.duration = max(1, cue.end_ms - cue.start_ms)
        self.saved = kt.timing_of(cue)
        self.state = kt.status(cue)
        self.rebuilt = self.state != "ok"
        self.edited_marks = set()
        self.timing = None
        self.result = None
        self.cleared = False
        self._cancel = None
        self._stop_at = None

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        head = QLabel(f"{clock(cue.start_ms)} – {clock(cue.end_ms)}　{cue.text.replace(chr(10), ' ')}")
        head.setProperty("i18nUserText", True)
        head.setWordWrap(True)
        head.setObjectName("karaokeEditorHead")
        layout.addWidget(head)

        self.warning = QLabel()
        self.warning.setObjectName("checkWarning")
        self.warning.setWordWrap(True)
        self.rescale_button = QPushButton(tr("按比例缩放"))
        self.rescale_button.setToolTip(tr("保留每个字的相对节奏，拉伸到现在的字幕时长"))
        self.rescale_button.clicked.connect(self._rescale)
        warning_row = QHBoxLayout()
        warning_row.addWidget(self.warning, 1)
        warning_row.addWidget(self.rescale_button)
        layout.addLayout(warning_row)

        from ..design.soft_widgets import SegmentedControl
        split_row = QHBoxLayout()
        split_label = QLabel(tr("切分"))
        split_row.addWidget(split_label)
        self.split = QComboBox()
        for key in kt.SPLIT_MODES:
            self.split.addItem(tr(kt.SPLIT_LABELS[key]), key)
        self.split_segments = SegmentedControl(self.split, self)
        split_row.addWidget(self.split_segments, 1)
        self.source_label = QLabel()
        self.source_label.setObjectName("exportHint")
        split_row.addWidget(self.source_label)
        layout.addLayout(split_row)

        self.lane = KaraokeLane(self)
        self.lane.changed.connect(self._lane_changed)
        self.lane.seek_requested.connect(self._play_from)
        layout.addWidget(self.lane)

        self.ass_preview = QLineEdit()
        self.ass_preview.setReadOnly(True)
        self.ass_preview.setObjectName("karaokeAssPreview")
        self.ass_preview.setToolTip(tr("导出 ASS 时写入的卡拉 OK 标签（\\kf）"))
        layout.addWidget(self.ass_preview)

        actions = QHBoxLayout()
        self.play_button = QPushButton(tr("播放本句"))
        self.play_button.clicked.connect(lambda: self._play_from(0))
        actions.addWidget(self.play_button)
        self.realign_button = QPushButton(tr("重新对齐"))
        self.realign_button.setToolTip(tr("按现在的字幕文字重新切分，用逐字时间重新计算每个字的时间"))
        self.realign_button.clicked.connect(self._realign)
        actions.addWidget(self.realign_button)
        self.lyrics_button = QPushButton(tr("用歌词模型测时"))
        self.lyrics_button.clicked.connect(self._measure_lyrics)
        ready = lyrics_model_ready() and self.duration <= 30_000
        self.lyrics_button.setEnabled(ready)
        self.lyrics_button.setToolTip(tr("用本机 Sylla-600M 歌词模型重新听这一句，得到更准的逐字时间")
                                      if ready else tr("需要先准备本机 Sylla-600M 歌词模型，且字幕不超过 30 秒"))
        actions.addWidget(self.lyrics_button)
        self.even_button = QPushButton(tr("平均分配"))
        self.even_button.clicked.connect(self._even)
        actions.addWidget(self.even_button)
        actions.addStretch(1)
        self.clear_button = QPushButton(tr("清除 K 轴"))
        self.clear_button.setEnabled(self.saved is not None)
        self.clear_button.clicked.connect(self._clear)
        actions.addWidget(self.clear_button)
        layout.addLayout(actions)

        footer = QHBoxLayout()
        footer.addStretch(1)
        cancel = QPushButton(tr("取消"))
        cancel.clicked.connect(self.reject)
        footer.addWidget(cancel)
        self.save_button = QPushButton(tr("保存 K 轴"))
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        footer.addWidget(self.save_button)
        layout.addLayout(footer)

        self.lyrics_done.connect(self._lyrics_finished)
        if self.state == "ok":
            self.timing = dict(self.saved)
        else:
            self.timing = kt.realign(self.project, cue, (self.saved or {}).get("split") or "char")
        self.split.setCurrentIndex(max(0, self.split.findData(self.timing["split"])))
        self.split.currentIndexChanged.connect(self._split_changed)
        self._refresh()
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._follow_playhead)
        self._timer.start()

    # -- state ---------------------------------------------------------------
    def _refresh(self):
        self.lane.set_timing(self.timing, self.duration)
        self.source_label.setText(tr(SOURCE_LABELS.get(self.timing.get("source"), "")))
        stale = self.state in kt.STATUS_MESSAGES
        self.warning.setVisible(stale)
        self.rescale_button.setVisible(self.state == "duration_changed")
        if stale:
            self.warning.setText(tr(kt.STATUS_MESSAGES[self.state]) + tr("（下面是按现在的字幕重新计算的结果）"))
        self.ass_preview.setText(kt.karaoke_ass_text(self.timing, "kf") or "")

    def _set_timing(self, timing):
        # Realignment / rescaling produces new marks even at identical ticks.
        self.rebuilt = True
        self.timing = timing
        self._refresh()

    def _split_changed(self, index):
        if index >= 0:
            self._set_timing(kt.realign(self.project, self.cue, self.split.itemData(index)))

    def _lane_changed(self):
        # Remember an excursion and return within one dialog, before Save.
        self.edited_marks.update(i for i, (a, b) in enumerate(zip(self.timing["marks"], self.lane.marks))
                                 if a != b)
        self.timing = {**self.timing, "marks": list(self.lane.marks), "source": "manual"}
        self.source_label.setText(tr(SOURCE_LABELS["manual"]))
        self.ass_preview.setText(kt.karaoke_ass_text(self.timing, "kf") or "")

    def _realign(self):
        self.state = "ok"
        self._set_timing(kt.realign(self.project, self.cue, self.split.currentData() or "char"))

    def _rescale(self):
        if self.saved is None or self.saved.get("text") != self.cue.text:
            return self._realign()
        self.state = "ok"
        self._set_timing(kt.rescale(self.saved, self.duration))

    def _even(self):
        spans = kt.split_units(self.cue.text, self.split.currentData() or "char")
        marks, _ = kt.measure(self.cue.text, spans, self.duration, ())
        self._set_timing(kt.make_timing(self.cue.text, self.duration, self.split.currentData() or "char", spans, marks, "even"))

    def _measure_lyrics(self):
        if self._cancel is not None:
            return
        self._cancel = threading.Event()
        self.lyrics_button.setEnabled(False)
        self.lyrics_button.setText(tr("正在测时…"))
        page, cue, cancel = self.page, copy.copy(self.cue), self._cancel

        def work():
            try:
                self.lyrics_done.emit(measure_with_lyrics_model(page, cue, cancel), "")
            except Exception as exc:  # noqa: BLE001 - shown in the window
                self.lyrics_done.emit(None, str(exc)[:200] if isinstance(exc, ValueError) else type(exc).__name__)

        threading.Thread(target=work, daemon=True, name="karaoke-lyrics-measure").start()

    def _lyrics_finished(self, words, error):
        self._cancel = None
        self.lyrics_button.setText(tr("用歌词模型测时"))
        self.lyrics_button.setEnabled(True)
        if error or not words:
            self.warning.setText(tr("歌词模型没有测出时间：{error}", error=tr(error) if error else tr("没有结果")))
            self.warning.show()
            return
        mode = self.split.currentData() or "char"
        self.state = "ok"
        self._set_timing(kt.realign(self.project, self.cue, mode, words=words, source="lyrics"))

    def _clear(self):
        self.cleared = True
        self.result = None
        self.accept()

    def _save(self):
        self.result = kt.make_timing(self.cue.text, self.duration, self.split.currentData() or self.timing["split"],
                                     self.timing["spans"], self.timing["marks"], self.timing.get("source", "manual"))
        self.accept()

    # -- live preview --------------------------------------------------------
    def _playhead(self) -> int | None:
        timeline = getattr(self.page, "timeline", None)
        value = getattr(timeline, "playhead_ms", None)
        return int(value) if isinstance(value, (int, float)) else None

    def _follow_playhead(self):
        now = self._playhead()
        if now is None:
            self.lane.set_playhead(None)
            return
        relative = now - self.cue.start_ms
        self.lane.set_playhead(relative if -200 <= relative <= self.duration + 200 else None)
        if self._stop_at is not None and now >= self._stop_at:
            self._stop_at = None
            self._pause()

    def _paused(self) -> bool:
        return bool(getattr(getattr(self.page, "video", None), "_paused", True))

    def _pause(self):
        if not self._paused() and callable(getattr(self.page, "_toggle_playback", None)):
            self.page._toggle_playback()

    def _play_from(self, relative_ms: int):
        seek = getattr(self.page, "_seek", None)
        if not callable(seek):
            return
        seek((self.cue.start_ms + max(0, int(relative_ms))) / 1000)
        self._stop_at = self.cue.end_ms
        if self._paused() and callable(getattr(self.page, "_toggle_playback", None)):
            self.page._toggle_playback()

    def done(self, code):  # noqa: D401 - Qt override
        self._timer.stop()
        if self._cancel is not None:
            self._cancel.set()
        if self._stop_at is not None:
            self._stop_at = None
            self._pause()
        super().done(code)


def _bind_mark_history(command, cue, timing, edited_marks, rebuilt):
    """Retire superseded ticks in the same undo step as the K axis."""
    from ..timeline.retime_clock import REMAINDERS
    from ..timeline.studio_caption_timeline import KEY

    receipt = command.project.studio_state.get(KEY, {}).get("instances", {}).get(cue.id)
    bank = (receipt or {}).get(REMAINDERS)
    if not isinstance(bank, dict) or not bank:
        return
    # Clearing or replacing an unreadable axis must not require parsing it.
    try:
        old = kt.timing_of(cue) if timing and not rebuilt and kt.status(cue) == "ok" else None
    except (ValueError, TypeError, IndexError, KeyError, OverflowError):
        old = None
    same_axis = (old and len(old["marks"]) == len(timing["marks"])
                 and all(old.get(k) == timing.get(k) for k in ("version", "text", "duration_ms", "split", "spans")))
    if same_axis:
        remove = {f"karaoke.{i}" for i, (a, b) in enumerate(zip(old["marks"], timing["marks"]))
                  if a != b or i in edited_marks}
    else:
        remove = {key for key in bank if key.startswith("karaoke.")}
    if remove.isdisjoint(bank):
        return
    before = copy.deepcopy(receipt)
    after = copy.deepcopy(receipt)
    for key in remove:
        after[REMAINDERS].pop(key, None)
    if not after[REMAINDERS]:
        del after[REMAINDERS]
    # A receipt-only edit still writes this cue and must pass its lock check.
    from ..projects.studio_runtime_state import DirtyDomain
    command.additional_dirty = DirtyDomain.PROJECT_METADATA
    command._delta.adopt(cue)
    command._merge_caption_states = ({cue.id: before}, {cue.id: after})


def _locked_reason(page, cue) -> str:
    from .studio_text_tools import caption_locked, locked_reason
    timeline = getattr(page, "timeline", None)
    return locked_reason(page.project, [cue], timeline) if caption_locked(page.project, cue, timeline) else ""


def apply_timing(page, cue_id: str, timing: dict | None, *, edited_marks=(), rebuilt=False) -> bool:
    """Write (or remove, with None) a caption's K axis as one undoable step."""
    project = page.project
    cue = next((item for item in project.cues if item.id == cue_id), None)
    if cue is None:
        return False
    if reason := _locked_reason(page, cue):
        hint = getattr(page, '_show_studio_hint', None)
        if callable(hint):
            hint(reason)
        return False
    transform = dict(cue.transform or {})
    if timing is None:
        if kt.KEY not in transform:
            return False
        transform.pop(kt.KEY)
        title = tr("清除 K 轴")
    else:
        transform[kt.KEY] = copy.deepcopy(timing)
        title = tr("编辑 K 轴")
    updated = copy.deepcopy(cue)
    updated.transform = transform
    cues = [updated if item.id == cue_id else item for item in project.cues]
    from ..timeline.studio_commands import ReplaceCuesCommand, MutationOrigin
    command = ReplaceCuesCommand(project, cues, title, getattr(page, "_changed", None),
                                 origin=MutationOrigin.USER_EDIT, selection_after=cue_id)
    _bind_mark_history(command, cue, timing, edited_marks, rebuilt)
    page.undo_stack.push(command)
    return True


def open_karaoke_editor(page, cue_id: str = "", *, exec_dialog: bool = True):
    project = getattr(page, "project", None)
    if project is None:
        return None
    if not cue_id:
        from ..projects.studio_runtime_state import state_for
        cue_id = state_for(project).selected_cue_id or ""
    cue = next((item for item in project.cues if item.id == cue_id), None)
    if cue is None or not cue.text.strip():
        from ..design.studio_theme import studio_message_box
        studio_message_box(page, QMessageBox.Icon.Information, tr("K 轴编辑"), tr("请先选中一条有文字的字幕。"))
        return None
    if reason := _locked_reason(page, cue):
        from ..design.studio_theme import studio_message_box
        studio_message_box(page, QMessageBox.Icon.Information, tr("K 轴编辑"), reason)
        return None
    dialog = KaraokeEditorDialog(page, cue)
    if not exec_dialog:
        return dialog
    if dialog.exec() == QDialog.DialogCode.Accepted and page.project is project:
        apply_timing(page, cue.id, None if dialog.cleared else dialog.result,
                     edited_marks=dialog.edited_marks, rebuilt=dialog.rebuilt)
    return dialog
