"""On-picture presentation of the bounded, public view of a generation event."""
from __future__ import annotations

import math
import re
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..design.ui_motion import reduced_motion, watch_motion
from ..i18n import bind_text, tr


def palette(values):
    # CSS and Qt disagree about the position of the alpha channel.
    result = []
    for item in values or ():
        if isinstance(item, str) and re.fullmatch(r'#[0-9a-fA-F]{3,4}|#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?', item):
            color = item[:4] if len(item) <= 5 else item[:7]
            result.append(QColor(color).name())
    return tuple(dict.fromkeys(result))[:6]


def prose(value):
    """Keep swatches as visual samples rather than literal CSS in the brief."""
    value = re.sub(r'#[a-fA-F0-9]{3,8}(?![a-fA-F0-9])', '', _line(value))
    value = re.sub(r'[(（]\s*[,、/，\s]*[）)]', '', value)
    value = re.sub(r'[\s，、,／/；;]+(?=[。！？，、；])', '', value)
    return value.strip(' ，、/／；')


def tags(values, title):
    return tuple(dict.fromkeys(term for item in values if 1 < len(term := prose(item)) <= 6
                               and term not in title))[:4]


def activity_label(activity):
    if activity.get('provider_state') == 'complete':
        return tr('已收到回复')
    if activity.get('output_chars'):
        return tr('已收到正文')
    if activity.get('transport_connected'):
        return tr('已连接')
    if activity.get('last_response_monotonic') is not None:
        return tr('已收到响应')
    return tr('等待响应')


def _line(value):
    return ' '.join(value.split()) if isinstance(value, str) else ''


def _ink(color, alpha):
    ink = QColor(color)
    ink.setAlpha(alpha)
    return ink


class GenerationStage(QWidget):
    """The film stays visible behind a lower-third design brief. No simulated percentages."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setObjectName('generationStage')
        self.timer = QTimer(self, interval=42)
        self.timer.timeout.connect(self._pulse)
        self.indicator = None
        self.content = None
        watch_motion(self._motion)
        self.hide()

    def _motion(self, *_):
        if self.isVisible() and not reduced_motion():
            self.timer.start()
        else:
            self.timer.stop()

    def showEvent(self, event):
        super().showEvent(event)
        self._motion()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def _pulse(self):
        if self.indicator is not None:
            self.update(self.indicator)

    def present(self, title, stage, text, summary, keywords, colors, theme):
        content = (title, stage, _line(text), _line(summary), tuple(keywords), colors, theme)
        if self.content != content:
            self.content = content
            self.setAccessibleName(' · '.join(str(v) for v in (stage, title, summary, text, *keywords, *colors) if v))
            self.update()

    def paintEvent(self, event):
        if not self.content:
            return
        from ..app.ui_zoom import px
        title, stage, text, summary, keywords, colors, theme = self.content
        w, h = self.width(), self.height()
        scale = min(px(1_000)/1_000, w/368, h/195)
        if scale <= 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        # The overlay is transparent outside the text column.
        p.scale(scale, scale)
        w, h = w/scale, h/scale
        pad = min(54., max(20., w*.063))
        width = min(680., w-2*pad)
        compact = h < 310
        title_px = round(min(42., max(23., w/20), h*.123))
        line_px = 21 if compact else 27
        ink = QColor(theme.accent).lighter(125)
        if ink.lightness() < 180:
            ink.setHsl(ink.hue(), ink.saturation(), 193)
        font = QFont(self.font())

        def face(size, bold=False):
            font.setPixelSize(int(size))
            font.setWeight(QFont.Bold if bold else QFont.Normal)
            p.setFont(font)

        def line(x, y, room, high, words, color):
            p.setPen(color)
            p.drawText(QRectF(x, y, room, high), Qt.AlignLeft | Qt.AlignVCenter,
                       p.fontMetrics().elidedText(words, Qt.ElideRight, max(1, int(room)-1)))

        def wrapped(value, count):
            result = []
            while value and len(result) < count:
                if len(result) == count-1:
                    result.append(value)
                    break
                # Bound work on long provider responses independently of the stream length.
                lo, hi = 1, min(len(value), 160)
                while lo < hi:
                    mid = (lo+hi+1)//2
                    if p.fontMetrics().horizontalAdvance(value[:mid]) <= width:
                        lo = mid
                    else:
                        hi = mid-1
                # Closing punctuation should stay attached to its last character.
                while 1 < lo < len(value) and value[lo] in '，。！？：；、】）》”’,.!?;:':
                    lo -= 1
                result.append(value[:lo])
                value = value[lo:].lstrip()
            return result

        face(14 if compact else 17)
        main = wrapped(text or summary, 1 if compact else 3)
        face(13 if compact else 15)
        extra = wrapped(tr('公开摘要')+'  ·  '+summary, 1 if compact else 2) if summary and text and summary != text else []
        footer = bool(colors or keywords)
        height = 28 + title_px*1.55 + (len(main)+len(extra))*line_px + (38 if footer else 0)
        if main:
            height += 6
        if extra:
            height += 5
        y = max(10., (h-height)*.61)
        y = min(y, h-height-8)
        face(14, True)
        self.indicator = QRectF(pad*scale-2, y*scale-2, 33*scale+4, 26*scale+4).toAlignedRect()
        p.setPen(Qt.NoPen)
        p.setBrush(ink)
        phase = time.monotonic()*6 if self.timer.isActive() else 0
        for i in range(5):
            size = 6 + (1+math.cos(phase-1.32*i))*6
            p.drawRoundedRect(QRectF(pad+i*6, y+12-size/2, 3.6, size), 1.8, 1.8)
        line(pad+39, y, width-39, 24, stage, ink)
        y += 28
        face(title_px, True)
        line(pad, y, width, title_px*1.55, title, QColor('#ffffff'))
        y += title_px*1.55
        for lines, size, alpha in ((main, 14 if compact else 17, 239), (extra, 13 if compact else 15, 201)):
            if lines:
                y += 5
                face(size)
                for item in lines:
                    line(pad, y, width, line_px, item, _ink('#ffffff', alpha))
                    y += line_px
        if footer:
            y += 13
            x = pad
            for color in colors:
                p.setBrush(QColor(color))
                p.setPen(QPen(_ink('#ffffff', 125), 1))
                p.drawRoundedRect(QRectF(x, y+2, 21, 21), 6, 6)
                x += 26
            if colors:
                x += 10
            face(13, True)
            line(x, y, width-(x-pad), 25, '   /   '.join(keywords), _ink('#ffffff', 222))
        p.end()


class LiveOutput(QFrame):
    """A plain-text tail. Pausing freezes the visible text, including any selection."""

    def __init__(self, parent):
        super().__init__(parent)
        self.key = None
        self.latest = ''
        self.writing = False
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(6)
        row = QHBoxLayout()
        column.addLayout(row)
        self.toggle, self.pause = QPushButton(), QPushButton()
        for button in (self.toggle, self.pause):
            button.setObjectName('railSmall')
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            row.addWidget(button)
        self.body = QPlainTextEdit()
        self.body.setObjectName('railDetailText')
        bind_text(self.body, '实时输出', property='accessibleName')
        self.body.setReadOnly(True)
        self.body.setFixedHeight(148)
        column.addWidget(self.body)
        self.toggle.toggled.connect(self._opened)
        self.pause.toggled.connect(self._pause)
        self.body.verticalScrollBar().valueChanged.connect(self._scrolled)
        self._opened(False)
        self._pause(False)

    def _opened(self, on):
        bind_text(self.toggle, '收起实时输出' if on else '实时输出')
        self.body.setVisible(on)
        self.pause.setVisible(on)
        if on:
            self._paint_latest()

    def _scrolled(self, value):
        if not self.writing and self.toggle.isChecked() and value < self.body.verticalScrollBar().maximum()-2:
            self.pause.setChecked(True)

    def _pause(self, on):
        bind_text(self.pause, '继续滚动' if on else '暂停滚动')
        if not on:
            self._paint_latest()

    def feed(self, key, raw):
        self.latest = raw[-4096:] if isinstance(raw, str) else ''
        if self.key != key or self.latest == '[已隐藏]':
            self.key = key
            self.body.clear()
            self.pause.setChecked(False)
        if self.toggle.isChecked() and not self.pause.isChecked():
            self._paint_latest()

    def _paint_latest(self):
        if self.pause.isChecked():
            return
        value = self.latest or tr('还没有收到正文。')
        self.writing = True
        try:
            if value != self.body.toPlainText():
                self.body.setPlainText(value)
            bar = self.body.verticalScrollBar()
            bar.setValue(bar.maximum())
        finally:
            self.writing = False
