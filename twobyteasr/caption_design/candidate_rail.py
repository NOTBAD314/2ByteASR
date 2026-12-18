"""The right side of the caption candidate window: small cards for the design, its movement and what to change.

「想改哪里」 is the loudest thing here after the main button: 兔白 (the app's own picture of her) sits on its edge,
offers a few changes that fit this very candidate, and a click writes one as a sentence into the input, where it
can still be edited. Records, source and technical text open over the column.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy,
                               QStackedWidget, QToolButton, QVBoxLayout, QWidget)

from ..design.soft_widgets import WrapLayout
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr
from . import candidate_advice as advice
from .candidate_words import STEPS

TONE_ICONS = {'ready': 'fa5s.check', 'busy': 'fa5s.magic', 'failed': 'fa5s.exclamation', 'idle': 'fa5s.pause'}
ABOUT_LINES = 3
SCOPES = {'': '写一句，或点上面的建议', advice.LOOK: '只改外观，动作照旧', advice.MOVE: '只改动作和位置，配色字体照旧',
          advice.BOTH: '重写这一稿，没提到的尽量不动'}


def _px(value):
    from ..app.ui_zoom import px
    return px(value)


def _icon(name, colour, size=12):
    """One painted icon for a label or button of the column."""
    from ..design.themed_icons import colored_icon
    return colored_icon(name, colour).pixmap(QSize(_px(size), _px(size)))


def _repolish(widget):
    widget.style().unpolish(widget)
    widget.style().polish(widget)


class ElidedLabel(QLabel):
    """One line that shortens instead of widening its column; the tooltip has all of it."""

    def set_words(self, words):
        if self.text() != words:
            self.setText(words)
            self.setToolTip(words)

    def minimumSizeHint(self):
        return QSize(_px(40), super().minimumSizeHint().height())

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        painter.setFont(self.font())
        rect = self.contentsRect()
        painter.drawText(rect, Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self.text(), Qt.ElideRight, rect.width()))


class Badge(QFrame):
    """「能用」, 「制作中」, 「没做完」: an icon and a word on a soft pill of the state's colour."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('railBadge')
        row = QHBoxLayout(self)
        row.setContentsMargins(9, 0, 11, 0)
        row.setSpacing(6)
        self.icon, self.text = QLabel(), QLabel()
        self.text.setObjectName('railBadgeText')
        row.addWidget(self.icon)
        row.addWidget(self.text)
        self.setFixedHeight(24)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.tone = ''

    def show_state(self, tone, words, theme):
        self.text.setText(words)
        if self.tone != tone:
            self.tone = tone
            for widget in (self, self.text):
                widget.setProperty('tone', tone)
                _repolish(widget)
        self.icon.setPixmap(_icon(TONE_ICONS[tone], tone_ink(theme, tone), 10))


def tone_ink(theme, tone) -> str:
    return {'ready': theme.success, 'busy': theme.accent_text, 'failed': theme.danger}.get(tone, theme.text_secondary)


class Swatches(QWidget):
    """The candidate's real colours as overlapping dots; the tooltip names them."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colours, self.rim = (), '#252028'
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)

    def set_colours(self, colours, rim):
        self.colours, self.rim = tuple(colours), rim
        self.setToolTip(tr('这一稿用的颜色：{colours}', colours='、'.join(tr(advice.colour_name(c)) for c in colours)) if colours else '')
        self.setVisible(bool(colours))
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(_px(20+14*max(0, len(self.colours)-1)), _px(20))

    def paintEvent(self, _event):
        painter = QPainter(self)
        paint_dots(painter, self.colours, QPointF(0, 0), _px(20), _px(14), QColor(self.rim))


def paint_dots(painter, colours, at, side, step, rim):
    painter.setRenderHint(QPainter.Antialiasing)
    for index, colour in enumerate(colours):
        rect = QRectF(at.x()+index*step, at.y(), side, side)
        painter.setPen(Qt.NoPen)
        painter.setBrush(rim)
        painter.drawEllipse(rect)
        painter.setBrush(QColor(colour))
        painter.setPen(QPen(QColor(255, 255, 255, 60) if advice.luminance(colour) < .5 else QColor(0, 0, 0, 40), 1))
        painter.drawEllipse(rect.adjusted(1.8, 1.8, -1.8, -1.8))


class MoveButton(QAbstractButton):
    """入场, 停留 or 退场: click to see only that part, again and again. The part on show fills along its foot."""

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(62)
        bind_text(self, name)
        self.note, self.seconds, self.progress, self.running, self.theme, self.peers = '', '', 0., False, None, (self,)

    def _name_room(self):
        """(font of the name, whether it fits beside the round play sign)."""
        from ..design.typography import heavy_font
        bold = heavy_font(QFont(self.font()))
        bold.setPixelSize(_px(13))
        return bold, QFontMetrics(bold).horizontalAdvance(self.text()) <= self.width()-_px(48)

    def describe(self, note, seconds):
        self.note, self.seconds = note, seconds
        words = f'{self.text()} · {note}' if note else self.text()
        self.setAccessibleName(words)
        self.setToolTip(words+'\n'+tr('点一下只反复播这一段，再点一下播完整的'))
        self.update()

    def set_progress(self, value, running):
        if (self.progress, self.running) != (value, running):
            self.progress, self.running = value, running
            self.update()

    def event(self, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def paintEvent(self, _event):
        theme = self.theme
        if theme is None:
            return
        from ..design.ui_theme import blend_hex
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1 if self.isEnabled() else .45)
        on, over, down = self.isChecked(), self.underMouse() and self.isEnabled(), self.isDown()
        ground = theme.accent_soft if on else theme.surface_elevated
        ground = blend_hex(ground, theme.accent, .22) if down else blend_hex(ground, theme.accent, .1) if over else ground
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(rect, _px(13), _px(13))
        painter.fillPath(path, QColor(ground))
        if on:
            painter.save()
            painter.setClipPath(path)
            painter.fillRect(QRectF(rect.x(), rect.bottom()-_px(5), rect.width(), _px(5)), QColor(blend_hex(ground, theme.accent, .35)))
            painter.fillRect(QRectF(rect.x(), rect.bottom()-_px(5), rect.width()*self.progress, _px(5)), QColor(theme.accent_text))
            painter.restore()
        edge = theme.focus if self.hasFocus() and not on and not over else theme.accent_text if on or over else theme.border_strong
        painter.setPen(QPen(QColor(edge), 2 if on else 1.5))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)
        pad, line = _px(10), _px(20)
        disc = QRectF(rect.x()+pad, rect.y()+_px(8), line, line)
        painter.setPen(Qt.NoPen)
        centre, unit, signed = disc.center(), line/20, all(peer._name_room()[1] for peer in self.peers)
        if signed:
            painter.setBrush(QColor(theme.accent if on else blend_hex(theme.surface_elevated, theme.accent, .3)))
            painter.drawEllipse(disc)
            painter.setBrush(QColor((theme.text_on_accent or '#ffffff') if on else theme.accent_text))
        if not signed:                      # 「Entrance」 in a narrow window: the whole width for the words, in all three
            disc.setRight(rect.x()+pad-_px(6))
        elif on and self.running:
            for x in (-3.2, .9):
                painter.drawRoundedRect(QRectF(centre.x()+x*unit, centre.y()-3.8*unit, 2.3*unit, 7.6*unit), unit*.6, unit*.6)
        else:
            play = QPainterPath(QPointF(centre.x()-2.6*unit, centre.y()-4.2*unit))
            play.lineTo(centre.x()+4.4*unit, centre.y())
            play.lineTo(centre.x()-2.6*unit, centre.y()+4.2*unit)
            play.closeSubpath()
            painter.drawPath(play)
        small = QFont(self.font())
        small.setPixelSize(_px(11))
        painter.setFont(small)
        painter.setPen(QColor(theme.text_muted))
        head = QRectF(disc.right()+_px(6), disc.y(), rect.right()-pad-disc.right()-_px(4), line)
        wide = painter.fontMetrics().horizontalAdvance(self.seconds)
        painter.setFont(self._name_room()[0])
        room = painter.fontMetrics().horizontalAdvance(self.text())
        painter.setPen(QColor(theme.text))
        painter.drawText(head, Qt.AlignVCenter, self.text())
        painter.setFont(small)
        if room+wide+_px(4) <= head.width():
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(head, Qt.AlignVCenter | Qt.AlignRight, self.seconds)
        painter.setPen(QColor(theme.text_secondary))
        note = QRectF(rect.x()+pad, disc.bottom()+_px(4), rect.width()-2*pad, _px(17))
        painter.drawText(note, Qt.AlignVCenter, painter.fontMetrics().elidedText(self.note, Qt.ElideRight, int(note.width())))


class StepsCard(QFrame):
    """What is being done for this candidate now, with 兔白 on its edge as on the change box."""

    def __init__(self, names, parent=None):
        super().__init__(parent)
        self.setObjectName('changeBox')
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 14)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.addSpacing(54)
        title = bind_text(QLabel(), '做到哪了')
        title.setObjectName('changeTitle')
        head.addWidget(title, 1)
        self.spent = QLabel()
        self.spent.setObjectName('railAside')
        head.addWidget(self.spent)
        column.addLayout(head)
        self.rows = _Steps(names)
        column.addWidget(self.rows)
        self.about = QLabel()
        self.about.setObjectName('changeScope')
        self.about.setWordWrap(True)
        bind_text(self.about, '看别的候选、关掉窗口都行，做好会留着。')
        column.addWidget(self.about)
        from .generation_stage import LiveOutput
        self.stream = LiveOutput(self)
        column.addWidget(self.stream)
        self.stream.toggle.toggled.connect(self._reveal_stream)

    def _reveal_stream(self, expanded):
        if expanded:
            from PySide6.QtCore import QTimer
            def reveal():
                host = self.parentWidget()
                while host is not None and not isinstance(host, QScrollArea):
                    host = host.parentWidget()
                if host is not None:
                    host.ensureWidgetVisible(self.stream, 0, 8)
            QTimer.singleShot(0, self, reveal)

    def show_step(self, step, spent, theme, names=STEPS):
        if self.rows.names != names:
            self.rows.names = names
            self.rows.setFixedHeight(self.rows.HIGH * len(names))
            self.rows.update()
        self.rows.setAccessibleName(tr(names[step]))
        if self.spent.text() != spent:
            self.spent.setText(spent)
        self.rows.show_step(step, theme)


class _Steps(QWidget):
    HIGH = 32

    def __init__(self, names):
        super().__init__()
        self.names, self.step, self.theme = names, 0, None
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(self.HIGH*len(names))

    def show_step(self, step, theme):
        if (self.step, self.theme) != (step, theme):
            self.step, self.theme = step, theme
            self.update()

    def paintEvent(self, _event):
        theme = self.theme
        if theme is None:
            return
        from ..design.typography import heavy_font
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        high, side = self.height()/len(self.names), _px(20)
        plain = QFont(self.font())
        plain.setPixelSize(_px(13.5))
        heavy = heavy_font(QFont(plain))
        for index, name in enumerate(self.names):
            done, now = index < self.step, index == self.step
            disc = QRectF(_px(4), index*high+(high-side)/2, side, side)
            if index:                           # the thread between the steps
                painter.setPen(QPen(QColor(theme.accent_text if done or now else theme.border_strong), 2))
                painter.drawLine(QPointF(disc.center().x(), disc.top()-(high-side)), QPointF(disc.center().x(), disc.top()))
            painter.setPen(QPen(QColor(theme.accent_text if done or now else theme.border_strong), 2))
            painter.setBrush(QColor(theme.accent) if now else QColor(theme.accent_soft) if done else QColor(theme.surface_elevated))
            painter.drawEllipse(disc.adjusted(1, 1, -1, -1))
            if done:
                icon = _icon('fa5s.check', theme.accent_text, 9)
                painter.drawPixmap(QPointF(disc.center().x()-_px(9)/2, disc.center().y()-_px(9)/2), icon)
            elif now:
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(theme.text_on_accent or '#ffffff'))
                painter.drawEllipse(disc.center(), _px(3), _px(3))
            painter.setFont(heavy if now else plain)
            painter.setPen(QColor(theme.text if now else theme.text_secondary if done else theme.text_muted))
            painter.drawText(QRectF(disc.right()+_px(10), index*high, self.width(), high), Qt.AlignVCenter, tr(name))


class SuggestionChip(QPushButton):
    """One thing that could be changed. On while its sentence is in the input."""

    def __init__(self, suggestion, theme, parent=None):
        super().__init__(parent)
        self.suggestion = suggestion
        self.setObjectName('changeChip')
        self.setCheckable(True)
        self.setAutoDefault(False)
        self.setCursor(Qt.PointingHandCursor)
        self.setText(suggestion.label)
        self.setToolTip(suggestion.sentence)
        if suggestion.colours:
            side, step = _px(14), _px(9)
            ratio = self.devicePixelRatioF()
            width = side+step*(len(suggestion.colours)-1)+_px(3)
            picture = QPixmap(round(width*ratio), round(side*ratio))
            picture.setDevicePixelRatio(ratio)
            picture.fill(Qt.transparent)
            painter = QPainter(picture)
            paint_dots(painter, suggestion.colours, QPointF(0, 0), side, step, QColor(theme.surface_elevated))
            painter.end()
            self.setIcon(QIcon(picture))
            self.setIconSize(QSize(width, side))
        elif suggestion.icon:
            from ..design.themed_icons import colored_icon
            self.setIcon(colored_icon(suggestion.icon, theme.accent_text))
            self.setIconSize(QSize(_px(17), _px(12)))


class _ChangeText(QPlainTextEdit):
    focused = Signal(bool)
    sent = Signal()

    def focusInEvent(self, event):
        super().focusInEvent(event)
        self.focused.emit(True)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.focused.emit(False)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
            self.sent.emit()
        elif event.key() == Qt.Key_Escape:
            self.clearFocus()               # the first Esc leaves the input, only the next one closes the window
        else:
            super().keyPressEvent(event)


class ChangeBox(QFrame):
    """「想改哪里」. ``sent(text, redo)``: redo is True in 「换个方向重做」."""
    sent = Signal(str, bool)
    redo_wanted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('changeBox')
        self.theme, self.found, self.turn, self.redo, self.waiting, self.concept = None, [], 0, False, '', {}
        column = QVBoxLayout(self)
        column.setContentsMargins(14, 12, 14, 14)
        column.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addSpacing(54)                 # 兔白 sits here, over the card's edge (``CandidateRail`` places her)
        self.title = QLabel()
        self.title.setObjectName('changeTitle')
        self.title.setMinimumWidth(1)       # may shrink, so that ``resizeEvent`` gets to choose the short words
        head.addWidget(self.title, 1)
        self.next_button = QPushButton()
        self.next_button.setObjectName('changeNext')
        self.next_button.setAutoDefault(False)
        self.next_button.setCursor(Qt.PointingHandCursor)
        bind_text(self.next_button, '换一批')
        install_themed_icon(self.next_button, 'fa5s.random', 'accent')
        self.next_button.setIconSize(QSize(16, 12))      # wider than the icon: room before the words
        self.next_button.clicked.connect(self._turn)
        head.addWidget(self.next_button)
        column.addLayout(head)
        self.chips = QWidget()
        self.chips_row = WrapLayout(self.chips, spacing=7, fill=False)
        column.addWidget(self.chips)
        self.field = QFrame()
        self.field.setObjectName('changeField')
        inside = QVBoxLayout(self.field)
        inside.setContentsMargins(11, 8, 9, 9)
        inside.setSpacing(6)
        self.text = _ChangeText()
        self.text.setObjectName('changeText')
        self.text.setFrameShape(QFrame.NoFrame)
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(70)
        self.text.viewport().setAutoFillBackground(False)
        bind_text(self.text, '想改的地方写给 AI', property='accessibleName')
        self.text.textChanged.connect(self._typed)
        self.text.focused.connect(self._focused)
        self.text.sent.connect(self._send)
        inside.addWidget(self.text)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.scope = QLabel()
        self.scope.setObjectName('changeScope')
        self.scope.setWordWrap(True)
        foot.addWidget(self.scope, 1)
        self.send_button = QPushButton()
        self.send_button.setObjectName('changeSend')
        self.send_button.setAutoDefault(False)
        self.send_button.setCursor(Qt.PointingHandCursor)
        install_themed_icon(self.send_button, 'fa5s.magic', 'on_accent')
        self.send_button.setIconSize(QSize(18, 13))
        self.send_button.clicked.connect(self._send)
        foot.addWidget(self.send_button, 0, Qt.AlignBottom)
        inside.addLayout(foot)
        column.addWidget(self.field)
        self.redo_button = QPushButton()
        self.redo_button.setObjectName('changeRedo')
        self.redo_button.setAutoDefault(False)
        self.redo_button.setCursor(Qt.PointingHandCursor)
        self.redo_button.setIconSize(QSize(18, 12))
        self.redo_button.clicked.connect(self._other_way)
        column.addWidget(self.redo_button)

    # ---- what is offered
    def show_concept(self, concept, text, *, redo, theme):
        """Another candidate, another version of it, or another theme: its own suggestions and unsent words."""
        self.theme, self.concept, self.redo = theme, concept, redo
        self.found, self.turn = [] if redo else advice.suggestions(concept), 0
        self._name_title()
        bind_text(self.text, '例如：不要木牌了，改成水晶做的字；字还是放中间' if redo else '例如：描边换成金色，动作别动', property='placeholderText')
        bind_text(self.send_button, '重做这一稿' if redo else '改这一稿')
        bind_text(self.send_button, '用一次 AI；别的候选不动，原来这稿留到新的做好为止（Ctrl+Enter）', property='toolTip')
        bind_text(self.redo_button, '不重做了，只改一点' if redo else '换个方向重做…')
        install_themed_icon(self.redo_button, 'fa5s.undo' if redo else 'fa5s.sync-alt', 'muted')
        self.redo_button.setVisible(bool(concept.get('authored_theme')) or not redo)
        if self.text.toPlainText() != text:
            self.text.setPlainText(text)
        self._fill()
        self._typed()

    def _name_title(self):
        whole = '换成什么样？写写看' if self.redo else '想改哪里？点一下就写好' if self.found else '想改哪里？写给 AI'
        fits = self.title.fontMetrics().horizontalAdvance(tr(whole)) <= self.title.width()       # 「换一批」 stands beside it
        bind_text(self.title, whole if fits or self.redo else '想改哪里？')

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._name_title()

    def _fill(self):
        while self.chips_row.count():
            old = self.chips_row.takeAt(0).widget()
            old.hide()
            old.deleteLater()
        for suggestion in advice.batch(self.found, self.turn):
            chip = SuggestionChip(suggestion, self.theme)
            chip.clicked.connect(lambda _checked=False, chosen=chip: self._pick(chosen))
            self.chips_row.addWidget(chip)
            chip.show()
        self.chips.setVisible(bool(self.found))
        self.next_button.setVisible(len(self.found) > advice.BATCH)
        self.chips.updateGeometry()
        self._mark()

    def _turn(self):
        self.turn += 1
        self._fill()

    def _mark(self):
        text = self.text.toPlainText()
        for index in range(self.chips_row.count()):
            chip = self.chips_row.itemAt(index).widget()
            chip.setChecked(chip.suggestion.sentence in text)

    def _pick(self, chip):
        """Write the sentence, or take it out again while it is still as it was written."""
        text, sentence = self.text.toPlainText(), chip.suggestion.sentence
        if sentence in text:
            kept = '\n'.join(line for line in text.replace(sentence, '').split('\n') if line.strip())
        else:
            kept = (text.rstrip()+'\n' if text.strip() else '')+sentence
        cursor = self.text.textCursor()         # through the cursor, so Ctrl+Z brings the words back
        cursor.select(cursor.SelectionType.Document)
        cursor.insertText(kept)
        self.text.setTextCursor(cursor)
        self.text.setFocus(Qt.OtherFocusReason)

    # ---- the input
    def set_waiting(self, reason):
        if reason != self.waiting:
            self.waiting = reason
            self._typed()

    def _typed(self):
        text = self.text.toPlainText()
        scope = '' if not text.strip() else advice.BOTH if self.redo else advice.effective_scope(self.concept, text)
        words = self.waiting or ('整稿重新设计，写了要留的会留' if self.redo and scope else SCOPES[scope])
        if self.redo and not scope and not self.waiting:
            words = '写写要改什么、要留什么'
        bind_text(self.scope, words)
        self.send_button.setEnabled(bool(scope) and not self.waiting)
        self._mark()

    def _focused(self, on):
        self.field.setProperty('active', on)
        _repolish(self.field)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.field.property('active') and self.theme is not None:       # a soft ring around the input in use
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            ring = QColor(self.theme.accent)
            ring.setAlpha(70)
            painter.setPen(QPen(ring, _px(4)))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(QRectF(self.field.geometry()).adjusted(-2, -2, 2, 2), _px(15), _px(15))

    def _send(self):
        if self.send_button.isEnabled():
            self.sent.emit(self.text.toPlainText().strip(), self.redo)

    def _other_way(self):
        self.redo_wanted.emit()


class OptionRow(QAbstractButton):
    """One way on for a candidate that is not finished: what it does, and whether it uses the AI."""

    def __init__(self, mode, icon, name, cost, text, parent=None):
        super().__init__(parent)
        self.mode, self.icon_name, self.theme, self.best = mode, icon, None, False
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(62)
        self.cost, self.about = tr(cost), tr(text)
        bind_text(self, name)
        self.setAccessibleName(f'{tr(name)} · {self.cost}')
        self.setToolTip(self.about)

    def mark_best(self, best):
        if self.best != best:
            self.best = best
            self.update()

    def event(self, event):
        if event.type() in (QEvent.Type.Enter, QEvent.Type.Leave):
            self.update()
        return super().event(event)

    def paintEvent(self, _event):
        theme = self.theme
        if theme is None:
            return
        from ..design.typography import heavy_font
        from ..design.ui_theme import blend_hex
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1 if self.isEnabled() else .45)
        ground = theme.accent_soft if self.best else theme.surface_elevated
        over = self.underMouse() and self.isEnabled()
        ground = blend_hex(ground, theme.accent, .22) if self.isDown() else blend_hex(ground, theme.accent, .1) if over else ground
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.accent_text if self.best or over else theme.focus if self.hasFocus() else theme.border_strong), 2 if self.best else 1.5))
        painter.setBrush(QColor(ground))
        painter.drawRoundedRect(rect, _px(13), _px(13))
        pad = _px(12)
        icon = _icon(self.icon_name, theme.accent_text, 13)
        painter.drawPixmap(QPointF(rect.x()+pad, rect.y()+_px(12)), icon)
        head = QRectF(rect.x()+pad+_px(23), rect.y()+_px(8), rect.width()-2*pad-_px(23), _px(21))
        font = heavy_font(QFont(self.font()))
        font.setPixelSize(_px(13.5))
        small = QFont(self.font())
        small.setPixelSize(_px(12))
        painter.setFont(font)
        painter.setPen(QColor(theme.text))
        room = int(head.width()-QFontMetrics(small).horizontalAdvance(self.cost)-_px(8))
        painter.drawText(head, Qt.AlignVCenter, painter.fontMetrics().elidedText(self.text(), Qt.ElideRight, room))
        painter.setFont(small)
        painter.setPen(QColor(theme.text_secondary))
        painter.drawText(head, Qt.AlignVCenter | Qt.AlignRight, self.cost)
        line = QRectF(head.x(), head.bottom()+_px(1), head.width(), _px(20))
        painter.drawText(line, Qt.AlignVCenter, painter.fontMetrics().elidedText(self.about, Qt.ElideRight, int(line.width())))


def card(title='', side=''):
    """(frame, its column, the small text at the right of its heading)."""
    frame = QFrame()
    frame.setObjectName('railCard')
    column = QVBoxLayout(frame)
    column.setContentsMargins(14, 12, 14, 14)
    column.setSpacing(9)
    aside = QLabel()
    if title:
        row = QHBoxLayout()
        heading = bind_text(QLabel(), title)
        heading.setObjectName('railHeading')
        aside.setObjectName('railAside')
        bind_text(aside, side)
        row.addWidget(heading)
        row.addStretch(1)
        row.addWidget(aside)
        column.addLayout(row)
    return frame, column, aside


class CandidateRail(QFrame):
    """Design, movement, change box or ways on, rare things, and the main button that never scrolls away."""
    DETAILS = ('设计说明', '动效', '生成记录', '源码与诊断')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('candidateRail')
        self.setMinimumWidth(320)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.pages.addWidget(self._build_cards())
        self.pages.addWidget(self._build_details())
        foot = QWidget()
        foot.setObjectName('railFoot')
        column = QVBoxLayout(foot)
        column.setContentsMargins(16, 10, 16, 12)
        column.setSpacing(6)
        self.feedback = QLabel()
        self.feedback.setObjectName('railFeedback')
        self.feedback.setWordWrap(True)
        self.feedback.hide()
        column.addWidget(self.feedback)
        self.primary = QPushButton()
        self.primary.setObjectName('railPrimary')
        self.primary.setAutoDefault(False)
        self.primary.setCursor(Qt.PointingHandCursor)
        column.addWidget(self.primary)
        self.later = QPushButton()
        self.later.setObjectName('railLater')
        self.later.setAutoDefault(False)
        self.later.setCursor(Qt.PointingHandCursor)
        column.addWidget(self.later, 0, Qt.AlignHCenter)
        outer.addWidget(foot)

    def _build_cards(self):
        self.scroll = QScrollArea()
        self.scroll.setObjectName('railScroll')
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName('railBody')
        column = self.body_column = QVBoxLayout(body)
        column.setContentsMargins(16, 16, 16, 4)
        column.setSpacing(12)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._mind_scroll_bar)
        self.design_card, inside, _aside = card()
        row = QHBoxLayout()
        row.setSpacing(9)
        self.name = ElidedLabel()
        self.name.setObjectName('railName')
        self.name.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Preferred)
        row.addWidget(self.name)
        self.badge = Badge()
        row.addWidget(self.badge, 0, Qt.AlignVCenter)
        row.addStretch(1)
        self.swatches = Swatches()
        row.addWidget(self.swatches, 0, Qt.AlignVCenter)
        inside.addLayout(row)
        self.about = QLabel()
        self.about.setObjectName('railAbout')
        self.about.setWordWrap(True)
        self.about.setAlignment(Qt.AlignTop)
        self.about.setTextFormat(Qt.RichText)
        self.about.linkActivated.connect(lambda _link: self.open_detail('设计说明'))
        inside.addWidget(self.about)
        self.notes = QLabel()
        self.notes.setObjectName('railNotes')
        self.notes.setWordWrap(True)
        self.notes.hide()
        inside.addWidget(self.notes)
        column.addWidget(self.design_card)

        self.move_card, inside, self.move_aside = card('怎么动', '点一下，只播这一段')
        row = QHBoxLayout()
        row.setSpacing(8)
        self.moves = [MoveButton(name) for name in ('入场', '停留', '退场')]
        for button in self.moves:
            button.peers = self.moves
            row.addWidget(button, 1)
        inside.addLayout(row)
        column.addWidget(self.move_card)

        self.ways_card, inside, _aside = card('接下来怎么办')
        self.ways = []
        for mode, icon, name, cost, text in (
                ('continue', 'fa5s.tools', '修好再试', '最多一次 AI', '从断掉的地方接着做，写好的都留着'),
                ('preview', 'fa5s.eye', '只重出预览', '不用 AI', '内容没问题，只是画预览卡住时用'),
                ('implementation', 'fa5s.puzzle-piece', '补全没写完的部分', '最多一次 AI', '前面写好的不动，只补后面缺的'),
                ('rebuild', 'fa5s.pen', '按原说明重新写', '最多一次 AI', '方向不变，从头写一遍；旧的留着'),
                ('redo', 'fa5s.sync-alt', '换个方向重做…', '重新设计', '先写下要改什么、要留什么')):
            way = OptionRow(mode, icon, name, cost, text)
            self.ways.append(way)
            inside.addWidget(way)
        column.addWidget(self.ways_card)

        self.change, self.steps = ChangeBox(), StepsCard(STEPS)
        column.addSpacing(16)
        column.addWidget(self.steps)
        column.addWidget(self.change)
        self.steps.hide()
        self.bunny = _Bunny(body)
        for box in (self.change, self.steps):
            box.installEventFilter(self)

        rare = QHBoxLayout()
        rare.setSpacing(8)
        self.records = self._small('fa5s.history', '生成记录')
        self.records.clicked.connect(lambda: self.open_detail('生成记录'))
        self.source = self._small('fa5s.code', '源码与诊断')
        self.source.clicked.connect(lambda: self.open_detail('源码与诊断'))
        self.more = QToolButton()
        self.more.setObjectName('railMore')
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.setPopupMode(QToolButton.InstantPopup)
        install_themed_icon(self.more, 'fa5s.ellipsis-h', 'secondary')
        self.more.setIconSize(QSize(14, 14))
        bind_text(self.more, '更多操作', property='toolTip')
        bind_text(self.more, '更多操作', property='accessibleName')
        for button, stretch in ((self.records, 1), (self.source, 1), (self.more, 0)):
            rare.addWidget(button, stretch)
        column.addLayout(rare)
        column.addStretch(1)
        self.scroll.setWidget(body)
        return self.scroll

    @staticmethod
    def _small(icon, name):
        button = QPushButton()
        button.setObjectName('railSmall')
        button.setAutoDefault(False)
        button.setCursor(Qt.PointingHandCursor)
        button.setIconSize(QSize(18, 12))
        install_themed_icon(button, icon, 'muted')
        return bind_text(button, name)

    def _build_details(self):
        page = QWidget()
        page.setObjectName('railDetails')
        column = QVBoxLayout(page)
        column.setContentsMargins(16, 14, 16, 4)
        column.setSpacing(10)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.back = QToolButton()
        self.back.setObjectName('railBack')
        self.back.setCursor(Qt.PointingHandCursor)
        install_themed_icon(self.back, 'fa5s.arrow-left', 'primary')
        self.back.setIconSize(QSize(13, 13))
        bind_text(self.back, '返回', property='toolTip')
        bind_text(self.back, '返回', property='accessibleName')
        self.back.clicked.connect(lambda: self.pages.setCurrentIndex(0))
        row.addWidget(self.back)
        self.detail_title = QLabel()
        self.detail_title.setObjectName('railHeadingBig')
        row.addWidget(self.detail_title, 1)
        column.addLayout(row)
        self.detail_stack, self.details = QStackedWidget(), {}
        for name in self.DETAILS:
            field = QPlainTextEdit()
            field.setObjectName('railDetailText')
            field.setReadOnly(True)
            self.detail_stack.addWidget(field)
            self.details[name] = field
        column.addWidget(self.detail_stack, 1)
        return page

    def open_detail(self, name):
        bind_text(self.detail_title, name)
        self.detail_stack.setCurrentWidget(self.details[name])
        self.pages.setCurrentIndex(1)
        self.back.setFocus(Qt.OtherFocusReason)

    def eventFilter(self, watched, event):
        if watched in (self.change, self.steps) and event.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show,
                                                                     QEvent.Type.Hide):
            self.seat_bunny()
        return super().eventFilter(watched, event)

    def seat_bunny(self):
        self.bunny.sit_on(self.steps if self.steps.isVisibleTo(self.steps.parentWidget()) else self.change)

    def set_about(self, text, colour):
        """The first lines of the design text; a link at their end opens all of it."""
        self._about, self._link = ' '.join(str(text or '').split()), colour
        self._fit_about()

    def set_notes(self, notes):
        """What is hard to read in a finished candidate; 「想改哪里」 offers the way out first."""
        self.notes.setText('\n'.join(notes))
        self.notes.setVisible(bool(notes))

    def _fit_about(self):
        from html import escape
        text, more = getattr(self, '_about', ''), '\u2060'.join(tr('全部'))       # joined: the link is never broken over two lines
        metrics, width = self.about.fontMetrics(), max(120, self.about.width())

        def lines(words):
            return metrics.boundingRect(0, 0, width, 10_000, Qt.TextWordWrap, words).height() / metrics.lineSpacing()
        shown = escape(text)
        if lines(text) > ABOUT_LINES+.2:
            low, high = 0, len(text)
            while low < high:
                middle = (low+high+1)//2
                low, high = (middle, high) if lines(text[:middle]+'…  '+more+'　') <= ABOUT_LINES+.2 else (low, middle-1)
            shown = (f'{escape(text[:low].rstrip("，。、；,. "))}… <a href="all" style="color:{self._link};text-decoration:none">'
                     f'{escape(more)}</a>')
        if self.about.text() != shown:
            self.about.setText(shown)
        self.about.setVisible(bool(text))

    def needed_width(self):
        """What the words of this language need without being cut."""
        return self.scroll.widget().minimumSizeHint().width()+self.width()-self.scroll.viewport().width()

    def _mind_scroll_bar(self, _low, high):
        """The cards stay as wide as the main button below them: a scroll bar takes its room from the margin."""
        from ..app.ui_zoom import set_layout
        bar = self.scroll.verticalScrollBar()
        set_layout(self.body_column, margins=(16, 16, 16-min(12, bar.sizeHint().width()) if high else 16, 4))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, self._fit_about)


class _Bunny(QLabel):
    """The app's own picture of 兔白, sitting on the change box's edge. Absent when its art is not installed."""
    HEIGHT = 52

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setObjectName('changeBunny')
        self.setProperty('uiZoomOwnSize', True)
        self.hide()

    def sit_on(self, box):
        from ..design.bunny_mascot import bunny_head_pixmap
        picture = bunny_head_pixmap(_px(self.HEIGHT), self.devicePixelRatioF() or 1.)
        if picture.isNull() or not box.isVisibleTo(self.parentWidget()):
            self.hide()
            return
        if self.pixmap().cacheKey() != picture.cacheKey():
            self.setPixmap(picture)
            self.resize((picture.deviceIndependentSize()).toSize())
        self.move(box.x()+_px(13), box.y()-_px(17))
        self.raise_()
        self.show()
