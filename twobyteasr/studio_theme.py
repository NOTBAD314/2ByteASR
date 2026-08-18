"""Shared styling for Studio dialogs, menus, tooltips, and popup views."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QCursor, QFontMetrics, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QMenu,
    QMessageBox,
    QStyle,
    QWidget,
)

from .ui_theme import BORDER, GREEN, GREEN_HOVER, GREEN_PRESSED, INK, MUTED, SURFACE


SECONDARY_SURFACE_QSS = f"""
QDialog, QMessageBox {{ background: #f8f5ee; color: {INK}; }}
QDialog QLabel, QMessageBox QLabel {{ color: {INK}; background: transparent; }}
QMenu {{
    background: {SURFACE}; color: {INK}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 5px;
}}
QMenu::item {{ min-height: 28px; padding: 2px 30px 2px 10px; border-radius: 4px; }}
QMenu::item:selected {{ background: #e2ecdf; color: #213027; }}
QMenu::item:disabled {{ color: #9a978f; background: transparent; }}
QMenu::separator {{ height: 1px; background: #e8e1d6; margin: 5px 7px; }}
QMenu::indicator {{ width: 16px; height: 16px; }}
QToolTip {{
    background: #fffdf8; color: {INK}; border: 1px solid #cfc5b7;
    border-radius: 4px; padding: 5px 7px;
}}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox, QKeySequenceEdit {{
    background: #fffefa; color: {INK}; border: 1px solid #d5d1c8;
    border-radius: 6px; min-height: 32px; padding: 0 8px;
    selection-background-color: {GREEN}; selection-color: white;
}}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QKeySequenceEdit:focus {{ border-color: #71987a; }}
QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled,
QKeySequenceEdit:disabled {{ background: #f1eee7; color: #99968e; border-color: #e1ddd5; }}
QComboBox::drop-down {{ border: 0; width: 26px; }}
QAbstractItemView {{
    background: #fffefa; color: {INK}; border: 1px solid #d5d1c8;
    border-radius: 6px; padding: 4px; outline: 0;
    selection-background-color: #dfeadf; selection-color: #233028;
}}
QAbstractItemView::item {{ min-height: 30px; padding: 2px 8px; border-radius: 4px; }}
QAbstractItemView::item:hover {{ background: #eef2eb; color: {INK}; }}
QAbstractItemView::item:selected {{ background: #dfeadf; color: #233028; }}
QAbstractItemView::item:disabled {{ color: #9a978f; background: transparent; }}
QPushButton {{
    background: #fffdf9; color: {INK}; border: 1px solid #d6d0c6;
    border-radius: 6px; min-height: 32px; padding: 1px 12px; font-weight: 600;
}}
QPushButton:hover {{ background: #edf0ea; border-color: #c8d2c6; }}
QPushButton:pressed {{ background: #dfe5dd; }}
QPushButton:disabled {{ background: #f1eee8; color: #9b9890; border-color: #e1ddd5; }}
QPushButton[studioPrimary="true"] {{ background: {GREEN}; color: white; border-color: #3e714f; }}
QPushButton[studioPrimary="true"]:hover {{ background: {GREEN_HOVER}; }}
QPushButton[studioPrimary="true"]:pressed {{ background: {GREEN_PRESSED}; }}
QPushButton[studioPrimary="true"]:disabled {{ background: #aebbb0; color: #f4f5f2; }}
QGroupBox {{
    background: #fcfaf6; color: {INK}; border: 1px solid #e2ddd4;
    border-radius: 6px; margin-top: 10px; padding-top: 8px; font-weight: 600;
}}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; }}
QProgressBar {{ background: #ece7de; border: 0; border-radius: 4px; min-height: 8px; max-height: 8px; }}
QProgressBar::chunk {{ background: {GREEN}; border-radius: 4px; }}
QScrollBar:vertical {{ background: #eee9df; width: 12px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #aaa79e; min-height: 28px; border-radius: 4px; }}
QScrollBar::handle:vertical:hover {{ background: #7d867e; }}
QScrollBar:horizontal {{ background: #eee9df; height: 12px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #aaa79e; min-width: 28px; border-radius: 4px; }}
QScrollBar::handle:horizontal:hover {{ background: #7d867e; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
"""


def apply_secondary_surface_theme(widget: QWidget) -> QWidget:
    """Apply the Studio popup/dialog theme at the top-level ownership boundary."""
    widget.setStyleSheet(SECONDARY_SURFACE_QSS)
    return widget


def create_studio_menu(parent: QWidget | None = None) -> QMenu:
    menu = QMenu(parent)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    apply_secondary_surface_theme(menu)
    return menu


class StudioComboBox(QComboBox):
    """A consistently sized and themed popup across Windows DPI settings."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMaxVisibleItems(12)
        self.view().setUniformItemSizes(True)
        self.view().setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.view().setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Base, QColor("#fffefa"))
        palette.setColor(QPalette.ColorRole.Text, QColor(INK))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(INK))
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#dfeadf"))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#233028"))
        self.setPalette(palette)
        self.view().setPalette(palette)

    def showPopup(self) -> None:
        metrics = QFontMetrics(self.view().font())
        content_width = max(
            (metrics.horizontalAdvance(self.itemText(index)) for index in range(self.count())),
            default=0,
        )
        scrollbar = self.style().pixelMetric(QStyle.PixelMetric.PM_ScrollBarExtent)
        self.view().setMinimumWidth(max(self.width(), content_width + scrollbar + 34))
        apply_secondary_surface_theme(self.view())
        super().showPopup()
        popup = self.view().window()
        popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        popup.setStyleSheet("background: transparent; border: 0;")
        popup.setPalette(self.palette())
        screen = QApplication.screenAt(QCursor.pos()) or self.screen()
        if screen is not None:
            available = screen.availableGeometry()
            below = self.mapToGlobal(QPoint(0, self.height()))
            above = self.mapToGlobal(QPoint(0, 0))
            height = popup.height()
            x = min(max(available.left(), below.x()), available.right() - popup.width() + 1)
            if available.bottom() - below.y() + 1 >= height:
                popup.move(x, below.y())
            elif above.y() - available.top() >= height:
                popup.move(x, above.y() - height)

    def wheelEvent(self, event) -> None:
        if self.hasFocus() or self.view().isVisible():
            super().wheelEvent(event)
            return
        event.ignore()

    def setCurrentText(self, text: str) -> None:
        index = self.findText(text)
        if index < 0:
            wanted = str(text).strip().lower()
            index = next(
                (
                    item
                    for item in range(self.count())
                    if str(self.itemData(item) or "").strip().lower() == wanted
                ),
                -1,
            )
        if index >= 0:
            self.setCurrentIndex(index)


def studio_message_box(
    parent: QWidget | None,
    icon: QMessageBox.Icon,
    title: str,
    text: str,
    buttons: QMessageBox.StandardButton = QMessageBox.StandardButton.Ok,
    default_button: QMessageBox.StandardButton = QMessageBox.StandardButton.NoButton,
) -> QMessageBox.StandardButton:
    box = QMessageBox(icon, title, text, buttons, parent)
    apply_secondary_surface_theme(box)
    if default_button != QMessageBox.StandardButton.NoButton:
        box.setDefaultButton(default_button)
    return QMessageBox.StandardButton(box.exec())
