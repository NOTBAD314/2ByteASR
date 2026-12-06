"""The bar above the 动效 cards that tells what a card does (2026-12-04, user's pick C).

User (2026-12-04): the cards of 字幕动效 / 画面效果 / 过渡 should look harmonious, make the point
of each clear, its description readable and its name prominent; of three drafts the user picked
C: compact cards with the name only, and a bar above them that tells, in large type, the card
under the pointer — its name (with the English name, if any), one plain sentence, and where it
belongs (「入场 · 基础」, 「过渡 · 运镜转场」). With nothing under the pointer it tells the chosen
card, or invites to point at one.

``CardInfo`` is the bar. ``StickyCardInfo`` keeps it over a placeholder in a scrolled column
and pinned to the top of the view once the placeholder scrolls past (the 字幕动效 page scrolls
its parameters, chips and cards together; the 画面效果 list scrolls by itself under its bar).
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QGridLayout, QLabel, QSizePolicy

HEIGHT = 58
STRIPE = 4
INVITE = '指到卡片上，这里会说明它的效果'


def _theme():
    from .theme_manager import theme_key
    from .ui_theme import theme_definition
    return theme_definition(theme_key())


class CardInfo(QFrame):
    """Name, English name and tag on the first line; the sentence on the second."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('cardInfo')
        self.setFixedHeight(HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        grid = QGridLayout(self)
        grid.setContentsMargins(STRIPE + 11, 7, 10, 7)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(1)
        self.name = QLabel(self)
        self.name.setObjectName('cardInfoName')
        self.english = QLabel(self)
        self.english.setObjectName('cardInfoEnglish')
        self.english.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.english.setMinimumWidth(1)
        self.tag = QLabel(self)
        self.tag.setObjectName('cardInfoTag')
        self.tag.setFixedHeight(20)
        self.text = QLabel(self)
        self.text.setObjectName('cardInfoText')
        self.text.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.text.setMinimumWidth(1)
        grid.addWidget(self.name, 0, 0)
        grid.addWidget(self.english, 0, 1, Qt.AlignmentFlag.AlignBottom)
        grid.addWidget(self.tag, 0, 2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        grid.addWidget(self.text, 1, 0, 1, 3)
        grid.setColumnStretch(1, 1)
        self._sentence = ''
        self.shown = None                    # what the bar tells now (callers and checks)
        self.refresh_theme()
        self.invite()

    def refresh_theme(self):
        t = _theme()
        self._theme = t
        # Each label's own sheet: the panels' sheets style every QLabel and must not win here.
        self.name.setStyleSheet(f'color: {t.text}; font-size: 16px; font-weight: 700; background: transparent;')
        self.english.setStyleSheet(f'color: {t.text_muted}; font-size: 11px; font-weight: 500;'
                                   f' background: transparent; padding-bottom: 2px;')
        self.tag.setStyleSheet(f'color: {t.text_muted}; font-size: 11px; font-weight: 600; background: {self._chip(t)};'
                               f' border: 0; border-radius: 10px; padding: 0 9px;')
        self._style_sentence()
        self.update()

    def _style_sentence(self):
        t = self._theme
        color = t.text_muted if self.text.property('invite') else t.text_secondary
        self.text.setStyleSheet(f'color: {color}; font-size: 13px; background: transparent;')

    @staticmethod
    def _chip(t):
        from .ui_theme import blend_hex
        return blend_hex(t.panel, t.text, .07)

    def show_card(self, name, english='', sentence='', tag='', key=None):
        """Tell this card (``key`` is kept as ``shown`` for callers and checks)."""
        self.shown = key
        self.name.setText(str(name or ''))
        self.name.setVisible(bool(name))
        self.english.setText(str(english or ''))
        self.english.setVisible(bool(english))
        self.tag.setText(str(tag or ''))
        self.tag.setVisible(bool(tag))
        self._set_sentence(str(sentence or ''), invite=False)

    def invite(self, text=INVITE):
        """Nothing to tell: ask to point at a card."""
        self.shown = None
        self.name.clear()
        self.name.hide()
        self.english.clear()
        self.english.hide()
        self.tag.clear()
        self.tag.hide()
        self._set_sentence(text, invite=True)

    def _set_sentence(self, sentence, invite):
        self._sentence = sentence
        if bool(self.text.property('invite')) != invite:
            self.text.setProperty('invite', invite)
            self._style_sentence()
        self.setToolTip(sentence if not invite else '')
        self._elide()

    def sentence(self):
        return self._sentence

    def _elide(self):
        width = max(20, self.text.width() or (self.width() - STRIPE - 21))
        self.text.setText(self.text.fontMetrics().elidedText(self._sentence, Qt.TextElideMode.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._elide)

    def paintEvent(self, event):
        t = self._theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        path = QPainterPath()
        path.addRoundedRect(box, 10, 10)
        painter.fillPath(path, QColor(t.surface))
        painter.save()
        painter.setClipPath(path)
        painter.fillRect(QRectF(0, 0, STRIPE, self.height()), QColor(t.accent))
        painter.restore()
        painter.setPen(QPen(QColor(t.border), 1))
        painter.drawPath(path)


class StickyCardInfo(QObject):
    """Keeps ``info`` over the placeholder ``follow()`` names, inside ``scroll``'s view, and
    pinned to the view's top once the placeholder has scrolled above it."""

    def __init__(self, scroll, info):
        super().__init__(info)
        self.scroll, self.info, self.slot = scroll, info, None
        info.setParent(scroll.viewport())
        scroll.verticalScrollBar().valueChanged.connect(self.place)
        scroll.viewport().installEventFilter(self)
        self._watched = []
        self._pending = False

    def follow(self, slot):
        if slot is self.slot:
            self.later()
            return
        self.slot = slot
        for widget in self._watched:
            try:
                widget.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watched = []
        widget = slot
        content = self.scroll.widget()
        while widget is not None and widget is not self.scroll.viewport():
            widget.installEventFilter(self)
            self._watched.append(widget)
            if widget is content:
                break
            widget = widget.parentWidget()
        self.later()

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide,
                            QEvent.Type.LayoutRequest):
            self.later()
        return False

    def later(self):
        if not self._pending:
            self._pending = True
            QTimer.singleShot(0, self, self.place)

    @property
    def pinned(self):
        """The placeholder has scrolled above the view: the bar holds at the view's top."""
        return (self.slot is not None and self.info.isVisible()
                and self.slot.mapTo(self.scroll.viewport(), QPoint(0, 0)).y() < 0)

    def place(self, *_):
        self._pending = False
        slot = self.slot
        if slot is None or not slot.isVisibleTo(self.scroll.widget()):
            self.info.hide()
            return
        top_left = slot.mapTo(self.scroll.viewport(), QPoint(0, 0))
        self.info.setGeometry(top_left.x(), max(0, top_left.y()), slot.width(), slot.height())
        self.info.show()
        self.info.raise_()


__all__ = ['CardInfo', 'HEIGHT', 'INVITE', 'StickyCardInfo']
