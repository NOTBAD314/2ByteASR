"""The list of 「剪掉多余的」: every pause and sentence that could go, one under the other (2026-12-22).

A round button to listen, the words (drawn through when they go), and a switch 剪 / 留 on every row. The row
being looked at opens: its whole sentence, 听剪完的 and 听原来的. Only what is on screen is painted, so the length
of the film does not matter.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QTextLayout, QTextOption
from PySide6.QtWidgets import QAbstractScrollArea, QFrame, QSizePolicy, QToolTip

from ..design.interface_zoom import px
from ..design.page_paint import body_font, draw_glyph
from ..design.ui_motion import reduced_motion
from ..i18n import tr
from .cut_list import ASK, KIND_OF, PAUSE, VOICE
from .cut_parts import KIND_LOOK, begin, clock, cut_look, width_of, words
from .cut_stretches import ENDS, KEEP, MIDDLE, WHOLE

ROW, GAP, HEAD = 60, 6, 32
TITLE, NOTE, LINE = 17, 14, 24           # the two lines of a row, and how far one line of a title is from the next
AFTER, BEFORE, CONTENT = "after", "before", "content"
AUDITIONS = ((AFTER, "听剪完的"), (CONTENT, "听待删"), (BEFORE, "听原来的"))
# A long stretch without words can go in more than one way; the last one has − and ＋ beside it.
SHAPES = ((WHOLE, "整段剪掉"), (ENDS, "留头尾"), (MIDDLE, "剪短中间"), (KEEP, "留 {n} 秒"))
LESS, MORE = "fewer", "longer"
# The list's own keys while it has the focus. ← and → stay with the playhead: a press there must not decide.
KEYS = {"Up": Qt.Key.Key_Up, "Down": Qt.Key.Key_Down, "PgUp": Qt.Key.Key_PageUp, "PgDown": Qt.Key.Key_PageDown,
        "Home": Qt.Key.Key_Home, "End": Qt.Key.Key_End, "Space": Qt.Key.Key_Space, "Return": Qt.Key.Key_Return,
        "Enter": Qt.Key.Key_Enter}
# What the sound check called a stretch -> why nobody dares to cut it.
SOUND_WORDS = (
    ("人声", "可能有人在说话，听一下"), ("主播", "可能是你在说话，听一下"), ("指定轨", "别的声音里可能有人说话"),
    ("音乐", "有音乐，听一下"), ("配乐", "有音乐，听一下"), ("音效", "有游戏声，听一下"),
    ("声音未知", "只看了字幕，听一下"), ("声音类型未知", "声音有点杂，听一下"), ("混", "声音有点杂，听一下"),
    ("近静音", "在开头或结尾，看一眼"))


def seconds(ms: int) -> str:
    return tr("{n} 秒", n=f"{ms / 1000:.1f}")


def _why(text) -> str:
    """What the AI said, without the label it was asked to begin with (that is the row's icon)."""
    for label in KIND_OF:
        text = text.removeprefix(label)
    return text.strip(" ·，,：:。-—")


def row_words(row) -> tuple[str, str]:
    """(what it is, what happens to it)"""
    name = tr(KIND_LOOK[row.kind][0])
    if row.paragraph and row.text:
        return row.text, tr("段落待复核") + " · " + _why(row.why)
    if row.cuts:
        title = tr("{at} {kind} {time}", at=clock(row.start_ms), time=seconds(row.total_ms),
                   kind=tr("没字幕的一段") if row.kind == ASK else name)
        return title, (tr("剪掉 {time}", time=seconds(row.length_ms)) if row.cut else
                       tr("可剪 {time}", time=seconds(row.length_ms))) + " · " + tr(row.why)
    if row.said_ms is not None:
        return " ".join(row.text.split()), tr("{at} 说过几乎一样的话", at=clock(row.said_ms))
    if row.members and row.members[0].startswith("cue:"):
        why = _why(row.why) if row.unsure else ""
        return " ".join(row.text.split()) or tr("（空白字幕）"), (
            tr(why) if why else tr("{kind}，{time}", kind=name, time=seconds(row.length_ms)))
    if row.sound in ("声音类型未知", "声音未知", "混合声音未知") or (not row.sound and not row.total_ms):
        return tr("无字幕 {time}", time=seconds(row.length_ms)),tr("证据不足，请先试听")
    title = (tr("没字幕的人声 {time}", time=seconds(row.length_ms)) if row.kind == VOICE else
             tr("没人说话 {time}", time=seconds(row.total_ms or row.length_ms)))
    if row.unsure:
        return title, tr(next((said for key, said in SOUND_WORDS if key in row.sound), "拿不准，听一下"))
    if row.kind == PAUSE and row.cut:
        return title, tr("剪到剩 {time}", time=seconds(row.left_ms))
    return title, name


class CutList(QAbstractScrollArea):
    """``set_rows`` shows the rows; what is pressed comes out as signals, nothing is decided here."""

    decided = Signal(object, bool)          # row, whether it goes
    listen = Signal(object, str)            # row, "after" or "before"
    stop = Signal()
    looked_at = Signal(object)
    reshaped = Signal(str, str, float)      # a long stretch: its key, how it is to be cut, seconds left

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setObjectName("contextContent")          # the ground of the panel
        self.setProperty("uiZoomOwnSize", True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName(tr("找到的停顿和废话"))
        self.viewport().setMouseTracking(True)
        self.viewport().setObjectName("contextViewport")
        self.rows, self.tops, self.unsure_from = [], [], 0
        self.current, self.playing, self.mode = -1, "", AFTER
        self._hover, self._open, self._height = None, (0, []), 0
        self._beat = 0
        self._ring = False                      # reached with the keyboard: show where it is
        self._beats = QTimer(self)
        self._beats.setInterval(110)
        self._beats.timeout.connect(self._tick)
        self.apply_ui_zoom(1)

    def sizeHint(self):  # noqa: N802 - Qt override
        # The surrounding overflow area uses this for its height-for-width
        # calculation. Let the list expand into spare space, not through it.
        size = super().sizeHint()
        size.setHeight(self.minimumHeight())
        return size

    # ---------------------------------------------------------------- rows and their places
    def set_rows(self, rows):
        """New rows. The one being looked at stays the same one, at the same height on screen."""
        old = self.current_row()
        above = self.tops[self.current] - self.verticalScrollBar().value() if old else 0
        self.rows = list(rows)
        self.unsure_from = next((i for i, row in enumerate(self.rows) if row.unsure), len(self.rows))
        self.current = next((i for i, row in enumerate(self.rows) if old and row.key == old.key), -1)
        self._place()
        if self.current >= 0:
            self.verticalScrollBar().setValue(self.tops[self.current] - above)

    def current_row(self):
        return self.rows[self.current] if 0 <= self.current < len(self.rows) else None

    def row_of(self, start_ms, end_ms):
        """The row that covers most of a stretch of time."""
        best, most = None, 0
        for row in self.rows:
            shared = min(end_ms, row.end_ms) - max(start_ms, row.start_ms)
            if shared > most:
                best, most = row, shared
        return best

    def _place(self):
        width = self.viewport().width()
        self._open = self._measure(width) if self.current >= 0 else (0, [])
        extra, y, self.tops = self._open[0], 0, []
        for index in range(len(self.rows)):
            if index == self.unsure_from:
                y += px(HEAD)
            self.tops.append(y)
            y += px(ROW) + (extra if index == self.current else 0) + px(GAP)
        self._height = max(0, y - px(GAP))
        bar = self.verticalScrollBar()
        bar.setSingleStep(px(ROW + GAP) // 2)
        bar.setPageStep(self.viewport().height())
        bar.setRange(0, max(0, self._height - self.viewport().height()))
        self.viewport().update()

    def _measure(self, width):
        """The opened row: its whole sentence on up to five lines, and the two ways to listen below."""
        layout = QTextLayout(row_words(self.rows[self.current])[0], body_font(TITLE))
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        room, lines = max(px(60), width - px(53) - px(88)), []
        layout.beginLayout()
        while len(lines) < 5:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(room)
            lines.append((layout.text()[line.textStart():line.textStart() + line.textLength()].rstrip(),
                          line.naturalTextWidth()))
        rest = layout.createLine().isValid() if len(lines) == 5 else False
        layout.endLayout()
        if rest:
            lines[-1] = (lines[-1][0][:-1] + "…", lines[-1][1])
        return px(LINE) * (len(lines) - 1) + px(36) + (px(34) if self.rows[self.current].shape else 0), lines

    def _rect(self, index) -> QRectF:
        height = px(ROW) + (self._open[0] if index == self.current else 0)
        return QRectF(0, self.tops[index] - self.verticalScrollBar().value(), self.viewport().width(), height)

    def _parts(self, index) -> dict:
        """What can be pressed on a row, in viewport pixels."""
        rect = self._rect(index)
        parts = dict(play=QRectF(px(9), rect.top() + px(11), px(34), px(34)))
        side = max(px(35), *(width_of(tr(word), 14, heavy=True) + px(18) for word in ("剪", "留")))
        parts["cut"] = QRectF(rect.right() - px(8) - side * 2, rect.top() + px(12), side, px(32))
        parts["keep"] = parts["cut"].translated(side, 0)
        if index == self.current:
            x, top = float(px(53)), rect.bottom() - px(38)
            for mode, label in AUDITIONS:
                width = width_of(tr(label), 13, heavy=True) + px(22)
                parts[mode] = QRectF(x, top, width, px(30))
                x += width + px(6)
            if self.rows[index].shape:
                parts.update(self._shape_parts(rect, top - px(34)))
        return parts

    def _shape_parts(self, rect, top) -> dict:
        row = self.rows[self.current]
        widths = [(shape, width_of(tr(label, n=f"{row.seconds:g}"), 13, heavy=True) + px(14)) for shape, label in SHAPES]
        room, step = rect.right() - px(8), px(24)
        total = sum(width + px(3) for _shape, width in widths) + 2 * step
        x, parts = min(float(px(53)), max(float(px(6)), room - total)), {}
        for shape, width in widths:
            parts["as " + shape] = QRectF(x, top, width, px(30))       # "keep" alone is the switch beside the words
            x += width + px(3)
        for name in (LESS, MORE):
            parts[name] = QRectF(x, top, step, px(30))
            x += step
        return parts

    def index_at(self, y):
        index = bisect_right(self.tops, y + self.verticalScrollBar().value()) - 1
        return index if index >= 0 and self._rect(index).contains(1, y) else -1

    def _hit(self, pos):
        index = self.index_at(pos.y())
        if index < 0:
            return None
        for name, rect in self._parts(index).items():
            if rect.adjusted(-px(3), -px(5), px(3), px(5)).contains(pos):
                return index, name
        return index, "row"

    # ---------------------------------------------------------------- looking, listening, deciding
    def look_at(self, index, *, tell=True):
        if not 0 <= index < len(self.rows):
            return
        if index != self.current:
            self.current = index
            self._place()
        self.ensure_visible(index)
        self.setAccessibleDescription("，".join(row_words(self.rows[index])))
        if tell:
            self.looked_at.emit(self.rows[index])

    def ensure_visible(self, index):
        rect, bar = self._rect(index), self.verticalScrollBar()
        if rect.top() < 0:
            bar.setValue(bar.value() + math.floor(rect.top()) - (px(HEAD) if index == self.unsure_from else 0))
        elif rect.bottom() > self.viewport().height():
            bar.setValue(bar.value() + math.ceil(rect.bottom()) - self.viewport().height())

    def set_playing(self, key):
        self.playing = key
        if key and not reduced_motion():
            self._beats.start()
        else:
            self._beats.stop()
        self.viewport().update()

    def focusInEvent(self, event):  # noqa: N802 - Qt override
        self._ring = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        if self._ring and self.current < 0 and self.rows:
            self.look_at(0, tell=False)
        super().focusInEvent(event)

    def _tick(self):
        self._beat += 1
        index = next((i for i, row in enumerate(self.rows) if row.key == self.playing), -1)
        if index >= 0:
            self.viewport().update(self._parts(index)["play"].toAlignedRect())

    def hideEvent(self, event):  # noqa: N802 - Qt override
        self._beats.stop()
        super().hideEvent(event)

    def _press(self, index, name):
        row = self.rows[index]
        if name in ("cut", "keep"):
            if row.cut != (name == "cut"):
                # Seen at once: the decision itself goes through the whole project, a few hundred ms on a long film.
                self.rows[index] = replace(row, cut=name == "cut")
                self.viewport().repaint(self._rect(index).toAlignedRect())
                self.decided.emit(row, name == "cut")
            return
        if name in (LESS, MORE) or name.startswith("as "):
            left = max(1., row.seconds + (name == MORE) - (name == LESS))
            self.reshaped.emit(row.key, KEEP if name in (LESS, MORE) else name.removeprefix("as "), left)
            return
        if name == "play" and self.playing == row.key:
            self.stop.emit()
            return
        if name in (AFTER, BEFORE, CONTENT):
            self.mode = name
        self.look_at(index, tell=name == "row")
        if name != "row":
            self.listen.emit(self.rows[self.current], self.mode)

    # ---------------------------------------------------------------- mouse and keys
    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        hit = self._hit(event.position()) if event.button() == Qt.MouseButton.LeftButton else None
        if hit is None:
            return super().mousePressEvent(event)
        self._ring = False
        self._press(*hit)
        event.accept()

    mouseDoubleClickEvent = mousePressEvent  # noqa: N815

    def mouseMoveEvent(self, event):  # noqa: N802 - Qt override
        self._point_at(self._hit(event.position()))

    def leaveEvent(self, event):  # noqa: N802 - Qt override
        self._point_at(None)
        super().leaveEvent(event)

    def _point_at(self, hit):
        if hit != self._hover:
            self._hover = hit
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.viewport().update()

    def keyPressEvent(self, event):  # noqa: N802 - Qt override
        key, row = event.key(), self.current_row()
        self._ring = True
        page = max(1, self.viewport().height() // px(ROW + GAP) - 1)
        steps = {Qt.Key.Key_Up: -1, Qt.Key.Key_Down: 1, Qt.Key.Key_PageUp: -page, Qt.Key.Key_PageDown: page,
                 Qt.Key.Key_Home: -len(self.rows), Qt.Key.Key_End: len(self.rows)}
        if key in steps and self.rows:
            self.look_at(max(0, min(len(self.rows) - 1, self.current + steps[key])))
        elif row and key == Qt.Key.Key_Space:
            self._press(self.current, "play")
        elif row and key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._press(self.current, "keep" if row.cut else "cut")
        else:
            super().keyPressEvent(event)

    def owns_shortcut(self, sequence) -> bool:
        """The workbench leaves these to the list while it has the focus."""
        return sequence in KEYS and bool(self.rows)

    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride and event.key() in KEYS.values() and not event.modifiers():
            event.accept()
            return True
        return super().event(event)

    def viewportEvent(self, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.ToolTip:
            hit = self._hit(QPointF(event.pos()))
            text = ""
            if hit is not None:
                row = self.rows[hit[0]]
                text = {"cut": tr("剪掉"), "keep": tr("留下"), "play": tr("听一下"), "as " + WHOLE: tr("从头到尾都剪掉"),
                        "as " + ENDS: tr("开头和结尾各留一点，中间剪掉"), "as " + MIDDLE: tr("开头和结尾各留两成，只剪中间"),
                        "as " + KEEP: tr("一共只留这么久"), LESS: tr("少留一秒"), MORE: tr("多留一秒")}.get(
                    hit[1], "\n".join((*row_words(row), *((tr("你在 {time} 确认过要剪", time=row.confirmed[:16].replace("T", " ")),)
                                                       if row.confirmed and row.cut else ()))))
            QToolTip.showText(event.globalPos(), text, self.viewport())
            return True
        return super().viewportEvent(event)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._place()

    def apply_ui_zoom(self, _factor):
        # Fewer than three rows cannot be compared with each other; on a short panel the page scrolls instead.
        self.setMinimumHeight(px(3 * ROW + 2 * GAP))
        self._place()

    def refresh_theme_palette(self):
        self.viewport().update()

    # ---------------------------------------------------------------- painting
    def paintEvent(self, event):  # noqa: N802 - Qt override
        painter = begin(self.viewport())
        try:
            clip, top = event.rect(), self.verticalScrollBar().value()
            index = max(0, bisect_right(self.tops, top + clip.top()) - 1)
            if self.unsure_from < len(self.rows):
                head = QRectF(px(2), self.tops[self.unsure_from] - top - px(HEAD), self.viewport().width() - px(4), px(HEAD))
                if head.intersects(QRectF(clip)):
                    self._paint_head(painter, head)
            while index < len(self.rows):
                rect = self._rect(index)
                if rect.top() > clip.bottom():
                    break
                self._paint_row(painter, index, rect)
                index += 1
        finally:
            painter.end()

    def _paint_head(self, painter, rect):
        unsure = self.rows[self.unsure_from:]
        cut = sum(row.cut for row in unsure)
        text = (tr("这 {n} 处拿不准，先帮你留着", n=len(unsure)) if not cut else
                tr("这 {n} 处拿不准，听一下再决定", n=len(unsure)))
        words(painter, rect.adjusted(0, px(4), 0, 0), text, 14, cut_look().soft, heavy=True)

    def _paint_row(self, painter, index, rect):
        look, row, parts = cut_look(), self.rows[index], self._parts(index)
        hover = self._hover[1] if self._hover and self._hover[0] == index else ""
        ground = (look.cut_hover if hover == "row" else look.cut) if row.cut else (
            look.fill_hover if hover == "row" else look.fill)
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(rect, px(13), px(13))
        if index == self.current and self._ring and self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QColor(look.link))
            painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), px(13), px(13))
            painter.setPen(Qt.PenStyle.NoPen)
        self._paint_play(painter, parts["play"], look, row.key == self.playing, hover == "play")
        title, note = row_words(row)
        if row.confirmed and row.cut:
            note = tr("你确认过") + " · " + note
        elif row.confidence is not None:
            note = f"{row.confidence:.0%} · {note}"
        elif not row.unsure and row.kind != "hand" and not row.cuts:
            note = ("高可信 · " if row.sound == "近静音" else "建议 · ") + note
        left, right = float(px(53)), rect.right() - px(88)
        y = rect.top() + px(7)
        lines = self._open[1] if index == self.current else [(title, None)]
        for text, width in lines:
            box = QRectF(left, y, right - left, px(25))
            words(painter, box, text, TITLE, look.ink)
            if row.cut:
                drawn = min(box.width(), width if width is not None else width_of(text, TITLE))
                painter.setBrush(QColor(look.accent if look.accent != ground else look.link))
                painter.drawRect(QRectF(left, box.center().y() + px(1), drawn, px(2)))
            y += px(LINE)
        y += px(1)
        draw_glyph(painter, KIND_LOOK[row.kind][2], look.kind(row.kind), QPointF(left + px(6), y + px(10)), px(11))
        words(painter, QRectF(left + px(16), y, right - left - px(16), px(21)), note, NOTE, look.soft)
        self._paint_switch(painter, parts, look, row.cut, hover)
        if index == self.current:
            for mode, label in AUDITIONS:
                chosen = mode == self.mode
                if chosen or hover == mode:
                    painter.setBrush(QColor(look.up if chosen else look.cut_track if row.cut else look.track))
                    painter.drawRoundedRect(parts[mode], px(9), px(9))
                words(painter, parts[mode], tr(label), 13, look.ink if chosen else look.soft, heavy=True,
                      align=Qt.AlignmentFlag.AlignHCenter)
            if row.shape:
                self._paint_shapes(painter, parts, look, row, hover)

    def _paint_shapes(self, painter, parts, look, row, hover):
        ground = look.cut_track if row.cut else look.track
        for shape, label in SHAPES:
            chosen = row.cut and shape == row.shape
            box = parts["as " + shape]
            if chosen or hover == "as " + shape:
                painter.setBrush(QColor(look.up if chosen else ground))
                painter.drawRoundedRect(box, px(9), px(9))
            words(painter, box, tr(label, n=f"{row.seconds:g}"), 13, look.link if chosen else look.soft,
                  heavy=True, align=Qt.AlignmentFlag.AlignHCenter)
        for name, icon in ((LESS, "fa5s.minus"), (MORE, "fa5s.plus")):
            if hover == name:
                painter.setBrush(QColor(ground))
                painter.drawRoundedRect(parts[name], px(9), px(9))
            draw_glyph(painter, icon, look.link if hover == name else look.soft, parts[name].center(), px(9))

    def _paint_play(self, painter, box, look, playing, hover):
        painter.setBrush(QColor(look.accent_side if playing else look.up_side))
        painter.drawEllipse(box.translated(0, px(2)))
        painter.setBrush(QColor(look.accent if playing else look.up))
        painter.drawEllipse(box)
        if not playing:
            draw_glyph(painter, "fa5s.play", look.link, box.center() + QPointF(px(10) / 10, 0), px(13 if hover else 12))
            return
        painter.setBrush(QColor(look.on_accent))
        for bar in range(3):
            high = px(12) * (.35 + .65 * abs(math.sin(self._beat * .55 + bar * 1.1 + .6)))
            painter.drawRoundedRect(QRectF(box.center().x() + (bar - 1) * px(5) - px(3) / 2,
                                           box.center().y() - high / 2, px(3), high), 1, 1)

    def _paint_switch(self, painter, parts, look, cut, hover):
        track = parts["cut"].united(parts["keep"])
        painter.setBrush(QColor(look.cut_track if cut else look.track))
        painter.drawRoundedRect(track, px(10), px(10))
        for name, label, chosen in (("cut", "剪", cut), ("keep", "留", not cut)):
            box = parts[name].adjusted(px(3) if name == "cut" else 1, px(3), -1 if name == "cut" else -px(3), -px(3))
            if chosen:
                painter.setBrush(QColor(look.knob))
                painter.drawRoundedRect(box, px(7), px(7))
            ink = (look.link if name == "cut" else look.ink) if chosen else look.ink if hover == name else look.soft
            words(painter, box, tr(label), 14, ink, heavy=True, align=Qt.AlignmentFlag.AlignHCenter)
