"""Shared dialog primitives for the Main UI."""

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve, QPoint, QParallelAnimationGroup, QPropertyAnimation, Qt,
)
from PySide6.QtGui import QColor, QPainter, QPalette
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .i18n import apply_ui_language, current_language
from .main_ui_theme import APP_QSS
from .qss_retheme import retheme_qss
from .studio_theme import build_secondary_surface_qss
from .theme_manager import theme_key
from .ui_theme import ThemeDefinition, theme_definition
from .ui_motion import MOTION_STANDARD_MS, motion_duration


def _active_theme() -> ThemeDefinition:
    return theme_definition(theme_key())


class DialogSurface(QFrame):
    """Shared opaque Header/Body/Footer surface for dialogs and modal hosts."""

    def __init__(
        self,
        parent=None,
        *,
        title: str = "",
        close_callback=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("dialogSurface")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAutoFillBackground(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.header = QFrame(self)
        self.header.setObjectName("dialogSurfaceHeader")
        self.header_layout = QHBoxLayout(self.header)
        self.header_layout.setContentsMargins(18, 12, 10, 12)
        self.header_layout.setSpacing(10)
        self.header_title = QLabel(str(title))
        self.header_title.setObjectName("dialogSurfaceTitle")
        self.header_layout.addWidget(self.header_title, 1)
        self.close_button = QPushButton("×")
        self.close_button.setObjectName("dialogSurfaceClose")
        self.close_button.setFixedSize(30, 30)
        self.close_button.setToolTip("关闭")
        self.close_button.setAccessibleName("关闭")
        if close_callback is not None:
            self.close_button.clicked.connect(close_callback)
        self.header_layout.addWidget(self.close_button)
        layout.addWidget(self.header)

        self.body = QWidget(self)
        self.body.setObjectName("dialogSurfaceBody")
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(20, 18, 20, 18)
        self.body_layout.setSpacing(14)
        layout.addWidget(self.body, 1)

        self.footer = QFrame(self)
        self.footer.setObjectName("dialogSurfaceFooter")
        self.footer_layout = QHBoxLayout(self.footer)
        self.footer_layout.setContentsMargins(20, 12, 20, 14)
        self.footer_layout.setSpacing(10)
        layout.addWidget(self.footer)
        self.refresh_theme_palette()

    def set_title(self, title: str) -> None:
        self.header_title.setText(str(title or ""))

    def refresh_theme_palette(self) -> None:
        theme = _active_theme()
        self.setStyleSheet(
            f"""
            QFrame#dialogSurface, QFrame#completionCard {{
                background: {theme.surface};
                border: 1px solid {theme.border};
                border-radius: 8px;
            }}
            QFrame#dialogSurfaceHeader {{
                background: {theme.surface};
                border: 0;
                border-bottom: 1px solid {theme.border};
            }}
            QLabel#dialogSurfaceTitle {{
                color: {theme.text};
                font-size: 14px;
                font-weight: 700;
                background: transparent;
                border: 0;
            }}
            QPushButton#dialogSurfaceClose {{
                color: {theme.text_muted};
                background: transparent;
                border: 0;
                border-radius: 6px;
                font-size: 21px;
                padding: 0;
            }}
            QPushButton#dialogSurfaceClose:hover {{
                color: {theme.text};
                background: {theme.selected};
            }}
            QWidget#dialogSurfaceBody, QFrame#dialogSurfaceFooter {{
                color: {theme.text};
                background: {theme.surface};
                border: 0;
            }}
            QFrame#dialogSurfaceFooter {{
                border-top: 1px solid {theme.border};
            }}
            """
        )


class SpringDialog(QDialog):
    """Solid dialog base that follows the current ThemeDefinition."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._modal_backdrop = None
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAutoFillBackground(True)
        self.refresh_theme_palette()

    def refresh_theme_palette(self) -> None:
        applied_theme_key = theme_key()
        theme = theme_definition(applied_theme_key)
        self._theme_fill = theme.surface
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(theme.surface))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(theme.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(theme.input_surface))
        palette.setColor(QPalette.ColorRole.Text, QColor(theme.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(theme.surface))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(theme.text))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(theme.text_muted))
        self.setPalette(palette)
        self.setStyleSheet(retheme_qss(APP_QSS, theme) + build_secondary_surface_qss(theme))
        if self._modal_backdrop is not None:
            self._modal_backdrop.setStyleSheet(
                f"background: {theme.media}; border: 0;"
            )
        self._applied_theme_key = applied_theme_key

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(getattr(self, "_theme_fill", _active_theme().surface)))
        super().paintEvent(event)

    def showEvent(self, event):
        if getattr(self, "_applied_theme_key", None) != theme_key():
            self.refresh_theme_palette()
        apply_ui_language(self, current_language())
        parent = self.parentWidget()
        if parent is not None and self._modal_backdrop is None:
            host = parent.window()
            theme = _active_theme()
            backdrop = QFrame(host)
            backdrop.setObjectName("modalBackdrop")
            backdrop.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            backdrop.setAutoFillBackground(False)
            color = QColor(theme.media)
            color.setAlpha(140)
            backdrop.setStyleSheet(
                f"background: rgba({color.red()}, {color.green()}, {color.blue()}, 140); border: 0;"
            )
            backdrop.setGeometry(host.rect())
            def _close_on_backdrop(_e):
                try:
                    self.reject()
                except Exception:
                    self.close()
            backdrop.mousePressEvent = _close_on_backdrop
            backdrop.show()
            backdrop.raise_()
            self._modal_backdrop = backdrop
        super().showEvent(event)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.update()
        duration = motion_duration(MOTION_STANDARD_MS)
        if duration:
            final_pos = QPoint(self.pos())
            self.move(final_pos + QPoint(0, 6))
            self.setWindowOpacity(0.0)
            group = QParallelAnimationGroup(self)
            position = QPropertyAnimation(self, b"pos", group)
            position.setStartValue(self.pos())
            position.setEndValue(final_pos)
            opacity = QPropertyAnimation(self, b"windowOpacity", group)
            opacity.setStartValue(0.0)
            opacity.setEndValue(1.0)
            for animation in (position, opacity):
                animation.setDuration(duration)
                animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._entrance_motion = group
            group.start()
        else:
            self.setWindowOpacity(1.0)

    def hideEvent(self, event):
        if self._modal_backdrop is not None:
            try:
                self._modal_backdrop.hide()
                self._modal_backdrop.deleteLater()
            except Exception:
                pass
            self._modal_backdrop = None
        super().hideEvent(event)
