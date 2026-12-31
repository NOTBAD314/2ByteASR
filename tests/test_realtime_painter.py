"""Painting must finish before Qt takes back its backing store, even with a retained Python frame."""
from PySide6 import QtWidgets
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from twobyteasr.studio.studio_workspace import CountChip


def test_filter_chip_ends_even_when_profiler_retains_local(monkeypatch):
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    retained = []
    real = QtWidgets.QStylePainter

    def hold(device):
        painter = real(device)
        retained.append(painter)
        return painter

    states = []

    class Observed(CountChip):
        def paintEvent(self, event):
            super().paintEvent(event)
            # Observe before returning to Qt. Always clean up, even on the
            # pre-fix branch, so this test itself cannot leave Qt painting.
            if retained:
                active = retained[-1].isActive()
                states.append(active)
                if active:
                    retained[-1].end()

    monkeypatch.setattr(QtWidgets, 'QStylePainter', hold)
    button = Observed("建议确认 86", "priority")
    button.setCheckable(True)
    for checked, width in ((False, 75), (True, 160)):
        button.setChecked(checked)
        button.resize(width, 42)
        target = QImage(button.size(), QImage.Format_ARGB32_Premultiplied)
        target.fill(Qt.transparent)
        button.render(target)
    assert states and not any(states)
    assert all(not item.isActive() for item in retained)
    button.close()
