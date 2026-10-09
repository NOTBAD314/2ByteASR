"""AI glossary proofreading workspace (2026-10-09, M14, user request).

Opened from the completion page. Left: organise the vocabulary — choose the
libraries, type proper nouns (and misheard spellings) and add them to a
library, browse what the libraries already confirm. Right: the actual
suggestions — original against suggested text with the changed span
highlighted, the matched term, the neighbouring lines, and the cue's own
audio on demand. Each suggestion can be unticked; ticked ones are written
back only when the user confirms, as one undo step, to the same project the
completion preview, Studio and every export read.

Nothing here decides text. Suggestions come from the existing
``preview_glossary_correction`` (confirmed local names, plus the configured
proofreading model behind the existing safety adjudicator); the write-back is
the existing ``apply_occurrences`` / ``BatchReplaceTextCommand`` (word timing
remap, glossary ids, review receipt, locked cues untouched).
"""
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPointF, QRectF, Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPolygonF, QUndoStack
from PySide6.QtWidgets import (QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QScrollArea, QScrollBar, QSizePolicy,
                               QVBoxLayout, QWidget)

from .i18n import bind_text, tr
from .typography import MONO_FONT_STACK, UI_FONT_STACK
from .studio_find_replace import PreviewBinding


class _TextReviewBinding(PreviewBinding):
    @staticmethod
    def _document_payload(project):
        payload = PreviewBinding._document_payload(project)
        # mpv refreshes cached source durations during page transitions. Text
        # review neither reads nor writes these metadata values. Actual cue
        # timing, media identity, edits, locks and evidence remain fenced.
        payload['media'].pop('duration_ms', None)
        for asset in payload.get('media_pool', ()):
            asset.pop('duration_ms', None)
        return payload

CATEGORIES = ("选手 ID", "人物", "角色", "Boss", "物品", "方块", "阵营", "地点", "模型", "技能", "事件", "其他")
_SPLIT_ITEMS = re.compile(r"[\n、，,；;]+")
_SPLIT_ALIAS = re.compile(r"\s*(?:→|->|=>|=)\s*")


def _theme():
    from .theme_manager import theme_key
    from .ui_theme import theme_definition
    return theme_definition(theme_key())


def parse_term_lines(text):
    """'CHICHOO' → canonical; '球球 → CHICHOO' → alias of a canonical.

    Returns [(alias_or_None, canonical)] in input order without duplicates.
    """
    rows = []
    for item in _SPLIT_ITEMS.split(str(text or "")):
        item = item.strip()
        if not item:
            continue
        parts = [part.strip() for part in _SPLIT_ALIAS.split(item) if part.strip()]
        if len(parts) >= 2:
            row = (parts[0], parts[-1]) if parts[0] != parts[-1] else (None, parts[-1])
        else:
            row = (None, parts[0])
        if row not in rows:
            rows.append(row)
    return rows


def _occurs(key, texts):
    """Cues containing ``key`` with the resolver's ASCII word edges."""
    edge = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[:1]) else ""
    tail = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", key[-1:]) else ""
    pattern = re.compile(edge + re.escape(key) + tail, re.I | re.ASCII)
    return sum(1 for text in texts if pattern.search(str(text or "")))


def spelling_conflicts(snapshot, texts):
    """Ambiguous spellings among the chosen libraries that occur in ``texts``.

    Each row: key, cue count and one option per target spelling with the
    libraries that claim it (2026-10-09, M15: conflicts are shown and decided
    by the user instead of being skipped silently)."""
    from .terminology import TermResolver
    if snapshot is None:
        return []
    names = {library.id: library.name for library in snapshot.libraries}
    rows = []
    for conflict in TermResolver(snapshot).conflicts:
        if conflict.reason != "ambiguous_mapping" or len(conflict.targets) < 2:
            continue
        count = _occurs(conflict.key, texts)
        if not count:
            continue
        options = []
        for target in conflict.targets:
            libraries = []
            for library in snapshot.libraries:
                for term in library.terms:
                    sources = {source.casefold() for source in (term.canonical, *term.aliases) if source}
                    if term.confirmed and term.canonical == target and conflict.key in sources:
                        libraries.append(library.id)
                        break
            options.append(dict(target=target, library_ids=tuple(libraries),
                                names=tuple(names.get(identity, identity) for identity in libraries)))
        rows.append(dict(key=conflict.key, count=count, options=options))
    return rows


def prefer_spellings(snapshot, choices):
    """A copy of ``snapshot`` where each chosen claim outranks its tie.

    ``choices`` maps a conflict key to (library_id, target). Only this review
    uses the copy; the glossary store is never written."""
    from dataclasses import replace
    from .terminology import GlossarySnapshot
    if not choices:
        return snapshot
    libraries = []
    for library in snapshot.libraries:
        terms = []
        for term in library.terms:
            sources = {source.casefold() for source in (term.canonical, *term.aliases) if source}
            boost = any(key in sources and library.id == identity and term.canonical == target
                        for key, (identity, target) in choices.items())
            terms.append(replace(term, priority=term.priority + 100) if boost else term)
        libraries.append(replace(library, terms=tuple(terms)))
    return GlossarySnapshot(tuple(libraries))


def window_text(text, start, end, metrics, width):
    """(prefix, middle, suffix) of ``text`` fitting ``width``, keeping the
    span [start, end) visible; trimmed sides get an ellipsis."""
    prefix, middle, suffix = text[:start], text[start:end], text[end:]
    full = metrics.horizontalAdvance(text)
    if full <= width:
        return prefix, middle, suffix
    room = max(0, width - metrics.horizontalAdvance(middle) - metrics.horizontalAdvance("……"))
    left_room = room // 2
    while prefix and metrics.horizontalAdvance(prefix) > left_room:
        prefix = prefix[1:]
    if prefix != text[:start]:
        prefix = "…" + prefix
    right_room = max(0, width - metrics.horizontalAdvance(prefix + middle) - metrics.horizontalAdvance("…"))
    while suffix and metrics.horizontalAdvance(suffix) > right_room:
        suffix = suffix[:-1]
    if suffix != text[end:]:
        suffix += "…"
    return prefix, middle, suffix


# --------------------------------------------------------------------------
# Audio of one cue
# --------------------------------------------------------------------------

class _DecodeThread(QThread):
    decoded = Signal(str, bytes)
    failed = Signal(str, str)

    def __init__(self, key, media_path, start_ms, end_ms, parent=None):
        super().__init__(parent)
        self.key, self.media_path, self.start_ms, self.end_ms = key, media_path, start_ms, end_ms

    def run(self):
        try:
            from .studio_video_track import ffmpeg_executable
            start = max(0, int(self.start_ms) - 300) / 1000
            duration = max(0.4, (int(self.end_ms) - int(self.start_ms) + 600) / 1000)
            command = [str(ffmpeg_executable()), "-v", "error", "-ss", f"{start:.3f}", "-t", f"{duration:.3f}",
                       "-i", str(self.media_path), "-vn", "-ac", "2", "-ar", "48000", "-f", "s16le", "-"]
            result = subprocess.run(command, capture_output=True, timeout=30,
                                    creationflags=0x08000000 if os.name == "nt" else 0)
            if result.returncode != 0 or not result.stdout:
                raise RuntimeError(result.stderr.decode("utf-8", "replace").strip()[-200:] or "ffmpeg")
            self.decoded.emit(self.key, bytes(result.stdout))
        except Exception as exc:  # reported in the page, never raised
            self.failed.emit(self.key, str(exc))


class ClipPlayer(QObject):
    """Plays one cue's source audio (ffmpeg → PCM → the default output)."""

    state_changed = Signal(str)  # key being played, '' when stopped
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sink = None
        self._buffer = None
        self._thread = None
        self.key = ""

    def play(self, key, media_path, start_ms, end_ms):
        self.stop()
        if not media_path or not Path(media_path).is_file():
            self.failed.emit(tr("找不到素材文件，无法播放这一句"))
            return
        self.key = key
        self.state_changed.emit(key)
        thread = _DecodeThread(key, media_path, start_ms, end_ms, self)
        thread.decoded.connect(self._start)
        thread.failed.connect(self._decode_failed)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        thread.start()

    def _decode_failed(self, key, message):
        if key == self.key:
            self.key = ""
            self.state_changed.emit("")
            self.failed.emit(tr("这一句的音频无法读取：{reason}", reason=message))

    def _start(self, key, payload):
        if key != self.key:
            return
        from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
        fmt = QAudioFormat()
        fmt.setSampleRate(48000)
        fmt.setChannelCount(2)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        self._buffer = QBuffer(self)
        self._buffer.setData(QByteArray(payload))
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._sink = QAudioSink(QMediaDevices.defaultAudioOutput(), fmt, self)
        self._sink.stateChanged.connect(self._sink_state)
        self._sink.start(self._buffer)

    def _sink_state(self, state):
        from PySide6.QtMultimedia import QAudio
        if state == QAudio.State.IdleState:
            self.stop()

    def stop(self):
        if self._sink is not None:
            sink, self._sink = self._sink, None
            sink.stop()
            sink.deleteLater()
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        if self.key:
            self.key = ""
            self.state_changed.emit("")


# --------------------------------------------------------------------------
# Suggestions
# --------------------------------------------------------------------------

def review_state(entry):
    """(label, reviewed): what a person has done with this suggestion."""
    if entry["kind"] == "pending":
        return tr("需要确认关联"), False
    if entry.get("reviewed"):
        return (tr("你已勾选") if entry["checked"] else tr("你已取消")), True
    if entry.get("listened"):
        return tr("已试听 · 待复核"), False
    return tr("待你复核"), False


class SuggestionList(QWidget):
    """Painted rows: tick · time · play · state; original / suggestion with the
    changed span highlighted; matched term and context."""

    ROW = 118
    toggled = Signal()
    play_requested = Signal(int)
    associate_requested = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadSuggestions")
        self.entries = []
        self.visible = []
        self._offset = 0
        self._hover = -1
        self.current = -1
        self.playing = -1
        self.empty_text = ""
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bar = QScrollBar(Qt.Orientation.Vertical, self)
        self.bar.valueChanged.connect(self._scrolled)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        # One row minimum: short windows with open conflicts still fit.
        self.setMinimumHeight(self.ROW)

    # model ------------------------------------------------------------
    def set_entries(self, entries, visible=None):
        self.entries = list(entries)
        self.visible = list(range(len(self.entries))) if visible is None else list(visible)
        self.current = -1
        self._sync_minimum()
        self._sync_bar()
        self.bar.setValue(0)
        self.update()

    def set_visible(self, visible):
        self.visible = list(visible)
        self._sync_minimum()
        self._sync_bar()

    def _sync_minimum(self):
        # An empty list only needs its one-line message; short windows give
        # the rest to open conflicts (M15).
        self.setMinimumHeight(self.ROW if self.visible else 64)
        self.update()

    def set_playing(self, index):
        self.playing = index
        self.update()

    # geometry ---------------------------------------------------------
    def _sync_bar(self):
        total = len(self.visible) * self.ROW
        self.bar.setRange(0, max(0, total - self.height()))
        self.bar.setPageStep(max(1, self.height()))
        self.bar.setSingleStep(self.ROW // 2)
        self.bar.setVisible(total > self.height())
        self.bar.setGeometry(self.width() - 10, 0, 10, self.height())

    def _scrolled(self, value):
        self._offset = int(value)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_bar()

    def wheelEvent(self, event):
        self.bar.setValue(self.bar.value() - event.angleDelta().y() // 120 * self.ROW)
        event.accept()

    def _rects(self, slot):
        y = slot * self.ROW - self._offset
        right = self.width() - (16 if self.bar.isVisible() else 6)
        return dict(row=QRectF(0, y, right, self.ROW), check=QRectF(14, y + 14, 20, 20),
                    play=QRectF(118, y + 11, 26, 26), associate=QRectF(right - 128, y + 62, 118, 30), right=right, y=y)

    def _slot_at(self, pos):
        slot = (int(pos.y()) + self._offset) // self.ROW
        return slot if 0 <= slot < len(self.visible) else -1

    def mouseMoveEvent(self, event):
        slot = self._slot_at(event.position())
        if slot != self._hover:
            self._hover = slot
            self.update()
        if slot >= 0:
            rects = self._rects(slot)
            entry = self.entries[self.visible[slot]]
            pointer = (rects["play"].contains(event.position()) or rects["check"].contains(event.position())
                       or (entry["kind"] == "pending" and rects["associate"].contains(event.position())))
            self.setCursor(Qt.CursorShape.PointingHandCursor if pointer else Qt.CursorShape.ArrowCursor)
            source_rect = entry.get("_source_rect")
            tip = entry.get("source_tip", "") if source_rect is not None and source_rect.contains(event.position()) else ""
            if self.toolTip() != tip:
                self.setToolTip(tip)

    def leaveEvent(self, event):
        self._hover = -1
        self.update()

    def mousePressEvent(self, event):
        slot = self._slot_at(event.position())
        if slot < 0:
            return
        index = self.visible[slot]
        entry = self.entries[index]
        rects = self._rects(slot)
        self.current = index
        if rects["play"].contains(event.position()):
            self.play_requested.emit(index)
        elif entry["kind"] == "pending" and rects["associate"].contains(event.position()):
            self.associate_requested.emit(index)
        elif entry["kind"] == "hit" and (rects["check"].contains(event.position()) or event.position().x() < 44):
            entry["checked"] = not entry["checked"]
            entry["reviewed"] = True
            self.toggled.emit()
        self.update()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space and self.current >= 0:
            entry = self.entries[self.current]
            if entry["kind"] == "hit":
                entry["checked"] = not entry["checked"]
                entry["reviewed"] = True
                self.toggled.emit()
                self.update()
            return
        super().keyPressEvent(event)

    # painting ---------------------------------------------------------
    def paintEvent(self, event):
        from .ui_theme import blend_hex
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.visible:
            font = QFont(self.font()); font.setPixelSize(15)
            painter.setFont(font)
            painter.setPen(QColor(theme.text_muted))
            top = min(24, max(4, (self.height() - QFontMetrics(font).height() * 2) // 2))
            painter.drawText(QRectF(24, top, self.width() - 48, self.height() - top),
                             int(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop | Qt.TextFlag.TextWordWrap),
                             self.empty_text)
            painter.end()
            return
        mono = QFont(self.font()); mono.setFamilies([p.strip().strip("'\"") for p in MONO_FONT_STACK.split(",")]); mono.setPixelSize(13)
        small = QFont(self.font()); small.setPixelSize(13)
        label_font = QFont(self.font()); label_font.setPixelSize(13); label_font.setWeight(QFont.Weight.DemiBold)
        body = QFont(self.font()); body.setPixelSize(16)
        strong = QFont(body); strong.setWeight(QFont.Weight.Bold)
        first = self._offset // self.ROW
        last = min(len(self.visible), (self._offset + self.height()) // self.ROW + 2)
        for slot in range(first, last):
            index = self.visible[slot]
            entry = self.entries[index]
            rects = self._rects(slot)
            row, y, right = rects["row"], rects["y"], rects["right"]
            if index == self.current:
                painter.fillRect(row, QColor(blend_hex(theme.surface, theme.accent, 0.10)))
            elif slot == self._hover:
                painter.fillRect(row, QColor(theme.selected))
            if slot:
                painter.fillRect(QRectF(8, y, right - 16, 1), QColor(theme.border))
            # tick
            check = rects["check"]
            if entry["kind"] == "hit":
                painter.setPen(QColor(theme.accent if entry["checked"] else theme.border_strong))
                painter.setBrush(QColor(theme.accent) if entry["checked"] else Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(check, 5, 5)
                if entry["checked"]:
                    pen = painter.pen(); pen.setColor(QColor(theme.text_on_accent)); pen.setWidthF(2.2); painter.setPen(pen)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
                    x0, y0 = check.left(), check.top()
                    painter.drawPolyline(QPolygonF([QPointF(x0 + 5, y0 + 10), QPointF(x0 + 9, y0 + 14),
                                                    QPointF(x0 + 15, y0 + 6)]))
            # time, play, meta
            painter.setFont(mono)
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(44, y + 10, 70, 28), int(Qt.AlignmentFlag.AlignVCenter), entry["time"])
            play = rects["play"]
            playing = index == self.playing
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent if playing else blend_hex(theme.surface, theme.accent_text, 0.18)))
            painter.drawEllipse(play)
            painter.setBrush(QColor(theme.text_on_accent if playing else theme.accent_text))
            c = play.center()
            if playing:
                painter.drawRect(QRectF(c.x() - 5, c.y() - 5, 10, 10))
            else:
                painter.drawPolygon(QPolygonF([QPointF(c.x() - 4, c.y() - 6), QPointF(c.x() - 4, c.y() + 6), QPointF(c.x() + 6, c.y())]))
            painter.setFont(small)
            painter.setPen(QColor(theme.text_muted))
            number = entry["number"]
            painter.drawText(QRectF(154, y + 10, 60, 28), int(Qt.AlignmentFlag.AlignVCenter), number)
            # The speaker as Studio and the result preview show it: the
            # display name of the cue's stable speaker identity.
            name, color = entry["speaker"]
            if name:
                chip_font = QFont(mono); chip_font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(chip_font)
                chip_w = QFontMetrics(chip_font).horizontalAdvance(name) + 18
                chip = QRectF(160 + QFontMetrics(small).horizontalAdvance(number), y + 14, chip_w, 20)
                tint = QColor(color) if QColor(color).isValid() else QColor(theme.text_secondary)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(blend_hex(theme.surface, tint.name(), 0.26)))
                painter.drawRoundedRect(chip, 5, 5)
                painter.setPen(QColor(blend_hex(tint.name(), theme.text, 0.35)))
                painter.drawText(chip, int(Qt.AlignmentFlag.AlignCenter), name)
            # Source (where the suggestion came from) and review state (what
            # a person has done with it) are separate facts (M15, user).
            source = entry["source"]
            painter.setFont(label_font)
            source_w = QFontMetrics(label_font).horizontalAdvance(source) + 22
            source_rect = QRectF(right - source_w - 10, y + 12, source_w, 24)
            painter.setPen(QColor(theme.border_strong))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(source_rect.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)
            painter.setPen(QColor(theme.text_secondary))
            painter.drawText(source_rect, int(Qt.AlignmentFlag.AlignCenter), source)
            review, reviewed = review_state(entry)
            painter.setFont(small)
            review_w = QFontMetrics(small).horizontalAdvance(review) + 8
            painter.setPen(QColor(theme.success if reviewed else
                                  theme.warning if entry["kind"] == "pending" else theme.text_muted))
            painter.drawText(QRectF(source_rect.left() - review_w - 12, y + 10, review_w, 28),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight), review)
            entry["_source_rect"] = source_rect
            # original / suggestion lines with highlighted spans
            text_left, text_width = 104, right - 104 - (140 if entry["kind"] == "pending" else 16)
            lines = [("原文", entry["before"], entry["span"], theme.danger if entry["kind"] == "hit" else theme.warning, False)]
            if entry["kind"] == "hit":
                lines.append(("建议", entry["after"], entry["new_span"], theme.success, True))
            for number, (caption, text, span, color, bold) in enumerate(lines):
                line_y = y + 42 + number * 28
                painter.setFont(label_font)
                painter.setPen(QColor(theme.text_muted))
                painter.drawText(QRectF(44, line_y, 54, 26), int(Qt.AlignmentFlag.AlignVCenter), tr(caption))
                self._draw_highlight(painter, body, strong if bold else body, text, span, color,
                                     QRectF(text_left, line_y, text_width, 26), theme)
            if entry["kind"] == "pending":
                painter.setFont(body)
                painter.setPen(QColor(theme.text_secondary))
                painter.drawText(QRectF(text_left, y + 70, text_width, 26), int(Qt.AlignmentFlag.AlignVCenter),
                                 QFontMetrics(body).elidedText(entry["after"], Qt.TextElideMode.ElideRight, int(text_width)))
                button = rects["associate"]
                painter.setPen(QColor(theme.accent))
                painter.setBrush(QColor(blend_hex(theme.surface, theme.accent, 0.12)))
                painter.drawRoundedRect(button, 8, 8)
                painter.setFont(label_font)
                painter.setPen(QColor(theme.accent_text))
                painter.drawText(button, int(Qt.AlignmentFlag.AlignCenter), tr("确认关联…"))
            # matched term and context
            painter.setFont(small)
            painter.setPen(QColor(theme.text_secondary))
            info_y = y + 92
            half = (right - 44) * 0.48
            painter.drawText(QRectF(44, info_y, half, 22), int(Qt.AlignmentFlag.AlignVCenter),
                             QFontMetrics(small).elidedText(entry["info"], Qt.TextElideMode.ElideRight, int(half)))
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(44 + half + 12, info_y, right - half - 66, 22), int(Qt.AlignmentFlag.AlignVCenter),
                             QFontMetrics(small).elidedText(entry["context"], Qt.TextElideMode.ElideRight, int(right - half - 66)))
        painter.end()

    @staticmethod
    def _draw_highlight(painter, font, span_font, text, span, color, rect, theme):
        from .ui_theme import blend_hex
        start = max(0, min(len(text), int(span[0])))
        end = max(start, min(len(text), int(span[1])))
        metrics = QFontMetrics(font)
        prefix, middle, suffix = window_text(text, start, end, metrics, int(rect.width()) - 12)
        x = rect.left()
        painter.setFont(font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(x, rect.top(), rect.width(), rect.height()), int(Qt.AlignmentFlag.AlignVCenter), prefix)
        x += metrics.horizontalAdvance(prefix)
        span_metrics = QFontMetrics(span_font)
        width = span_metrics.horizontalAdvance(middle)
        if middle:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(blend_hex(theme.surface, color, 0.28)))
            painter.drawRoundedRect(QRectF(x - 2, rect.top() + 2, width + 4, rect.height() - 4), 4, 4)
            painter.setFont(span_font)
            painter.setPen(QColor(color))
            painter.drawText(QRectF(x, rect.top(), width + 2, rect.height()), int(Qt.AlignmentFlag.AlignVCenter), middle)
        x += width
        painter.setFont(font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(x, rect.top(), max(0, rect.right() - x), rect.height()), int(Qt.AlignmentFlag.AlignVCenter), suffix)


# --------------------------------------------------------------------------
# Spelling conflicts
# --------------------------------------------------------------------------

class ConflictPanel(QFrame):
    """'词条冲突 N 项' — expands into one decision per conflicting spelling.

    Each option names the libraries that use it; the user keeps one spelling
    for this project's proofreading or skips the word this time. Nothing is
    written to the glossary store (M15, user request)."""

    changed = Signal(str, object)  # key, (library_id, target) or None = skip

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("proofreadConflicts")
        self._rows = []
        self._choices = {}
        self._mine = set()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 10, 8)
        layout.setSpacing(6)
        # A short toggle plus a wrapping explanation: long copy never clips.
        top = QHBoxLayout()
        top.setSpacing(10)
        self.header = QPushButton()
        self.header.setObjectName("proofreadConflictHeader")
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.setCheckable(True)
        self.header.toggled.connect(self._expand)
        top.addWidget(self.header, 0, Qt.AlignmentFlag.AlignTop)
        self.explain = QLabel()
        self.explain.setObjectName("proofreadConflictExplain")
        self.explain.setWordWrap(True)
        self.explain.setMinimumWidth(0)
        top.addWidget(self.explain, 1)
        layout.addLayout(top)
        self.body = QWidget()
        self.body.setObjectName("proofreadConflictBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 2, 0, 0)
        self.body_layout.setSpacing(8)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("proofreadConflictScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setWidget(self.body)
        # Grows into spare height up to its content and shrinks before
        # anything overlaps on short windows (M15).
        self.scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        self.scroll.hide()
        layout.addWidget(self.scroll)
        # The scope note scrolls with the rows instead of claiming height.
        self.note = QLabel(tr("选择只用于本工程的 AI 词库校对，词库本身不变；要长期统一写法，请在术语库中修改。"))
        self.note.setObjectName("proofreadNote")
        self.note.setWordWrap(True)
        self.hide()

    def set_conflicts(self, rows, choices, mine=()):
        self._rows = list(rows)
        self._choices = dict(choices)
        self._mine = set(mine)
        self._rebuild()
        self.setVisible(bool(self._rows))

    def unresolved(self):
        return [row for row in self._rows if row["key"] not in self._choices]

    def _expand(self, expanded):
        self.scroll.setVisible(expanded)
        arrow = "▾" if expanded else "▸"
        self.header.setText(tr("{arrow}  词条冲突 {count} 项", arrow=arrow, count=len(self._rows)))
        self.explain.setText(tr("这些词在所选词库里写法不同，选定写法前不会生成对应建议") if self.unresolved()
                             else tr("已全部选定写法"))
        self.header.setProperty("resolved", not self.unresolved())
        self.header.style().unpolish(self.header)
        self.header.style().polish(self.header)
        if expanded:
            content = self.body.sizeHint().height() + 4
            self.scroll.setMaximumHeight(min(340, content))
            self.scroll.setMinimumHeight(min(100, content))

    def _rebuild(self):
        while self.body_layout.count():
            item = self.body_layout.takeAt(0)
            if item.widget() is not None and item.widget() is not self.note:
                item.widget().deleteLater()
        for row in self._rows:
            self.body_layout.addWidget(self._row_widget(row))
        self.note.setParent(None)
        self.body_layout.addWidget(self.note)
        self._expand(self.header.isChecked())

    def _row_widget(self, row):
        frame = QFrame()
        frame.setObjectName("proofreadConflictRow")
        grid = QGridLayout(frame)
        grid.setContentsMargins(12, 8, 12, 8)
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        title = QLabel(tr("「{key}」 · 出现在 {count} 条字幕", key=self._display_key(row), count=row["count"]))
        title.setObjectName("proofreadConflictTitle")
        grid.addWidget(title, 0, 0, 1, 3)
        # Each choice sits right after the spelling it keeps; skipping is
        # the row's own (default) state at the top right.
        skip = QPushButton(tr("本次跳过"))
        skip.setObjectName("proofreadConflictChoice")
        skip.setCheckable(True)
        skip.setChecked(self._choices.get(row["key"]) is None)
        skip.clicked.connect(lambda _=False, key=row["key"]: self._choose(key, None))
        grid.addWidget(skip, 0, 4, Qt.AlignmentFlag.AlignRight)
        chosen = self._choices.get(row["key"])
        mine_targets = {option["target"] for option in row["options"]
                        if any((identity, option["target"]) in self._mine for identity in option["library_ids"])}
        line = 1
        for option in row["options"]:
            is_mine = option["target"] in mine_targets
            libraries = "、".join(f"「{name}」" for name in option["names"]) or tr("（未知词库）")
            caption = (tr("你添加的规范写法 {libraries}：", libraries=libraries) if is_mine
                       else tr("{libraries} 采用：", libraries=libraries))
            label = QLabel(caption)
            label.setObjectName("proofreadNote")
            value = QLabel(option["target"])
            value.setObjectName("proofreadConflictValue")
            if is_mine:
                text = tr("使用我的写法（仅本工程）")
            elif mine_targets:
                text = tr("保留这个写法")
            else:
                text = tr("采用这个写法")
            button = QPushButton(text)
            button.setObjectName("proofreadConflictChoice")
            button.setCheckable(True)
            identity = option["library_ids"][0] if option["library_ids"] else ""
            button.setChecked(chosen == (identity, option["target"]))
            button.clicked.connect(lambda _=False, key=row["key"], value=(identity, option["target"]): self._choose(key, value))
            grid.addWidget(label, line, 0)
            grid.addWidget(value, line, 1)
            grid.addWidget(button, line, 2)
            line += 1
        grid.setColumnMinimumWidth(1, 120)
        grid.setColumnStretch(3, 1)
        return frame

    @staticmethod
    def _display_key(row):
        for option in row["options"]:
            if option["target"].casefold() == row["key"]:
                return option["target"]
        return row["key"]

    def _choose(self, key, value):
        if value is None:
            self._choices.pop(key, None)
        else:
            self._choices[key] = tuple(value)
        self._rebuild()
        self.changed.emit(key, value)


# --------------------------------------------------------------------------
# Background review
# --------------------------------------------------------------------------

class _ReviewThread(QThread):
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, project, cue_ids, snapshot, settings, use_ai, parent):
        super().__init__(parent)
        from .service import CancellationToken
        self.token = CancellationToken()
        self.inputs = (project, cue_ids, snapshot, settings)
        self.use_ai = use_ai

    def run(self):
        try:
            from .studio_glossary_service import preview_glossary_correction
            result = preview_glossary_correction(*self.inputs, cancel_token=self.token, use_ai=self.use_ai)
            self.token.raise_if_cancelled()
            self.ready.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class _StandalonePage:
    """The minimal Studio-page surface ``apply_occurrences`` needs, for a
    project that Studio does not have open (one undo step on a private stack,
    then an atomic save)."""

    def __init__(self, project):
        self.session = SimpleNamespace(project=project, undo_stack=QUndoStack())
        self.cue_controller = None

    def _changed(self, *_args, **_kwargs):
        return None


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------

def _time_label(ms):
    seconds, millis = divmod(max(0, int(ms)), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes:02d}:{seconds:02d}.{millis // 100}"


class GlossaryProofreadPage(QWidget):
    back_requested = Signal()
    applied = Signal(str)

    def __init__(self, window):
        super().__init__()
        self.setObjectName("glossaryProofreadPage")
        self._window = window
        self._project_path = ""
        self._project = None
        self._studio_project = None
        self._binding = None
        self._snapshot = None
        self._snapshot_digest = None
        self._library_ids = ()
        self._receipt = None
        self._worker = None
        self._generation = 0
        self._entries = []
        self._flash = ""
        self._queued = None
        self._conflict_choices = {}
        self._conflict_rows = []
        self._review_choices = {}
        self._session_added = set()
        self._player = ClipPlayer(self)
        self._player.state_changed.connect(self._playing_changed)
        self._player.failed.connect(self._set_status)
        self._build()
        self.refresh_theme_palette()

    # build ------------------------------------------------------------
    def _caption(self, text):
        label = QLabel(text)
        label.setObjectName("proofreadCaption")
        return label

    def _note(self, text=""):
        label = QLabel(text)
        label.setObjectName("proofreadNote")
        label.setWordWrap(True)
        return label

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 18, 28, 14)
        root.setSpacing(14)
        header = QHBoxLayout()
        header.setSpacing(16)
        self.back_button = QPushButton("返回结果")
        self.back_button.setObjectName("proofreadNav")
        self.back_button.setFixedHeight(42)
        self.back_button.clicked.connect(self._back)
        from .themed_icons import install_themed_icon
        install_themed_icon(self.back_button, "fa5s.arrow-left", "secondary")
        header.addWidget(self.back_button, 0, Qt.AlignmentFlag.AlignVCenter)
        heading = QVBoxLayout()
        heading.setSpacing(2)
        title = QLabel("AI 词库校对")
        title.setObjectName("proofreadTitle")
        heading.addWidget(title)
        self.file_label = QLabel()
        self.file_label.setObjectName("proofreadFile")
        heading.addWidget(self.file_label)
        header.addLayout(heading, 1)
        self.status_label = QLabel()
        self.status_label.setObjectName("proofreadStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumWidth(420)
        self.status_label.setMaximumWidth(640)
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.status_label, 0, Qt.AlignmentFlag.AlignVCenter)
        root.addLayout(header)

        body = QHBoxLayout()
        body.setSpacing(16)
        # ---------------------------------------------------------- left
        left = QFrame()
        left.setObjectName("proofreadPanel")
        left.setFixedWidth(420)
        self.left_panel = left
        # Short windows scroll the vocabulary column instead of squeezing
        # its lists to a single row.
        left_outer = QVBoxLayout(left)
        left_outer.setContentsMargins(0, 0, 0, 0)
        left_scroll = QScrollArea()
        left_scroll.setObjectName("proofreadLeftScroll")
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_body = QWidget()
        left_body.setObjectName("proofreadLeftBody")
        left_scroll.setWidget(left_body)
        left_outer.addWidget(left_scroll)
        left_layout = QVBoxLayout(left_body)
        left_layout.setContentsMargins(18, 16, 18, 16)
        left_layout.setSpacing(8)
        left_layout.addWidget(self._caption("使用的词库"))
        self.library_list = QListWidget()
        self.library_list.setObjectName("proofreadList")
        self.library_list.setFixedHeight(120)
        self.library_list.itemChanged.connect(self._libraries_changed)
        left_layout.addWidget(self.library_list)
        self.library_summary = self._note()
        left_layout.addWidget(self.library_summary)
        rule = QFrame(); rule.setObjectName("proofreadRule"); rule.setFixedHeight(1)
        left_layout.addSpacing(4); left_layout.addWidget(rule); left_layout.addSpacing(4)
        left_layout.addWidget(self._caption("添加专有名词"))
        left_layout.addWidget(self._note(tr("每行一个正确写法；常被听错的写法用 → 连到正确写法，例如：球球 → CHICHOO")))
        self.term_input = QPlainTextEdit()
        self.term_input.setObjectName("proofreadInput")
        self.term_input.setFixedHeight(104)
        bind_text(self.term_input, 'CHICHOO\n球球 → CHICHOO', property='placeholderText')
        left_layout.addWidget(self.term_input)
        target_row = QHBoxLayout()
        target_row.setSpacing(8)
        self.target_combo = QComboBox()
        self.target_combo.setEditable(True)
        self.target_combo.setObjectName("proofreadCombo")
        self.target_combo.lineEdit().setPlaceholderText(tr("加入的词库（可输入新名称）"))
        target_row.addWidget(self.target_combo, 1)
        self.category_combo = QComboBox()
        self.category_combo.setObjectName("proofreadCombo")
        for category in CATEGORIES:
            self.category_combo.addItem(category, category)
        self.category_combo.setCurrentIndex(self.category_combo.findData("其他"))
        target_row.addWidget(self.category_combo)
        left_layout.addLayout(target_row)
        add_row = QHBoxLayout()
        self.add_button = QPushButton("加入词库")
        self.add_button.setObjectName("proofreadSecondary")
        self.add_button.setFixedHeight(38)
        self.add_button.clicked.connect(self._add_terms)
        add_row.addWidget(self.add_button)
        add_row.addStretch(1)
        left_layout.addLayout(add_row)
        self.add_status = self._note()
        self.add_status.hide()
        left_layout.addWidget(self.add_status)
        rule = QFrame(); rule.setObjectName("proofreadRule"); rule.setFixedHeight(1)
        left_layout.addSpacing(4); left_layout.addWidget(rule); left_layout.addSpacing(4)
        terms_header = QHBoxLayout()
        terms_header.addWidget(self._caption("词库中的规范词"))
        terms_header.addStretch(1)
        self.term_count = self._note()
        terms_header.addWidget(self.term_count)
        left_layout.addLayout(terms_header)
        self.term_filter = QLineEdit()
        self.term_filter.setObjectName("proofreadSearch")
        self.term_filter.setPlaceholderText(tr("筛选规范词或别名"))
        self.term_filter.textChanged.connect(self._fill_terms)
        left_layout.addWidget(self.term_filter)
        self.term_list = QListWidget()
        self.term_list.setObjectName("proofreadList")
        self.term_list.setMinimumHeight(160)
        self.term_list.itemClicked.connect(self._term_clicked)
        left_layout.addWidget(self.term_list, 1)
        body.addWidget(left, 0)

        # ---------------------------------------------------------- right
        right = QFrame()
        right.setObjectName("proofreadPanel")
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(18, 16, 18, 12)
        right_layout.setSpacing(10)
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(self._caption("修改建议"))
        self.count_label = self._note()
        top.addWidget(self.count_label)
        top.addStretch(1)
        self.local_button = QPushButton("按词库匹配")
        self.local_button.setObjectName("proofreadSecondary")
        self.local_button.setFixedHeight(38)
        bind_text(self.local_button, '只用所选词库里已确认的写法，立即生成建议', property='toolTip')
        self.local_button.clicked.connect(lambda: self._run(False))
        top.addWidget(self.local_button)
        self.ai_button = QPushButton("AI 校对建议")
        self.ai_button.setObjectName("proofreadAccent")
        self.ai_button.setFixedHeight(38)
        bind_text(self.ai_button, '用已配置的校对模型结合所选词库生成建议；不会直接修改字幕', property='toolTip')
        self.ai_button.clicked.connect(lambda: self._run(True))
        top.addWidget(self.ai_button)
        right_layout.addLayout(top)
        filters = QHBoxLayout()
        filters.setSpacing(8)
        self.filter_combo = QComboBox()
        self.filter_combo.setObjectName("proofreadCombo")
        for label, key in (("全部", "all"), ("已勾选", "checked"), ("未勾选", "unchecked"), ("需要确认关联", "pending")):
            self.filter_combo.addItem(label, key)
        self.filter_combo.currentIndexChanged.connect(self._apply_filter)
        filters.addWidget(self.filter_combo)
        self.search = QLineEdit()
        self.search.setObjectName("proofreadSearch")
        self.search.setPlaceholderText(tr("搜索字幕或词条"))
        self.search.textChanged.connect(self._apply_filter)
        filters.addWidget(self.search, 1)
        self.select_all = QPushButton("全选")
        self.select_none = QPushButton("全不选")
        for button, state in ((self.select_all, True), (self.select_none, False)):
            button.setObjectName("proofreadGhost")
            button.setFixedHeight(34)
            button.clicked.connect(lambda _=False, value=state: self._set_all(value))
            filters.addWidget(button)
        right_layout.addLayout(filters)
        # Why the user is here (opened from an unfinished AI check), and
        # spellings the chosen libraries disagree on (M15).
        self.hint_label = QLabel()
        self.hint_label.setObjectName("proofreadHint")
        self.hint_label.setWordWrap(True)
        self.hint_label.hide()
        right_layout.addWidget(self.hint_label)
        self.conflicts = ConflictPanel()
        self.conflicts.changed.connect(self._conflict_chosen)
        right_layout.addWidget(self.conflicts)
        # Open conflicts share spare height with the list (capped by content).
        self.conflicts.header.toggled.connect(
            lambda expanded: right_layout.setStretchFactor(self.conflicts, 3 if expanded else 0))
        self.suggestions = SuggestionList()
        self.suggestions.toggled.connect(self._selection_changed)
        self.suggestions.play_requested.connect(self._play)
        self.suggestions.associate_requested.connect(self._associate)
        right_layout.addWidget(self.suggestions, 1)
        body.addWidget(right, 1)
        root.addLayout(body, 1)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.footer_note = self._note(tr("勾选的修改只有在点击应用后才写回字幕；写回后可在字幕工作台撤销。"))
        footer.addWidget(self.footer_note, 1)
        self.apply_button = QPushButton("应用所选修改")
        self.apply_button.setObjectName("proofreadPrimary")
        self.apply_button.setFixedHeight(46)
        self.apply_button.setMinimumWidth(220)
        self.apply_button.clicked.connect(self._apply)
        footer.addWidget(self.apply_button)
        root.addLayout(footer)

    def refresh_theme_palette(self):
        from .ui_theme import blend_hex
        t = _theme()
        self.setStyleSheet(f"""
QWidget#glossaryProofreadPage {{ background: transparent; }}
QScrollArea#proofreadLeftScroll, QWidget#proofreadLeftBody {{ background: transparent; border: 0; }}
QScrollArea#proofreadLeftScroll > QWidget#qt_scrollarea_viewport {{ background: transparent; }}
QFrame#proofreadPanel {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 12px; }}
QLabel#proofreadTitle {{ color: {t.text}; font-size: 24px; font-weight: 800; background: transparent; }}
QLabel#proofreadFile {{ color: {t.text_secondary}; font-size: 14px; background: transparent; }}
QLabel#proofreadStatus {{ color: {t.text_secondary}; font-size: 14px; background: transparent; }}
QLabel#proofreadCaption {{ color: {t.text}; font-size: 16px; font-weight: 700; background: transparent; }}
QLabel#proofreadNote {{ color: {t.text_muted}; font-size: 13px; background: transparent; }}
QFrame#proofreadRule {{ background: {t.border}; border: 0; }}
QListWidget#proofreadList {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 8px; color: {t.text};
    font-size: 14px; padding: 4px; }}
QListWidget#proofreadList::item {{ padding: 4px 6px; border-radius: 6px; }}
QListWidget#proofreadList::item:hover {{ background: {t.selected}; }}
QPlainTextEdit#proofreadInput, QLineEdit#proofreadSearch {{ background: {t.panel}; border: 1px solid {t.border};
    border-radius: 8px; color: {t.text}; font-size: 15px; padding: 6px 8px; }}
QPlainTextEdit#proofreadInput:focus, QLineEdit#proofreadSearch:focus {{ border-color: {t.accent}; }}
QComboBox#proofreadCombo {{ font-size: 14px; min-height: 32px; }}
QPushButton#proofreadNav, QPushButton#proofreadSecondary {{ background: {t.surface}; color: {t.text};
    border: 1px solid {t.border_strong}; border-radius: 8px; font-size: 15px; font-weight: 600; padding: 0 16px; }}
QPushButton#proofreadNav:hover, QPushButton#proofreadSecondary:hover {{ background: {t.selected}; border-color: {t.accent}; }}
QPushButton#proofreadAccent {{ background: {blend_hex(t.surface, t.accent, 0.16)}; color: {t.accent_text};
    border: 1px solid {t.accent}; border-radius: 8px; font-size: 15px; font-weight: 700; padding: 0 16px; }}
QPushButton#proofreadAccent:hover {{ background: {blend_hex(t.surface, t.accent, 0.26)}; }}
QPushButton#proofreadGhost {{ background: transparent; color: {t.text_secondary}; border: 1px solid {t.border};
    border-radius: 8px; font-size: 14px; padding: 0 12px; }}
QPushButton#proofreadGhost:hover {{ color: {t.text}; background: {t.selected}; }}
QPushButton#proofreadPrimary {{ background: {t.accent}; color: {t.text_on_accent}; border: 1px solid {t.accent_pressed};
    border-radius: 8px; font-size: 16px; font-weight: 700; padding: 0 22px; }}
QPushButton#proofreadPrimary:hover {{ background: {t.accent_hover}; }}
QPushButton#proofreadPrimary:disabled, QPushButton#proofreadAccent:disabled, QPushButton#proofreadSecondary:disabled {{
    background: {t.panel}; color: {t.disabled}; border-color: {t.border}; }}
QLabel#proofreadHint {{ background: {blend_hex(t.surface, t.info, 0.10)}; color: {t.text};
    border: 1px solid {blend_hex(t.surface, t.info, 0.35)}; border-radius: 8px; font-size: 14px; padding: 8px 12px; }}
QFrame#proofreadConflicts {{ background: {blend_hex(t.surface, t.warning, 0.08)};
    border: 1px solid {blend_hex(t.surface, t.warning, 0.40)}; border-radius: 10px; }}
QPushButton#proofreadConflictHeader {{ background: transparent; border: 0; color: {t.warning}; font-size: 15px;
    font-weight: 700; text-align: left; padding: 4px 2px; }}
QPushButton#proofreadConflictHeader[resolved="true"] {{ color: {t.text_secondary}; }}
QPushButton#proofreadConflictHeader:hover {{ color: {t.text}; }}
QLabel#proofreadConflictExplain {{ color: {t.text_secondary}; font-size: 14px; background: transparent; padding-top: 5px; }}
QScrollArea#proofreadConflictScroll, QWidget#proofreadConflictBody {{ background: transparent; border: 0; }}
QFrame#proofreadConflictRow {{ background: {t.surface}; border: 1px solid {t.border}; border-radius: 8px; }}
QLabel#proofreadConflictTitle {{ color: {t.text}; font-size: 15px; font-weight: 700; background: transparent; }}
QLabel#proofreadConflictValue {{ color: {t.text}; font-size: 15px; font-weight: 700; background: transparent; }}
QPushButton#proofreadConflictChoice {{ background: {t.surface}; color: {t.text_secondary}; border: 1px solid {t.border};
    border-radius: 7px; font-size: 13px; padding: 4px 12px; min-height: 24px; }}
QPushButton#proofreadConflictChoice:hover {{ border-color: {t.accent}; color: {t.text}; }}
QPushButton#proofreadConflictChoice:checked {{ background: {blend_hex(t.surface, t.accent, 0.16)}; color: {t.accent_text};
    border-color: {t.accent}; font-weight: 700; }}
""")
        self.suggestions.update()

    # task -------------------------------------------------------------
    def open_task(self, project_path, project=None, hint="", *, studio=None):
        """Show ``project_path``; run the fast local match right away."""
        if studio is not None and project is not studio.session.project:
            raise ValueError('Proofreading must bind the open Studio document')
        self._studio_project = project if studio is not None else None
        self._project_path = str(project_path or "")
        self._project = project
        live, _studio = self._live_project()
        self.file_label.setText(Path(getattr(getattr(live, "media", None), "path", "") or self._project_path).name)
        self.hint_label.setText(str(hint or ""))
        self.hint_label.setVisible(bool(hint))
        self._conflict_choices = self._load_choices(live)
        self._fill_libraries(live)
        self.term_input.clear()
        self.add_status.hide()
        self._run(False)

    def _studio_page(self):
        studio = getattr(self._window, "studio_page", None)
        path = str(getattr(studio, "project_path", "") or "")
        project = getattr(getattr(studio, "session", None), "project", None)
        if self._studio_project is not None:
            return studio if project is self._studio_project else None
        if (studio is not None and project is not None and path and self._project_path
                and os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(self._project_path))):
            return studio
        return None

    def _live_project(self):
        """Studio's open project when it has this file open, else our copy."""
        studio = self._studio_page()
        if studio is not None:
            return studio.session.project, studio
        if self._studio_project is not None:
            return None, None  # The editor replaced the document; never apply to its old copy.
        if self._project is None and self._project_path:
            from .studio_project import load_project
            self._project = load_project(self._project_path)
        return self._project, None

    # conflict choices -------------------------------------------------
    def _choices_key(self, project):
        identity = str(getattr(project, "project_id", "") or self._project_path)
        return "glossary_proofread/conflict_choices/" + re.sub(r"[^0-9A-Za-z_-]", "_", identity)

    def _load_choices(self, project):
        """Per-project spelling decisions (UI state, not the project file)."""
        from PySide6.QtCore import QSettings
        try:
            raw = json.loads(str(QSettings("2ByteASR", "2ByteASR").value(self._choices_key(project), "{}") or "{}"))
        except (TypeError, ValueError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(key): (str(value[0]), str(value[1])) for key, value in raw.items()
                if isinstance(value, list) and len(value) == 2}

    def _save_choices(self):
        from PySide6.QtCore import QSettings
        live, _studio = self._live_project()
        QSettings("2ByteASR", "2ByteASR").setValue(
            self._choices_key(live), json.dumps({key: list(value) for key, value in self._conflict_choices.items()},
                                                ensure_ascii=False))

    def _conflict_chosen(self, key, value):
        if value is None:
            self._conflict_choices.pop(key, None)
        else:
            self._conflict_choices[key] = tuple(value)
        self._save_choices()
        self._refresh_library_summary()
        self._invalidate(tr("正在按新的写法选择重新匹配…"))
        self._run(False)

    def _active_choices(self):
        """Decisions for conflicts that still exist among the chosen libraries."""
        rows = {row["key"]: row for row in self._conflict_rows}
        return {key: value for key, value in self._conflict_choices.items()
                if key in rows and any(value[1] == option["target"] and value[0] in option["library_ids"]
                                       for option in rows[key]["options"])}

    # libraries --------------------------------------------------------
    def _fill_libraries(self, project, keep=None):
        import subtitle_core as legacy
        chosen = set(keep if keep is not None else (getattr(project, "glossary_ids", ()) or ()))
        self.library_list.blockSignals(True)
        self.library_list.clear()
        self.target_combo.clear()
        catalog = sorted(legacy.glossary_catalog(), key=lambda row: (str(row["id"]) not in chosen, str(row["name"]).casefold()))
        for row in catalog:
            item = QListWidgetItem(str(row["name"]))
            item.setData(Qt.ItemDataRole.UserRole, str(row["id"]))
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if str(row["id"]) in chosen else Qt.CheckState.Unchecked)
            self.library_list.addItem(item)
            self.target_combo.addItem(str(row["name"]), str(row["id"]))
        self.library_list.blockSignals(False)
        selected = self._selected_ids()
        if selected:
            self.target_combo.setCurrentIndex(max(0, self.target_combo.findData(selected[0])))
        self._read_snapshot()

    def _selected_ids(self):
        return tuple(str(self.library_list.item(i).data(Qt.ItemDataRole.UserRole))
                     for i in range(self.library_list.count())
                     if self.library_list.item(i).checkState() == Qt.CheckState.Checked)

    def _read_snapshot(self):
        import subtitle_core as legacy
        from .terminology import snapshot_glossaries
        try:
            legacy.load_learned_term_payload(strict=True)
            self._snapshot = snapshot_glossaries(legacy, self._selected_ids())
        except (OSError, ValueError) as exc:
            self._snapshot = None
            bind_text(self.library_summary, '词库读取失败：{reason}', reason=str(exc)[:160])
            self._fill_terms()
            return
        live, _studio = self._live_project()
        texts = [cue.text for cue in getattr(live, "cues", ())]
        self._conflict_rows = spelling_conflicts(self._snapshot, texts)
        self.conflicts.set_conflicts(self._conflict_rows, self._active_choices(), self._session_added)
        self._refresh_library_summary()
        self._fill_terms()

    def _refresh_library_summary(self):
        if self._snapshot is None:
            return
        summary = self._snapshot.summary()
        if not self._selected_ids():
            bind_text(self.library_summary, '尚未选择词库；勾选后才能匹配专有名词')
            return
        unresolved = len(self._conflict_rows) - len(self._active_choices())
        bind_text(self.library_summary, '已选 {count} 个词库 · 有效 {terms} 个规范词{conflicts}',
                  count=len(self._selected_ids()), terms=summary["effective_terms"],
                  conflicts=tr(' · {count} 项词条冲突待处理（见右侧）', count=unresolved) if unresolved else '')

    def _libraries_changed(self, *_args):
        # A new selection re-matches right away (local, fast).
        self._read_snapshot()
        self._invalidate(tr("正在按新的词库选择重新匹配…"))
        self._run(False)

    def _fill_terms(self, *_args):
        self.term_list.clear()
        if self._snapshot is None:
            self.term_count.setText("")
            return
        needle = self.term_filter.text().strip().casefold()
        terms = {}
        for library in self._snapshot.libraries:
            for term in library.terms:
                if term.confirmed:
                    terms.setdefault(term.canonical, set()).update(term.aliases)
        shown = 0
        for canonical in sorted(terms, key=str.casefold):
            aliases = sorted(alias for alias in terms[canonical] if alias and alias != canonical)
            if needle and needle not in canonical.casefold() and not any(needle in a.casefold() for a in aliases):
                continue
            fresh = canonical in getattr(self, "_session_added_labels", ())
            item = QListWidgetItem(canonical + (f"   ← {'、'.join(aliases[:4])}" if aliases else "")
                                   + ("   · " + tr("刚添加") if fresh else ""))
            item.setData(Qt.ItemDataRole.UserRole, canonical)
            item.setToolTip("、".join([canonical, *aliases]))
            if fresh:
                item.setForeground(QColor(_theme().accent_text))
                font = item.font(); font.setBold(True); item.setFont(font)
            self.term_list.addItem(item)
            shown += 1
        bind_text(self.term_count, '{count} 个', count=len(terms))

    def _term_clicked(self, item):
        self.search.setText(str(item.data(Qt.ItemDataRole.UserRole) or ""))

    # adding terms -----------------------------------------------------
    def _add_terms(self):
        import subtitle_core as legacy
        rows = parse_term_lines(self.term_input.toPlainText())
        if not rows:
            self._show_add_status(tr("请先输入专有名词，每行一个"))
            return
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and not prepare():
            self._show_add_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再添加"))
            return
        target = self.target_combo.currentText().strip()
        index = self.target_combo.findText(target)
        identity = str(self.target_combo.itemData(index)) if index >= 0 else target
        if not identity:
            self._show_add_status(tr("请选择或输入要加入的词库"))
            return
        category = str(self.category_combo.currentData() or "其他")
        added, existing, errors = [], [], []
        for alias, canonical in rows:
            label = f"{alias} → {canonical}" if alias else canonical
            try:
                new = bool(legacy.add_learned_mapping(identity, canonical, canonical, category=category, origin="手动"))
                if alias:
                    new = bool(legacy.add_learned_mapping(identity, alias, canonical, category=category, origin="手动")) or new
                (added if new else existing).append(label)
            except (OSError, ValueError, TypeError) as exc:
                errors.append(f"{label}：{exc}")
        self._notify_library_changed()
        # The library added to becomes part of this review.
        chosen = set(self._selected_ids())
        catalog = {str(row["name"]): str(row["id"]) for row in legacy.glossary_catalog()}
        library_id = identity if identity in catalog.values() else catalog.get(target, identity)
        chosen.add(library_id)
        for alias, canonical in rows:
            self._session_added.add((library_id, canonical))
        self._session_added_labels = getattr(self, "_session_added_labels", set()) | {canonical for _alias, canonical in rows}
        live, _studio = self._live_project()
        self._fill_libraries(live, keep=chosen)
        self.target_combo.setCurrentIndex(max(0, self.target_combo.findText(target)))
        # Say exactly what changed in the library (M15, user).
        lines = []
        if added:
            lines.append(tr("已加入「{library}」{count} 项：{items}", library=target, count=len(added), items="、".join(added)))
        if existing:
            lines.append(tr("已在词库中，未重复添加：{items}", items="、".join(existing)))
        if errors:
            lines.append(tr("未加入：") + "；".join(errors[:3]))
        else:
            self.term_input.clear()
        self._show_add_status("\n".join(lines) or tr("没有新的词条"))
        self._run(False)

    def _show_add_status(self, text):
        self.add_status.setText(str(text))
        self.add_status.setVisible(bool(text))

    def _notify_library_changed(self):
        library = getattr(getattr(self._window, "term_library_page", None), "library", None)
        notify = getattr(library, "_notify_library_changed", None)
        if callable(notify):
            notify()
        else:
            refresh = getattr(self._window, "_refresh_content_choices", None)
            if callable(refresh):
                refresh()

    # review -----------------------------------------------------------
    def _invalidate(self, message):
        self._generation += 1
        self._binding = None
        self._receipt = None
        self._entries = []
        self.suggestions.empty_text = str(message)
        self.suggestions.set_entries([])
        self._selection_changed()

    def _run(self, use_ai):
        if self._worker is not None and self._worker.isRunning():
            # The newest request wins: drop the running result, run after it.
            self._queued = bool(use_ai)
            self._generation += 1
            self._worker.token.cancel()
            return
        import subtitle_core as legacy
        from .studio_find_replace import PreviewBinding
        from .studio_project import SubtitleProject
        prepare = getattr(self._window, "_prepare_glossary_for_task", None)
        if callable(prepare) and not prepare():
            self._set_status(tr("术语库里有尚未提交的编辑，请先保存或放弃后再生成建议"))
            return
        self._read_snapshot()
        live, _studio = self._live_project()
        if live is None:
            return
        if self._snapshot is None or not self._selected_ids():
            self._invalidate(tr("先在左侧勾选词库，或输入专有名词加入词库，再生成建议"))
            self._set_status("")
            return
        if use_ai and not self._snapshot.canonical_terms:
            self._set_status(tr("所选词库还没有已确认的规范词"))
            return
        self._generation += 1
        generation = self._generation
        self._binding = _TextReviewBinding.capture(live)
        self._library_ids = self._selected_ids()
        self._snapshot_digest = self._snapshot.digest
        copied = SubtitleProject.from_dict(copy.deepcopy(live.to_dict()))
        settings = copy.deepcopy(getattr(legacy, "RUNTIME_SETTINGS", {}) or {})
        # The user's per-project spelling choices decide the ties this run;
        # the stored glossaries (and the staleness digest) stay as read.
        self._review_choices = self._active_choices()
        review_snapshot = prefer_spellings(self._snapshot, self._review_choices)
        worker = _ReviewThread(copied, [cue.id for cue in live.cues], review_snapshot, settings, bool(use_ai), self)
        self._worker = worker
        self._set_busy(True)
        self._set_status(tr("正在请求 AI 校对建议…") if use_ai else tr("正在按词库匹配…"))
        snapshot = review_snapshot

        def ready(result):
            if generation != self._generation:
                return
            current, _studio_now = self._live_project()
            if self._binding is None or not self._binding.matches(current):
                self._invalidate(tr("字幕在生成建议期间被修改，请重新生成"))
                return
            self._show_result(result, current, snapshot, use_ai)

        def failed(message):
            if generation == self._generation:
                self._invalidate(tr("没有生成建议：{reason}", reason=str(message)[:200]))
                self._set_status(tr("没有生成建议"))

        def finished():
            self._worker = None
            self._set_busy(False)
            worker.deleteLater()
            if self._queued is not None:
                queued, self._queued = self._queued, None
                self._run(queued)

        worker.ready.connect(ready)
        worker.failed.connect(failed)
        worker.finished.connect(finished)
        worker.start()

    def _set_busy(self, busy):
        for button in (self.local_button, self.ai_button, self.add_button):
            button.setEnabled(not busy)
        self._selection_changed()

    def _show_result(self, result, project, snapshot, use_ai):
        self._receipt = result.receipt
        cues = sorted(project.cues, key=lambda cue: (cue.start_ms, cue.end_ms))
        order = {cue.id: number for number, cue in enumerate(cues)}
        by_id = {cue.id: cue for cue in cues}
        entries = []

        def context(cue_id):
            number = order.get(cue_id, -1)
            before = cues[number - 1].text if number > 0 else ""
            after = cues[number + 1].text if 0 <= number < len(cues) - 1 else ""
            parts = [part for part in (("…" + before[-14:]) if before else "", (after[:14] + "…") if after else "") if part]
            return tr("上下文：") + " ｜ ".join(parts) if parts else ""

        from .studio_cue_table import _speaker_color, _speaker_name

        def speaker(cue):
            # The display name of the cue's stable identity, as Studio and
            # the result preview show it — never the raw identity key.
            return (_speaker_name(project, cue.speaker_id), _speaker_color(project, cue.speaker_id).name())

        # Where a suggestion came from; never a claim that it is correct.
        sources = {"local_confirmed": ("词库匹配", "按所选词库里已确认的写法做的文字匹配，没有核对原音；请试听后决定"),
                   "ai_accepted": ("AI 建议", "校对模型结合词库给出的建议，通过了安全检查，但没有核对原音；请试听后决定")}
        for hit in result.hits:
            cue = by_id.get(hit.cue_id)
            if cue is None:
                continue
            start, end = hit.span
            after = cue.text[:start] + hit.replacement + cue.text[end:]
            source, tip = sources.get(hit.source, ("词库建议", "由词库规则生成的建议，没有核对原音"))
            entries.append(dict(
                kind="hit", hit=hit, cue_id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms,
                time=_time_label(cue.start_ms), number=f"#{order.get(cue.id, 0) + 1}", speaker=speaker(cue),
                before=cue.text, after=after, span=(start, end), new_span=(start, start + len(hit.replacement)),
                info=tr("命中：{term_from} → {term_to} · {reason}", term_from=hit.original or "∅",
                        term_to=hit.replacement or "∅", reason=tr(hit.reason) if hit.reason else ""),
                context=context(cue.id), source=tr(source), source_tip=tr(tip),
                checked=bool(hit.default_selected)))
        for row in (result.receipt or {}).get("pending_rows", ()):
            if row.get("state") != "missing_alias_or_candidate":
                continue
            cue = by_id.get(row.get("cue_id"))
            if cue is None:
                continue
            start, end = (row.get("span") or [0, 0])[:2]
            options = row.get("canonical_options") or []
            entries.append(dict(
                kind="pending", row=row, cue_id=cue.id, start_ms=cue.start_ms, end_ms=cue.end_ms,
                time=_time_label(cue.start_ms), number=f"#{order.get(cue.id, 0) + 1}", speaker=speaker(cue),
                before=cue.text, after=(tr("候选：") + "、".join(options)) if options else tr("词库里没有对应的已确认写法"),
                span=(int(start), int(end)), new_span=(0, 0),
                info=tr("疑似专有名词：{surface} · {reason}", surface=row.get("surface", ""), reason=tr(str(row.get("reason") or ""))),
                context=context(cue.id), source=tr("疑似专有名词"),
                source_tip=tr("校对时发现的疑似专有名词，词库里还没有对应写法；确认关联后才会生成修改建议"),
                checked=False))
        entries.sort(key=lambda entry: (entry["start_ms"], entry["span"][0]))
        self._entries = entries
        if entries:
            self.suggestions.empty_text = ""
        else:
            receipt = result.receipt or {}
            reason = (tr("AI 请求未成功：{reason}", reason="；".join(receipt.get("request_errors", ()))[:200])
                      if use_ai and receipt.get("request_errors") else
                      tr("先处理上方的词条冲突，选定写法后这里会出现对应的修改建议") if self.conflicts.unresolved() else
                      tr("所选词库在这些字幕里没有需要修改的地方"))
            self.suggestions.empty_text = reason
        self.suggestions.set_entries(entries)
        self._apply_filter()
        receipt = result.receipt or {}
        if use_ai:
            status = tr("AI 已核对 {checked} 条 · 返回 {ok} 条 · 回退 {fallback} 条",
                        checked=receipt.get("checked_cues", 0), ok=receipt.get("successful_cues", 0),
                        fallback=receipt.get("fallback_cues", 0))
        else:
            status = tr("已按词库匹配 {checked} 条字幕", checked=receipt.get("checked_cues", 0))
        flash, self._flash = self._flash, ""
        self._set_status(f"{flash}\n{status}" if flash else status)

    # filtering / selection --------------------------------------------
    def _apply_filter(self, *_args):
        key = str(self.filter_combo.currentData() or "all")
        needle = self.search.text().strip().casefold()
        visible = []
        for index, entry in enumerate(self._entries):
            if key == "checked" and not (entry["kind"] == "hit" and entry["checked"]):
                continue
            if key == "unchecked" and not (entry["kind"] == "hit" and not entry["checked"]):
                continue
            if key == "pending" and entry["kind"] != "pending":
                continue
            if needle and needle not in (entry["before"] + entry["after"] + entry["info"]).casefold():
                continue
            visible.append(index)
        self.suggestions.set_visible(visible)
        self._selection_changed()

    def _set_all(self, checked):
        for index in self.suggestions.visible:
            entry = self._entries[index]
            if entry["kind"] == "hit":
                entry["checked"] = bool(checked)
        self.suggestions.update()
        self._selection_changed()

    def checked_hits(self):
        return [entry["hit"] for entry in self._entries if entry["kind"] == "hit" and entry["checked"]]

    def _selection_changed(self, *_args):
        hits = self.checked_hits()
        total = sum(entry["kind"] == "hit" for entry in self._entries)
        pending = sum(entry["kind"] == "pending" for entry in self._entries)
        bind_text(self.count_label, '共 {total} 处 · 已勾选 {checked} 处{pending}', total=total, checked=len(hits),
                  pending=tr(' · {count} 处需要确认关联', count=pending) if pending else '')
        busy = self._worker is not None and self._worker.isRunning()
        self.apply_button.setEnabled(bool(hits) and not busy)
        cues = len({hit.cue_id for hit in hits})
        bind_text(self.apply_button, '应用所选 {count} 处修改' if hits else '应用所选修改', count=len(hits))
        self.apply_button.setToolTip(tr("涉及 {count} 条字幕", count=cues) if hits else "")

    # audio ------------------------------------------------------------
    def _play(self, index):
        entry = self._entries[index]
        if self._player.key == str(index):
            self._player.stop()
            return
        live, _studio = self._live_project()
        media = str(getattr(getattr(live, "media", None), "path", "") or "")
        entry["listened"] = True
        self._player.play(str(index), media, entry["start_ms"], entry["end_ms"])

    def _playing_changed(self, key):
        self.suggestions.set_playing(int(key) if key else -1)

    # association ------------------------------------------------------
    def _associate(self, index):
        entry = self._entries[index]
        if self._snapshot is None:
            return
        from .studio_find_replace import TermAssociationDialog
        dialog = TermAssociationDialog(entry["row"], self._snapshot, self)
        self._association_dialog = dialog
        dialog.saved.connect(lambda *_args: (self._notify_library_changed(), self._run(False)))
        dialog.open()

    # apply ------------------------------------------------------------
    def _apply(self):
        import subtitle_core as legacy
        from .studio_find_replace import apply_occurrences
        from .studio_text_tools import occurrence_conflicts
        from .terminology import snapshot_glossaries
        hits = self.checked_hits()
        if not hits:
            return
        project, studio = self._live_project()
        if self._binding is None or not self._binding.matches(project):
            self._set_status(tr("字幕已改变，请重新生成建议；本次没有修改字幕"))
            return
        if occurrence_conflicts(hits):
            self._set_status(tr("同一位置勾选了不同的修改，请只保留一个；本次没有修改字幕"))
            return
        try:
            if snapshot_glossaries(legacy, self._library_ids).digest != self._snapshot_digest:
                self._set_status(tr("词库已更新，请重新生成建议；本次没有修改字幕"))
                return
        except (OSError, ValueError) as exc:
            self._set_status(tr("词库读取失败：{reason}", reason=str(exc)[:160]))
            return
        page = studio if studio is not None else _StandalonePage(project)
        receipt = self._receipt
        if receipt is not None and self._review_choices:
            receipt = {**receipt, "spelling_choices": [
                {"key": key, "library_id": identity, "target": target, "scope": "project_proofreading"}
                for key, (identity, target) in sorted(self._review_choices.items())]}
        total, cue_count = apply_occurrences(page, hits, title=tr("AI 词库校对"), binding=self._binding,
                                             glossary_ids=self._library_ids, review_receipt=receipt)
        if not total:
            self._set_status(tr("没有写入任何修改"))
            return
        try:
            if studio is not None:
                studio.project_controller.save()
            else:
                from .studio_project import save_project
                save_project(project, self._project_path)
        except Exception as exc:
            self._set_status(tr("修改已应用，但保存失败：{reason}", reason=str(exc)[:200]))
            return
        self._project = None if studio is not None else project
        self.applied.emit(self._project_path)
        self._flash = str(tr("已写回 {count} 处修改，涉及 {cues} 条字幕；可在字幕工作台撤销", count=total, cues=cue_count))
        self._set_status(self._flash)
        self._run(False)

    # misc -------------------------------------------------------------
    def _set_status(self, text):
        self.status_label.setText(str(text or ""))

    def _back(self):
        self._player.stop()
        self.back_requested.emit()

    def hideEvent(self, event):
        self._player.stop()
        super().hideEvent(event)

    def shutdown(self):
        self._player.stop()
        if self._worker is not None and self._worker.isRunning():
            self._worker.token.cancel()
            self._worker.wait(3000)
