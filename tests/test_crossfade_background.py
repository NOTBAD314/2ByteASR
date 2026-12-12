from PySide6.QtWidgets import QApplication,QWidget,QStackedWidget,QLabel,QVBoxLayout
from PySide6.QtGui import QColor,QPainter
import pytest

@pytest.mark.parametrize('custom',[True,False])
def test_target_picture_includes_ancestor_paint(custom):
    from twobyteasr.design.transitions import _page_with_background
    app=QApplication.instance() or QApplication([])
    class Painted(QWidget):
        def paintEvent(self,event):
            with QPainter(self) as p:p.fillRect(self.rect(),QColor('red'))
    w=Painted() if custom else QWidget()
    if not custom:
        w.setObjectName('card');w.setStyleSheet('QWidget#card{background:#00ff00;}')
    stack=QStackedWidget()
    QVBoxLayout(w).addWidget(stack);stack.addWidget(QLabel('page'))
    w.resize(300,200);w.show();app.processEvents()
    try:
        img=_page_with_background(stack).toImage()
        assert img.pixelColor(img.width()-5,img.height()-5)==QColor('red' if custom else '#00ff00')
    finally:w.close()
