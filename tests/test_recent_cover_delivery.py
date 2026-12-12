import threading
import time

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest

from twobyteasr.app.home_studio_entry import RecentProjectHero
from twobyteasr.app import recent_project_checks as checks


def test_fast_cover_is_displayed_while_first_share_is_still_blocked(monkeypatch,tmp_path):
    app=QApplication.instance() or QApplication([])
    release, slow_started = threading.Event(), threading.Event()
    calls=[]
    def inspect(path,cover):
        calls.append(path)
        if path=='slow':
            slow_started.set()
            release.wait(4)
            return False,'',QImage()
        img=QImage(48,48,QImage.Format_RGB32)
        img.fill(QColor('blue'))
        return True,'known.png',img
    monkeypatch.setattr(checks,'inspect_entry',inspect)
    class Home(QWidget):
        def _refresh_studio_entry_card(self):
            rows=self.probe.apply([dict(path=k,cover='',name=k) for k in ('slow','fast')])
            self.visible=[row['name'] for row in rows]
            fast=next(e for e in rows if e['name']=='fast')
            self.hero.set_entry(fast)
    home=Home()
    home.probe=checks.RecentChecks(home)
    home.hero=RecentProjectHero(home)
    home.resize(480,250)
    home.hero.setGeometry(0,0,400,200)
    home.show()
    try:
        home._refresh_studio_entry_card()
        assert slow_started.wait(1)
        deadline=time.monotonic()+1
        while home.hero._cover[1].isNull() and time.monotonic()<deadline:
            QTest.qWait(10)
        assert not home.hero._cover[1].isNull() and not release.is_set()
        assert home.hero._cover[1].pixelColor(4,4)==QColor('blue')
        assert home.hero.grab().save(str(tmp_path/'fast-cover.png'))
        assert home.probe.busy
        release.set()
        deadline=time.monotonic()+2
        while (home.probe.busy or home.visible!=['fast']) and time.monotonic()<deadline:
            QTest.qWait(10)
        assert home.visible==['fast']
        assert sorted(calls)==['fast','slow']
    finally:
        release.set()
        home.close()
