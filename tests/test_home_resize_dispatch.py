"""Native resize callbacks must not synchronously reshape home card layouts."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication
from twobyteasr.app.ui_recognition import RecognitionRoleCard


def test_model_card_size_changes_settle_after_native_resize_returns():
    app = QApplication.instance() or QApplication([])

    class ObservedCard(RecognitionRoleCard):
        def __init__(self):
            self.in_resize = False
            self.own_resizes = 0
            super().__init__('primary')

        def resizeEvent(self, event):
            assert not self.in_resize                # the card never asks for another size of its own
            self.in_resize = True
            try:
                super().resizeEvent(event)
            finally:
                self.in_resize = False
            self.own_resizes += 1

    card = ObservedCard()
    card.set_state('Qwen3-ForcedAligner Ultra + Local Head', '本地', '已就绪', 'good')
    card.resize(350, 240)
    card.show()
    for _ in range(4):
        app.processEvents()
    assert card.layout() is None                     # nothing for a native resize to re-enter
    before = card.own_resizes
    for width in range(351, 371):
        card.resize(width, 240)
    for _ in range(4):
        app.processEvents()
    assert card.own_resizes == before + 20 and card.width() == 370
    assert card.model_label.height() >= card.model_label.fontMetrics().lineSpacing()
    card.close()
    card.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
