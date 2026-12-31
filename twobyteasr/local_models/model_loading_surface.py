"""One low-cost loading veil for the complete model list, owned by its viewport."""
from time import perf_counter

from PySide6.QtCore import QObject, QEvent, QPoint, QRectF, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget


PICKER_SLICE = .008     # the picker's rows below the visible part: several small cards a turn


class _SkeletonVeil(QWidget):
    def __init__(self, viewport, cards):
        super().__init__(viewport)
        self.cards = cards
        self.opacity = 1.0
        self._shapes = None
        self.setObjectName('modelLoadingVeil')
        self.setAccessibleName('正在准备模型列表')
        self.setGeometry(viewport.rect())

    def paintEvent(self, event):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition, blend_hex
        theme = theme_definition(theme_key())
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(self.opacity)
        painter.fillRect(self.rect(), QColor(theme.surface))
        painter.setPen(QColor(theme.border))
        if self._shapes is None:
            # Freeze the quiet first frame while native card layouts settle
            # underneath it. Construction must not move the visible skeleton.
            self._shapes = [(QRectF(card.mapTo(self.parentWidget(), QPoint()), card.size()),
                             hasattr(card, 'role')) for card in self.cards.values() if not card.isHidden()]
        for rect, picker in self._shapes:
            if not rect.intersects(QRectF(self.rect())):
                continue
            inset = rect.adjusted(1, 1, -1, -1)
            painter.setBrush(QColor(blend_hex(theme.surface, theme.surface_elevated, .5)))
            painter.drawRoundedRect(inset, 22 if picker else 14, 22 if picker else 14)
            painter.setPen(QColor('transparent'))
            quiet = QColor(blend_hex(theme.surface, theme.text, .07 if theme.is_light else .12))
            painter.setBrush(quiet)
            x, y, width, height = rect.x(), rect.y(), rect.width(), rect.height()
            painter.drawRoundedRect(QRectF(x+17, y+17, 42, 42), 13, 13)
            painter.drawRoundedRect(QRectF(x+72, y+20, max(24, width*.42), 13), 6, 6)
            painter.drawRoundedRect(QRectF(x+72, y+42, max(24, width*.25), 8), 4, 4)
            if picker:
                for offset, proportion in ((83,.82),(113,.62),(146,.88)):
                    painter.drawRoundedRect(QRectF(x+18,y+offset,width*proportion,9),4,4)
                painter.drawRoundedRect(QRectF(x+18,y+height-44,width-36,28),13,13)
            else:
                painter.drawRoundedRect(QRectF(x+72,y+66,max(24,width*.5),8),4,4)
                painter.drawRoundedRect(QRectF(x+width-100,y+height/2-15,82,30),12,12)

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        event.accept()


class ModelListReveal(QObject):
    """Build the first frame behind one veil and defer offscreen cards during page entry.

    GUI-only timers belong to the page. Hide stops construction and any fade;
    reopening resumes existing widgets without spawning detection tasks.
    """
    def __init__(self, scroll, cards, *, workshop=None, picker=False):
        super().__init__(scroll)
        self.scroll, self.cards = scroll, cards
        self.workshop = workshop
        self.picker = picker
        self.background = QTimer(self)
        self.background.setSingleShot(True)
        self.background.timeout.connect(self._warm_hidden)
        self.warming = False
        if workshop is not None or picker:
            scroll.verticalScrollBar().valueChanged.connect(self._check_visible)
        self.ready = False
        self.generation = 0
        self.veil = _SkeletonVeil(scroll.viewport(), cards)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._next)
        self.fade = QVariantAnimation(self)
        self.fade.setStartValue(1.)
        self.fade.setEndValue(0.)
        self.fade.valueChanged.connect(self._opacity)
        self.fade.finished.connect(self._revealed)
        scroll.viewport().installEventFilter(self)
        self.veil.hide()
        self.started = None
        self.building = False          # cards are being built behind the veil right now

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show:
            self.schedule()
        elif event.type() == QEvent.Type.Resize:
            self.veil.setGeometry(obj.rect())
            self.veil._shapes = None
            if not self.ready:
                self.veil.update()
            else:
                self._check_visible()
        elif event.type() == QEvent.Type.Hide:
            self.generation += 1
            self.timer.stop()
            self.background.stop()
            self.building = self.warming = False
            self.fade.stop()
            self.veil.hide()
        return False

    def _picker_in_motion(self):
        if self.picker:
            parent = self.scroll.parentWidget()
            while parent is not None:
                effect = parent.graphicsEffect()
                if effect is not None and effect.objectName() == 'dialogCanvas':
                    return True
                parent = parent.parentWidget()
        return False

    def show_built(self) -> bool:
        """Every card in view is built and laid out: no veil, the first picture is the real one
        (``ModelPickerPanel.settle_first_view``). The rows below are built after it."""
        if any(card._card is None and not card.isHidden() and self._in_view(card) for card in self.cards.values()):
            return False
        self.generation += 1
        self.timer.stop()
        self.fade.stop()
        if not self.warming:
            self._revealed()
        self.veil.hide()
        return True

    def _in_view(self, card):
        top = card.mapTo(self.scroll.viewport(), QPoint()).y()
        return top + card.height() > 0 and top < self.scroll.viewport().height()

    def _check_visible(self, *_):
        if self.warming and any(c._card is None and not c.isHidden() and self._in_view(c)
                                for c in self.cards.values()):
            self.content_changed()

    def content_changed(self):
        """A new role or search invalidates the frozen placeholders and any pending reveal."""
        self.generation += 1
        self.timer.stop()
        self.background.stop()
        self.warming = False
        self.fade.stop()
        self.veil._shapes = None
        self.ready = False
        self.schedule()

    def _warm_hidden(self):
        if not self.warming or not self.scroll.isVisible():
            return
        if self._picker_in_motion():
            self.background.start(16)
            return
        started, built = perf_counter(), False
        for card in self.cards.values():
            if card._card is None:
                card.materialize()
                built = True
                if not self.picker or perf_counter() - started >= PICKER_SLICE:
                    break
        else:
            self.warming = False
        if built:
            # 2026-12-21: the list grows by this row below the visible part. Until its scroll
            # area heard of it, the rows in view were squeezed by 8 px for a frame.
            from ..design.ui_motion import flush_layout_requests
            flush_layout_requests()
        if self.warming:
            self.background.start(8 if self.picker else 16)

    def schedule(self, *_):
        if not self.scroll.isVisible() or self.timer.isActive() or self.warming:
            return
        if self.fade.state() == self.fade.State.Running:
            return
        if all(card._card is not None or (self.workshop is not None and card.isHidden())
               for card in self.cards.values()):
            self._revealed()
            return
        self.ready = False
        if self.started is None:
            self.started = perf_counter()
        self.building = True
        self.veil.opacity = 1.
        self.veil.setGeometry(self.scroll.viewport().rect())
        self.veil.show()
        self.veil.raise_()
        self.veil.update()
        self.timer.start(0)

    def _next(self):
        if not self.scroll.isVisible():
            return
        # The modal paints one frozen surface. Building cards while it flies
        # would stall the same GUI thread without changing a single pixel.
        if self._picker_in_motion():
            self.timer.start(16)
            return
        started = perf_counter()
        # 2026-11-19: behind the old page's picture (design.transitions.PageHold) nobody watches
        # the list fill, so it is built in bigger steps and shown complete.
        from ..design.transitions import is_held
        held = is_held(self.scroll)
        budget = .03 if held else .004
        for card in self.cards.values():
            if (self.picker or (held and self.workshop is not None)) and (card.isHidden() or not self._in_view(card)):
                continue
            if card._card is None:
                card.materialize()
                if perf_counter()-started >= budget:
                    self.timer.start(0)
                    return
        if held and self.workshop is not None:
            # The host itself waits for a quiet layout turn before capturing.
            self._revealed()
            return
        # One final event-loop turn settles the complete grid under the veil.
        generation = self.generation
        QTimer.singleShot(0, self, lambda: self._complete()
                         if generation == self.generation else None)

    def _complete(self):
        if not self.scroll.isVisible():
            return
        from ..design.ui_motion import motion_duration
        from ..design.transitions import is_held
        duration = 0 if is_held(self.scroll) else motion_duration(160)
        self.fade.setDuration(duration)
        if duration:
            self.fade.start()
        else:
            self._revealed()

    def _opacity(self, value):
        self.veil.opacity = float(value)
        self.veil.update()

    def _revealed(self):
        self.ready = True
        self.building = False
        self.veil.hide()
        if (self.picker or self.workshop is not None) and any(c._card is None for c in self.cards.values()):
            self.warming = True
            if self.picker:
                self.background.start(16)
                return
            # Show can fire before the main window has installed PageHold.
            # Ask on the next turn so a reopen also waits until the fade ends.
            generation = self.generation
            def resume():
                if generation == self.generation:
                    self.background.start(16)

            def after_entry():
                if generation != self.generation:
                    return
                after = getattr(self.workshop.window(), '_after_page_motion', None)
                if callable(after):
                    after(self.workshop, resume)
                else:
                    resume()
            QTimer.singleShot(0, self, after_entry)
