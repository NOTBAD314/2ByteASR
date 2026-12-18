"""A cut under a magnifier (draft C 「迷你接縫圖」, 2026-12-17): the transition's length in the tool panel.

The clip before on the left, the clip after on the right, the transition a frame between them. Drag
either side of the frame, turn the wheel over the strip (a frame a notch, ten with Shift), or click
the number twice and type. Arrow keys do the same when the strip has the focus. The strip says what
it shows with ``live`` and, once per gesture, what to keep with ``committed`` (one undo step each).

It asks for no frames of its own: it shows what the timeline has decoded, which always includes the
last frame before a cut and the first one after it.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QSizePolicy, QVBoxLayout, QWidget

from ..design.typography import weighted_font
from ..i18n import bind_text, tr
from .transition_length import frame_ms, text, whole

HALVES = (60, 100, 150, 200, 300, 400, 500, 750, 1000, 1500, 2000, 3000, 4000, 5000, 7500, 10000)
TICKS = (20, 50, 100, 250, 500, 1000, 2500, 5000)
FILM, LIP, RULER = 60, 5, 24            # px: the pictures, how far the frame stands over them, the ruler
WHEEL_REST = 350                        # ms after the last notch before it is kept
COLOURS = {'video': '#FFD98F', 'audio': '#79DCCC'}


def typed(value, step) -> int | None:
    """Milliseconds from what was typed: 「0.5」「0.5 秒」「30 帧」「500 ms」; a bare number of 20 or more is ms."""
    found = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(秒|帧|幀|フレーム|毫秒|s|f|fr|ms|sec|frames?)?\s*', str(value), re.IGNORECASE)
    if not found:
        return None
    number, unit = float(found.group(1).replace(',', '.')), (found.group(2) or '').lower()
    if unit in ('帧', '幀', 'フレーム', 'f', 'fr', 'frame', 'frames'):
        number *= step
    elif unit not in ('ms', '毫秒') and (unit or number < 20):
        number *= 1000
    return round(number) if number > 0 else None


class SeamStrip(QWidget):
    live = Signal(int)
    committed = Signal(int)
    KEYS = {Qt.Key.Key_Left: -1, Qt.Key.Key_Down: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: 1}
    ENTER = (Qt.Key.Key_Return, Qt.Key.Key_Enter)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('transitionSeamStrip')
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(FILM + 2 * LIP + RULER + 4)
        self.setMinimumWidth(180)
        bind_text(self, '过渡时长', property='accessibleName')
        bind_text(self, '拖两边改长短；在图上滚动滚轮一格 1 帧，按住 Shift 一格 10 帧；双击数字可以直接输入', property='toolTip')
        self.item = None
        self.page = None
        self._value = self._kept = 500
        self._step, self._most, self._half = 1000 / 30, 10_000, 500
        self._drag = None           # (side, x at the press, value at the press)
        self._hover = ''
        self._aimed = None          # where the pointer last moved over the strip: the wheel acts only there
        self._turned = 0.0
        self._editor = None
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.setInterval(WHEEL_REST)
        self._rest.timeout.connect(self._keep)

    # ---- what it shows
    def value(self) -> int:
        return self._value

    def at_most(self) -> bool:
        return self._value >= self._most

    def show_item(self, page, item) -> None:
        from ..timeline.studio_transitions import longest
        if self.item is None or item is None or self.item['id'] != item['id']:
            self._rest.stop()
            self._drag = None
            self._close_editor()
        self.page, self.item = page, item
        if item is None:
            return
        self._step = frame_ms(page.project)
        try:
            self._most = longest(page.project, item)
        except (ValueError, KeyError):
            self._most = item['duration_ms']
        if self._drag is None and not self._rest.isActive():
            self._value = self._kept = int(item['duration_ms'])
            self._fit()
        self.update()

    def show_live(self, value) -> None:
        """The length being dragged on the timeline."""
        if self._drag is None:
            self._value = int(value)
            self._follow()
            self.update()

    def _follow(self):
        """Magnify anew when the frame has outgrown the strip or become too small to read."""
        left, right = self._ends()
        if left < 4 or right > self.width() - 4 or right - left < self.width() * .08:
            self._fit()

    def _fit(self):
        """The magnification: the transition takes about half of the strip, in round numbers."""
        reach = self._value * (0.9 if self.item['edge'] == 'seam' else 1.8)
        self._half = next((half for half in HALVES if half >= reach), HALVES[-1])

    # ---- places
    def _cut_x(self) -> float:
        return self.width() * {'in': 0.12, 'out': 0.88}.get(self.item['edge'], 0.5)

    def _scale(self) -> float:
        """px of a millisecond."""
        return self.width() / (2.0 * self._half)

    def _ends(self) -> tuple[float, float]:
        value, cut = self._value, self._cut_x()
        before = {'in': 0, 'out': value}.get(self.item['edge'], value / 2)
        return cut - before * self._scale(), cut + (value - before) * self._scale()

    def _frame(self) -> QRectF:
        left, right = self._ends()
        left, right = max(1.5, left), min(self.width() - 1.5, right)
        return QRectF(left, 1.5, max(2.0, right - left), FILM + 2 * LIP - 3)

    def _number_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(12)
        weighted_font(font, 700)
        return font

    def _pill(self) -> QRectF:
        """The number: inside the frame, or beside it when the frame is too narrow."""
        width = QFontMetricsF(self._number_font()).horizontalAdvance(text(self._value, self._step)) + 18
        frame = self._frame()
        if frame.width() >= width + 22:
            left = frame.center().x() - width / 2
        elif frame.right() + 12 + width <= self.width():
            left = frame.right() + 12
        else:
            left = max(0.0, frame.left() - 12 - width)
        return QRectF(left, LIP + FILM / 2 - 11, width, 22)

    def _side_at(self, point) -> str:
        if self.item is None or not 0 <= point.y() <= FILM + 2 * LIP:
            return ''
        frame, edge = self._frame(), self.item['edge']
        distance, side = min((abs(point.x() - x), side) for side, x, still in
                             (('left', frame.left(), 'in'), ('right', frame.right(), 'out')) if edge != still)
        return side if distance <= 10 else ''

    # ---- pointer and keys
    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.item is None:
            super().mousePressEvent(event)
            return
        side = self._side_at(event.position())
        if side:
            self._keep()
            self._drag = (side, event.position().x(), self._value)
        event.accept()

    def mouseMoveEvent(self, event):
        self._aimed = event.globalPosition()
        if self.item is None:
            return
        if self._drag is None:
            side = self._side_at(event.position())
            if side != self._hover:
                self._hover = side
                self.update()
            over_number = self._pill().contains(event.position())
            self.setCursor(Qt.CursorShape.SizeHorCursor if side else
                           Qt.CursorShape.IBeamCursor if over_number else Qt.CursorShape.ArrowCursor)
            return
        side, x, before = self._drag
        change = (event.position().x() - x) / self._scale() * (1 if side == 'right' else -1)
        self._try(before + change * (2 if self.item['edge'] == 'seam' else 1))

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self._keep()
            self._fit()
            self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.item is not None and not self._side_at(event.position()):
            self._edit()
            event.accept()

    def leaveEvent(self, event):
        self._hover = ''
        self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        # A wheel that was scrolling the panel when the strip came under the pointer keeps scrolling it.
        here = self._aimed is not None and (event.globalPosition() - self._aimed).manhattanLength() <= 3
        delta = event.angleDelta().y() or event.angleDelta().x()        # Shift or Alt turns it sideways
        if self.item is None or not here or not delta or self._drag is not None:
            event.ignore()
            return
        self._turned += delta / 120
        notches = int(self._turned)
        if notches:
            self._turned -= notches
            self._nudge(notches * (10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1))
        event.accept()

    def event(self, event):
        # The page's own shortcuts use the arrows, digits and Enter too; with the focus here they are the strip's.
        if event.type() == QEvent.Type.ShortcutOverride and self.item is not None and (
                event.key() in self.KEYS or event.key() in self.ENTER or event.text().isdigit()
                or event.key() == Qt.Key.Key_Escape and self._drag is not None):
            event.accept()
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        key, modifiers = event.key(), event.modifiers()
        if self.item is None:
            super().keyPressEvent(event)
        elif key in self.KEYS:
            self._nudge(self.KEYS[key] * (10 if modifiers & Qt.KeyboardModifier.ShiftModifier else 1))
        elif key in self.ENTER:
            self._edit()
        elif event.text().isdigit() and not modifiers & Qt.KeyboardModifier.ControlModifier:
            self._edit(event.text())
        elif key == Qt.Key.Key_Escape and self._drag is not None:
            self._value, self._drag = self._drag[2], None
            self.live.emit(self._value)
            self.update()
        else:
            super().keyPressEvent(event)

    def _nudge(self, frames):
        self._try((round(self._value / self._step) + frames) * self._step)
        self._rest.start()

    def _try(self, value):
        value = whole(value, self._step, self._most)
        if value != self._value:
            self._value = value
            if self._drag is None:          # under a drag the scale stays: the side is where the pointer is
                self._follow()
            self.live.emit(value)
            self.update()

    def _keep(self):
        self._rest.stop()
        if self._value != self._kept:
            self._kept = self._value
            if self._drag is None:
                self._fit()
            self.committed.emit(self._value)
            self.update()

    # ---- typing
    def _edit(self, start=''):
        self._drag = None
        self._keep()
        self._close_editor()
        editor = self._editor = QLineEdit(self)
        editor.setObjectName('transitionLengthEdit')
        editor.setAlignment(Qt.AlignmentFlag.AlignCenter)
        editor.setFont(self._number_font())
        bind_text(editor, '过渡时长，秒；也可以写「30 帧」', property='accessibleName')
        box = self._pill()
        editor.setGeometry(round(max(0, min(box.center().x() - 46, self.width() - 92))), round(box.top() - 2), 92, 26)
        editor.setStyleSheet('QLineEdit { background: #16121a; color: #fff6e6; border: 1px solid #FFD98F; border-radius: 8px;'
                             ' padding: 0 6px; min-height: 0; }')
        editor.setText(start or f'{self._value / 1000:.2f}')
        if not start:
            editor.selectAll()
        editor.installEventFilter(self)
        editor.editingFinished.connect(self._typed)
        editor.show()
        editor.setFocus(Qt.FocusReason.OtherFocusReason)
        self.update()

    def eventFilter(self, watched, event):
        if (watched is self._editor and event.type() in (QEvent.Type.KeyPress, QEvent.Type.ShortcutOverride)
                and event.key() in (*self.ENTER, Qt.Key.Key_Escape)):
            event.accept()
            if event.type() == QEvent.Type.KeyPress:        # kept from the strip, where Enter opens the editor
                if event.key() in self.ENTER:
                    self._typed()
                else:
                    self._close_editor()
                    self.setFocus(Qt.FocusReason.OtherFocusReason)
            return True
        return super().eventFilter(watched, event)

    def _typed(self):
        if self._editor is None:
            return
        value, focused = typed(self._editor.text(), self._step), self._editor.hasFocus()
        self._close_editor()
        if focused:
            self.setFocus(Qt.FocusReason.OtherFocusReason)
        if value is not None:
            self._try(value)
            self._keep()

    def _close_editor(self):
        editor, self._editor = self._editor, None
        if editor is not None:
            editor.hide()
            editor.deleteLater()
            self.update()

    # ---- the picture
    def _clips(self):
        project, item = self.page.project, self.item
        tracks = project.video_tracks if item['media'] == 'video' else project.audio_tracks
        clips = {clip.id: clip for track in tracks if track.id == item['track_id'] for clip in track.clips}
        return clips.get(item.get('left_clip_id', '')), clips.get(item.get('right_clip_id', ''))

    def paintEvent(self, _event):
        if self.item is None or getattr(self.page, 'project', None) is None:
            return
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        film, cut = QRectF(0, LIP, self.width(), FILM), self._cut_x()
        shape = QPainterPath()
        shape.addRoundedRect(film, 7, 7)
        painter.save()
        painter.setClipPath(shape)
        painter.fillRect(film, QColor(14, 12, 16))
        left, right = self._clips()
        if left is not None:
            self._paint_side(painter, left, QRectF(0, film.top(), cut, FILM), ends=True)
        if right is not None:
            self._paint_side(painter, right, QRectF(cut, film.top(), self.width() - cut, FILM), ends=False)
        painter.fillRect(QRectF(round(cut) - 1, film.top(), 1, FILM), QColor(8, 6, 10, 210))
        painter.fillRect(QRectF(round(cut), film.top(), 1, FILM), QColor(255, 255, 255, 120))
        painter.restore()
        accent = QColor(COLOURS[self.item['media']])
        self._paint_frame(painter, accent)
        if self._editor is None:
            pill = self._pill()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(20, 16, 24, 226))
            painter.drawRoundedRect(pill, 11, 11)
            painter.setFont(self._number_font())
            painter.setPen(QColor('#fff6e6'))
            painter.drawText(pill, Qt.AlignmentFlag.AlignCenter, text(self._value, self._step))
        self._paint_ruler(painter, accent)
        if self.hasFocus() and self._editor is None:
            painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Highlight), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 7, 7)
        painter.end()

    def _paint_frame(self, painter, accent):
        frame, edge = self._frame(), self.item['edge']
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(accent.red(), accent.green(), accent.blue(), 52))
        painter.drawRoundedRect(frame, 6, 6)
        painter.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 170), 1.4))
        low, high = frame.bottom() - 3, frame.top() + 3
        painter.drawLine(QPointF(frame.left() + 3, high if edge == 'out' else low),
                         QPointF(frame.right() - 3, low if edge == 'out' else high))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(accent, 2))
        painter.drawRoundedRect(frame, 6, 6)
        held = self._drag[0] if self._drag else self._hover
        for side, x, still in (('left', frame.left(), 'in'), ('right', frame.right(), 'out')):
            if edge == still:
                continue
            grip = QRectF(x - 5, LIP + FILM / 2 - 15, 10, 30)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(accent.lighter(112) if held == side else accent)
            painter.drawRoundedRect(grip, 5, 5)
            painter.setPen(QPen(QColor(50, 36, 20), 1.2))
            for dx in (-1.6, 1.6):
                painter.drawLine(QPointF(x + dx, grip.top() + 9), QPointF(x + dx, grip.bottom() - 9))

    def _paint_side(self, painter, clip, area, *, ends):
        """The clip that ends (or begins) at the cut, from the cut outwards."""
        from .media_clip_folder import media_colors
        timeline, project = self.page.timeline, self.page.project
        asset = next((row for row in project.media_pool if row.asset_id == clip.asset_id), None)
        source = asset.canonical_source if asset is not None else ''
        colors = media_colors(timeline._timeline_palette(), source or clip.asset_id)
        length = max(1, clip.timeline_out_ms - clip.timeline_in_ms)
        wide = min(area.width(), length * self._scale())
        body = QRectF(area.right() - wide if ends else area.left(), area.top(), wide, area.height())
        rate = (clip.source_out_ms - clip.source_in_ms) / length

        def source_ms(x):
            away = (x - (area.right() if ends else area.left())) / self._scale() * rate
            at = (clip.source_out_ms if ends else clip.source_in_ms) + away
            return min(clip.source_out_ms - 1, max(clip.source_in_ms, at))
        painter.save()
        painter.setClipRect(body, Qt.ClipOperation.IntersectClip)
        if self.item['media'] == 'audio':
            painter.fillRect(body, colors.tint)
            self._paint_wave(painter, clip, source, body, source_ms, colors.ink)
        else:
            painter.fillRect(body, colors.base)
            cell = area.height() * 16 / 9
            for index in range(int(wide // cell) + 1):
                x = body.right() - (index + 1) * cell if ends else body.left() + index * cell
                # The frame beside the cut is the one at the cut; the others are from their middle.
                at = source_ms((body.right() if ends else body.left()) if index == 0 else x + cell / 2)
                picture = timeline._thumbnails.get(source, round(at), lod_ms=250) if source else None
                if picture is not None and not picture.isNull():
                    size = QRectF(picture.rect())
                    width = min(size.width(), size.height() * 16 / 9)
                    height = min(size.height(), size.width() * 9 / 16)
                    painter.drawPixmap(QRectF(x, area.top(), cell, area.height()), picture, QRectF(
                        (size.width() - width) / 2, (size.height() - height) / 2, width, height))
        painter.restore()

    def _paint_wave(self, painter, clip, source, body, source_ms, ink):
        timeline, middle = self.page.timeline, body.center().y()
        cache = timeline.waveform_cache_for_source(source, int(getattr(clip, 'stream_index', 0) or 0)) if source else None
        pairs = ()
        if cache is not None:
            try:
                _level, pairs = cache.read_window(round(source_ms(body.left())), round(source_ms(body.right())),
                                                  max(1, round(body.width())))
            except (OSError, ValueError):
                pass
        if not len(pairs):
            painter.fillRect(QRectF(body.left(), middle - .5, body.width(), 1), ink)
            return
        step = body.width() / len(pairs)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(ink)
        for index, (low, high) in enumerate(pairs):
            tall = max(1.0, (float(high) - float(low)) * body.height() * .46)
            painter.drawRect(QRectF(body.left() + index * step, middle - tall / 2, step, tall))

    def _paint_ruler(self, painter, accent):
        top, cut, scale = FILM + 2 * LIP + 3, self._cut_x(), self._scale()
        ink = self.palette().color(QPalette.ColorRole.WindowText)
        faint, words = QColor(ink), QColor(ink)
        faint.setAlpha(100)
        words.setAlpha(170)
        tick = next((value for value in TICKS if value * scale >= 34), TICKS[-1])
        painter.setPen(QPen(faint, 1))
        painter.drawLine(QPointF(0, top), QPointF(self.width(), top))
        font = QFont(self.font())
        font.setPixelSize(10)
        painter.setFont(font)
        metrics, taken = painter.fontMetrics(), []

        def label(x, said, colour):
            width = metrics.horizontalAdvance(said) + 6
            box = QRectF(min(max(0, x - width / 2), self.width() - width), top + 6, width, 14)
            if not any(box.intersects(other) for other in taken):
                taken.append(box)
                painter.setPen(colour)
                painter.drawText(box, Qt.AlignmentFlag.AlignCenter, said)
        label(cut, tr('切点') if self.item['edge'] == 'seam' else '0', words)
        mark = accent if ink.lightness() > 128 else ink       # yellow words are unreadable on a light panel
        for x in self._ends():
            if abs(x - cut) > 1 and 0 <= x <= self.width():
                label(x, f'{(x - cut) / scale / 1000:+.2f}'.replace('-', '−'), mark)
        for index in range(-int(cut / scale / tick * 2), int((self.width() - cut) / scale / tick * 2) + 1):
            x = cut + index * tick / 2 * scale
            painter.setPen(QPen(faint, 1))
            painter.drawLine(QPointF(x, top), QPointF(x, top + (5 if index % 2 == 0 else 3)))
            if index and index % 2 == 0:
                label(x, f'{index * tick / 2000:+g}'.replace('-', '−'), faint)


class TransitionLength(QWidget):
    """「持续时间」 with its strip; what both panels that show a transition use."""

    live = Signal(int)
    committed = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 2, 0, 0)
        outer.setSpacing(5)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        title = bind_text(QLabel(), '持续时间')
        title.setObjectName('transitionLengthTitle')
        row.addWidget(title)
        row.addStretch(1)
        self.hint = QLabel()
        self.hint.setObjectName('transitionLengthHint')
        row.addWidget(self.hint)
        outer.addLayout(row)
        self.strip = SeamStrip(self)
        outer.addWidget(self.strip)
        self.setFocusProxy(self.strip)
        self.strip.live.connect(self._said)
        self.strip.committed.connect(self.committed)
        self._thumbnails = None

    def value(self):
        return self.strip.value()

    def show_item(self, page, item):
        self.strip.show_item(page, item)
        thumbnails = getattr(getattr(page, 'timeline', None), '_thumbnails', None)
        if thumbnails is not None and thumbnails is not self._thumbnails:
            self._thumbnails = thumbnails
            thumbnails.updated.connect(self._frames_came)
        self._say()

    def _frames_came(self, _key):
        if self.strip.isVisible():
            self.strip.update()

    def show_live(self, value):
        self.strip.show_live(value)
        self._say()

    def _said(self, value):
        self._say()
        self.live.emit(value)

    def _say(self):
        if self.strip.item is not None and self.strip.at_most():
            bind_text(self.hint, '已到最长：片段或素材只够这么长')
        else:
            bind_text(self.hint, '拖两边，或在图上滚动滚轮')
