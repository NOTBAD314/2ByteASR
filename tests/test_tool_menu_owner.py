"""A clamped menu must not turn a second owner click into a command."""
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu, QToolButton

from twobyteasr.design.tool_menu import set_click_menu


def test_tall_popup_keeps_its_owner_exposed_and_does_not_trigger_a_row():
    app = QApplication.instance() or QApplication([])
    owner = QToolButton()
    owner.setText("菜单")
    bounds = app.primaryScreen().availableGeometry()
    owner.move(bounds.center())
    menu = QMenu(owner)
    for i in range(16):
        menu.addAction(str(i))
    menu.setMinimumHeight(bounds.height()*2//3)
    set_click_menu(owner,menu)
    activated = []
    menu.triggered.connect(lambda action: activated.append(action.text()))
    owner.show()
    try:
        QTest.mouseClick(owner,Qt.LeftButton)
        assert menu.isVisible()
        assert not menu.frameGeometry().intersects(QRect(owner.mapToGlobal(QPoint()),owner.size()))
        pos = menu.mapFromGlobal(owner.mapToGlobal(owner.rect().center()))
        QTest.mouseClick(menu.windowHandle(),Qt.LeftButton,pos=pos)
        assert not menu.isVisible() and not activated
    finally:
        menu.close()
        owner.close()
