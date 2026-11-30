from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

from twobyteasr.cover.cover_save_picker import CoverSavePicker
from twobyteasr.design.app_events import hub


class DeferredFileProbe(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def start(self, function):
        self.function = function


def test_picker_cancel_discards_a_late_path_validation(tmp_path):
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.resize(780, 480)
    layout = QVBoxLayout(owner)
    previous = QPushButton('Export')
    layout.addWidget(previous)
    picker = CoverSavePicker(owner, DeferredFileProbe)
    owner.show()
    previous.setFocus()
    QTest.qWait(10)

    assert not picker.isWindow() and picker.window() is owner
    assert picker.isHidden()
    finished = []
    picker.finished.connect(finished.append)
    picker.choose(tmp_path/'旧名.png')
    assert picker.isVisible()
    assert picker.name.selectedText() == '旧名'
    assert hub(app).listening(picker)
    clicks = []
    previous.clicked.connect(lambda: clicks.append(True))
    QTest.mouseClick(previous, Qt.LeftButton)
    assert not clicks
    QTest.keyClick(picker.name, Qt.Key_Tab)
    assert app.focusWidget() is picker.folder
    QTest.keyClick(picker.folder, Qt.Key_Tab, Qt.ShiftModifier)
    assert app.focusWidget() is picker.name
    QTest.keyClick(picker.name, Qt.Key_Return)
    pending = picker._check
    assert pending is not None and not pending.function()
    QTest.keyClick(picker.name, Qt.Key_Escape)
    assert not picker.isVisible()
    assert not hub(app).listening(picker)
    assert app.focusWidget() is previous
    assert finished == [0]

    picker.choose(tmp_path/'新しい.png')
    pending.finished.emit(False)
    QTest.qWait(10)
    assert picker.isVisible() and picker.path is None
    assert picker.name.text() == '新しい.png'
    assert finished == [0]
    picker.reject()
    owner.close()
