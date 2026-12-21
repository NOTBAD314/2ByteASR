"""One look and one way of opening for every dropdown list (2026-10-26).

User report (link window and home page): some lists opened upward, one ran
from the top of the screen to the bottom, one hid its first row under a
scroll arrow, and rounded lists sat inside a square frame with a shadow.
Fusion's default combo popup is menu-like: it centres the current row on the
box and ignores the row limit; its container paints a square background and
gets the system drop shadow.

Ordinary combos are prepared the first time they are shown. A
``DeferredPopupComboBox`` prepares on the first request to open its list.
``prepare_combo`` creates a list popup (``combobox-popup: 0`` in the window
sheet), rows drawn by a styled delegate, a transparent container without a
system shadow. Its popup is placed when shown (``place_native_popup``). The
home page's own popup (``main_ui_popup``) uses the same sheet, row height and
placement (``popup_qss``, ``ROW``, ``below_rect``).

Placement: below the box. Short of room, the list gets shorter; only when not
even ``MIN_ROWS`` rows fit below does it open above.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPainterPath
from PySide6.QtWidgets import QAbstractItemView, QComboBox, QStyledItemDelegate, QWidget

ROW = 34          # row height in logical px at 100% interface zoom
MAX_ROWS = 10
MIN_ROWS = 3      # the user asked for downward lists wherever it is usable
GAP = 4           # between the box and its list
PAD = 5           # inside the list's rounded border
RADIUS = 12
EDGE = 4          # kept free at the screen's edge
SHADOW = 10       # transparent margin left, right and below the list for its soft shadow (2026-12-10)
SHADOW_DROP = 3   # the shadow sits this much lower than the list: light from above
CONTAINER = "QComboBoxPrivateContainer"
READY = "_comboPopupReady"   # set by combos that own their popup (FramelessPopupCombo)
SHADOWED = "comboShadow"     # a see-through list window with room for its shadow (2026-12-10)
_DEFAULT_DELEGATES = frozenset({"QComboBoxDelegate", "QComboMenuDelegate"})


def popup_qss(theme) -> str:
    """The list sheet, set on the popup window itself so no page or dialog
    sheet above it can change its rows (the closest sheet wins in Qt).

    2026-12-10 (user: the open list had the colour of the panel behind it): the sheet, edge, hover
    and chosen row come from ``soft_qss.popup_tokens``, lifted off the panel with a visible edge."""
    from .soft_qss import popup_tokens
    p = popup_tokens(theme)
    return f"""
QComboBoxPrivateContainer, QFrame#comboPopupWindow {{ background: transparent; border: 0; margin: 0; padding: 0; }}
QComboBoxPrivateContainer[comboShadow="true"] QAbstractItemView {{ margin: 0px {SHADOW}px {SHADOW}px {SHADOW}px; }}
QAbstractItemView {{
    background: {p.sheet}; color: {theme.text}; border: 1px solid {p.edge}; border-radius: {RADIUS}px;
    padding: {PAD}px; outline: 0; selection-background-color: {p.current}; selection-color: {p.current_text};
}}
QAbstractItemView::item {{
    min-height: {ROW}px; padding: 0 10px; margin: 0; border: 0; border-radius: 8px;
    background: transparent; color: {theme.text};
}}
QAbstractItemView::item:hover {{ background: {p.hover}; color: {theme.text}; }}
QAbstractItemView::item:selected {{ background: {p.current}; color: {p.current_text}; font-weight: 700; }}
QAbstractItemView::item:disabled {{ background: transparent; color: {theme.disabled}; }}
QScrollBar:vertical {{ background: transparent; border: 0; width: 10px; margin: 6px 2px 6px 0; }}
QScrollBar::handle:vertical {{ background: {p.edge}; border-radius: 3px; min-height: 28px; margin: 0 2px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; border: 0; background: transparent; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
"""


def style_popup(window: QWidget) -> None:
    """Give a popup window the shared sheet; nothing to do when the theme and
    zoom are the ones it already has."""
    from ..app import ui_zoom
    from .theme_manager import theme_definition, theme_key
    theme = theme_definition(theme_key())
    key = f"{theme.key}:{ui_zoom.zoom_percent()}"
    if window.property("_comboPopupSheet") != key:
        window.setProperty("_comboPopupSheet", key)
        ui_zoom.set_sheet(window, popup_qss(theme))


def prepare_combo(combo: QComboBox) -> None:
    """Make the combo's popup window transparent, frameless and
    shadowless and its rows styled. Before the popup ever opens, so the native
    window is created that way (changing a shown window recreates it and
    flashes).

    Frameless too (2026-10-27, user: black corners around many lists): Windows
    only makes a see-through window layered when it has no native frame, and
    Qt's combo popup is a plain ``Popup``. Without the flag the corners outside
    the rounded border came out black."""
    if combo.property(READY):
        return
    combo.setProperty(READY, True)
    view = combo.view()
    container = view.window()
    if container is not combo.window() and not container.isVisible():
        # A hidden window that already exists is recreated on its next show.
        container.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        container.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)
        container.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        container.setAutoFillBackground(False)
    delegate = combo.itemDelegate()
    if delegate is None or delegate.metaObject().className() in _DEFAULT_DELEGATES:
        combo.setItemDelegate(QStyledItemDelegate(view))
    if container is not combo.window() and container.metaObject().className() == CONTAINER             and container.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground):
        # Only a see-through window can have a margin round its list: an opaque one would paint it black.
        container.setProperty(SHADOWED, True)
        container.installEventFilter(_shadow_painter())
    style_popup(container)


class _ShadowPainter(QObject):
    """Paints a soft shadow in the transparent margin round a combo's list (2026-12-10, user: an
    open list did not stand off the panel). Qt's own shadow was square and is switched off (module
    note); this one follows the rounded list. One for the application, kept by this module, and it
    keeps nothing of the windows it paints (see ``popup_corners._RegionKeeper`` for why)."""

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.Paint and isinstance(watched, QWidget):
            paint_shadow(watched)
        return False


_SHADOW_PAINTER = []


def _shadow_painter() -> _ShadowPainter:
    if not _SHADOW_PAINTER:
        _SHADOW_PAINTER.append(_ShadowPainter())
    return _SHADOW_PAINTER[0]


def paint_shadow(container: QWidget) -> None:
    """Rounded rings, fainter outwards, between the list's edge and the window's (the list's
    margin, ``SHADOW``, left, right and below: none above, so the window never covers the box it
    opens from), a little lower than the list."""
    from ..app.ui_zoom import px
    from .soft_qss import popup_tokens
    from .theme_manager import theme_definition, theme_key
    view = container.findChild(QAbstractItemView)
    margin = px(SHADOW)
    if view is None or margin <= 0:
        return
    list_rect = QRectF(view.geometry()).adjusted(margin, 0, -margin, -margin)
    red, green, blue, alpha = popup_tokens(theme_definition(theme_key())).shadow
    painter = QPainter(container)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setPen(Qt.PenStyle.NoPen)
    radius = px(RADIUS)
    drop = px(SHADOW_DROP)
    rings = max(1, margin)
    for ring in range(rings, 0, -1):            # outermost first; the inner ones add up
        weight = (rings - ring + 1) / rings
        painter.setBrush(QColor(red, green, blue, max(1, round(alpha * weight * weight / rings * 2.2))))
        path = QPainterPath()
        path.addRoundedRect(list_rect.adjusted(-ring, -ring + drop, ring, ring + drop), radius + ring, radius + ring)
        painter.drawPath(path)
    painter.end()


class DeferredPopupComboBox(QComboBox):
    """Prepare the popup before the first request to show it."""

    def showPopup(self) -> None:
        prepare_combo(self)
        super().showPopup()


def below_rect(anchor: QWidget, width: int, height: int, min_height: int) -> QRect:
    """Global rectangle for a list under ``anchor`` (see the module note)."""
    from ..app.ui_zoom import px
    screen = (anchor.screen() or QGuiApplication.primaryScreen()).availableGeometry()
    # Points inside the box: an edge pixel can belong to the next monitor,
    # which converts it with that monitor's scale (2026-10-26, maximized window).
    top_left = anchor.mapToGlobal(QPoint(0, 0))
    bottom = anchor.mapToGlobal(QPoint(0, max(0, anchor.height() - 1))).y() + 1
    edge, gap = px(EDGE), px(GAP)
    width = max(1, min(int(width), screen.width() - 2 * edge))
    x = max(screen.left() + edge, min(top_left.x(), screen.right() + 1 - edge - width))
    y = bottom + gap
    room = screen.bottom() + 1 - edge - y
    if room >= min(height, min_height):
        return QRect(x, y, width, max(1, min(height, room)))
    above = top_left.y() - gap - (screen.top() + edge)
    if above > room:
        h = max(1, min(height, above))
        return QRect(x, top_left.y() - gap - h, width, h)
    return QRect(x, y, width, max(1, room))


def content_width(combo: QComboBox, font_metrics) -> int:
    """Width that shows the longest item without eliding."""
    from ..app.ui_zoom import px
    custom=getattr(combo,'popup_content_width',None)
    if callable(custom):return round(custom(font_metrics))
    text = max((font_metrics.horizontalAdvance(combo.itemText(i)) for i in range(combo.count())), default=0)
    icon = combo.iconSize().width() + px(6) if any(
        not combo.itemIcon(i).isNull() for i in range(min(combo.count(), 64))) else 0
    return text + icon + px(64)


def place_native_popup(container: QWidget) -> None:
    """Shown Qt combo popup: as wide as its longest item, below its box."""
    combo = container.parentWidget()
    if not isinstance(combo, QComboBox):
        return
    style_popup(container)   # the theme or zoom may have changed since the box was shown
    view = combo.view()
    if not isinstance(view, QAbstractItemView):
        return
    # Qt sets the scroll bars once, when the container is made: a box built
    # before its window had the theme sheet (StudioComboBox calls view() in
    # its constructor) kept the menu-style "never" and showed no scroll bar.
    view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    hidden = getattr(view, "isRowHidden", None)
    rows = [row for row in range(combo.count()) if not (callable(hidden) and hidden(row))][:combo.maxVisibleItems()]
    from ..app.ui_zoom import px
    # The window is the list plus the shadow's margin left, right and below (2026-12-10): placed and
    # kept on the screen whole, then moved left by the margin so the list lines up with its box.
    shadow = px(SHADOW) if container.property(SHADOWED) else 0
    chrome = max(0, container.height() - view.viewport().height())
    heights = [max(1, view.sizeHintForRow(row)) for row in rows]
    natural = chrome + sum(heights)
    least = chrome + sum(heights[:MIN_ROWS])
    # A box inside a captioned plate opens under the plate (2026-12-20).
    anchor = combo.__dict__.get("popup_anchor") or combo
    width = max(container.width() - 2 * shadow, anchor.width(),
                min(content_width(combo, view.fontMetrics()), anchor.width() * 3))
    container.setGeometry(below_rect(anchor, width + 2 * shadow, natural, least).translated(-shadow, 0))
