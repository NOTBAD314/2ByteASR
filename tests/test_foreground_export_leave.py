from contextlib import nullcontext
from types import SimpleNamespace as NS
import threading

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication,QMessageBox,QWidget

from twobyteasr.app.ui import MainWindow
from twobyteasr.exports.studio_export_ui import StudioExportWorkspace
from twobyteasr.studio.studio_project_flow import StudioProjectFlowMixin


@pytest.mark.parametrize('route',['back','toolbar','home','close','quit'])
@pytest.mark.parametrize('choice',['继续','取消压制','转到后台'])
def test_leave_active_export(route,choice):
    app=QApplication.instance() or QApplication([])
    work=StudioExportWorkspace.__new__(StudioExportWorkspace);QWidget.__init__(work)
    seen=[];events=[];work._running=True;work._cancelled=threading.Event()
    work._confirm_affixes=lambda:None
    work._cancel_export=lambda:(events.append('cancel'),work._cancelled.set())
    work.release_preview=lambda:events.append('release')
    work.back_requested.connect(lambda:events.append('back'))
    def adopt():
        events.append('adopt')
        work._running=False
        return True
    work._adopt_foreground=adopt
    work.show()
    studio=NS(export_workspace=work,_close_export_workspace=lambda:events.append('closed'),
              video=NS(set_paused=lambda _:None),project_path=None,_studio_trace=lambda *a,**k:None,
              return_requested=NS(emit=lambda:events.append('home')))
    host=NS(_prepare_glossary_for_task=lambda:True)
    def click():
        box=app.activeModalWidget()
        if not isinstance(box,QMessageBox):return
        seen.extend(button.text() for button in box.buttons())
        import os
        screenshot = os.environ.get('TWOBYTEASR_EXPORT_LEAVE_CAPTURE')
        if screenshot and choice == '继续' and route == 'back':
            box.repaint()
            box.grab().save(screenshot)
        button=next((b for b in box.buttons() if b.text()==choice),None)
        (button.click if button else box.reject)()
    timer=QTimer();timer.setInterval(5);timer.timeout.connect(click);timer.start()
    try:
        if route=='back': work._back()
        elif route=='toolbar': StudioProjectFlowMixin._request_back(studio)
        elif route=='home': StudioProjectFlowMixin._request_return_home(studio)
        elif route=='close': work.close()
        else:
            accepted=MainWindow._confirm_application_close(host,studio,False)
            assert accepted==(choice=='取消压制')
        assert set(seen)=={'继续','取消压制','转到后台'}
        assert ('cancel' in events)==(choice=='取消压制')
        assert ('adopt' in events)==(choice=='转到后台')
        if choice=='继续': assert not events
        if choice!='继续' and route=='home': assert 'home' in events
    finally:
        timer.stop();work.hide();work.deleteLater();app.processEvents()
