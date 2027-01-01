"""Runtime application theme registry and Qt palette/QSS application."""

from __future__ import annotations

import os
import time
from weakref import WeakValueDictionary

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QWidget

from .ui_theme import DEFAULT_THEME_KEY, THEMES, ThemeDefinition, theme_definition
from ..app.lazy_pages import existing_page
from .typography import emphasized
from .interface_zoom import _attr


def _trace_mark(label: str, start: float | None = None) -> float:
    """Optional phase timer for theme apply (TWOBYTEASR_THEME_TRACE=1)."""
    now = time.perf_counter()
    if os.environ.get("TWOBYTEASR_THEME_TRACE") == "1":
        elapsed = f"{now - start:.3f}s" if start is not None else "0"
        print(f"[theme-trace] {label}: {elapsed}", flush=True)
    return now


SETTINGS_ORG = "2ByteASR"
SETTINGS_APP = "2ByteASR"
_volatile_theme_keys: dict[str, str] = {}


_PARENT_CHANGE = QEvent.Type.ParentChange
_POLISH = QEvent.Type.Polish
_SHOW = QEvent.Type.Show


class _ThemeRootFilter(QObject):
    """Theme new independent windows before their first paint."""

    _library_names = {"projectLibraryScroll", "projectLibraryViewport", "projectLibraryPage"}

    def __init__(self, app):
        super().__init__(app)
        self.targets = WeakValueDictionary()
        self._native = app.__dict__.get('_native_style')
        # The first theme may be installed after an existing window was polished.
        for widget in app.allWidgets():
            self.register(widget)
            if self._native is not None:
                self._native.prepare(widget)

    def register(self, widget):
        if (widget.__dict__.get('_secondary_theme_surface') or callable(_attr(widget, 'refresh_theme_palette'))
                or widget.objectName() in self._library_names):
            self.targets[id(widget)] = widget

    def notify(self, app):
        from shiboken6 import isValid
        from .theme_updates import dispatch

        version = app._theme_version
        for widget in tuple(self.targets.values()):
            if not isValid(widget):
                continue
            if widget.objectName() in self._library_names:
                widget.setProperty("themeKey", app._applied_theme_key)
            if not widget.isVisible():
                widget._theme_refresh_pending = True
                continue
            if widget.__dict__.get('_secondary_theme_surface'):
                from .studio_theme import refresh_secondary_surface_theme
                refresh_secondary_surface_theme(widget)
            if callable(_attr(widget, 'refresh_theme_palette')):
                dispatch(lambda w=widget: self._refresh(w, version))

    @staticmethod
    def _refresh(widget, version):
        from shiboken6 import isValid
        if not isValid(widget) or widget.__dict__.get('_palette_applied') == version:
            return
        if not widget.isVisible():
            widget._theme_refresh_pending = True
            return
        refresh = _attr(widget, 'refresh_theme_palette')
        if callable(refresh):
            widget._palette_applied = version
            widget._theme_refresh_pending = False
            refresh()

    def eventFilter(self, widget, event):
        # Installed on the application: every event passes through here. Read
        # the type once (PySide builds an enum object per call) and leave
        # immediately for the many events this filter does not handle.
        event_type = event.type()
        if (event_type == QEvent.Type.Paint and isinstance(widget, QWidget)
                and widget.__dict__.get('_theme_component_scope', False)):
            from .theme_scopes import apply_scope
            apply_scope(widget)
        if (self._native is not None and self._native.deferred
                and event_type in (_POLISH, _SHOW, _PARENT_CHANGE) and isinstance(widget, QWidget)):
            self._native.restore_inheritance(widget)
        if event_type == _POLISH:
            if isinstance(widget, QWidget):
                self.register(widget)
                if self._native is not None:
                    self._native.prepare(widget)
            if isinstance(widget, QAbstractButton) and widget.isCheckable():
                # QWidget's own Polish applies the initial checked font.
                _follow_checked_emphasis(widget, polish_now=False)
            return False
        if event_type != _PARENT_CHANGE and event_type != _SHOW:
            return False
        if event_type == _PARENT_CHANGE and isinstance(widget, QWidget):
            if widget.parentWidget() is not None and not widget.isWindow():
                previous = getattr(widget, "_theme_root_sheet", None)
                if previous is not None:
                    # Controls may be polished while temporarily parentless
                    # (notably lazy font selectors). Once adopted, inherit the
                    # owning window instead of retaining a frozen root theme.
                    if widget.styleSheet() == previous:
                        widget.setStyleSheet(getattr(widget, "_theme_root_local_sheet", ""))
                    del widget._theme_root_sheet
                    widget._theme_root_local_sheet = ""
        if event_type == _SHOW and isinstance(widget, QAbstractButton) and widget.isCheckable():
            _follow_checked_emphasis(widget)
        if event_type == _SHOW and isinstance(widget, QWidget):
            if id(widget) not in self.targets:
                self.register(widget)  # instance hooks attached after Polish
            if widget.__dict__.get('_theme_icon_pending', False):
                from .themed_icons import refresh_widget_icons
                refresh_widget_icons(widget)
            from .theme_scopes import shown
            shown(widget)
            if widget.__dict__.get('_secondary_theme_surface'):
                from .studio_theme import refresh_secondary_surface_theme
                refresh_secondary_surface_theme(widget)
            if id(widget) in self.targets or widget.__dict__.get('_theme_refresh_pending'):
                version = self.parent()._theme_version
                pending = widget.__dict__.pop('_theme_refresh_pending', False)
                if pending and widget.objectName() == "subtitleStudio":
                    hub_refresh = getattr(widget, "_set_hub_toolbar_mode", None)
                    if callable(hub_refresh):
                        hub_refresh(getattr(widget, "_project_view_state", "") == "hub")
                # A widget may have been built but never polished until after
                # a switch. It hasn't yet had a chance to join the registry.
                if pending or version > 1:
                    self._refresh(widget, version)
        # Many controls are constructed parentless and adopted immediately.
        # Polishing them with the entire application sheet, then stripping it
        # on ParentChange, cost hundreds of redundant native style passes.
        # Show still precedes first paint, when window ownership is settled.
        if event_type == _SHOW and isinstance(widget, QWidget):
            if widget.parentWidget() is None and widget.objectName() != "subtitleStudio":
                self.apply_root(widget)
            if widget.isWindow():
                from ..app.ui_zoom import window_shown
                window_shown(widget)
                if widget.metaObject().className() == "QComboBoxPrivateContainer":
                    from .combo_popup import place_native_popup
                    place_native_popup(widget)
            elif isinstance(widget, QComboBox):
                from .combo_popup import DeferredPopupComboBox, prepare_combo
                if not isinstance(widget, DeferredPopupComboBox):
                    prepare_combo(widget)
            if widget.metaObject().className() == "QTipLabel":
                _fit_tooltip(widget)
        return False

    def apply_root(self, widget):
        from .theme_scopes import managed_window, refresh
        if managed_window(widget):
            refresh(widget)
            return
        if getattr(widget, '_owns_theme_sheet', False):
            refresh = getattr(widget, 'refresh_theme_palette', None)
            if callable(refresh):refresh()
            return
        sheet = getattr(self.parent(), "_theme_window_qss", "")
        if not sheet or getattr(widget, "_theme_root_busy", False):
            return
        previous = getattr(widget, "_theme_root_sheet", None)
        current = widget.styleSheet()
        if current != previous:
            widget._theme_root_local_sheet = current
        # Interface zoom scales the window sheet's geometry (ui_zoom).
        from ..app.ui_zoom import scale_qss
        combined = scale_qss(sheet + getattr(widget, "_theme_root_local_sheet", ""))
        if current != combined:
            widget._theme_root_busy = True
            started = time.perf_counter()
            try:
                widget._theme_root_sheet = combined
                widget.setStyleSheet(combined)
            finally:
                widget._theme_root_busy = False
                if os.environ.get('TWOBYTEASR_THEME_TRACE') == '1':
                    print(f'[theme-root] {widget.metaObject().className()} {widget.objectName()!r} '
                          f'{(time.perf_counter()-started)*1000:.3f}ms', flush=True)


def _follow_checked_emphasis(button: QAbstractButton, *, polish_now: bool = True) -> None:
    """Re-polish a button whose sheet makes it Heavy when checked (once hooked).

    Qt only resolves a widget's font while polishing it; see
    typography.CHECKED_EMPHASIS for the ``[checked="true"]`` mirror rules.
    """
    if button.__dict__.get('_checked_emphasis_hooked', False):
        return
    from .typography import wants_checked_emphasis
    if not wants_checked_emphasis(button):
        return
    button._checked_emphasis_hooked = True

    def repolish(_checked=False, target=button):
        style = target.style()
        style.unpolish(target)
        style.polish(target)
        target.updateGeometry()
        target.update()

    button.toggled.connect(repolish)
    if polish_now:
        repolish()


def _fit_tooltip(label: QWidget) -> None:
    """Re-measure a tooltip after the window sheet restyled it on Show.

    QToolTip sizes the tip before it is shown; apply_root then gives it the
    window sheet scaled by the interface zoom (12 px text becomes 14 px at
    120%) and Qt never measures again, so longer tips were cut off
    (2026-10-21, user at 120%). Grow it to the new hint, kept on screen."""
    label.ensurePolished()
    hint = label.sizeHint()
    if hint.width() <= label.width() and hint.height() <= label.height():
        return
    geometry = label.geometry()
    geometry.setSize(hint.expandedTo(label.size()))
    screen = label.screen()
    if screen is not None:
        bounds = screen.availableGeometry()
        if geometry.right() > bounds.right():
            geometry.moveRight(bounds.right())
        if geometry.bottom() > bounds.bottom():
            geometry.moveBottom(bounds.bottom())
        if geometry.left() < bounds.left():
            geometry.moveLeft(bounds.left())
    label.setGeometry(geometry)


def _settings() -> QSettings:
    return QSettings(SETTINGS_ORG, SETTINGS_APP)


# 2026-11-19 (user: opening a project froze the workbench). Painting asked
# for the theme several times per list row and timeline lane, and every ask
# opened the settings store (the registry on Windows). One answer now serves
# a short window; save_theme_key forgets it at once, and the window bounds how
# long a write by another process or settings object can go unseen.
# 2026-12-26: 0.25 -> 30 s. Where the settings are a file (a trial copy), a busy disk held the window for up to 3 s at an ask.
THEME_KEY_REUSE_S = 30.
_theme_key_memo: tuple = (None, 0.0, "")
_decoration_memo: tuple = (None, 0.0, True)


def _known(key: str) -> str:
    """``key`` when there is such a theme, else "". The user's own picture is read when it is first asked for."""
    if key in THEMES or not key.startswith("photo-"):
        return key if key in THEMES else ""
    from .picture_theme import stored_key
    return stored_key()


def theme_key() -> str:
    global _theme_key_memo
    factory, at, value = _theme_key_memo
    now = time.monotonic()
    if factory is _settings and now - at < THEME_KEY_REUSE_S:
        return value
    settings = _settings()
    stored = settings.value("appearance/theme")
    value = str(stored or _volatile_theme_keys.get(settings.fileName(), DEFAULT_THEME_KEY))
    value = _known(value) or DEFAULT_THEME_KEY
    _theme_key_memo = (_settings, now, value)
    return value


def _forget_theme_key() -> None:
    global _theme_key_memo
    _theme_key_memo = (None, 0.0, "")


def save_theme_key(key: str) -> str:
    normalized = str(key or DEFAULT_THEME_KEY)
    normalized = _known(normalized) or DEFAULT_THEME_KEY
    _forget_theme_key()
    settings = _settings()
    if str(settings.value("appearance/theme") or "") != normalized:      # every start called this: write only a change
        settings.setValue("appearance/theme", normalized)
        settings.sync()
    settings_id = settings.fileName()
    if str(settings.value("appearance/theme") or "") == normalized:
        _volatile_theme_keys.pop(settings_id, None)
    else:
        # Sandboxed Windows sessions can read HKCU but reject writes. Keep the
        # active selection usable for this process without confusing another
        # QSettings backend used by tests or portable builds.
        _volatile_theme_keys[settings_id] = normalized
    return normalized


# 2026-12-20 (user: 「主題裝飾主要是無或B」): the coloured home page and header, or the theme's plain surfaces.
def theme_decorated() -> bool:
    global _decoration_memo
    factory, at, value = _decoration_memo
    now = time.monotonic()
    if factory is _settings and now - at < THEME_KEY_REUSE_S:
        return value
    settings = _settings()
    stored = settings.value("appearance/decoration")
    value = str(stored or _volatile_theme_keys.get(settings.fileName() + "#decoration", "colour")) != "none"
    _decoration_memo = (_settings, now, value)
    return value


def save_theme_decoration(decorated: bool) -> None:
    global _decoration_memo
    _decoration_memo = (None, 0.0, True)
    settings, value = _settings(), "colour" if decorated else "none"
    if str(settings.value("appearance/decoration") or "colour") != value:
        settings.setValue("appearance/decoration", value)
        settings.sync()
    if str(settings.value("appearance/decoration") or "colour") != value:      # see save_theme_key
        _volatile_theme_keys[settings.fileName() + "#decoration"] = value


def _palette(theme: ThemeDefinition) -> QPalette:
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: theme.app_background,
        QPalette.ColorRole.Base: theme.input_surface,
        QPalette.ColorRole.AlternateBase: theme.panel,
        QPalette.ColorRole.Button: theme.surface,
        QPalette.ColorRole.ToolTipBase: theme.bg_popup,
        QPalette.ColorRole.WindowText: theme.text,
        QPalette.ColorRole.Text: theme.text,
        QPalette.ColorRole.ButtonText: theme.text,
        QPalette.ColorRole.ToolTipText: theme.text,
        QPalette.ColorRole.PlaceholderText: theme.text_muted,
        QPalette.ColorRole.Highlight: theme.accent,
        # 五十二轮：浅色 accent（暖夜炭绿/岩灰橘）上白字对比不足——
        # 选中项文字颜色与 QSS 的 text_on_accent 契约对齐。
        QPalette.ColorRole.HighlightedText: theme.text_on_accent,
    }
    for role, value in colors.items():
        palette.setColor(role, QColor(value))
    return palette


@emphasized
def _global_qss(theme: ThemeDefinition) -> str:
    """Override semantic surfaces while retaining existing component geometry."""
    return f"""
/* Every dropdown opens a list, not Fusion's menu that centres the current row
   on the box and ignores the row limit (2026-10-26, see combo_popup). */
QComboBox {{ combobox-popup: 0; }}
QMainWindow, QWidget#appRoot, QWidget#appContent, QStackedWidget,
QStackedWidget > QWidget, QScrollArea, QAbstractScrollArea,
QAbstractScrollArea::viewport, QWidget#qt_scrollarea_viewport {{
    background: {theme.app_background}; color: {theme.text};
}}
QWidget#appRoot {{ border-color: {theme.shell_border}; }}
QFrame#appHeader, QFrame#windowTitleBar {{ background: {theme.shell}; border-color: {theme.shell_border}; }}
QFrame#workflow, QFrame#accordion, QFrame#modalFooter, QFrame#settingTile, QFrame#smartSourceCard {{
    background: {theme.surface}; border-color: {theme.border}; color: {theme.text};
}}
/* On the home page the window buttons stand on the header itself. */
QFrame#appHeader QFrame#windowTitleBar {{ background: transparent; }}
QFrame#dropOverlay {{ background: {theme.overlay_scrim}; border: 0; }}
QFrame#dropTarget {{
    background: {theme.drop_surface}; border: 3px dashed {theme.accent}; border-radius: 24px;
}}
QLabel#dropOverlayTitle {{ color: {theme.text}; }}
QLabel#dropOverlayHint {{ color: {theme.text_muted}; }}
QFrame#settingTile[checked="true"], QFrame#settingTile:checked {{
    background: {theme.surface}; border: 1px solid {theme.border_strong};
}}
QFrame#settingTile:hover {{ background: {theme.control_background}; border-color: {theme.border_strong}; }}
QLabel#contentHeroTitle, QLabel#sectionTitle, QLabel#pageSubtitle, QLabel#termLibraryTitle,
QLabel#termGameTitle, QLabel#smartDialogTitle, QLabel#headerSubtitle, QLabel#settingTileTitle,
QLabel#settingTileSummary {{ color: {theme.text}; }}
QLabel#pageSubtitle, QLabel#settingTileSummary {{ color: {theme.text_muted}; }}
QLabel#headerStatus {{ color: {theme.success}; }}
QLabel#brand {{ color: {theme.accent}; background: transparent; }}
QLabel#headerStatus {{ padding: 0; min-width: 0; min-height: 0; background: transparent; }}
QPushButton, QToolButton {{ color: {theme.text}; border-color: {theme.border}; }}
QPushButton#outline, QPushButton#softAction {{
    background: {theme.control_background}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px;
    padding: 8px 16px; font-weight: 650;
}}
QPushButton#outline:hover, QPushButton#softAction:hover {{
    background: {theme.selected}; border-color: {theme.accent}; color: {theme.text};
}}
QPushButton#primary {{
    background: {theme.accent}; color: {theme.text_on_accent}; border: 1px solid {theme.accent};
    border-radius: 8px; padding: 11px 28px; font-weight: 750;
}}
QPushButton#primary:hover {{ background: {theme.accent_hover}; color: {theme.text_on_accent}; }}
QPushButton#primary:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
QPushButton:hover, QToolButton:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {theme.input_surface}; color: {theme.text}; border-color: {theme.border};
    selection-background-color: {theme.accent}; selection-color: {theme.text_on_accent};
}}
QAbstractItemView {{
    background: {theme.input_surface}; color: {theme.text}; border-color: {theme.border};
    selection-background-color: {theme.selected}; selection-color: {theme.text};
}}
QMessageBox, QDialog {{ background: {theme.surface}; color: {theme.text}; border-color: {theme.border}; }}
QAbstractItemView::item:selected {{ background: {theme.selected}; color: {theme.text}; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: {theme.panel}; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {theme.border_strong}; }}
/* Window controls: explicit bright tokens instead of remapped warm literals.
   Dark themes need clearly visible normal/hover/disabled states. */
QPushButton#windowControl, QPushButton#windowControlClose {{
    background: transparent; color: {theme.text}; border: 0; border-radius: 6px;
    padding: 0; min-width: 28px; min-height: 26px; max-width: 28px; max-height: 26px;
}}
QPushButton#windowControl:hover {{ background: {theme.selected}; color: {theme.text}; }}
QPushButton#windowControl:pressed {{ background: {theme.border}; color: {theme.text}; }}
QPushButton#windowControl:disabled {{ color: {theme.disabled}; }}
QPushButton#windowControlClose:hover {{ background: {theme.danger}; color: #ffffff; }}
QPushButton#windowControlClose:pressed {{ background: {theme.danger}; color: #ffffff; }}
QLabel#muted {{ color: {theme.text_muted}; }}
QLabel#pageSubtitle {{ color: {theme.text_secondary}; }}
QDialog, QMessageBox {{ background: {theme.surface}; color: {theme.text}; border-radius: 4px; }}
/* Completion-page hierarchy: a solid elevated secondary CTA and readable
   soft action pills replace transparent outlines that vanish on dark themes. */
QPushButton#secondaryCTA {{
    background: {theme.control_background}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px;
    padding: 8px 16px; font-weight: 700;
}}
QPushButton#secondaryCTA:hover {{ background: {theme.selected}; border-color: {theme.accent}; color: {theme.text}; }}
QPushButton#secondaryCTA:pressed {{ background: {theme.accent_soft}; border-color: {theme.accent}; }}
QPushButton#softAction {{
    background: {theme.selected}; color: {theme.text};
    border: 1px solid {theme.border}; border-radius: 8px;
    padding: 8px 16px; font-weight: 600;
}}
QPushButton#softAction:hover {{ background: {theme.accent_soft}; border-color: {theme.accent}; color: {theme.text}; }}
QPushButton#softAction:pressed {{ background: {theme.border}; border-color: {theme.accent}; }}
"""


def _install_root_filter(app):
    # Keep the application stylesheet empty. Even a comment forces an
    # inherited style-sheet proxy on every child during construction.
    if not hasattr(app, "_theme_root_filter"):
        app._theme_root_filter = _ThemeRootFilter(app)
        from .app_events import listen
        listen(app._theme_root_filter, (QEvent.Type.Paint, _PARENT_CHANGE, _POLISH, _SHOW))


def apply_application_theme(app: QApplication | None = None, key: str | None = None) -> ThemeDefinition:
    """Apply one theme to the application and all currently-created Studio pages."""
    app = app or QApplication.instance()
    if app is None:
        raise RuntimeError("QApplication is required before applying a theme")
    app._theme_request_generation = getattr(app, '_theme_request_generation', 0) + 1
    from .theme_updates import queue, dispatch
    normalized = save_theme_key(key or theme_key())
    theme = theme_definition(normalized)
    from .popup_corners import install_rounded_popups
    from .control_tokens import popup_tokens
    install_rounded_popups(app, popup_tokens(theme).edge)     # the native edge and the drawn one are one line
    decorated = theme_decorated()
    if (getattr(app, "_applied_theme_key", None) == normalized and getattr(app, "_applied_decoration", decorated) == decorated
            and getattr(app, "_theme_root_filter", None) is not None):
        # Same theme already live: stylesheet churn would only re-polish
        # every widget for no visual change.
        return theme
    queue().reset()
    app._theme_version = getattr(app, '_theme_version', 0) + 1
    app._applied_theme_key = normalized
    app._applied_decoration = decorated
    # Choose one engine at startup. Swapping a live QApplication's style
    # would destroy its Qt-owned proxy and repolish the entire widget tree.
    if ('_native_style' in app.__dict__ or
            ('_theme_root_filter' not in app.__dict__ and os.environ.get("TWOBYTEASR_NATIVE_STYLE") == "1")):
        from .native_style import apply
        apply(app, theme, _palette(theme))
        return theme
    from .main_ui_theme import APP_QSS
    from .qss_retheme import retheme_qss
    # Dialog/menu/input surfaces are inherited from the owning window.
    # Parentless future windows receive the same sheet before first paint.
    from .studio_theme import build_secondary_surface_qss, build_studio_qss

    from PySide6.QtCore import Qt

    t = _trace_mark(f"apply[{normalized}] start")
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        # QStyleSheetStyle wraps Fusion and has an empty objectName. Testing
        # that proxy's name recreated Fusion (and repolished the entire tree)
        # on every theme change.
        if not getattr(app, "_theme_fusion_installed", False):
            app.setStyle("Fusion")
            app._theme_fusion_installed = True
            # The roll-down effect animates a grab of the popup on an opaque
            # window: black corners around the rounded list (combo_popup).
            app.setEffectEnabled(Qt.UIEffect.UI_AnimateCombo, False)
        app.setPalette(_palette(theme))
        t = _trace_mark("app.setPalette", t)
        from .glossary_page_qss import build_glossary_page_qss
        from .typography import emphasis_qss
        sheet = emphasis_qss(
            retheme_qss(APP_QSS, theme)
            + _global_qss(theme)
            + build_secondary_surface_qss(theme)
            + build_glossary_page_qss(theme)
        )
        # QApplication's repolish visits its cached widgets AND recursively
        # their descendants (~300k style events for 3.6k widgets). A window
        # sheet traverses each subtree once; new independent windows receive
        # it from the Polish filter before their first paint.
        app._theme_window_qss = sheet
        _install_root_filter(app)
        for root in app.topLevelWidgets():
            if root.parentWidget() is None and root.objectName() != "subtitleStudio" and root.isVisible():
                app._theme_root_filter.apply_root(root)
        t = _trace_mark("window theme sheets", t)

        # Studio owns a page-level stylesheet for its editor controls. Refresh it
        # after the application sheet so Hub, Editor, and dialogs use one theme.
        for widget in list(app.topLevelWidgets()):
            page = widget if widget.objectName() == "subtitleStudio" else existing_page(widget, "studio")
            if isinstance(page, QWidget):
                if page.parentWidget() is not None and not page.isVisible():
                    page._theme_refresh_pending = True
                    continue
                from .theme_scopes import refresh
                refresh(page)
                hub_refresh = getattr(page, "_set_hub_toolbar_mode", None)
                if callable(hub_refresh):
                    hub_refresh(getattr(page, "_project_view_state", "") == "hub")
        t = _trace_mark("studio page sheet + hub mode", t)
        app._theme_root_filter.notify(app)
        t = _trace_mark("registered palette updates", t)
        # Visible dialogs with their own secondary sheet are refreshed too.
        for widget in app.topLevelWidgets():
            if widget.objectName() == "subtitleStudio" or existing_page(widget, "studio") is not None:
                continue
            if widget.isWindow() and widget.isVisible():
                if not callable(getattr(widget, "refresh_theme_palette", None)):
                    widget.setStyleSheet(build_secondary_surface_qss(theme))
        t = _trace_mark("secondary surfaces", t)
        # Re-rasterize only the registered theme-sensitive icons (toolbar,
        # timeline tools, inspector tabs); content data is never refreshed here.
        from .themed_icons import refresh_themed_icons

        refresh_themed_icons(app)
        _trace_mark("refresh_themed_icons", t)
        # Pages and dialogs re-set their own (unscaled) sheets above.
        from ..app.ui_zoom import reapply_all
        dispatch(lambda: reapply_all(app))
    finally:
        QApplication.restoreOverrideCursor()
    return theme


def apply_theme(key: str, app: QApplication | None = None) -> ThemeDefinition:
    """Public concise alias used by settings and acceptance scripts."""
    return apply_application_theme(app=app, key=key)


def request_theme(key: str, app: QApplication | None = None) -> None:
    """Let the selected card/hint paint; collapse pending previews to the last one."""
    from PySide6.QtCore import QTimer
    app = app or QApplication.instance()
    app._theme_request_generation = getattr(app, '_theme_request_generation', 0) + 1
    generation = app._theme_request_generation
    native = '_native_style' in app.__dict__

    def commit():
        if generation == app._theme_request_generation:
            app._theme_async_apply = not native
            try:
                apply_theme(key, app)
            finally:
                app._theme_async_apply = False
    QTimer.singleShot(0 if native else 16, app, commit)


def available_themes() -> tuple[ThemeDefinition, ...]:
    return tuple(THEMES.values())
