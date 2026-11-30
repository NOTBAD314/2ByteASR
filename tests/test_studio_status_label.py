from PySide6.QtCore import QEvent, QObject
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QHBoxLayout, QWidget

from twobyteasr.studio.studio_widgets import StudioStatusLabel


def test_status_text_repaints_without_reflowing_the_toolbar():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    layout = QHBoxLayout(owner)
    label = StudioStatusLabel('已保存')
    layout.addWidget(label)

    class WatchLayout(QObject):
        layout_requests = 0

        def eventFilter(self, obj, event):
            if event.type() == QEvent.LayoutRequest:
                self.layout_requests += 1
            return super().eventFilter(obj, event)

    watch = WatchLayout(owner)
    owner.installEventFilter(watch)
    owner.show()
    QTest.qWait(20)
    before = label.sizeHint()
    requests = watch.layout_requests
    message = '正在打开封面编辑器… 新的工程名称 日本語'
    label.setText(message)
    QTest.qWait(20)
    assert label.sizeHint() == before
    assert watch.layout_requests == requests
    assert label.text() == label.toolTip() == label.accessibleName() == message
    owner.close()
