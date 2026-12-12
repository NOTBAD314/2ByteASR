from PySide6.QtWidgets import QApplication,QWidget,QStackedWidget,QLabel,QVBoxLayout
from PySide6.QtGui import QColor,QPainter
import pytest

def test_hidden_page_shrinks_before_it_is_shown(monkeypatch):
    from twobyteasr.app import ui_zoom
    from PySide6.QtWidgets import QPushButton
    app=QApplication.instance() or QApplication([])
    monkeypatch.setitem(ui_zoom._state,'touched',True)
    root=QWidget();stack=QStackedWidget();QVBoxLayout(root).addWidget(stack)
    for _ in range(2):
        b=QPushButton('x');b.setFixedWidth(200);stack.addWidget(b)
    root.show();app.processEvents()
    try:
        ui_zoom.apply_to(root,1.5);large=stack.minimumSizeHint().width()
        ui_zoom.apply_to(root,1.,defer_pages=True)
        assert stack.widget(1).minimumWidth()==200 and stack.minimumSizeHint().width()<large
    finally:root.close()
