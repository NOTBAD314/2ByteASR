"""Token-driven QSS for interactive controls, popups, and scrollbars.

Appended LAST onto the application sheet and the Studio page sheet so
warm-authored STUDIO_QSS cannot collapse SURFACE_3 back into the panel.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..ui_theme import ThemeDefinition

_CHECK_ICON = (Path(__file__).resolve().parents[1] / "assets" / "check-dark.png").as_posix()
_DOT_ICON = (Path(__file__).resolve().parents[1] / "assets" / "dot-dark.png").as_posix()


def build_control_qss(theme: ThemeDefinition) -> str:
    """SURFACE_3 controls, themed popups, thin scrollbars. No gradients."""
    bg0 = theme.app_background
    bg1 = theme.panel
    bg2 = theme.surface
    bg3 = theme.input_surface
    hover = theme.selected
    pressed = theme.accent_soft
    popup = theme.surface_elevated
    modal = theme.surface
    border = theme.border
    border_d = theme.border_strong
    focus = theme.accent
    text = theme.text
    muted = theme.text_muted
    disabled = theme.disabled
    accent = theme.accent
    accent_soft = theme.accent_soft
    return f"""
/* P9A control system — SURFACE_3 sits above panel/card. */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QAbstractSpinBox {{
    background: {bg3};
    color: {text};
    border: 1px solid {border_d};
    border-radius: 6px;
    min-height: 28px;
    max-height: 32px;
    padding: 0 8px;
    selection-background-color: {accent};
    selection-color: {bg0};
}}
QPlainTextEdit, QTextEdit {{
    background: {bg3};
    color: {text};
    border: 1px solid {border_d};
    border-radius: 6px;
    padding: 8px;
    selection-background-color: {accent};
    selection-color: {bg0};
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover,
QAbstractSpinBox:hover, QPlainTextEdit:hover, QTextEdit:hover {{
    border-color: {focus};
    background: {hover};
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus,
QAbstractSpinBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{
    border: 1px solid {focus};
    background: {bg3};
}}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QComboBox:disabled,
QAbstractSpinBox:disabled, QPlainTextEdit:disabled, QTextEdit:disabled {{
    color: {disabled};
    background: {bg1};
    border-color: {border};
}}
QComboBox::drop-down {{
    border: 0;
    width: 22px;
    background: transparent;
}}
QComboBox::down-arrow {{
    width: 8px;
    height: 8px;
}}
QComboBox QAbstractItemView, QComboBox QListView, QComboBox QTreeView {{
    background: {popup};
    color: {text};
    border: 1px solid {border_d};
    outline: 0;
    selection-background-color: {accent_soft};
    selection-color: {text};
}}
QComboBox QAbstractItemView::item, QComboBox QListView::item {{
    min-height: 28px;
    padding: 4px 8px;
    color: {text};
    background: {popup};
}}
QComboBox QAbstractItemView::item:hover, QComboBox QListView::item:hover {{
    background: {hover};
    color: {text};
}}
QComboBox QAbstractItemView::item:selected, QComboBox QListView::item:selected {{
    background: {accent_soft};
    color: {text};
}}
QAbstractItemView, QListView, QTreeView, QListWidget, QTreeWidget {{
    background: {bg2};
    color: {text};
    border: 1px solid {border};
    outline: 0;
    selection-background-color: {accent_soft};
    selection-color: {text};
    alternate-background-color: {bg1};
}}
QAbstractItemView::item:hover, QListView::item:hover, QTreeView::item:hover,
QListWidget::item:hover, QTreeWidget::item:hover {{
    background: {hover};
    color: {text};
}}
QAbstractItemView::item:selected, QListView::item:selected, QTreeView::item:selected,
QListWidget::item:selected, QTreeWidget::item:selected {{
    background: {accent_soft};
    color: {text};
}}
QHeaderView::section {{
    background: {bg1};
    color: {muted};
    border: 0;
    border-bottom: 1px solid {border};
    padding: 8px 4px;
    font-weight: 600;
}}
QMenu {{
    background: {popup};
    color: {text};
    border: 1px solid {border_d};
    padding: 4px;
}}
QMenu::item {{
    background: transparent;
    color: {text};
    padding: 6px 12px;
    min-height: 24px;
}}
QMenu::item:selected {{
    background: {accent_soft};
    color: {text};
}}
QMenu::item:disabled {{
    color: {disabled};
}}
QMenu::separator {{
    height: 1px;
    background: {border};
    margin: 4px 8px;
}}
QToolTip {{
    background: {popup};
    color: {text};
    border: 1px solid {border_d};
    padding: 4px 8px;
}}
QDialog, QMessageBox {{
    background: {modal};
    color: {text};
}}
QWidget#studioModalScrim {{
    background: {theme.overlay_scrim};
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0;
    border: 0;
}}
QScrollBar::handle:vertical {{
    background: {border};
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: {border_d};
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 8px;
    margin: 0;
    border: 0;
}}
QScrollBar::handle:horizontal {{
    background: {border};
    min-width: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {border_d};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0;
    height: 0;
    background: transparent;
    border: 0;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: transparent;
}}
QToolButton#studioTool {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    min-width: 32px;
    min-height: 32px;
    padding: 4px;
}}
QToolButton#studioTool:hover {{
    background: {hover};
    border-color: {border};
}}
QToolButton#studioTool:checked, QToolButton#studioTool:pressed {{
    background: {pressed};
    border-color: {accent};
}}
QTabWidget#contextDrawer QTabBar::tab {{
    min-height: 36px;
    min-width: 56px;
    padding: 4px 8px;
    color: {muted};
    background: transparent;
    border: 0;
}}
QTabWidget#contextDrawer QTabBar::tab:hover {{
    background: {hover};
    color: {text};
}}
QTabWidget#contextDrawer QTabBar::tab:selected {{
    color: {text};
    font-weight: 700;
    background: {pressed};
    border-bottom: 2px solid {accent};
}}
QCheckBox, QRadioButton {{
    color: {text};
    spacing: 8px;
    padding: 4px 0;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px;
    height: 16px;
    background: {bg3};
    border: 1px solid {border_d};
}}
QCheckBox::indicator {{
    border-radius: 3px;
}}
QRadioButton::indicator {{
    border-radius: 8px;
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{
    border-color: {focus};
}}
QCheckBox, QRadioButton {{
    spacing: 6px;
}}
QCheckBox::indicator, QRadioButton::indicator {{
    margin-right: 2px;
}}
QCheckBox::indicator:checked {{
    background: {accent};
    border-color: {accent};
    image: url({_CHECK_ICON});
    image-position: center;
}}
QRadioButton::indicator:checked {{
    background: {accent};
    border: 1px solid {accent};
    image: url({_DOT_ICON});
    image-position: center;
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    background: {bg1};
    border-color: {border};
}}
"""
