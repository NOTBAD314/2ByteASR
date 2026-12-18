"""A progress window in the product's rounded shell instead of the Windows one (2026-12-09).

User (2026-12-09): 「正在生成嵌套画面…」 came up as a plain Windows dialog. ``BusyDialog`` takes the
place of ``QProgressDialog`` where the app waits for something long: the same constructor and the
methods those places use (``setValue``, ``wasCanceled``, ``canceled``, ``setLabelText``,
``setMinimumDuration`` …), so a call site changes only the class it names.

As with ``QProgressDialog``: it shows itself once the wait has lasted ``minimumDuration`` (4 s unless
set), a range of 0–0 is a bar that only shows that work is going on, reaching the maximum hides it
(``setAutoClose(False)`` keeps it), and closing it with ×, Esc or the button means cancel.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

WIDTH, HEIGHT = 420, 154


class BusyDialog(QDialog):
    canceled = Signal()

    def __init__(self, label='', cancel_text='', minimum=0, maximum=100, parent=None):
        super().__init__(parent)
        from ..i18n import tr
        from .rounded_dialog import RoundedDialogShell
        self._cancelled = False
        self._auto_close = True
        self._held = False
        self.setObjectName('busyDialog')
        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(2, 6, 6, 0)
        column.setSpacing(12)
        self.label = QLabel(str(label))
        self.label.setObjectName('busyDialogLabel')
        self.label.setWordWrap(True)
        column.addWidget(self.label)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.bar = QProgressBar()
        self.bar.setObjectName('busyDialogBar')
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        row.addWidget(self.bar, 1)
        self.percent = QLabel('')
        self.percent.setObjectName('busyDialogPercent')
        self.percent.setMinimumWidth(40)
        self.percent.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.percent)
        column.addLayout(row)
        column.addStretch(1)
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel_button = QPushButton(str(cancel_text or tr('取消')))
        self.cancel_button.setObjectName('busyDialogCancel')
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self.cancel)
        foot.addWidget(self.cancel_button)
        column.addLayout(foot)
        self.shell = RoundedDialogShell(self, content, title=str(tr('请稍候')), size=(WIDTH, HEIGHT),
                                        margins=(22, 14, 16, 16))
        self.shell.close_button.clicked.disconnect()
        self.shell.close_button.clicked.connect(self.cancel)
        self.refresh_theme()
        self.setRange(minimum, maximum)
        self._due = QTimer(self)
        self._due.setSingleShot(True)
        self._due.timeout.connect(self._show_if_waiting)
        self._due.start(4000)

    # ---------------------------------------------------------------- QProgressDialog's vocabulary
    def setWindowTitle(self, title):  # noqa: N802 - Qt name
        super().setWindowTitle(title)
        shell = getattr(self, 'shell', None)
        if shell is not None:
            shell.title_label.setText(str(title))

    def setLabelText(self, text):  # noqa: N802
        self.label.setText(str(text))

    def labelText(self):  # noqa: N802
        return self.label.text()

    def setCancelButton(self, button):  # noqa: N802
        """Only ``None``, as ``QProgressDialog`` takes it: work that cannot be called off. Neither × nor Esc
        takes the window away then; the code that waits hides it."""
        if button is not None:
            raise ValueError('BusyDialog has its own button')
        self._held = True
        self.cancel_button.hide()
        self.shell.close_button.hide()

    def setCancelButtonText(self, text):  # noqa: N802
        self.cancel_button.setText(str(text))

    def setRange(self, minimum, maximum):  # noqa: N802
        self.bar.setRange(int(minimum), int(maximum))
        self._show_percent()

    def setMaximum(self, maximum):  # noqa: N802
        self.setRange(self.bar.minimum(), maximum)

    def setMinimum(self, minimum):  # noqa: N802
        self.setRange(minimum, self.bar.maximum())

    def minimum(self):
        return self.bar.minimum()

    def maximum(self):
        return self.bar.maximum()

    def value(self):
        return self.bar.value()

    def setValue(self, value):  # noqa: N802
        self.bar.setValue(int(value))
        self._show_percent()
        if self._due.interval() == 0 and not self.isVisible() and not self._cancelled:
            self._show_if_waiting()
        if self._auto_close and self.bar.maximum() > self.bar.minimum() and int(value) >= self.bar.maximum():
            self._due.stop()
            self.hide()

    def setMinimumDuration(self, milliseconds):  # noqa: N802
        self._due.start(max(0, int(milliseconds)))

    def minimumDuration(self):  # noqa: N802
        return self._due.interval()

    def setAutoClose(self, enabled):  # noqa: N802
        self._auto_close = bool(enabled)

    def setAutoReset(self, enabled):  # noqa: N802 - kept for call sites; the bar is never reset here
        del enabled

    def wasCanceled(self):  # noqa: N802
        return self._cancelled

    def cancel(self):
        if self._held:
            return
        if not self._cancelled:
            self._cancelled = True
            self.cancel_button.setEnabled(False)
            self.canceled.emit()
        self._due.stop()
        self.hide()

    def reset(self):
        self._cancelled = False
        self.cancel_button.setEnabled(True)
        self.bar.reset()
        self._show_percent()

    # ---------------------------------------------------------------- window
    def reject(self):           # Esc
        self.cancel()

    def closeEvent(self, event):
        if self._held:
            event.ignore()
            return
        self._due.stop()
        super().closeEvent(event)

    def _show_if_waiting(self):
        done = (self._auto_close and self.bar.maximum() > self.bar.minimum()
                and self.bar.value() >= self.bar.maximum())
        if not self._cancelled and not done and not self.isVisible():
            self.show()

    def _show_percent(self):
        span = self.bar.maximum() - self.bar.minimum()
        known = span > 0 and self.bar.value() >= self.bar.minimum()
        self.percent.setVisible(span > 0)
        self.percent.setText(f'{round((self.bar.value() - self.bar.minimum()) * 100 / span)}%' if known else '')

    def refresh_theme(self):
        from ..design.typography import TITLE_FONT_STACK, UI_FONT_STACK
        from ..design.ui_theme import blend_hex
        from .rounded_dialog import _theme
        t = _theme()
        hover = blend_hex(t.surface, t.text, 0.08 if t.is_light else 0.14)
        self.shell.refresh_theme()
        self.setStyleSheet(f"""
            QLabel#busyDialogLabel {{ background: transparent; color: {t.text}; font-family: {UI_FONT_STACK};
                font-size: 14px; }}
            QLabel#busyDialogPercent {{ background: transparent; color: {t.text_muted};
                font-family: {TITLE_FONT_STACK}; font-size: 13px; font-weight: 800; }}
            QProgressBar#busyDialogBar {{ background: {t.selected}; border: 0; border-radius: 4px; }}
            QProgressBar#busyDialogBar::chunk {{ background: {t.accent}; border-radius: 4px; }}
            QPushButton#busyDialogCancel {{ background: transparent; color: {t.text_secondary};
                border: 1px solid {t.border_strong}; border-radius: 15px; min-height: 30px; padding: 0 18px;
                font-family: {UI_FONT_STACK}; font-size: 13px; }}
            QPushButton#busyDialogCancel:hover {{ background: {hover}; color: {t.text}; }}
            QPushButton#busyDialogCancel:disabled {{ color: {t.disabled}; border-color: {t.border}; }}
        """)


__all__ = ['BusyDialog']
