from types import SimpleNamespace
import pytest
from PySide6.QtCore import Qt, QPoint, QPointF, QEvent
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QLineEdit, QLabel, QHBoxLayout, QPushButton, QWidget
from PySide6.QtTest import QTest
from twobyteasr.studio.studio_source_monitor import SourcePointButton, SourceSelectionArea, StudioSourceMonitor

APP=QApplication.instance() or QApplication([])

@pytest.fixture
def point():
    clicks=[]; commits=[]; jumps=[]
    field=StudioSourceMonitor.time_field(lambda:commits.append(field.text()))
    button=StudioSourceMonitor.point(SimpleNamespace(),'入点',field,lambda:clicks.append(True),'设置入点',letter='I')
    button.jump=lambda:jumps.append(True)
    host=QWidget();row=QHBoxLayout(host);row.addWidget(field);row.addWidget(button)
    host.resize(320,64);host.show();APP.processEvents()
    yield button,field,clicks,commits,jumps
    host.close();host.deleteLater();APP.processEvents()

def test_point_is_one_round_button_with_its_letter(point):
    button,field,clicks,_,jumps=point
    # 2026-12-10 (user): no lettered badge inside a pill (a frame inside a frame) -- one round button;
    # its timecode sits beside it, outside.
    assert button.text()=='I' and not button.findChildren(QLabel) and field.parentWidget() is not button
    for pos in (button.rect().center(),QPoint(6,button.height()//2),QPoint(button.width()-6,button.height()//2)):
        QTest.mouseClick(button,Qt.LeftButton,pos=pos)
    assert len(clicks)==3 and field.isReadOnly() and not jumps

def test_point_timecode_click_jumps_double_click_edits_enter_once_and_escape(point):
    button,field,clicks,commits,jumps=point
    QTest.mouseClick(field,Qt.LeftButton,pos=field.rect().center())
    assert jumps==[True] and field.isReadOnly() and not clicks and not field.selectedText()
    QTest.mouseDClick(field,Qt.LeftButton,pos=field.rect().center())
    assert not field.isReadOnly() and field.hasFocus()
    QTest.keyClicks(field,'00:00:04.000');QTest.keyClick(field,Qt.Key_Return)
    assert commits==['00:00:04.000'] and field.isReadOnly()
    QTest.mouseDClick(field,Qt.LeftButton,pos=field.rect().center())
    QTest.keyClicks(field,'00:00:09.000');QTest.keyClick(field,Qt.Key_Escape)
    assert field.text()=='00:00:04.000' and commits==['00:00:04.000'] and field.isReadOnly()
    QTest.keyClick(button,Qt.Key_Space)
    assert len(clicks)==1

@pytest.mark.parametrize('mode',['av','video','audio'])
def test_selection_area_starts_one_drag_after_threshold(mode):
    calls=[];owner=SimpleNamespace(mode=mode,start_drag=lambda widget,value:calls.append(value))
    area=SourceSelectionArea(owner);area.resize(300,100);area.show();APP.processEvents()
    try:
        QTest.mousePress(area,Qt.LeftButton,pos=QPoint(20,20))
        def move(x):
            pos=QPointF(x,20)
            APP.sendEvent(area,QMouseEvent(QEvent.MouseMove,pos,QPointF(area.mapToGlobal(pos.toPoint())),
                Qt.NoButton,Qt.LeftButton,Qt.NoModifier))
        move(21);assert not calls
        move(20+APP.startDragDistance()+2);move(100)
        QTest.mouseRelease(area,Qt.LeftButton,pos=QPoint(100,20))
        assert calls==[mode] and area.origin is None
    finally:
        area.close();area.deleteLater();APP.processEvents()

def test_selection_controls_do_not_turn_clicks_into_drags():
    calls=[];owner=SimpleNamespace(mode='av',start_drag=lambda *args:calls.append('drag'))
    area=SourceSelectionArea(owner);layout=QHBoxLayout(area)
    button=QPushButton('试看选段');layout.addWidget(button);button.clicked.connect(lambda:calls.append('play'))
    area.show();APP.processEvents()
    try:
        QTest.mouseClick(button,Qt.LeftButton)
        assert calls==['play'] and area.origin is None
    finally:
        area.close();area.deleteLater();APP.processEvents()
