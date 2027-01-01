"""Interface zoom for the main pages and dialogs (2026-10-10).

Ctrl+wheel and Ctrl+= / Ctrl+- / Ctrl+0 change one remembered factor shared
by the home, settings, result and proofreading pages and by dialogs. A zoom
step scales stylesheet geometry (font sizes, paddings, radii, minimum sizes),
sizes fixed in code, layout margins and spacing, icon sizes and fonts set in
code; painted widgets read ``zoom_factor()`` or implement
``apply_ui_zoom(factor)``. Nothing is rebuilt: widgets keep their state,
scroll position, selection and focus.

Subtitle Studio keeps its own layout: Ctrl+wheel over it is left to Studio
(the timeline zooms time; Ctrl+drag trimming is untouched). Graphics
canvases (cover editor) keep their own wheel zoom. This is the reading size
of the application only — video subtitle styles and exports never read it.
"""

from __future__ import annotations

import ctypes
import os
import re

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QDialog, QGraphicsView, QLabel,
                               QScrollBar, QSplitterHandle, QStackedWidget, QWidget)

from ..design.interface_zoom import (DEFAULT_PERCENT, SETTINGS_KEY, STEPS, _attr, _class_has, _scope_factor, _settings,  # noqa: F401
                                     _state, effective_factor, logical, px, zoom_factor, zoom_percent)

_QWIDGETSIZE_MAX = (1 << 24) - 1
_PX = re.compile(r"(?<![\w.#-])(\d+(?:\.\d+)?)px")
_WHEEL, _CTRL = QEvent.Type.Wheel, Qt.KeyboardModifier.ControlModifier
_SHEET_CACHE: dict[tuple[str, int], str] = {}


def _has(widget, name) -> bool:
    """``hasattr(widget, name)`` with the same fast miss as :func:`_attr`."""
    return name in widget.__dict__ or _class_has(widget, name)


def _remember(owner, name, value) -> None:
    """Write zoom bookkeeping only when it changed.

    Every setProperty sends a DynamicPropertyChange through the application's
    Python event filters; a repeated pass rewrote ~2,500 unchanged values."""
    if owner.property(name) != value:
        owner.setProperty(name, value)


def _scale_px(value: float, factor: float) -> str:
    # Hairlines (borders, 1–2 px gaps) stay crisp; everything else scales.
    if value <= 2:
        return f"{value:g}px"
    return f"{max(1, round(value * factor))}px"


def scale_qss(sheet: str, factor: float | None = None) -> str:
    factor = zoom_factor() if factor is None else float(factor)
    if not sheet or abs(factor - 1.0) < 1e-6:
        return sheet
    key = (sheet, round(factor * 100))
    cached = _SHEET_CACHE.get(key)
    if cached is None:
        cached = _PX.sub(lambda match: _scale_px(float(match.group(1)), factor), sheet)
        if len(_SHEET_CACHE) > 256:
            _SHEET_CACHE.clear()
        _SHEET_CACHE[key] = cached
    return cached


def set_zoom_percent(percent: int) -> int:
    value = min(STEPS[-1], max(STEPS[0], int(percent)))
    _state["percent"] = value
    _state["touched"] = True
    settings = _settings()
    settings.setValue(SETTINGS_KEY, value)
    settings.sync()
    return value


def step(direction: int) -> int:
    current = zoom_percent()
    if direction > 0:
        larger = [value for value in STEPS if value > current]
        return larger[0] if larger else STEPS[-1]
    smaller = [value for value in STEPS if value < current]
    return smaller[-1] if smaller else STEPS[0]


# ---------------------------------------------------------------- applying
def _excluded(widget: QWidget) -> bool:
    if widget.objectName() == "subtitleStudio" or widget.property("uiZoomExclude"):
        return True
    return isinstance(widget, (QScrollBar, QSplitterHandle))


def _scaled_size(value: int, factor: float, *, maximum: bool) -> int:
    if maximum and value >= _QWIDGETSIZE_MAX:
        return value
    if value <= 0:
        return value
    return min(_QWIDGETSIZE_MAX, max(1, round(value * factor)))


def _apply_sheet(widget: QWidget, factor: float) -> None:
    if _has(widget, "_theme_root_sheet"):
        return  # window theme sheets are scaled by theme_manager.apply_root
    sheet = widget.styleSheet()
    if not sheet and widget.property("_uiZoomSheetLast") in (None, ""):
        return
    base = widget.property("_uiZoomSheetBase")
    if sheet != widget.property("_uiZoomSheetLast"):
        base = sheet  # set (or replaced) by code since the last zoom step
    scaled = scale_qss(base or "", factor)
    _remember(widget, "_uiZoomSheetBase", base or "")
    _remember(widget, "_uiZoomSheetLast", scaled)
    if scaled != sheet:
        from ..design.typography import set_prepared_sheet
        set_prepared_sheet(widget, scaled)


# One entry per dimension: (getter index, property, Qt's stylesheet marker).
_DIMENSIONS = (("min_w", "_q_stylesheet_minw"), ("min_h", "_q_stylesheet_minh"),
               ("max_w", "_q_stylesheet_maxw"), ("max_h", "_q_stylesheet_maxh"))


def _current_sizes(widget):
    minimum, maximum = widget.minimumSize(), widget.maximumSize()
    return {"min_w": minimum.width(), "min_h": minimum.height(), "max_w": maximum.width(), "max_h": maximum.height()}


def _write_sizes(widget, values, current):
    if values["min_w"] != current["min_w"] or values["min_h"] != current["min_h"]:
        widget.setMinimumSize(values["min_w"], values["min_h"])
    if values["max_w"] != current["max_w"] or values["max_h"] != current["max_h"]:
        widget.setMaximumSize(values["max_w"], values["max_h"])


def set_size(widget: QWidget, **logical: int) -> None:
    """Sizes set by code in logical px (min_w/min_h/max_w/max_h; fixed_w and
    fixed_h set both). The current zoom is applied now and on every later
    zoom step; at 100% this is exactly the plain Qt setter."""
    for key, axis in (("fixed_w", "w"), ("fixed_h", "h")):
        if key in logical:
            value = logical.pop(key)
            logical[f"min_{axis}"] = logical[f"max_{axis}"] = value
    factor = effective_factor(widget)
    current = _current_sizes(widget)
    values = dict(current)
    for name, value in logical.items():
        target = _scaled_size(int(value), factor, maximum=name.startswith("max"))
        widget.setProperty(f"_uiZoom_{name}", [int(value), target])
        values[name] = target
    _write_sizes(widget, values, current)


def set_sheet(widget: QWidget, sheet: str, *, emphasis: bool = True) -> None:
    """A widget's own style sheet written in logical px, applied at the
    current zoom right away. The first zoom pass over a lazily built page then
    finds nothing to change, instead of replacing (and re-polishing the whole
    subtree under) a large page sheet a second time (2026-10-12).
    Weighted rules get their bundled face here too (emphasis_qss, 2026-11-13;
    ``emphasis=False`` keeps the sheet's text as it is, only scaled).

    2026-12-10: windows that re-set their sheet on every opening (the chapter bar,
    Looks, the problem report) wrote it unscaled, and the zoom pass at their Show
    re-set it scaled: two re-polishes of the whole window per opening (0.47-0.63 s
    in a user's report at 125 %). Through here an unchanged sheet costs nothing."""
    if emphasis:
        from ..design.typography import emphasis_qss
        sheet = emphasis_qss(sheet)
    factor = effective_factor(widget)
    if abs(factor - 1.0) < 1e-6 and not _state["touched"]:
        if widget.styleSheet() != sheet:
            from ..design.typography import set_prepared_sheet
            set_prepared_sheet(widget, sheet)
        return
    scaled = scale_qss(sheet, factor)
    if widget.property("_uiZoomSheetBase") != sheet:
        widget.setProperty("_uiZoomSheetBase", sheet)
    if widget.property("_uiZoomSheetLast") != scaled:
        widget.setProperty("_uiZoomSheetLast", scaled)
    if widget.styleSheet() != scaled:
        from ..design.typography import set_prepared_sheet
        set_prepared_sheet(widget, scaled)


def logical_sheet(widget: QWidget) -> str:
    """``widget``'s own style sheet in logical px: what code last wrote, before the zoom scaled it."""
    sheet = widget.styleSheet()
    if sheet and sheet == widget.property("_uiZoomSheetLast"):
        return widget.property("_uiZoomSheetBase") or sheet
    return sheet


def set_layout(layout, margins=None, spacing=None) -> None:
    """Layout margins/spacing set by code in logical px (see set_size)."""
    current_margins = layout.contentsMargins()
    base = layout.property("_uiZoomLayout")
    values = list(base) if base is not None else [current_margins.left(), current_margins.top(),
                                                   current_margins.right(), current_margins.bottom(), layout.spacing()]
    if margins is not None:
        values[:4] = [int(value) for value in margins]
    if spacing is not None:
        values[4] = int(spacing)
    factor = effective_factor(layout.parentWidget())
    target = [value if value <= 0 else max(1, round(value * factor)) for value in values]
    layout.setProperty("_uiZoomLayout", values)
    layout.setProperty("_uiZoomLayoutLast", target)
    layout.setContentsMargins(*target[:4])
    if values[4] >= 0:
        layout.setSpacing(target[4])


def _apply_sizes(widget: QWidget, factor: float) -> None:
    if widget.property("uiZoomOwnSize"):
        return  # the widget sizes itself from zoom_factor()
    current = _current_sizes(widget)
    values = dict(current)
    for name, qss_marker in _DIMENSIONS:
        if widget.property(qss_marker):
            continue  # set by the (already scaled) stylesheet
        value = current[name]
        record = widget.property(f"_uiZoom_{name}")
        if record is None:
            if value <= 0 or value >= _QWIDGETSIZE_MAX:
                continue
            base = value  # first sight: what the code set at construction
        else:
            base, last = int(record[0]), int(record[1])
            if value != last:
                base = value  # set again by code since the last zoom step
        target = _scaled_size(base, factor, maximum=name.startswith("max"))
        _remember(widget, f"_uiZoom_{name}", [base, target])
        values[name] = target
    _write_sizes(widget, values, current)


def _apply_icon(widget: QWidget, factor: float) -> None:
    if not isinstance(widget, (QAbstractButton, QAbstractItemView)):
        return
    size = widget.iconSize()
    current = (size.width(), size.height())
    base, last = widget.property("_uiZoomIcon"), widget.property("_uiZoomIconLast")
    if base is None or last is None or tuple(last) != current:
        base = current
    target = (max(1, round(base[0] * factor)), max(1, round(base[1] * factor)))
    _remember(widget, "_uiZoomIcon", list(base))
    _remember(widget, "_uiZoomIconLast", list(target))
    if target != current:
        widget.setIconSize(QSize(*target))


def _apply_font(widget: QWidget, factor: float, native=None) -> None:
    if not widget.testAttribute(Qt.WidgetAttribute.WA_SetFont):
        if native is None or factor == 1 or not native.inherited_font(widget):
            return
    font = widget.font()
    pixel = font.pixelSize()
    current = pixel if pixel > 0 else font.pointSizeF()
    base, last = widget.property("_uiZoomFont"), widget.property("_uiZoomFontLast")
    if base is None or last is None or abs(float(last) - float(current)) > 1e-3:
        base = current
    target = max(1, round(base * factor)) if pixel > 0 else max(1.0, float(base) * factor)
    _remember(widget, "_uiZoomFont", float(base))
    _remember(widget, "_uiZoomFontLast", float(target))
    if abs(float(target) - float(current)) > 1e-3:
        if pixel > 0:
            font.setPixelSize(int(target))
        else:
            font.setPointSizeF(float(target))
        widget.setFont(font)


def _apply_layout(layout, factor: float) -> None:
    if layout is None:
        return
    margins = layout.contentsMargins()
    current = (margins.left(), margins.top(), margins.right(), margins.bottom(), layout.spacing())
    base, last = layout.property("_uiZoomLayout"), layout.property("_uiZoomLayoutLast")
    if base is None or last is None or tuple(last) != current:
        base = current
    target = tuple(value if value <= 0 else max(1, round(value * factor)) for value in base)
    _remember(layout, "_uiZoomLayout", list(base))
    _remember(layout, "_uiZoomLayoutLast", list(target))
    if target != current:
        layout.setContentsMargins(*target[:4])
        if base[4] >= 0:
            layout.setSpacing(target[4])
    for index in range(layout.count()):
        item = layout.itemAt(index)
        child = item.layout() if item is not None else None
        if child is not None:
            _apply_layout(child, factor)


def protect_studio(page: QWidget | None, factor: float | None = None) -> None:
    """Keep Subtitle Studio at its own size while the rest is zoomed.

    The window sheet (scaled) also reaches Studio's widgets. A widget's own
    sheet always wins over inherited ones, so Studio's sheet is prefixed
    with the unscaled window sheet whenever the zoom is not 100%."""
    if page is None:
        return
    if page.__dict__.get('_theme_component_scope', False):
        # Managed Studio's complete, unscaled sheet includes the window rules
        # exactly once, regardless of Home zoom. theme_scopes owns its update.
        from ..design.theme_scopes import apply_scope
        apply_scope(page)
        return
    factor = zoom_factor() if factor is None else float(factor)
    app = QApplication.instance()
    window_sheet = getattr(app, "_theme_window_qss", "") if app is not None else ""
    current = page.styleSheet()
    base = page.property("_uiZoomStudioBase")
    if base is None or current != page.property("_uiZoomStudioLast"):
        base = current  # Studio or the theme manager set a new sheet
    # theme_scopes.apply_scope already prefixes the unscaled window sheet.
    # Prefixing it again restyled the whole Studio a second time on every
    # zoom step and theme refresh, with the window sheet twice (2026-11-14).
    prefixed = bool(window_sheet) and base.startswith(window_sheet)
    target = (window_sheet + base) if abs(factor - 1.0) > 1e-6 and window_sheet and not prefixed else base
    page.setProperty("_uiZoomStudioBase", base)
    page.setProperty("_uiZoomStudioLast", target)
    if target != current:
        page.setStyleSheet(target)


def _fit_dialog(dialog: QWidget, factor: float) -> None:
    """A dialog grows with the zoom from its own 100% size, within the screen."""
    current = (dialog.width(), dialog.height())
    record = dialog.property("_uiZoomWindow")
    if record is None:
        base = (round(current[0] / factor), round(current[1] / factor)) if dialog.property("_uiZoomShownAt") else current
    else:
        base, last = tuple(record[:2]), tuple(record[2:])
        if current != last:
            base = (round(current[0] / factor), round(current[1] / factor))  # resized by the user or by code
    screen = dialog.screen() or QApplication.primaryScreen()
    area = screen.availableGeometry() if screen is not None else None
    target = (round(base[0] * factor), round(base[1] * factor))
    if area is not None:
        target = (min(target[0], int(area.width() * 0.92)), min(target[1], int(area.height() * 0.92)))
    target = (max(target[0], dialog.minimumWidth()), max(target[1], dialog.minimumHeight()))
    dialog.setProperty("_uiZoomWindow", [base[0], base[1], target[0], target[1]])
    if target != current:
        dialog.resize(*target)
        parent = dialog.parentWidget()
        anchor = parent.window().frameGeometry() if parent is not None else (area if area is not None else None)
        if anchor is not None:
            frame = dialog.frameGeometry()
            frame.moveCenter(anchor.center())
            if area is not None:
                frame.moveLeft(max(area.left(), min(frame.left(), area.right() - frame.width())))
                frame.moveTop(max(area.top(), min(frame.top(), area.bottom() - frame.height())))
            dialog.move(frame.topLeft())


def apply_to(root: QWidget | None, factor: float | None = None, *, defer_pages=False) -> int:
    """Scale ``root``'s subtree to ``factor``; returns widgets visited."""
    if root is None:
        return 0
    factor = effective_factor(root) if factor is None else float(factor)
    if abs(factor - 1.0) < 1e-6 and not _state["touched"] and root.property("_uiZoomApplied") is None:
        return 0  # nothing was ever scaled: leave startup alone
    # A hidden branch can catch up on Show only when that hook is installed.
    show_hook = defer_pages and hasattr(QApplication.instance(), '_theme_root_filter')
    root._page_zoom_factor = factor
    _remember(root, "_uiZoomApplied", round(factor * 100))
    visited = 0
    if isinstance(root, QDialog) and root.isWindow():
        _fit_dialog(root, factor)
    native = QApplication.instance().__dict__.get('_native_style')
    stack = [(root,factor)]
    while stack:
        widget,factor = stack.pop()
        widget.__dict__.pop('_deferred_page_zoom',None)
        factor = _scope_factor(widget,factor)
        if widget.objectName() == "subtitleStudio":
            protect_studio(widget, factor)
            continue
        if _excluded(widget):
            continue
        visited += 1
        _apply_sheet(widget, factor)
        if not widget.isWindow():
            _apply_sizes(widget, factor)
        _apply_icon(widget, factor)
        _apply_font(widget, factor, native)
        _apply_layout(widget.layout(), factor)
        if type(widget).__module__.startswith("twobyteasr"):
            widget.updateGeometry()  # painted widgets measure from zoomed fonts
        hook = _attr(widget, "apply_ui_zoom")
        if callable(hook):
            try:
                hook(factor)
            except Exception:
                pass
        children = widget.findChildren(QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly)
        pages = isinstance(widget, QStackedWidget)
        if not defer_pages and not pages:
            stack.extend((child, factor) for child in children)
            continue
        if pages and defer_pages and not show_hook and not widget.__dict__.get('_deferred_zoom_connected'):
            def scale_selected(i, stack=widget):
                page = stack.widget(i)
                pending = None if page is None else page.__dict__.pop('_deferred_page_zoom', None)
                if pending is not None:
                    apply_to(page, pending, defer_pages=True)
            widget.currentChanged.connect(scale_selected)
            widget._deferred_zoom_connected = True
        for child in children:
            if show_hook and child.isWindow():
                continue  # independent dialogs get their own pass at the user's scale
            if pages and widget.indexOf(child) >= 0:
                # QStackedLayout includes hidden pages in its minimum. A page
                # that was actually enlarged must shrink with its siblings.
                previous = child.__dict__.get('_page_zoom_factor', 1.)
                if defer_pages and child is not widget.currentWidget() and factor >= previous:
                    child._deferred_page_zoom = factor
                    continue
                child._page_zoom_factor = factor
            elif show_hook and child.isHidden():
                child._deferred_page_zoom = factor
                continue
            stack.append((child, factor))
    return visited


class _StructureChanges(QObject):
    """Only invalidate registered ancestors. ChildAdded can precede the child's constructor."""

    def eventFilter(self, owner, event):
        if isinstance(owner, QWidget):
            while owner is not None:
                state = owner.__dict__
                if '_zoom_structure' in state:
                    state['_zoom_structure'] += 1
                if owner.isWindow():
                    break
                owner = owner.parentWidget()
        return False


def apply_to_changed(root: QWidget | None, factor: float | None = None) -> int:
    """Skip unchanged pages without counting descendants or missing same-count replacements."""
    if root is None:
        return 0
    factor = zoom_factor() if factor is None else float(factor)
    if abs(factor - 1.0) < 1e-6 and not _state["touched"] and root.property("_uiZoomApplied") is None:
        return 0
    app = QApplication.instance()
    if not hasattr(app, '_zoom_structure_filter'):
        from ..design.app_events import listen
        app._zoom_structure_filter = _StructureChanges(app)
        listen(app._zoom_structure_filter, (QEvent.Type.ChildAdded, QEvent.Type.ChildRemoved))
    state = root.__dict__
    version = (round(factor * 100), state.setdefault('_zoom_structure', 0), getattr(app, '_theme_version', 0))
    if (state.get('_zoom_version') == version and root.property('_uiZoomApplied') == version[0]
            and '_deferred_page_zoom' not in state):
        return 0
    visited = apply_to(root, factor, defer_pages=True)
    state['_zoom_version'] = version
    return visited


# --------------------------------------------------------------- controller
def window_shown(window: QWidget) -> None:
    """A top-level window (dialog, menu, popup) was shown: give it the zoom.

    Called from the theme manager's existing Show hook, so the zoom adds no
    Python call to every other Qt event."""
    if zoom_percent() == DEFAULT_PERCENT and not _state["touched"]:
        return
    controller = getattr(QApplication.instance(), "_ui_zoom_controller", None)
    if controller is not None and window is controller._toast:
        return
    if getattr(window, '_owns_theme_sheet', False):
        apply_to_changed(window)
    else:
        apply_to(window, defer_pages=True)


def _shows_studio(window) -> bool:
    if window is None:
        return False
    return any(page.isVisible() for page in window.findChildren(QWidget, "subtitleStudio"))


def _zoomable(widget) -> bool:
    if not isinstance(widget, QWidget):
        return False
    current = widget
    while current is not None:
        if current.objectName() == "subtitleStudio" or current.property("ownsCtrlWheel"):
            return False  # Studio: the timeline zooms time; Ctrl+drag trims
        if isinstance(current, QGraphicsView):
            return False  # canvases zoom their own content
        current = current.parentWidget()
    # 2026-10-18 (user: in the workbench Ctrl+wheel zoomed the timeline and the
    # interface). While a window shows the workbench, none of it zooms the
    # interface: not its edges outside the page, nor a tool window floating
    # over it (overlays, the tour). Dialogs keep their own zoom.
    top = widget.window()
    if _shows_studio(top):
        return False
    owner = top.parentWidget()
    if owner is not None and not isinstance(top, QDialog) and _shows_studio(owner.window()):
        return False
    return True


if os.name == "nt":
    from ctypes import wintypes as _wt

    class _MSG(ctypes.Structure):
        _fields_ = [("hwnd", _wt.HWND), ("message", _wt.UINT), ("wParam", _wt.WPARAM), ("lParam", _wt.LPARAM),
                    ("time", _wt.DWORD), ("pt", _wt.POINT)]


def _widget_at_native_point(hwnd, lparam):
    """The widget under a WM_MOUSEWHEEL point (screen pixels in lParam)."""
    from ctypes import wintypes
    x = ctypes.c_short(lparam & 0xFFFF).value
    y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
    root = ctypes.windll.user32.GetAncestor(wintypes.HWND(hwnd), 2) if hwnd else 0  # GA_ROOT
    window = QWidget.find(int(root or hwnd)) if (root or hwnd) else None
    if window is None:
        return None
    window = window.window()
    rect = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(wintypes.HWND(int(window.winId())), ctypes.byref(rect)):
        return None
    ratio = window.devicePixelRatioF() or 1.0
    frame = window.frameGeometry()
    from PySide6.QtCore import QPoint
    global_point = QPoint(frame.x() + round((x - rect.left) / ratio), frame.y() + round((y - rect.top) / ratio))
    local = window.mapFromGlobal(global_point)
    return window.childAt(local) or window


class _NativeWheel(QAbstractNativeEventFilter):
    """Ctrl+wheel from the Windows message itself (WM_MOUSEWHEEL only).

    An application event filter would run Python for every Qt event in the
    whole app; this sees only native messages and returns at once for all
    but a Ctrl+wheel."""

    def __init__(self, controller):
        super().__init__()
        self.controller = controller

    def nativeEventFilter(self, event_type, message):
        if event_type not in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            return False, 0
        try:
            msg = ctypes.cast(int(message), ctypes.POINTER(_MSG)).contents
        except (TypeError, ValueError):
            return False, 0
        # WM_MOUSEWHEEL with MK_CONTROL; not with Shift or a mouse button held.
        if msg.message != 0x020A or not (msg.wParam & 0x0008) or msg.wParam & 0x0007:
            return False, 0
        target = _widget_at_native_point(int(msg.hwnd or 0), msg.lParam)
        if target is None or not _zoomable(target):
            return False, 0
        delta = ctypes.c_short((msg.wParam >> 16) & 0xFFFF).value
        self.controller.wheel(delta)
        return True, 0


class ZoomController(QObject):
    """Ctrl+wheel / Ctrl+= / Ctrl+- / Ctrl+0 → one remembered interface zoom."""

    changed = Signal(int)

    def __init__(self, app: QApplication, window: QWidget):
        super().__init__(app)
        self._app, self._window = app, window
        self._pending = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(60)
        self._timer.timeout.connect(self._commit)
        self._settled = QTimer(self)
        self._settled.setSingleShot(True)
        self._settled.setInterval(180)
        self._settled.timeout.connect(self.apply_all)
        self._toast = None
        self._wheel_rest = 0
        from PySide6.QtGui import QKeySequence, QShortcut
        self._shortcuts = []
        bindings = {}
        for action_id, keys, handler in (("app.zoom_reset", "Ctrl+0", lambda: self._key(DEFAULT_PERCENT)),
                                         ("app.zoom_in", "Ctrl+=", lambda: self._key(step(1))),
                                         ("app.zoom_in_alt", "Ctrl++", lambda: self._key(step(1))),
                                         ("app.zoom_out", "Ctrl+-", lambda: self._key(step(-1)))):
            shortcut = QShortcut(QKeySequence(keys), window)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(handler)
            self._shortcuts.append(shortcut)
            bindings[action_id] = shortcut
        self._reset_shortcut = bindings["app.zoom_reset"]  # its key is named in the toast
        try:
            from ..studio.shortcut_registry import keep_keys
            keep_keys(bindings)  # customizable in 应用设置 → 快捷键
        except Exception:
            pass  # defaults above stay in effect
        if os.name == "nt":
            self._native = _NativeWheel(self)
            app.installNativeEventFilter(self._native)
        else:
            from ..design.app_events import listen_types
            listen_types(self, 'Wheel')

    def _key(self, percent):
        target = QApplication.focusWidget() or QApplication.activeWindow() or self._window
        if _zoomable(target):
            self.request(percent)

    def wheel(self, delta):
        self._wheel_rest += delta
        if abs(self._wheel_rest) >= 60:
            self.request(step(1 if self._wheel_rest > 0 else -1), wheel=True)
            self._wheel_rest = 0

    def eventFilter(self, watched, event):
        # Non-Windows fallback only (Windows uses _NativeWheel).
        if event.type() == _WHEEL and event.modifiers() == _CTRL and _zoomable(watched):
            self.wheel(event.angleDelta().y() or event.pixelDelta().y())
            event.accept()
            return True
        return False

    # applying -------------------------------------------------------------
    def request(self, percent: int, *, wheel=False) -> None:
        self._settled.stop()
        self._pending = min(STEPS[-1], max(STEPS[0], int(percent)))
        if '_native_style' in self._app.__dict__:
            # Coalesce the wheel burst and toast into the same layout pass.
            self._timer.start(0)
            return
        self._show_toast(self._pending)
        self._timer.start(60 if wheel else 16)

    def _commit(self) -> None:
        percent, self._pending = self._pending, None
        if percent is None:
            return
        if percent == zoom_percent() and _state["touched"]:
            return
        set_zoom_percent(percent)
        self.apply_all()
        if '_native_style' in self._app.__dict__:
            self._show_toast(percent)
        self.changed.emit(percent)
        # Responsive code reacts to the relayout this caused and may re-set
        # constant sizes; one more pass after it settles scales those too.
        self._settled.start()

    def apply_all(self) -> None:
        factor = zoom_factor()
        filter_ = getattr(self._app, "_theme_root_filter", None)
        for window in list(self._app.topLevelWidgets()):
            if not window.isVisible() or window is self._toast:
                continue
            if filter_ is not None and window.parentWidget() is None and window.objectName() != "subtitleStudio":
                filter_.apply_root(window)
            apply_to(window, factor, defer_pages=True)
            if '_native_style' in self._app.__dict__:
                pin = window.__dict__.get('home_studio_pin')
                if pin is not None and pin.card.isVisible():
                    # The floating library card follows the right column.
                    # Settle its geometry before the native viewport paints,
                    # rather than leaving the old height for an extra frame.
                    window.layout().activate()
                    window.content_layout.activate()
                    window.pages.layout().activate()
                    # This call satisfies the pending zero-delay home fit.
                    # Any new request raised during it still runs normally.
                    fit = window.__dict__.get('_home_fit_timer')
                    if fit is not None:
                        fit.stop()
                    window._fit_home_rhythm()
                    pin._sync_timer.stop()
                    pin.sync(fit_now=True)

    def _show_toast(self, percent: int) -> None:
        window = QApplication.activeWindow() or self._window
        if window is None:
            return
        if self._toast is None or self._toast.parent() is not window:
            if self._toast is not None:
                self._toast.deleteLater()
            self._toast = QLabel(window)
            self._toast.setObjectName("uiZoomToast")
            self._toast.setProperty("uiZoomExclude", True)
            self._toast.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._toast.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._toast_timer = QTimer(self._toast)
            self._toast_timer.setSingleShot(True)
            self._toast_timer.timeout.connect(self._toast.hide)
        from ..i18n import tr
        from ..design.ui_theme import theme_definition
        from ..design.theme_manager import theme_key
        from ..design.typography import emphasis_qss
        theme = theme_definition(theme_key())
        self._toast.setStyleSheet(emphasis_qss(
            f"QLabel#uiZoomToast {{ background: {theme.surface_elevated}; color: {theme.text};"
            f" border: 1px solid {theme.border_strong}; border-radius: 10px; padding: 8px 16px;"
            f" font-size: 15px; font-weight: 600; }}"))
        self._toast.setText(tr("界面大小 {percent}%  ·  {key} 恢复默认", percent=percent, key=self._reset_key_text()))
        self._toast.adjustSize()
        self._toast.move(max(0, (window.width() - self._toast.width()) // 2), 72)
        self._toast.raise_()
        self._toast.show()
        self._toast_timer.start(1400)

    def _reset_key_text(self):
        """The reset key as the shortcut has it now (customizable in 应用设置 → 快捷键)."""
        from PySide6.QtGui import QKeySequence
        from ..i18n import tr
        from ..studio.shortcut_registry import display
        try:
            key = self._reset_shortcut.key().toString(QKeySequence.SequenceFormat.PortableText)
        except RuntimeError:  # the window behind the shortcut was deleted
            key = ""
        return display(key) if key else tr("未绑定")


def reapply_all(app: QApplication | None = None) -> None:
    """After a theme change re-set pages' own sheets: scale them again."""
    app = app or QApplication.instance()
    if app is None or (zoom_percent() == DEFAULT_PERCENT and not _state["touched"]):
        return
    for window in list(app.topLevelWidgets()):
        if window.isVisible():
            apply_to(window, defer_pages=True)


def install(app: QApplication, window: QWidget) -> ZoomController:
    controller = getattr(app, "_ui_zoom_controller", None)
    if controller is None:
        controller = ZoomController(app, window)
        app._ui_zoom_controller = controller
    if zoom_percent() != DEFAULT_PERCENT:
        apply_to(window)
    return controller
