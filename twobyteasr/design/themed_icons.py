"""Theme-aware icon generation and refresh registry.

qtawesome rasterizes icons at creation time, so a dark icon stays dark when
the app switches to a dark theme. Every themed icon is generated from a
semantic role mapped to the active theme's text tokens, and buttons/tabs
register themselves through dynamic properties so ``refresh_themed_icons``
can re-rasterize just the theme-sensitive icons on theme switch.
"""

from __future__ import annotations

from pathlib import Path
from functools import lru_cache
import sys
import weakref

from PySide6.QtCore import QRect, QSize
from PySide6.QtGui import QAction, QColor, QFontDatabase, QFontMetricsF, QIcon, QIconEngine, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QAbstractButton, QTabWidget, QWidget

import qtawesome as qta

from .ui_theme import ThemeDefinition, theme_definition

ICON_ROLES = (
    "primary", "secondary", "muted", "disabled", "on_accent", "accent", "warning",
    "window_control", "toolbar_primary", "toolbar_secondary", "toolbar_disabled",
    "zone_studio", "zone_ai", "zone_content",
)

_BUTTON_PROPERTY = "_themed_icon"          # (name, role) on QAbstractButton
_TABS_PROPERTY = "_themed_tab_icons"       # [(name, role)] on QTabWidget
_FONT_FALLBACK_PRIMED = False
_THEMED_OBJECTS = weakref.WeakSet()
_PIXMAP_CACHE: dict[tuple[str, str, int, int, int, str], QPixmap] = {}
_NORMAL_PIXMAP_CACHE: dict[tuple[str, int, int, int], QPixmap] = {}


def _prime_platform_font_fallback() -> None:
    global _FONT_FALLBACK_PRIMED
    if _FONT_FALLBACK_PRIMED:
        return
    app = QApplication.instance()
    if app is None:
        return
    import time
    started = time.perf_counter()
    if sys.platform == "win32":
        families = {str(item).casefold() for item in QFontDatabase.families()}
        if "microsoft yahei ui" not in families:
            fallback = Path("C:/Windows/Fonts/msyh.ttc")
            if fallback.is_file():
                QFontDatabase.addApplicationFont(str(fallback))
    # The first font with a fallback list makes Qt's DirectWrite database
    # open every installed font family; normally ~0.1 s, but seconds when a
    # sign-in session holds thousands of registered font copies. Timed so
    # startup traces show this machine-state cost separately.
    QFontMetricsF(app.font()).horizontalAdvance("字幕")
    _FONT_FALLBACK_PRIMED = True
    from ..diagnostics.startup_trace import mark
    mark("FONT_FALLBACK_READY", duration_ms=round((time.perf_counter() - started) * 1000, 1))


def _active_theme(theme: ThemeDefinition | None) -> ThemeDefinition:
    """Resolve the persisted theme when the caller did not pin one."""
    if theme is not None:
        return theme
    from .theme_manager import theme_key

    return theme_definition(theme_key())


def icon_role_color(role: str, theme: ThemeDefinition | None = None) -> str:
    active = _active_theme(theme)
    return {
        "primary": active.text,
        "secondary": active.text_secondary,
        "muted": active.text_muted,
        "disabled": active.disabled,
        "on_accent": active.text_on_accent,
        "accent": active.accent_text,
        "warning": active.warning,
        "window_control": active.text,
        "toolbar_primary": active.text,
        "toolbar_secondary": active.text_secondary,
        "toolbar_disabled": active.disabled,
        # Home section hues (2026-10-23): the icon on a section's tonal button.
        "zone_studio": active.zone_colors.get("studio", active.accent_text),
        "zone_ai": active.zone_colors.get("ai", active.accent_text),
        "zone_content": active.zone_colors.get("content", active.accent_text),
    }.get(str(role), active.text)


# A play triangle's visual centre sits right of its box centre; nudge it so it
# reads centred inside round play buttons (2026-10-14).
_OPTICAL_OPTIONS = {"fa5s.play": {"offset": (0.08, 0.0)}}


def prepare_icons(root):
    """Draw the icons ``root`` will show, a few milliseconds a turn: its first paint finds them drawn."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QAbstractButton, QWidget
    from shiboken6 import isValid
    from .gui_slices import GuiSlice
    budget, waiting = GuiSlice(), [root]
    while waiting:
        yield from budget.checkpoint()
        widget = waiting.pop()
        if not isValid(widget):
            continue
        if isinstance(widget, QAbstractButton) and not widget.icon().isNull():
            widget.icon().pixmap(widget.iconSize(), widget.devicePixelRatioF(),
                                 QIcon.Mode.Normal if widget.isEnabled() else QIcon.Mode.Disabled,
                                 QIcon.State.On if widget.isChecked() else QIcon.State.Off)
        waiting.extend(child for child in widget.findChildren(
            QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly) if not child.isHidden())


class _CachedIconEngine(QIconEngine):
    """A qtawesome icon rasterized once per pixel size, mode and state.

    qtawesome draws the glyph with QPainter text on every paint. Toolbars
    repaint on each step of a panel-divider drag; 2026-10-22 that was about
    35 glyph renders per step in the Studio. Theme changes build new icons
    (``refresh_themed_icons``), so a cache never outlives its colours.
    """

    def __init__(self, source: QIcon, cache: dict | None = None):
        super().__init__()
        self._source = source
        self._cache = {} if cache is None else cache

    def pixmap(self, size, mode, state):  # noqa: D401 - Qt override
        key = (size.width(), size.height(), mode.value, state.value)
        cached = self._cache.get(key)
        if cached is None:
            # dpr 1.0: ``size`` is already in device pixels here.
            cached = self._source.pixmap(size, 1.0, mode, state)
            self._cache[key] = cached
        return QPixmap(cached)

    def scaledPixmap(self, size, mode, state, scale):  # noqa: N802 - Qt override
        # Qt 6.9 passes the logical size and the device pixel ratio.
        scale = max(1.0, float(scale))
        pixmap = self.pixmap(QSize(max(1, round(size.width() * scale)), max(1, round(size.height() * scale))),
                             mode, state)
        pixmap.setDevicePixelRatio(scale)
        return pixmap

    def paint(self, painter, rect, mode, state):
        device = painter.device()
        dpr = float(device.devicePixelRatioF()) if device is not None else 1.0
        pixmap = self.pixmap(QSize(max(1, round(rect.width() * dpr)), max(1, round(rect.height() * dpr))),
                             mode, state)
        painter.drawPixmap(rect, pixmap)

    def actualSize(self, size, mode, state):  # noqa: N802 - Qt override
        return self._source.actualSize(size, mode, state)

    def clone(self):
        return _CachedIconEngine(self._source, self._cache)


@lru_cache(maxsize=256)
def _colored_icon(name: str, color: str) -> QIcon:
    return QIcon(_CachedIconEngine(qta.icon(name, color=color)))


def colored_icon(name: str, color) -> QIcon:
    # Explicit colours are immutable; copies share the raster cache. Unknown
    # colour objects keep qtawesome's existing interpretation.
    from .app_icons import app_icon, is_app_icon
    if is_app_icon(name):
        return app_icon(name, color if isinstance(color, str) else QColor(color).name())
    if isinstance(color, str):
        return QIcon(_colored_icon(str(name), color))
    return QIcon(_CachedIconEngine(qta.icon(name, color=color)))


def themed_icon(name: str, role: str = "primary", theme: ThemeDefinition | None = None) -> QIcon:
    active = _active_theme(theme)
    color = icon_role_color(role, active)
    from .app_icons import app_icon, is_app_icon
    if is_app_icon(name):  # 2026-11-14: icons the font lacks (工程音量, 次要角色)
        return app_icon(name, color, active.disabled)
    _prime_platform_font_fallback()
    return QIcon(_themed_qicon(str(name), color, active.disabled))


@lru_cache(maxsize=512)
def _themed_qicon(name: str, color: str, disabled: str) -> QIcon:
    # One raster cache per glyph and colours, shared by every button showing
    # it (2026-11-19: the Studio's first paint rasterized each copy itself).
    return QIcon(_CachedIconEngine(qta.icon(name, color=color, color_active=color, color_disabled=disabled,
                                            **_OPTICAL_OPTIONS.get(name, {}))))


def cached_icon_pixmap(
    name: str,
    color: str,
    size: QSize,
    *,
    device_pixel_ratio: float = 1.0,
    state: str = "normal",
) -> QPixmap:
    """Synchronously rasterize an icon with a guaranteed normal fallback."""

    from .app_icons import icon_pixmap, is_app_icon
    if is_app_icon(name):
        return icon_pixmap(name, color, size, device_pixel_ratio)
    _prime_platform_font_fallback()
    width, height = max(1, int(size.width())), max(1, int(size.height()))
    dpr_key = max(100, round(max(1.0, float(device_pixel_ratio)) * 100))
    state_key = str(state or "normal")
    key = (str(name), str(color), width, height, dpr_key, state_key)
    cached = _PIXMAP_CACHE.get(key)
    if cached is not None and not cached.isNull():
        return QPixmap(cached)

    dpr = dpr_key / 100.0
    icon = qta.icon(str(name), color=str(color))
    try:
        pixmap = icon.pixmap(QSize(width, height), dpr)
    except TypeError:
        pixmap = icon.pixmap(max(1, round(width * dpr)), max(1, round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
    normal_key = (str(name), width, height, dpr_key)
    if pixmap.isNull():
        fallback = _NORMAL_PIXMAP_CACHE.get(normal_key)
        if fallback is not None and not fallback.isNull():
            pixmap = QPixmap(fallback)
    if pixmap.isNull():
        # qtawesome is synchronous, so this means its font/icon source is not
        # usable. Fail in development instead of silently painting a blank.
        raise RuntimeError(f"timeline icon rasterization returned null: {name}")
    _PIXMAP_CACHE[key] = QPixmap(pixmap)
    if state_key == "normal" or normal_key not in _NORMAL_PIXMAP_CACHE:
        _NORMAL_PIXMAP_CACHE[normal_key] = QPixmap(pixmap)
    return pixmap


def paint_cached_icon(
    painter: QPainter,
    name: str,
    color: str,
    rect: QRect,
    *,
    state: str = "normal",
) -> QPixmap:
    device = painter.device()
    dpr = float(getattr(device, "devicePixelRatioF", lambda: 1.0)() or 1.0)
    pixmap = cached_icon_pixmap(
        name,
        color,
        rect.size(),
        device_pixel_ratio=dpr,
        state=state,
    )
    painter.drawPixmap(rect, pixmap)
    return pixmap


def clear_icon_pixmap_cache() -> None:
    _PIXMAP_CACHE.clear()
    _NORMAL_PIXMAP_CACHE.clear()


def install_themed_icon(button: QAbstractButton | QAction, name: str, role: str = "primary") -> None:
    """Set a role-driven icon and remember it for theme refreshes."""
    button.setProperty(_BUTTON_PROPERTY, (str(name), str(role)))
    _THEMED_OBJECTS.add(button)
    button.setIcon(themed_icon(name, role))


def install_themed_tabs(tabs: QTabWidget, entries: list[tuple[str, str]]) -> None:
    """Remember [(icon_name, role)] so tab icons can be re-rasterized."""
    payload = [(str(name), str(role)) for name, role in entries]
    tabs.setProperty(_TABS_PROPERTY, payload)
    _THEMED_OBJECTS.add(tabs)
    for index, (name, role) in enumerate(payload):
        tabs.setTabIcon(index, themed_icon(name, role))


def refresh_themed_icons(app: QApplication | None = None) -> int:
    """Re-rasterize registered icons for the active theme. Returns count."""
    app = app or QApplication.instance()
    if app is None:
        return 0
    refreshed = 0
    from shiboken6 import isValid
    from .theme_updates import dispatch
    for widget in tuple(_THEMED_OBJECTS):
        if not isValid(widget):
            continue
        if isinstance(widget, QWidget) and not widget.isVisible():
            widget._theme_icon_pending = True
            continue
        dispatch(lambda widget=widget: refresh_widget_icons(widget))
        refreshed += 1
    return refreshed


def refresh_widget_icons(widget):
    from shiboken6 import isValid
    if not isValid(widget):
        return
    widget._theme_icon_pending = False
    if isinstance(widget, (QAbstractButton, QAction)):
            spec = widget.property(_BUTTON_PROPERTY)
            if isinstance(spec, tuple) and len(spec) == 2:
                widget.setIcon(themed_icon(spec[0], spec[1]))
    elif isinstance(widget, QTabWidget):
            specs = widget.property(_TABS_PROPERTY)
            if isinstance(specs, list):
                for index, spec in enumerate(specs):
                    if isinstance(spec, tuple) and len(spec) == 2 and index < widget.count():
                        widget.setTabIcon(index, themed_icon(spec[0], spec[1]))


def widget_has_themed_icons(widget: QWidget) -> bool:
    return widget.property(_BUTTON_PROPERTY) is not None or widget.property(_TABS_PROPERTY) is not None
