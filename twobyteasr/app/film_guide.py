"""新手教学 in the workbench: the strip of the five steps, the ring and 兔白's words (2026-12-21).

The strip appears only for a film the user chose to do this way (「照这套做」, 「带我去做」), under the toolbar, and
goes with 「收起」. A step ticks itself when the project shows it is done. 「带我去做」 opens the place, rings the
control and says what to press there; the ring follows its control and goes once it is pressed. The Studio keeps
its own sizes, so nothing here follows the interface zoom.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QWidget

from ..design.home_colours import home_colours
from ..design.plate_paint import ThickButton, draw_glyph, paint_chosen, paint_plate, plain_font
from ..design.ui_motion import reduced_motion
from ..design.ui_widgets import AnimatedButton
from ..i18n import bind_text, tr
from ..design.themed_icons import install_themed_icon
from .film_parts import together
from . import film_facts, film_notes, film_places, film_recipes
from .film_places import DEEDS, PLACES

READ_AFTER_MS, LOOK_MS, FOLLOW_MS = 700, 4000, 160


# ---------------------------------------------------------------- the strip
class StepChip(AnimatedButton):
    """One step: done (theme green, a tick), now (the accent, with a side) or later."""

    def __init__(self, text: str, state: str, parent=None):
        super().__init__(text, parent)
        self.state = state
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty('flexibleWidth', True)
        self.setProperty('pressMotion', False)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def _font(self):
        return plain_font(15 if self.state == 'now' else 14, heavy=True)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(round(QFontMetricsF(self._font()).horizontalAdvance(self.text())) + 28 + (20 if self.state == 'done' else 0), 34)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return QSize(64, 34)

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.updateGeometry()
            self.update()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(0.75, 0.75, self.width() - 1.5, 31 - 1.5)
        if self.state == 'now':
            paint_chosen(painter, QRectF(0, 0, self.width(), 34), home.main, 11, 3)
            ink = home.main.ink
        elif self.state == 'done':
            paint_plate(painter, body, home.theme, home.theme_line, 11)
            ink = home.theme_ink
        else:
            paint_plate(painter, body, home.calm.cell, home.calm.line, 11)
            ink = home.ink
        left = 14.0
        if self.state == 'done':
            draw_glyph(painter, 'fa5s.check', ink, QPointF(left + 6, 15.5), 12)
            left += 20
        font = self._font()
        painter.setFont(font)
        painter.setPen(QColor(ink))
        words = QRectF(left, 0, self.width() - left - 10, 31)
        painter.drawText(words, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, words.width() + 2))
        if self.hasFocus():
            painter.setPen(QPen(QColor(ink), 1.4))
            painter.drawRoundedRect(body.adjusted(3, 3, -3, -3), 8, 8)
        painter.end()


class FilmStrip(QWidget):
    """「照「游戏实况」在做」 and its five steps, one line high."""

    step_wanted = Signal(str)          # show how
    step_ready = Signal(str)           # the user says it is done
    folded = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('filmStrip')
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(46)
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 6, 12, 6)
        row.setSpacing(8)
        self.title, self.kind, self.now, self.chips = '', '', -1, []
        self.title_room = QWidget()
        self.title_room.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        row.addWidget(self.title_room)
        self.places = QHBoxLayout()
        self.places.setSpacing(8)
        row.addLayout(self.places, 1)
        row.addStretch(0)
        self.ready = ThickButton(role='main', height=30, depth=3, radius=11, size=14, pad=13)
        install_themed_icon(self.ready, 'fa5s.check', 'on_accent')
        self.ready.clicked.connect(lambda: self.step_ready.emit(self.current()))
        self.fold = ThickButton(role='pill', height=30, depth=3, radius=11, size=14, pad=13)
        bind_text(self.fold, '收起')
        bind_text(self.fold, '收起这一条；「新手教学」里随时能再打开', property='toolTip')
        self.fold.clicked.connect(self.folded)
        row.addWidget(self.ready)
        row.addWidget(self.fold)

    def current(self) -> str:
        steps = film_recipes.kind_of(self.kind).steps
        return steps[self.now].id if 0 <= self.now < len(steps) else ''

    def set_film(self, kind: str, done, now: int) -> None:
        recipe = film_recipes.kind_of(kind)
        if kind != self.kind or len(self.chips) != len(recipe.steps):
            for chip in self.chips:
                chip.hide()
                chip.deleteLater()
            self.kind, self.chips = kind, []
            for step in recipe.steps:
                chip = StepChip(str(tr(step.title)), 'later', self)
                bind_text(chip, step.title)
                bind_text(chip, step.line, property='toolTip')
                chip.clicked.connect(lambda _checked=False, key=step.id: self.step_wanted.emit(key))
                self.places.addWidget(chip)
                self.chips.append(chip)
        self.now = now
        for index, chip in enumerate(self.chips):
            chip.set_state('now' if index == now else 'done' if done[index] else 'later')
        self.title = str(tr('照「{kind}」在做', kind=tr(recipe.name)) if now >= 0 else tr('五步都做好了'))
        self.title_room.setFixedWidth(round(QFontMetricsF(plain_font(18, playful=True)).horizontalAdvance(self.title)) + 8)
        self.ready.setVisible(now >= 0)
        bind_text(self.ready, '这步好了')
        self.update()

    def retranslate(self) -> None:
        kind, self.kind = self.kind, ''
        if kind:
            self.set_film(kind, [chip.state == 'done' for chip in self.chips], self.now)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        home, painter = home_colours(), QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_plate(painter, QRectF(4.75, 0.75, self.width() - 9.5, self.height() - 3), home.calm.ground, home.calm.line, 14)
        painter.setFont(plain_font(18, playful=True))
        painter.setPen(QColor(home.ink))
        painter.drawText(QRectF(self.title_room.geometry()).adjusted(0, -1, 0, -1), Qt.AlignmentFlag.AlignVCenter, self.title)
        painter.end()


# ---------------------------------------------------------------- the ring and her words
def _floats() -> bool:
    from .bunny_chat import _floating
    return _floating()


def _overlay(widget: QWidget, *, seen_through: bool) -> None:
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    if seen_through:
        widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)


def _flags(seen_through: bool):
    if not _floats():
        return Qt.WindowType.Widget
    flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
             | Qt.WindowType.WindowDoesNotAcceptFocus)
    return flags | Qt.WindowType.WindowTransparentForInput if seen_through else flags


class Ring(QWidget):
    """A rounded outline over one control; the film's native picture lies above ordinary widgets, so it floats."""

    PAD = 7

    def __init__(self, window):
        super().__init__(window, _flags(True))
        _overlay(self, seen_through=True)
        self.level = 1.0
        self.beat = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=1100, loopCount=3)
        self.beat.valueChanged.connect(self._beat)
        self.hide()

    def _beat(self, value) -> None:
        import math
        self.level = 0.55 + 0.45 * abs(math.cos(math.pi * float(value)))
        self.update()

    def put(self, area: QRect, *, fresh: bool = False) -> None:
        """``area``: in screen coordinates."""
        area = area.adjusted(-self.PAD, -self.PAD, self.PAD, self.PAD)
        self.setGeometry(area if self.isWindow() else QRect(self.parentWidget().mapFromGlobal(area.topLeft()), area.size()))
        self.show()
        self.raise_()
        if fresh and not reduced_motion():
            self.beat.stop()
            self.beat.start()

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour = QColor(home_colours().main.face)
        colour.setAlphaF(self.level)
        painter.setPen(QPen(colour, 4))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(2.5, 2.5, -2.5, -2.5), 13, 13)
        painter.end()


class Words(QWidget):
    """兔白 beside the control: the step and what to press there, one line each."""

    closed = Signal()
    WIDTH, TAIL, INSIDE, FACE = 420, 12, 18, 74

    def __init__(self, window):
        super().__init__(window, _flags(False))
        _overlay(self, seen_through=False)
        self.title, self.lines, self.side, self.tip = '', (), 'top', 0.0
        self.close_button = ThickButton('', self, role='pill', height=26, depth=2, radius=9, size=12, pad=8)
        install_themed_icon(self.close_button, 'fa5s.times', 'secondary')
        bind_text(self.close_button, '关掉', property='toolTip')
        self.close_button.clicked.connect(self.closed)
        self.hide()

    # -- layout
    def _rows(self) -> list[tuple[str, float]]:
        """(line, its height) for the width the words have."""
        metrics, width = QFontMetricsF(plain_font(15)), self.WIDTH - 2 * self.INSIDE - self.FACE - 12 - 24
        return [(line, metrics.boundingRect(QRectF(0, 0, width, 999), int(Qt.TextFlag.TextWordWrap), line).height()) for line in self.lines]

    def body_size(self) -> QSize:
        rows = self._rows()
        words = 30 + sum(height + 9 for _line, height in rows)
        return QSize(self.WIDTH, round(max(self.FACE + 4, words) + 2 * self.INSIDE - 4))

    def put(self, title: str, lines, area: QRect, inside: QRect) -> None:
        """Beside ``area`` and within ``inside`` (screen coordinates), wherever there is most room for it."""
        self.title, self.lines = title, tuple(lines)
        size, gap = self.body_size(), Ring.PAD + 6
        room = {'top': inside.bottom() - area.bottom() - size.height(), 'bottom': area.top() - inside.top() - size.height(),
                'right': area.left() - inside.left() - size.width(), 'left': inside.right() - area.right() - size.width()}
        need = self.TAIL + gap + 6
        side = next((key for key in ('top', 'bottom', 'right', 'left') if room[key] >= need), max(room, key=room.get))
        middle, tail = area.center(), self.TAIL
        if side in ('top', 'bottom'):
            whole = QSize(size.width(), size.height() + tail)
            left = min(max(inside.left() + 8, middle.x() - 90), inside.right() - whole.width() - 8)
            top = area.bottom() + gap if side == 'top' else area.top() - gap - whole.height()
            self.tip = min(max(middle.x() - left, 30), whole.width() - 30)
        else:
            whole = QSize(size.width() + tail, size.height())
            left = area.left() - gap - whole.width() if side == 'right' else area.right() + gap
            top = min(max(inside.top() + 8, middle.y() - 50), inside.bottom() - whole.height() - 8)
            self.tip = min(max(middle.y() - top, 30), whole.height() - 30)
        self.side = side                       # where its tail is
        place = QPoint(round(left), round(min(max(inside.top() + 4, top), inside.bottom() - whole.height() - 4)))
        self.setGeometry(QRect(place if self.isWindow() else self.parentWidget().mapFromGlobal(place), whole))
        body = self._body()
        self.close_button.move(round(body.right()) - self.close_button.sizeHint().width() - 12, round(body.top()) + 12)
        self.show()
        self.raise_()
        self.update()

    def _body(self) -> QRectF:
        tail = self.TAIL
        return QRectF(self.rect()).adjusted(tail if self.side == 'left' else 0, tail if self.side == 'top' else 0,
                                            -tail if self.side == 'right' else 0, -tail if self.side == 'bottom' else 0).adjusted(1, 1, -1, -1)

    def paintEvent(self, _event):  # noqa: N802 - Qt override
        from ..design.bunny_mascot import bunny_head_pixmap
        home, painter, body = home_colours(), QPainter(self), self._body()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        shape, tail = QPainterPath(), QPainterPath()
        shape.addRoundedRect(body, 18, 18)
        reach, wide = self.TAIL + 1, 11
        points = {'top': ((self.tip - wide, body.top() + 1), (self.tip, body.top() - reach + 1), (self.tip + wide, body.top() + 1)),
                  'bottom': ((self.tip - wide, body.bottom() - 1), (self.tip, body.bottom() + reach - 1), (self.tip + wide, body.bottom() - 1)),
                  'left': ((body.left() + 1, self.tip - wide), (body.left() - reach + 1, self.tip), (body.left() + 1, self.tip + wide)),
                  'right': ((body.right() - 1, self.tip - wide), (body.right() + reach - 1, self.tip), (body.right() - 1, self.tip + wide))}[self.side]
        tail.moveTo(*points[0])
        tail.lineTo(*points[1])
        tail.lineTo(*points[2])
        tail.closeSubpath()
        painter.setPen(QPen(QColor(home.calm.line), 1.5))
        painter.setBrush(QColor(home.card))
        painter.drawPath(shape.united(tail))
        face = bunny_head_pixmap(self.FACE, self.devicePixelRatioF())
        left = body.left() + self.INSIDE
        if not face.isNull():
            size = face.deviceIndependentSize()
            painter.drawPixmap(QPointF(left + (self.FACE - size.width()) / 2, body.center().y() - size.height() / 2), face)
        left += self.FACE + 12
        painter.setPen(QColor(home.ink))
        painter.setFont(plain_font(20, playful=True))
        painter.drawText(QRectF(left, body.top() + self.INSIDE - 5, body.right() - left - 48, 28), Qt.AlignmentFlag.AlignVCenter, self.title)
        top, font = body.top() + self.INSIDE + 29, plain_font(15)
        for number, (line, height) in enumerate(self._rows(), 1):
            badge = QRectF(left, top + 1, 18, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(home.theme))
            painter.drawEllipse(badge)
            painter.setPen(QColor(home.theme_ink))
            painter.setFont(plain_font(12, heavy=True))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(number))
            painter.setPen(QColor(home.ink))
            painter.setFont(font)
            painter.drawText(QRectF(left + 24, top, body.right() - self.INSIDE - left - 24, height + 2), int(Qt.TextFlag.TextWordWrap),
                             together(font, body.right() - self.INSIDE - left - 24, line))
            top += height + 9
        painter.end()


# ---------------------------------------------------------------- one film in the workbench
class FilmGuide:
    """Belongs to the Studio page (``guide_of``): reads the film, keeps the strip true, shows where a step is done."""

    def __init__(self, page):
        self.page, self.facts, self.step, self.watched = page, None, '', None
        self.strip = FilmStrip(page)
        self.strip.hide()
        layout = page.layout()
        layout.insertWidget(max(0, layout.indexOf(page.teach_banner)), self.strip)
        self.strip.step_wanted.connect(self.show_step)
        self.strip.step_ready.connect(self.tick)
        self.strip.folded.connect(self.fold)
        self.ring = self.words = None
        self.soon = QTimer(page, singleShot=True, interval=READ_AFTER_MS)
        self.soon.timeout.connect(self.refresh)
        self.look = QTimer(page, interval=LOOK_MS)              # a translation and an export have no undo step
        self.look.timeout.connect(self._look)
        self.follow = QTimer(page, interval=FOLLOW_MS)
        self.follow.timeout.connect(self._follow)
        page.undo_stack.indexChanged.connect(lambda _index: self.soon.start() if self.strip.isVisibleTo(page) else None)
        self._seen, self._history, self._terms = None, None, ('', [])
        from . import newbie_tasks
        newbie_tasks.watchers.append(self._did)
        page.destroyed.connect(lambda: newbie_tasks.watchers.remove(self._did) if self._did in newbie_tasks.watchers else None)

    # -- which film
    def project_id(self) -> str:
        project = getattr(self.page, 'project', None)
        return str(project.project_id) if project is not None else ''

    def in_workspace(self) -> bool:
        return self.page.project is not None and getattr(self.page, '_project_view_state', '') not in ('hub', 'loading')

    def start(self, kind: str, step: str = '') -> None:
        """The user wants this film done as ``kind``; ``step``: show this one now."""
        if self.page.project is None:
            return
        film_notes.set_kind(kind, self.project_id())
        film_notes.set_strip(self.project_id(), True)
        self.opened()
        if step:
            self.show_step(step)

    def opened(self) -> None:
        """A project came on screen, or left it."""
        self.hide_pointer()
        kind, _ticked = film_notes.film(self.project_id()) if self.in_workspace() else ('', ())
        wanted = bool(kind) and film_notes.strip_wanted(self.project_id())
        self._seen = None
        if wanted:
            self.refresh()
            self.look.start()
        else:
            self.soon.stop()
            self.look.stop()
        self.strip.setVisible(wanted)

    def fold(self) -> None:
        film_notes.set_strip(self.project_id(), False)
        self.hide_pointer()
        self.look.stop()
        self.strip.hide()

    # -- what is done
    def terms(self) -> list:
        """The user's own words of this film's libraries: read again only when the libraries change."""
        ids = tuple(film_facts.library_ids(self.page))
        if self._terms[0] != ids:
            self._terms = ids, film_facts.own_terms(ids)
        return self._terms[1]

    def refresh(self) -> None:
        if not self.in_workspace():
            return
        kind, ticked = film_notes.film(self.project_id())
        exported = bool(self.facts and self.facts.exported and self.facts.project_id == self.project_id())
        self.facts = film_facts.read_page(self.page, exported=exported, terms=self.terms())
        done, now = film_facts.progress(film_recipes.kind_of(kind), self.facts, ticked)
        before = self.strip.now if self.strip.kind == kind else None
        self.strip.set_film(kind, done, now)
        if self.step and before is not None and before != now and self.strip.current() != self.step:
            self.hide_pointer()                       # what she was explaining is done
        self._ask_history()

    def _ask_history(self) -> None:
        if self.facts is None or self.facts.exported or self._history is not None:
            return
        try:
            from ..storage.project_stage_history import recent_stages
            self._history = self.project_id(), recent_stages(self.project_id(), 64)
        except Exception:  # noqa: BLE001 - no history yet
            self._history = None

    def _look(self) -> None:
        """Every few seconds, never while the film plays: only a cheap comparison unless something changed."""
        page = self.page
        if not self.in_workspace() or not self.strip.isVisible() or not getattr(page.video_compositor, '_paused', True):
            return
        if self._history is not None and self._history[1].done():
            (project_id, future), self._history = self._history, None
            try:
                rows = future.result()
            except Exception:  # noqa: BLE001
                rows = []
            if project_id == self.project_id() and self.facts is not None and film_facts.was_exported(rows):
                self.facts.exported = True
                self.refresh()
                return
        from ..projects.document_read import read_records, read_records_only
        seen = page.undo_stack.index(), len(read_records(page.project)), len(read_records_only(page.project))
        if seen != self._seen:
            self._seen = seen
            self.refresh()

    def _did(self, key: str) -> None:
        """``newbie_tasks``: the user just did something for real."""
        if self.strip.isVisibleTo(self.page) and key in ('export', 'chapter_wizard', 'speakers', 'translate', 'cut', 'cut_video', 'add_term'):
            self.soon.start()

    def tick(self, step: str) -> None:
        if step:
            film_notes.tick(self.project_id(), step)
            self.refresh()

    # -- where it is done
    def show_step(self, step: str) -> None:
        film_places.show_place(self.page, step)
        self.step = step
        QTimer.singleShot(260, self.page, lambda: self._point(fresh=True))       # a panel slides in first

    def _area(self) -> QRect | None:
        found = film_places.target_of(self.page, self.step) if self.step else None
        if found is None:
            return None
        widget, rect = found
        if not widget.isVisible():
            return None
        area = rect if rect is not None else widget.rect()
        return QRect(widget.mapToGlobal(area.topLeft()), area.size())

    def _point(self, *, fresh: bool = False) -> None:
        kind = film_notes.film(self.project_id())[0] or film_notes.last_kind()
        step = film_recipes.step_of(kind, self.step) or next(
            (item for recipe in film_recipes.KINDS for item in recipe.steps if item.id == self.step), None)
        area = self._area()
        if step is None or area is None:
            self.hide_pointer()
            return
        window = self.page.window()
        if self.ring is None or self.ring.parentWidget() is not window:
            self.ring, self.words = Ring(window), Words(window)
            self.words.closed.connect(self.hide_pointer)
        self.ring.put(area, fresh=fresh)
        widget = film_places.target_of(self.page, self.step)[0]
        lines = [str(tr(line)) for line in step.how]
        if widget is getattr(self.page, 'workspace_more_button', None):          # a narrow window keeps it in there
            lines.insert(0, str(tr('点「•••」，要找的按钮收在里面')))
        self.words.put(str(tr(step.title)), lines, area,
                       QRect(window.mapToGlobal(QPoint(0, 0)), window.size()))
        if widget is not self.watched:
            self._unwatch()
            self.watched = widget
            self._filter = _PressFilter(widget, self._pressed)
        self._shown_at = area
        self.follow.start()

    def _pressed(self) -> None:
        """The control was found: the ring goes, her words stay while the next lines are done."""
        if self.ring is not None:
            self.ring.hide()

    def _follow(self) -> None:
        if self.words is None or not self.words.isVisible():
            self.follow.stop()
            return
        window, area = self.page.window(), self._area()
        if window.isMinimized() or not self.page.isVisible():
            self.hide_pointer()
        elif area is None:
            self.ring.hide()                          # the user went on to the next place; the words are still true
        elif area != self._shown_at:
            ringed = self.ring.isVisible()
            self._shown_at = area
            self.words.put(self.words.title, self.words.lines, area, QRect(window.mapToGlobal(QPoint(0, 0)), window.size()))
            if ringed:
                self.ring.put(area)

    def _unwatch(self) -> None:
        if getattr(self, '_filter', None) is not None:
            self._filter.stop()
        self._filter, self.watched = None, None

    def hide_pointer(self) -> None:
        self.step = ''
        self.follow.stop()
        self._unwatch()
        for widget in (self.ring, self.words):
            if widget is not None:
                widget.hide()


class _PressFilter(QWidget):
    """Tells once when a control is pressed (a QObject that lives with the control)."""

    def __init__(self, widget, told):
        super().__init__()
        self.widget, self.told = widget, told
        widget.installEventFilter(self)

    def eventFilter(self, _watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.MouseButtonPress and self.told is not None:
            QTimer.singleShot(0, self.told)
        return False

    def stop(self) -> None:
        self.told = None
        try:
            self.widget.removeEventFilter(self)
        except RuntimeError:
            pass
        self.deleteLater()


def guide_of(page) -> FilmGuide:
    """The guide of this Studio page, made when it is first needed."""
    guide = getattr(page, '_film_guide', None)
    if guide is None:
        guide = page._film_guide = FilmGuide(page)
    return guide


def project_shown(page) -> None:
    """The Studio opened a project or went back to its library. A film nobody does this way costs one small read."""
    guide = getattr(page, '_film_guide', None)
    if guide is None and film_notes.strip_wanted(str(getattr(page.project, 'project_id', '') or '')):
        guide = guide_of(page)
    if guide is not None:
        guide.opened()


__all__ = ['DEEDS', 'PLACES', 'FilmGuide', 'FilmStrip', 'Ring', 'StepChip', 'Words', 'guide_of', 'project_shown']
