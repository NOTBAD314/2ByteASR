"""Runtime application theme registry and Qt palette/QSS application."""

from __future__ import annotations

import os
import time

from PySide6.QtCore import QEvent, QObject, QSettings
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QWidget

from .ui_theme import DEFAULT_THEME_KEY, THEMES, ThemeDefinition, theme_definition
from ..app.lazy_pages import existing_page
from .typography import emphasized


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

    def eventFilter(self, widget, event):
        # Installed on the application: every event passes through here. Read
        # the type once (PySide builds an enum object per call) and leave
        # immediately for the many events this filter does not handle.
        event_type = event.type()
        if (event_type == QEvent.Type.Paint and isinstance(widget, QWidget)
                and widget.__dict__.get('_theme_component_scope', False)):
            from .theme_scopes import apply_scope
            apply_scope(widget)
        if event_type == _POLISH:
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
            if widget.__dict__.get('_theme_icon_pending', False):
                from .themed_icons import refresh_widget_icons
                refresh_widget_icons(widget)
            from .theme_scopes import shown
            shown(widget)
            if getattr(widget, "_secondary_theme_surface", False):
                from .studio_theme import refresh_secondary_surface_theme
                refresh_secondary_surface_theme(widget)
            pending = getattr(widget, "_theme_refresh_pending", False)
            if pending:
                widget._theme_refresh_pending = False
                if widget.objectName() == "subtitleStudio":
                    from .theme_scopes import refresh
                    refresh(widget)
                    widget._set_hub_toolbar_mode(getattr(widget, "_project_view_state", "") == "hub")
                refresh = getattr(widget, "refresh_theme_palette", None)
                if callable(refresh):
                    refresh()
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
THEME_KEY_REUSE_S = 0.25
_theme_key_memo: tuple = (None, 0.0, "")


def theme_key() -> str:
    global _theme_key_memo
    factory, at, value = _theme_key_memo
    now = time.monotonic()
    if factory is _settings and now - at < THEME_KEY_REUSE_S:
        return value
    settings = _settings()
    stored = settings.value("appearance/theme")
    value = str(stored or _volatile_theme_keys.get(settings.fileName(), DEFAULT_THEME_KEY))
    value = value if value in THEMES else DEFAULT_THEME_KEY
    _theme_key_memo = (_settings, now, value)
    return value


def _forget_theme_key() -> None:
    global _theme_key_memo
    _theme_key_memo = (None, 0.0, "")


def save_theme_key(key: str) -> str:
    normalized = str(key or DEFAULT_THEME_KEY)
    if normalized not in THEMES:
        normalized = DEFAULT_THEME_KEY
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


def _palette(theme: ThemeDefinition) -> QPalette:
    palette = QPalette()
    colors = {
        QPalette.ColorRole.Window: theme.app_background,
        QPalette.ColorRole.Base: theme.input_surface,
        QPalette.ColorRole.AlternateBase: theme.panel,
        QPalette.ColorRole.Button: theme.surface,
        QPalette.ColorRole.ToolTipBase: theme.surface_elevated,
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
    from .tokens import WEIGHT_SCALE
    from .ui_theme import blend_hex
    rest, hover, edge = theme.role_wash
    role_rules = "\n".join(
        f'QFrame#recognitionRoleCard[role="{role}"] {{ background: {blend_hex(theme.surface, color, rest)};'
        f' border: 1px solid {blend_hex(theme.surface, color, edge)}; border-radius: 14px; }}\n'
        f'QFrame#recognitionRoleCard[role="{role}"]:hover {{ background: {blend_hex(theme.surface, color, hover)};'
        f' border-color: {color}; }}\n'
        f'QFrame#recognitionRoleCard[role="{role}"]:focus {{ border: 1px solid {theme.focus}; }}\n'
        # Light themes fill the chip with the identity hue; dark ones keep a
        # soft chip with the glyph in that hue (2026-10-17, calmer on dark).
        f'QFrame#recognitionRoleCard[role="{role}"] QLabel#recognitionRoleIcon {{ background: '
        f'{color if theme.is_light else blend_hex(theme.surface, color, 0.22)};'
        f' color: {theme.on_vivid if theme.is_light else color}; }}\n'
        f'QFrame#recognitionRoleCard[role="{role}"] QLabel#recognitionRoleLabel {{ color: {color}; }}'
        for role, color in theme.role_colors.items()
    )
    media_ready = blend_hex(theme.surface, theme.success, 0.16)
    media_ready_edge = blend_hex(theme.surface, theme.success, 0.55)
    media_empty_edge = blend_hex(theme.surface, theme.accent_text, 0.45)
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
QFrame#workflow, QFrame#accordion, QFrame#mediaRow, QFrame#actionBar,
QFrame#modalFooter, QFrame#settingTile, QFrame#smartSourceCard {{
    background: {theme.surface}; border-color: {theme.border}; color: {theme.text};
}}
QFrame#dropOverlay {{ background: {theme.overlay_scrim}; border: 0; }}
QFrame#dropTarget {{
    background: {theme.drop_surface}; border: 3px dashed {theme.accent}; border-radius: 24px;
}}
QLabel#dropOverlayTitle {{ color: {theme.text}; }}
QLabel#dropOverlayHint {{ color: {theme.text_muted}; }}
/* 2026-10-07: each recognition role has its own identity hue (blue / teal /
   orchid, theme.role_colors) on a light wash, icon chip and role label, so the
   plan reads as three distinct steps. Identity hues are never status colours:
   readiness stays in the success/warning chips below. */
QLabel#recognitionRoleLabel, QFrame#recognitionRoleCard[density="compact"] QLabel#recognitionRoleLabel,
QFrame#recognitionRoleCard[density="large"] QLabel#recognitionRoleLabel,
QFrame#recognitionRoleCard[density="extra_large"] QLabel#recognitionRoleLabel {{
    color: {theme.text_secondary}; font-size: 13px; font-weight: 700;
}}
{role_rules}
QFrame#recognitionRoleCard[role="primary"] QLabel#recognitionModelName {{ color: {theme.text}; }}
QLabel#recognitionModelDescription {{ color: {theme.text_secondary}; }}
QLabel#recognitionKindBadge {{ background: {theme.surface_elevated}; color: {theme.text_secondary};
    border: 0; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 500; }}
QLabel#recognitionStatusGood {{ background: {theme.success_soft}; color: {theme.success};
    border: 0; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 500; }}
QLabel#recognitionStatusWarn {{ background: {theme.warning_soft}; color: {theme.warning};
    border: 0; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 500; }}
QLabel#recognitionStatusMuted {{ background: {theme.surface_elevated}; color: {theme.text_secondary};
    border: 0; border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 500; }}
QPushButton#recognitionRecovery {{ background: {theme.surface_elevated}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px; padding: 4px 12px; min-height: 26px;
    font-size: 12px; font-weight: 500; }}
QPushButton#recognitionRecovery:hover {{ background: {theme.selected}; border-color: {theme.text_muted}; }}
QPushButton#recognitionRecovery:focus {{ border-color: {theme.focus}; }}
QLabel#recognitionChangeHint {{ color: {theme.text_muted}; }}
QFrame#settingTile[checked="true"], QFrame#settingTile:checked {{
    background: {theme.surface}; border: 1px solid {theme.border_strong};
}}
QFrame#settingTile:hover {{ background: {theme.surface_elevated}; border-color: {theme.border_strong}; }}
QLabel#contentHeroTitle, QLabel#sectionTitle, QLabel#pageSubtitle,
QLabel#termLibraryTitle, QLabel#termGameTitle, QLabel#smartDialogTitle,
QLabel#headerSubtitle, QLabel#recognitionRoleLabel, QLabel#recognitionModelName,
QLabel#settingTileTitle, QLabel#settingTileSummary {{ color: {theme.text}; }}
QLabel#pageSubtitle, QLabel#settingTileSummary {{ color: {theme.text_muted}; }}
QLabel#headerStatus {{ color: {theme.success}; }}
QLabel#brand {{ color: {theme.accent}; background: transparent; }}
QLabel#headerStatus {{ padding: 0; min-width: 0; min-height: 0; background: transparent; }}
QPushButton, QToolButton {{ color: {theme.text}; border-color: {theme.border}; }}
QPushButton#outline, QPushButton#softAction {{
    background: {theme.surface_elevated}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px;
    padding: 8px 16px; font-weight: 650;
}}
QPushButton#outline:hover, QPushButton#softAction:hover {{
    background: {theme.selected}; border-color: {theme.accent}; color: {theme.text};
}}
QPushButton#studioFooterButton {{
    background: {theme.surface_elevated}; color: {theme.text};
    border: 1px solid {theme.border_strong}; border-radius: 8px;
    padding: 11px 24px; min-width: 190px;
    font-size: 15px; font-weight: 750;
}}
QPushButton#studioFooterButton:hover {{ background: {theme.selected}; border-color: {theme.accent}; }}
QPushButton#primary {{
    background: {theme.accent}; color: {theme.text_on_accent}; border: 1px solid {theme.accent};
    border-radius: 8px; padding: 11px 28px; font-weight: 750;
}}
QPushButton#primary:hover {{ background: {theme.accent_hover}; color: {theme.text_on_accent}; }}
QPushButton#primary:pressed {{ background: {theme.accent_pressed}; color: {theme.text_on_accent}; }}
QFrame#homeContentProfile, QFrame#homeBatchGlossary {{
    background: {theme.surface_elevated}; border: 1px solid {theme.border_strong}; border-radius: 10px;
}}
QFrame#homeContentProfile QFrame#homeBatchGlossary {{
    background: transparent; border: 0; border-top: 1px solid {theme.border}; border-radius: 0;
}}
QFrame#homeContentProfile QLabel#muted, QFrame#homeBatchGlossary QLabel#muted {{
    color: {theme.text_secondary};
}}
QLabel#homeCardTitle, QLabel#homeGlossaryStatus {{ color: {theme.text}; }}
QFrame#actionBar {{ background: {theme.surface}; border: 1px solid {theme.border}; border-radius: 8px; }}
QPushButton:hover, QToolButton:hover {{ background: {theme.selected}; border-color: {theme.border_strong}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    background: {theme.input_surface}; color: {theme.text}; border-color: {theme.border};
    selection-background-color: {theme.accent}; selection-color: {theme.text_on_accent};
}}
QComboBox QAbstractItemView, QAbstractItemView {{
    background: {theme.input_surface}; color: {theme.text}; border-color: {theme.border};
    selection-background-color: {theme.selected}; selection-color: {theme.text};
}}
QMenu, QMessageBox, QDialog {{ background: {theme.surface}; color: {theme.text}; border-color: {theme.border}; }}
QMenu::item:selected, QAbstractItemView::item:selected {{ background: {theme.selected}; color: {theme.text}; }}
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
QLabel#mediaName, QFrame#mediaRow QLabel#mediaName {{ color: {theme.text}; font-weight: 600; }}
QLabel#dropHint, QFrame#mediaRow QLabel#dropHint {{ color: {theme.text_secondary}; }}
QFrame#mediaRow QLabel {{ color: {theme.text}; }}
/* Media card: an inviting dashed drop zone while empty; a green "ready" card
   (real state: files are loaded) once media is chosen. */
QFrame#mediaRow[empty="true"] {{ background: {theme.input_surface}; border: 2px dashed {media_empty_edge}; }}
QFrame#mediaRow[empty="true"]:hover {{ border-color: {theme.accent_text}; }}
QFrame#mediaRow[empty="false"] {{ background: {media_ready}; border: 1px solid {media_ready_edge}; }}
QFrame#mediaRow[empty="false"]:hover {{ border-color: {theme.success}; }}
QFrame#mediaRow:focus {{ border-color: {theme.focus}; }}
QFrame#mediaRow[dropActive="true"] {{ background: {theme.accent_tint}; border: 2px dashed {theme.accent_text}; }}
QFrame#mediaRow QLabel#mediaIcon {{ border-radius: 10px; background: {theme.accent_tint}; }}
QFrame#mediaRow[empty="false"] QLabel#mediaIcon {{ background: {theme.success}; }}
QFrame#mediaRow QLabel#mediaReadyBadge {{ background: {theme.success}; color: {theme.on_vivid};
    border-radius: 6px; padding: 2px 8px; font-size: 12px; font-weight: 600; }}
QLabel#muted {{ color: {theme.text_muted}; }}
QLabel#pageSubtitle {{ color: {theme.text_secondary}; }}
QFrame#studioEntryCard {{
    background: {theme.warning_soft}; border: 1px solid {theme.warning}; border-radius: 8px;
}}
QLabel#studioEntryTitle {{ color: {theme.text}; font-size: 19px; font-weight: 800; }}
QLabel#studioEntryHint {{ color: {theme.text_secondary}; }}
QPushButton#studioEntryPrimary {{
    background: {theme.warning_soft}; color: {theme.text}; border: 1px solid {theme.warning};
    border-radius: 6px; min-height: 38px; padding: 0 14px; font-weight: 800;
}}
QPushButton#studioEntryPrimary:hover {{ background: {theme.selected}; }}
QDialog, QMessageBox {{ background: {theme.surface}; color: {theme.text}; border-radius: 4px; }}
/* Completion-page hierarchy: a solid elevated secondary CTA and readable
   soft action pills replace transparent outlines that vanish on dark themes. */
QPushButton#secondaryCTA {{
    background: {theme.surface_elevated}; color: {theme.text};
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
    install_rounded_popups(app, theme.border_strong)
    if getattr(app, "_applied_theme_key", None) == normalized and getattr(app, "_theme_root_filter", None) is not None:
        # Same theme already live: stylesheet churn would only re-polish
        # every widget for no visual change.
        return theme
    queue().reset()
    app._applied_theme_key = normalized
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
        if not hasattr(app, "_theme_root_filter"):
            app._theme_root_filter = _ThemeRootFilter(app)
            from .app_events import listen
            listen(app._theme_root_filter, (QEvent.Type.Paint, _PARENT_CHANGE, _POLISH, _SHOW))
            # 2026-11-19 (startup): no application-level sheet any more, not even the comment that
            # stood here. With any text in it Qt gives every widget a style-sheet style at once,
            # and then each time a built part is put into its parent (the app builds its pages
            # bottom-up) it walks that whole part again to hand the style down: a fifth of the
            # start, sampled. The windows own their sheets (_ThemeRootFilter), so nothing was
            # styled by it; measured: main-window construction 0.97 s -> 0.77 s, and Home, the
            # workshop, term library, history, settings and report windows are pixel-identical.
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
        for widget in app.allWidgets():
            if getattr(widget, "_secondary_theme_surface", False) and widget.isVisible():
                from .studio_theme import refresh_secondary_surface_theme
                refresh_secondary_surface_theme(widget)
            if hasattr(widget, "refresh_theme_palette"):
                if widget.isVisible():
                    dispatch(widget.refresh_theme_palette)
                else:
                    widget._theme_refresh_pending = True
            if widget.objectName() in {"projectLibraryScroll", "projectLibraryViewport", "projectLibraryPage"}:
                widget.setProperty("themeKey", normalized)
        t = _trace_mark("allWidgets palette loop", t)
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
        reapply_all(app)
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
    def commit():
        if generation == app._theme_request_generation:
            app._theme_async_apply = True
            try:
                apply_theme(key, app)
            finally:
                app._theme_async_apply = False
    QTimer.singleShot(16, app, commit)


def available_themes() -> tuple[ThemeDefinition, ...]:
    return tuple(THEMES.values())
