"""The user can cancel leaving while a frozen revision is being archived."""
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout

from ..i18n import tr


class DiscardProgress(QDialog):
    def __init__(self, page, future, messages):
        super().__init__(page.window())
        self.setObjectName('discardProgress')
        self.setWindowTitle(tr('正在保留修改'))
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumWidth(360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        self.message = QLabel(tr('正在等待版本备份…'))
        layout.addWidget(self.message)
        bar = QProgressBar()
        bar.setRange(0, 0)
        layout.addWidget(bar)
        note = QLabel(tr('修改会保留为重要版本。可在版本历史中取消星标。取消离开会保留当前工程和恢复点。'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.cancel_button = QPushButton(tr('取消离开'))
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.cancel_button, 0, Qt.AlignmentFlag.AlignRight)
        self.future, self.messages = future, messages
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._poll)
        self.finished.connect(self._finish)
        self._show_stage()
        self.timer.start(35)

    def _show_stage(self):
        while not self.messages.empty():
            self.message.setText(tr(self.messages.get()))

    def _poll(self):
        self._show_stage()
        if self.future.done():
            self.accept()

    def _finish(self, result):
        self.timer.stop()
        if result != QDialog.DialogCode.Accepted:
            # A running SQLite transaction may finish. Cancellation only withdraws
            # permission to leave and remove recovery points.
            self.future.cancel()
