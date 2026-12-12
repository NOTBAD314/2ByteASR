import sys, ctypes
from ctypes import wintypes
from types import SimpleNamespace
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QWidget

def test_restack_preserves_active_scrim():
    import pytest
    app = QApplication.instance() or QApplication([])
    if app.platformName()!='windows':
        pytest.skip('native Windows Z order')
    from twobyteasr.design.transitions import install_stage_cover
    from twobyteasr.design.window_scrim import acquire, supported
    win = QWidget(); win.setAttribute(Qt.WA_ShowWithoutActivating)
    win.setGeometry(100, 100, 400, 300); win.setStyleSheet("background:#eeeeee")
    win.show(); app.processEvents()
    cover = install_stage_cover(win)
    app.processEvents()
    user = ctypes.WinDLL('user32'); user.GetWindow.restype = wintypes.HWND; user.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    names = lambda: {int(win.winId()): 'owner', int(cover.winId()): 'cover', **({int(scrim.winId()): 'scrim'} if scrim else {})}
    def order():
        h = int(win.winId()); out = []
        for _ in range(4):
            h = user.GetWindow(h, 3)
            if not h: break
            out.append(names().get(int(h), hex(int(h))))
        return 'owner <- ' + ' <- '.join(out)
    scrim = None
    if not supported():pytest.skip('DWM unavailable')
    cover.stack_over_owner()
    scrim = acquire(SimpleNamespace(color=QColor('#000000'), alpha=115.0), cover)
    app.processEvents()
    print('after attach        ', order())
    cover.stack_over_owner()          # what PageCrossfade.start / _Ghost.appear call
    app.processEvents()
    print('after cover restack ', order())
    from PySide6.QtWidgets import QLabel
    from PySide6.QtGui import QPixmap
    mark=QLabel(cover);mark.setStyleSheet('background:#00ff00');mark.setGeometry(120,70,80,60);mark.show()
    cover.repaint();app.processEvents()
    print('restacked order',order())
    assert order().split(' <- ')[1:3]==['scrim','cover']
    pixmap=cover.grab(mark.geometry())
    image=pixmap.toImage()
    assert image.pixelColor(image.width()//2,image.height()//2)==QColor('#00ff00')
    import os
    if output:=os.environ.get('TWOBYTEASR_STAGE_PICTURE'):
        assert cover.grab().save(output)
    scrim.release(); win.close(); cover.close()
