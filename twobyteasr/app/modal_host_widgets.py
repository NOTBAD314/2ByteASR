"""In-window modal host: dims the main window and shows a card inside it
instead of opening a separate native window (model workshop details,
term library, smart glossary).

Split out of ``app/ui.py`` on 2026-10-15; ``ui`` still exports ``ModalHost``.
"""
from __future__ import annotations

import time

from PySide6.QtCore import QEvent, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from ..design.main_ui_dialogs import DialogSurface
from ..design.motion_tokens import SCRIM_ALPHA
from .main_ui_helpers import _active_theme_definition, GUI_PROFILE_ENABLED


def dim_color() -> QColor:
    """2026-12-23 (user: every popup dims the page as the AI text service dialog does): a card in the window
    washed the page out with the page's own background colour at 0.27, which hardly set the card off. The
    theme's dim and its strength (``motion_tokens.SCRIM_ALPHA``) are the same for cards and dialogs now."""
    return QColor(_active_theme_definition().media)


class _ModalBackdrop(QFrame):
    """Lightweight backdrop whose paint alpha can change without restyling Qt."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._alpha = 0.0
        self._under = None             # the window under the dim, held while the card grows
        self.setObjectName("modalBackdrop")
        self.setAutoFillBackground(False)

    @property
    def alpha(self) -> float:
        return self._alpha

    def set_alpha(self, value) -> None:
        alpha = max(0.0, min(1.0, float(value)))
        if abs(alpha - self._alpha) < 0.001:
            return
        self._alpha = alpha
        self.update()

    def hold(self, picture) -> None:
        """2026-12-03 (user: opening the model cards is not smooth, a little stuck): while the
        card's picture grows, every frame made Qt draw Home under the card again (its cards and
        all) before the dim. Meanwhile the dim paints a picture of the window taken once, and is
        opaque, so nothing under it is drawn again (like the dialogs' dim, ``_FadingBackdrop``)."""
        if picture is None or picture.isNull():
            return
        self._under = picture
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.update()

    def release(self) -> None:
        if self._under is None:
            return
        self._under = None
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, False)
        self.update()

    def paintEvent(self, event):
        under = self._under
        if self._alpha <= 0.0 and under is None:
            return
        painter = QPainter(self)
        if under is not None:
            from ..design.device_pixels import draw_picture
            draw_picture(painter, QPointF(), under)
        if self._alpha > 0.0:
            color = dim_color()
            color.setAlphaF(self._alpha)
            painter.fillRect(event.rect(), color)


class ModalHost(QFrame):
    """MainWindow-internal overlay for app popups.

    Eliminates new top-level native windows (SpringDialog / QDialog) for:
    Model Picker, Term Library, Technical Info, Edit/Delete Term, Smart Glossary.

    - Backdrop: the dialogs' dim (``dim_color``), painted here at its full strength at once. Its fade and the
      card's motion are played by the compositor over it (``design.panel_flight``), in one frame of start.
    - Card layout is final immediately; where the compositor cannot be used, a picker's painted surface moves.
    - No geometry/resize/scale/minHeight animation on the card.
    - Three close affordances: X (host header), click backdrop outside card, Esc.
    - Content is a plain QWidget placed into the card body.
    - Only Download/Repair truly independent windows stay as separate top-level.
    """

    closed = Signal()

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("appModalHost")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        # Host must be fully transparent container. Only its backdrop child dims the main UI.
        self.setStyleSheet("QFrame#appModalHost { background: transparent; border: 0; }")
        self.hide()

        self._current_content: QWidget | None = None
        self._retain_current_content = False
        self._animate_card = False
        self._handoff = False
        self._card_motion = None
        self._card_flight = None           # the same, played by the compositor (design.panel_flight)
        self._card_leaving = None          # the motion of a card that was just closed, until it is gone
        self._card_ahead = None            # a flight whose frame and dim already move; its content is being made
        self._on_closed = None
        self._click_ts: float | None = None

        # Full-size host that covers the window content area.
        # We draw nothing ourselves; backdrop + card are children.

        # Direct painting avoids per-frame stylesheet parsing and keeps the large
        # content tree free of QGraphicsOpacityEffect.
        self.backdrop = _ModalBackdrop(self)
        self._backdrop_target_alpha = SCRIM_ALPHA / 255

        # One shared opaque surface owns the modal chrome. Keeping Header,
        # Body, and Footer in one primitive prevents transparent edge drift.
        self.surface = DialogSurface(self, close_callback=self._request_close)
        self.card = self.surface
        self.header = self.surface.header
        self.title_label = self.surface.header_title
        self.xbtn = self.surface.close_button
        self.body = self.surface.body
        self.body.setObjectName("modalCardBody")
        self.body_lay = self.surface.body_layout
        self.surface.footer.hide()
        from .window_constraints import EmbeddedCardInteraction
        self._card_interaction = EmbeddedCardInteraction(self.card, self.header)
        from PySide6.QtGui import QShortcut, QKeySequence
        self._escape_shortcut = QShortcut(QKeySequence(Qt.Key_Escape), self)
        self._escape_shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        self._escape_shortcut.activated.connect(self._request_close)

        # Outside click closes.
        self.backdrop.mousePressEvent = lambda event: event.accept()
        self.backdrop.mouseReleaseEvent = self._backdrop_pressed
        self.backdrop.show()
        self.backdrop.lower()

        # Esc on card.
        self.card.installEventFilter(self)
        self.refresh_theme_palette()

    def refresh_theme_palette(self) -> None:
        self.surface.refresh_theme_palette()
        self.backdrop.update()

    def eventFilter(self, obj, ev):
        if obj is self.card and ev.type() == QEvent.Type.KeyPress:
            if ev.key() == Qt.Key.Key_Escape:
                self._request_close()
                return True
        return super().eventFilter(obj, ev)

    def _backdrop_pressed(self, e):
        e.accept()
        if self._card_flight is None and not self.card.geometry().contains(e.position().toPoint()):
            self._request_close()

    def _request_close(self):
        if self._current_content is None:
            return
        # Record close click time for real desktop "close click → dialog gone" measurement.
        self._close_click_ts = time.perf_counter() if GUI_PROFILE_ENABLED else None
        if self._fly_away():
            return
        if self._animate_card and self.card.isVisible():
            motion = self._card_motion or self._new_card_motion()
            if motion is not None:
                if motion.clock is None:
                    motion.amount = 1.0
                motion.close(0, on_closed=self._finish_close)
                return
        self._finish_close()

    def _land_card(self):
        flight, self._card_flight = self._card_flight, None
        if flight is not None:
            flight.finish()

    def _fly_away(self) -> bool:
        """Close with the compositor's motion: the result is delivered at once, the picture leaves by itself."""
        from ..design import panel_flight
        if not self.card.isVisible() or not panel_flight.usable():
            return False
        flight = self._card_flight
        if (flight is not None and flight.flying() and flight.opening and flight.scene is not None
                and not self._handoff):
            # Closed while it still opens: the same pictures go back from where they are.
            self._card_flight = None
            if flight.close():
                self._card_leaving = flight
                callback, self._on_closed = self._on_closed, None
                self._finish_close()
                self.window().repaint()             # a card the callback opens starts from the window without this dim
                self._call_back(callback)
                return True
        self._land_card()
        try:
            leaving = panel_flight.CardLeaving(self.card, dim_color(), self.backdrop.alpha)
        except (OSError, RuntimeError):
            return False
        leaving.retired = self._card_gone
        # A caller that puts its own content back here does so first, so the dim never lifts in between.
        callback = None
        if not self._handoff:
            callback, self._on_closed = self._on_closed, None
        try:
            self._finish_close()
            window = self.window()
            window.repaint()                   # the page without the card, under the held picture
        finally:
            leaving.go(dim=not self.isVisible())
            if leaving.stage is not None:
                self._card_leaving = leaving
        self._call_back(callback)
        return True

    @staticmethod
    def _call_back(callback):
        if callback is not None:
            try:
                callback()
            except Exception:
                pass

    def _card_gone(self, motion):
        if self._card_leaving is motion:
            self._card_leaving = None

    def open_ahead(self, size, min_size=None, *, bare: bool = False) -> bool:
        """The card's frame and the dim start now; ``show_content`` puts the content on it when it is made.

        2026-12-23 (user: the model picker answers later than it did): the first opening built the workshop
        page, the panel, its layout and its picture (0.2 s) before anything was to be seen. The compositor
        plays the motion, so the GUI thread can build while the frame grows. Must be followed by
        ``show_content`` in the same turn; if that fails, the flight ends by itself and nothing stays on
        the screen."""
        from ..design import panel_flight
        parent = self.parentWidget()
        window = self.window()
        if (parent is None or self.isVisible() or self._current_content is not None
                or not window.isVisible() or window.isMinimized() or not panel_flight.usable()):
            return False
        self._land_card()
        from ..design.native_surfaces import cover_native_video
        cover_native_video(self)
        self._place_card(parent, *self._card_size(size, min_size))
        chrome = "bare" if bare else ""
        restyle = self.card.property("chrome") != chrome
        self.card.setProperty("chrome", chrome)             # the frame takes its corner from it
        try:
            under = panel_flight.window_picture(window, video=self._native_surface_under(parent))
            if under is None or not self._fly_in(False, under):
                return False
            self._card_ahead = self._card_flight
            return True
        finally:
            if restyle:                                     # after the frame is on the screen: it takes 10 ms
                self.card.style().unpolish(self.card)
                self.card.style().polish(self.card)

    @staticmethod
    def _card_size(size, min_size, hinted=(0, 0)) -> tuple:
        return (max((size and size[0]) or hinted[0] or 520, (min_size and min_size[0]) or 420),
                max((size and size[1]) or hinted[1] or 420, (min_size and min_size[1]) or 320))

    def _place_card(self, parent, width, height):
        area = parent.rect()
        width = min(width, max(1, area.width() - 24))
        height = min(height, max(1, area.height() - 24))
        self.card.setGeometry((area.width() - width) // 2, max(12, (area.height() - height) // 2), width, height)
        self.setGeometry(area)

    def _fly_in(self, shown_before, under) -> bool:
        from ..design import panel_flight
        if not panel_flight.usable():
            return False
        def retired(flight):
            if self._card_flight is flight:
                self._card_flight = None
            self._card_gone(flight)
        origin = None
        motion = getattr(QApplication.instance(), '_dialog_motion', None)
        pressed = motion._origin() if motion is not None else None
        if pressed is not None and not shown_before:
            origin = panel_flight.native_rect(pressed, self.screen())
        self._card_flight = flight = panel_flight.PanelFlight(panel_flight.CardPanel(self.card), retired)
        if under is not None:
            # Opened again while the last one was still leaving: the dim and the panel turn around in place.
            flight.replaces, self._card_leaving = self._card_leaving, None
        return flight.open(origin, under=under, dim=(dim_color(), self._backdrop_target_alpha))

    def _new_card_motion(self):
        from ..design.transitions import _frame_ms, enabled
        if not self.card.isVisible() or not enabled() or self.card.graphicsEffect() is not None:
            return None
        from ..design.dialog_surface_motion import DialogSurfaceMotion
        def retired():
            self._card_motion = None
            # Keep the same dimmed scene through close. Release on resize or detach.
            if not self._animate_card:
                self.backdrop.release()

        motion = DialogSurfaceMotion(self.card, None, _frame_ms(self.card), retired)
        self._card_motion = motion
        self.card.setGraphicsEffect(motion)
        return motion

    def _finish_close(self):
        callback, self._on_closed = self._on_closed, None
        if callback is not None and self._handoff:
            # 2026-12-04 (user: choosing a model flashed the editor before 识别字幕 came back):
            # the caller's close callback puts its own content back in this host. Keep the dim
            # up while it does, so the window under it is never shown for a frame in between.
            self._handoff = False
            if self._card_motion is not None:
                self._card_motion.finish(cancelled=True)
            self._animate_card = False
            self.card.hide()
            self._detach_content()
            self.closed.emit()
            try:
                callback()
            except Exception:
                pass
            if self._current_content is None:
                self.hide_content()
            return
        self.hide_content()
        self.closed.emit()
        if callback:
            try:
                callback()
            except Exception:
                pass

    def show_content(
        self,
        content: QWidget,
        title: str = "",
        size=None,
        min_size=None,
        on_closed=None,
        *,
        retain_content: bool = False,
        bare: bool = False,
        animate_card: bool = False,
        handoff: bool = False,
    ):
        """Show a stable backdrop and lay out the card once, optionally animating its picture.

        ``bare`` (2026-11-12, model picker design B): the content draws its own
        title and close button; the host hides its header bar, drops the body
        margins and rounds the card more.

        ``handoff``: ``on_closed`` shows another content in this host (a sheet that opened this
        one comes back); the dim stays up between the two.
        """
        self.backdrop.release()
        ahead, self._card_ahead = self._card_ahead, None
        if ahead is None or ahead is not self._card_flight or not ahead.flying():
            ahead = None
            self._land_card()
        if self._card_motion is not None:
            closing = self._card_motion.result is not None
            self._card_motion.finish(cancelled=True)
            if closing:
                self._finish_close()
        self._animate_card = animate_card
        self._handoff = bool(handoff and on_closed is not None)
        self._set_bare(bare)
        from ..design.native_surfaces import cover_native_video
        cover_native_video(self)
        self._click_ts = time.perf_counter() if GUI_PROFILE_ENABLED else None
        self._first_paint = False
        self._first_paint_marked = False

        # Cached picker/technical widgets remain children of the modal body.
        # Reparenting a large styled tree on every open forces a full polish and
        # layout pass even though none of its content changed.
        if self._current_content is not None:
            self.body_lay.removeWidget(self._current_content)
            self._current_content.hide()
            if not self._retain_current_content:
                self._current_content.setParent(None)
        self._current_content = content
        self._retain_current_content = bool(retain_content)
        self._on_closed = on_closed

        self.title_label.setText(title or "")

        # Swap body content
        while self.body_lay.count():
            it = self.body_lay.takeAt(0)
            w = it.widget()
            if w and w is not content:
                w.hide()
                w.setParent(None)
        if content.parentWidget() is not self.body:
            content.setParent(self.body)
        self.body_lay.addWidget(content, 1)
        from ..design.presentation import prepare_controls
        prepare_controls(content)
        content.show()
        content.setMinimumSize(0, 0)
        from PySide6.QtWidgets import QLayout
        self.surface.layout().setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)

        # The body belongs to the shared host, not to any hosted page.  Restore
        # it defensively so one page's stale visibility state cannot blank the
        # next dialog shown through this host.
        self.body.show()

        # Explicitly sized production modals do not need an expensive
        # adjustSize()/sizeHint() traversal over every card or benchmark row.
        if size is None:
            content.adjustSize()
            sh = content.sizeHint()
            hinted_w, hinted_h = sh.width(), sh.height()
        else:
            hinted_w = hinted_h = 0
        target_w, target_h = self._card_size(size, min_size, (hinted_w, hinted_h))

        parent = self.parentWidget()
        if parent:
            self._place_card(parent, target_w, target_h)
        else:
            self.card.setGeometry(60, 60, target_w, target_h)
            self.setGeometry(self.card.geometry())

        held = None
        shown_before = self.isVisible()
        under = None
        from ..design import panel_flight
        flies = self.window().isVisible() and not self.window().isMinimized() and panel_flight.usable()
        if flies and ahead is None and not shown_before and parent is not None:
            # The window without the dim. The motion lies over this picture until the card has landed, so
            # the dim never waits for the window to paint itself (it used to come late and in steps).
            under = panel_flight.window_picture(self.window(), video=self._native_surface_under(parent))
        if animate_card and not flies and parent is not None and not self.isVisible():
            from ..design.transitions import enabled
            # Home's page stack is a native QWidget, not an external video.
            # Rendering that Qt tree once also excludes the floating mascot HWND.
            if enabled() and not self._native_surface_under(parent):
                held = parent.grab(parent.rect())

        # Card is already at its final geometry and remains fully opaque.
        self.show()
        self.card.show()

        # Real-desktop verification showed a short fade coalescing into 2-4
        # large paint steps under production content. Use the final alpha at
        # once; stable response is preferable to a segmented fade.
        self.backdrop.setGeometry(self.rect())
        self.backdrop.set_alpha(self._backdrop_target_alpha)
        self.backdrop.show()
        self.backdrop.lower()
        self.card.raise_()
        self.raise_()
        if flies or ahead is not None:
            # What the content shows first is made now, not behind a placeholder after the motion.
            settle = getattr(content, 'settle_first_view', None)
            if callable(settle):
                settle()
        if ahead is not None:
            flies = ahead.fill()
        else:
            flies = flies and (animate_card or not shown_before) and self._fly_in(shown_before, under)
        if not flies and self._card_leaving is not None:
            self._card_leaving.finish()

        if animate_card and not flies:
            motion = self._new_card_motion()
            if motion is not None:
                if held is not None:
                    self.backdrop.hold(held)
                motion.prepare()

        # Record real desktop timing: click → backdrop visible
        try:
            if self._click_ts is not None:
                dt_bd = (time.perf_counter() - self._click_ts) * 1000
                print(f"[perf] backdrop visible ~{int(dt_bd)}ms title={title!r}")
        except Exception:
            pass

        # Schedule the first paint without forcing a nested event loop.
        self.card.update()

    def _native_surface_under(self, parent) -> bool:
        """A visible native surface Qt does not draw (the video, the loading card's own window)
        under the host: a picture of the window would show it black. The page stack is native on
        Windows but drawn by Qt, so it does not count."""
        pages = getattr(parent, 'pages', None)
        # Inspect only exposed branches. A prepared, hidden Studio adds thousands
        # of descendants which cannot own pixels under this host.
        pending = [parent]
        direct = Qt.FindChildOption.FindDirectChildrenOnly
        native = Qt.WidgetAttribute.WA_NativeWindow
        while pending:
            branch = pending.pop()
            for child in branch.findChildren(QWidget, options=direct):
                if child is self or child.isWindow() or not child.isVisible():
                    continue
                if child is not pages and child.testAttribute(native):
                    return True
                pending.append(child)
        return False

    def paintEvent(self, event):
        # Mark first paint relative to the click timestamp captured in show_content.
        try:
            if not getattr(self, "_first_paint_marked", False) and self._click_ts is not None:
                dt = (time.perf_counter() - self._click_ts) * 1000
                title = getattr(self, "title_label", None)
                t = title.text() if title else ""
                print(f"[perf] modal paintEvent first-frame ~{int(dt)}ms title={t!r}")
                self._first_paint_marked = True
        except Exception:
            pass
        super().paintEvent(event)

    def _set_bare(self, bare: bool) -> None:
        bare = bool(bare)
        if not hasattr(self, "_body_margins"):
            self._body_margins = self.body_lay.contentsMargins()
        self.header.setVisible(not bare)
        if bare:
            self.body_lay.setContentsMargins(0, 0, 0, 0)
        else:
            self.body_lay.setContentsMargins(self._body_margins)
        if self.card.property("chrome") != ("bare" if bare else ""):
            self.card.setProperty("chrome", "bare" if bare else "")
            self.card.style().unpolish(self.card)
            self.card.style().polish(self.card)

    def hide_content(self):
        self._land_card()
        if self._card_motion is not None:
            self._card_motion.finish(cancelled=True)
        self._animate_card = False
        self._handoff = False
        # Card, content, and backdrop disappear together. No large-area effect
        # or coalesced alpha animation is kept alive after the close action.
        _now = time.perf_counter() if GUI_PROFILE_ENABLED else 0.0
        dirty_rect = self.geometry()
        try:
            self.card.hide()
        except Exception:
            pass
        self._detach_content()
        if GUI_PROFILE_ENABLED:
            try:
                base = getattr(self, "_close_click_ts", None) or getattr(self, "_click_ts", None)
                if base is not None:
                    dt = (_now - base) * 1000
                    src = "close_click" if getattr(self, "_close_click_ts", None) else "open_click_fallback"
                    print(f"[perf] close (dialog gone) ~{int(dt)}ms src={src}")
            except Exception:
                pass
        self.backdrop.release()
        self.backdrop.set_alpha(0.0)
        self.backdrop.hide()
        self.hide()
        parent = self.parentWidget()
        if parent is not None:
            # Embedded D3D video surfaces do not always invalidate the Qt
            # backing store after an in-window modal disappears. Force the
            # vacated card/backdrop area to repaint so no stale dialog pixels
            # remain over the Studio preview.
            parent.update(dirty_rect)
            if self._native_surface_under(parent):
                parent.repaint(dirty_rect)
        self._retain_current_content = False
        self._close_click_ts = None

    def _detach_content(self):
        if self._current_content is not None:
            try:
                self.body_lay.removeWidget(self._current_content)
                self._current_content.hide()
                if not self._retain_current_content:
                    from .dialog_workers import retire_dialog_workers
                    retire_dialog_workers(self._current_content)
                    self._current_content.setParent(None)
            except Exception:
                pass
            self._current_content = None

    def resize_to_parent(self):
        if self.parentWidget() is not None and self.size() != self.parentWidget().size():
            self._land_card()
        if self.parentWidget() is not None and self.size() != self.parentWidget().size():
            self.backdrop.release()
        parent = self.parentWidget()
        if not parent:
            return
        self.setGeometry(parent.rect())
        if self.card.isVisible():
            cr = self.card.geometry()
            pr = parent.rect()
            width = min(cr.width(), max(1, pr.width()-24))
            height = min(cr.height(), max(1, pr.height()-24))
            cx = max(12, (pr.width() - width) // 2)
            cy = max(12, (pr.height() - height) // 2)
            self.card.setGeometry(cx, cy, width, height)
        if self.backdrop.isVisible():
            self.backdrop.setGeometry(self.rect())
