"""「载入」 and 「释放显存」 for SAM 2.1 on the settings page, with what the model is really doing."""
from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from ..i18n import tr
from ..media import sam2_engine, sam2_preheat


class EngineSwitch(QWidget):
    """Speaks to the open workbench's mask controller; without one only a loaded model can be given back."""

    def __init__(self, parent=None):
        super().__init__(parent)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(8)
        self.state = QLabel(self)
        self.state.setObjectName('settingsDescription')
        self.load, self.unload = QPushButton(tr('载入'), self), QPushButton(tr('释放显存'), self)
        for widget in (self.state, self.load, self.unload):
            line.addWidget(widget)
        for button in (self.load, self.unload):
            button.setObjectName('settingsPathChange')
        self.load.clicked.connect(self._load)
        self.unload.clicked.connect(self._unload)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.reflect)
        self.reflect()

    def showEvent(self, event):
        self.reflect()
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    @staticmethod
    def controller():
        owner = sam2_preheat.live() if sam2_preheat.live is not None else None
        try:
            return owner if owner is not None and owner.page is not None and owner._film() is not None else None
        except RuntimeError:                    # the window behind it is gone
            return None

    def reflect(self):
        owner = self.controller()
        state = owner.engine_state() if owner is not None else 'ready' if sam2_engine.loaded() else 'none'
        words = str(tr(sam2_preheat.STATES[state]))
        why = owner.preheat.words() if owner is not None and state in ('held', 'failed') else ''
        if self.state.text() != words:
            self.state.setText(words)
        self.state.setToolTip(why)
        self.load.setVisible(state != 'ready')
        self.load.setEnabled(owner is not None and state != 'loading' and owner.model_selects())
        self.load.setToolTip('' if owner is not None else str(tr('在工作台打开一部影片后才能载入。')))
        self.unload.setVisible(state == 'ready')
        self.unload.setEnabled(owner is None or owner.tracking is None and owner.seg_job is None)

    def _load(self):
        owner = self.controller()
        if owner is not None:
            owner.load_engine()
        self.reflect()

    def _unload(self):
        owner = self.controller()
        if owner is not None:
            owner.release_engine()
        else:
            import threading
            threading.Thread(target=sam2_engine.shutdown, name='object-mask-unload', daemon=True).start()
        self.unload.setEnabled(False)
