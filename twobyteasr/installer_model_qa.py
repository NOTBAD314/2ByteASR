"""Opt-in QA driving real workshop controls and the production installer."""
import json
import os
from pathlib import Path
import sys
import time
import traceback


def start(window, out):
    from PySide6.QtCore import QTimer, Qt, QProcess, QSettings
    from PySide6.QtTest import QTest
    from .build_identity import load_build_identity
    config = json.loads((out/'installer-qa.json').read_text('utf8'))
    result = dict(executable=sys.executable, build=vars(load_build_identity()),
                  started=time.time(), checks=[], models=[], status='RUNNING', paid_calls=0,
                  status_scope='GUI preparation; consult separate download/dependencies/load/inference fields')
    dialog = None
    pending = list(config.get('models', ['sensevoice']))
    current = None
    started = 0

    def save():
        (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')

    def check(name, value):
        result['checks'].append(dict(name=name,passed=bool(value)))
        save()
        if not value: raise AssertionError(name)

    def finish(error=None):
        result['status']='FAIL' if error or any(not m.get('prepare_ok') for m in result['models']) else 'PASS'
        if error: result['error']=str(error)
        result['finished']=time.time(); save()
        window.close()

    def next_model():
        nonlocal dialog,current,started
        try:
            if not pending:
                finish();return
            key=pending.pop(0)
            page=window.workshop_page
            page._view_model(key)
            QTest.qWait(150)
            current=dict(key=key, started=time.time(),
                         phase_samples=[],
                         download='NOT VERIFIED', dependencies='NOT VERIFIED', load='NOT VERIFIED', inference='NOT VERIFIED')
            result['models'].append(current)
            action=page.detail_repair if page.detail_repair.isVisible() and page.detail_repair.isEnabled() else page.detail_action
            from PySide6.QtWidgets import QScrollArea, QApplication
            ancestor=action.parentWidget()
            while ancestor is not None:
                if isinstance(ancestor,QScrollArea):ancestor.ensureWidgetVisible(action)
                ancestor=ancestor.parentWidget()
            QTest.qWait(150)
            check('prepare button enabled '+key,action.isEnabled())
            check('prepare button reachable '+key,QApplication.widgetAt(action.mapToGlobal(action.rect().center())) is action)
            QTest.mouseClick(action, Qt.LeftButton)
            QTest.qWait(200)
            candidates=[x for x in page._download_dialogs if x.model.key==key]
            check('real workshop prepares '+key,len(candidates)==1)
            dialog=candidates[0]
            dialog.source_combo.setCurrentIndex(max(0,dialog.source_combo.findData(config.get('source','AUTO'))))
            dialog.show()
            dialog.grab().save(str(out/(key+'-before.png')))
            QTest.mouseClick(dialog.start_button,Qt.LeftButton)
            started=time.monotonic()
            save(); QTimer.singleShot(1000,poll)
        except Exception:
            finish(traceback.format_exc())

    def poll():
        try:
            log=dialog.log.toPlainText()
            (out/(current['key']+'-prepare.log')).write_text(log,'utf8')
            current['elapsed_s']=round(time.monotonic()-started,3)
            current['phase']=getattr(dialog,'_phase','unknown')
            phases=current['phase_samples']
            if not phases or phases[-1]['phase']!=current['phase']:
                phases.append(dict(phase=current['phase'],elapsed_s=current['elapsed_s']))
            if dialog.process.state()!=QProcess.NotRunning:
                if time.monotonic()-started>config.get('timeout_s',7200):
                    dialog._request_pause();raise TimeoutError('QA model preparation deadline')
                save();QTimer.singleShot(1000,poll);return
            current['prepare_ok']=dialog._finished_ok
            current['download']='PASS' if dialog._finished_ok else 'FAIL'
            current['dependencies']='PASS' if 'runtime_ready' in log else 'FAIL'
            current['summary']=dialog.progress_status.text()
            dialog.grab().save(str(out/(current['key']+'-after.png')))
            dialog.hide();save()
            if dialog._finished_ok and (out/'sample.wav').is_file() and current['key'] in {'sensevoice','paraformer','funasr_nano'}:
                verify_inference()
            else:
                QTimer.singleShot(100,next_model)
        except Exception:
            finish(traceback.format_exc())

    def run():
        try:
            check('isolated QSettings',Path(QSettings('2ByteASR','2ByteASR').fileName()).resolve().is_relative_to(out))
            screen=window.screen(); geometry=screen.availableGeometry()
            result['display']=dict(qt_available=[geometry.x(),geometry.y(),geometry.width(),geometry.height()],
                                   qt_dpr=screen.devicePixelRatio(),logical_dpi=screen.logicalDotsPerInch(),simulation=os.environ.get('QT_SCALE_FACTOR',''))
            window._open_model_workshop()
            QTest.qWait(800)
            window.grab().save(str(out/'workshop.png'))
            if config.get('ui_only'):
                verify_windows()
                finish()
                return
            next_model()
        except Exception:
            finish(traceback.format_exc())
    QTimer.singleShot(500,run)

    def verify_inference():
        import threading
        completion={}
        def task():
            try:
                import wave
                import numpy as np
                from .runtime_registry import reset_runtime_registry_cache
                from .asr import _transcribe_funasr_worker
                reset_runtime_registry_cache()
                with wave.open(str(out/'sample.wav'),'rb') as audio:
                    assert audio.getsampwidth()==2 and audio.getnchannels()==1
                    sample_rate=audio.getframerate()
                    samples=np.frombuffer(audio.readframes(audio.getnframes()),dtype='<i2').astype(np.float32)/32768
                began=time.monotonic()
                output=_transcribe_funasr_worker(current['key'],[dict(audio=(samples,sample_rate),start=0.0,end=len(samples)/sample_rate)])
                if not output or not any(item.get('text','').strip() for item in output):
                    raise RuntimeError('正式 adapter 返回空文本')
                completion.update(load='PASS',inference='PASS',inference_s=round(time.monotonic()-began,3),asr_output=output)
            except Exception:
                completion.update(load='NOT VERIFIED',inference='FAIL',inference_error=traceback.format_exc())
            finally:completion['done']=True
        threading.Thread(target=task,daemon=True,name='installer-qa-inference').start()
        def poll_inference():
            if not completion.get('done'):
                QTimer.singleShot(500,poll_inference);return
            current.update(completion);save();QTimer.singleShot(100,next_model)
        poll_inference()

    def verify_windows():
        from PySide6.QtWidgets import QDialogButtonBox, QApplication, QPushButton
        from PySide6.QtCore import QPoint
        from .application_settings_ui import ApplicationSettingsDialog
        from .model_workshop import ModelDownloadDialog, MODELS
        # Actual Windows windows; widths/heights here are logical, not physical
        # display mode changes. QT_SCALE_FACTOR, if used, is explicitly recorded.
        for width,height in ((1200,680),(900,540),(720,460),(640,400)):
            window.resize(width,height);QTest.qWait(200)
            window.grab().save(str(out/f'workshop-{width}x{height}.png'))
            for iteration in range(10):
                settings=ApplicationSettingsDialog(window,{},out/'projects',browse=lambda *a:None,
                    clear_recent=lambda:None,reset_layout=lambda:None)
                settings.show();QTest.qWait(80)
                save_button=settings.buttons.button(QDialogButtonBox.Save)
                point=save_button.mapToGlobal(save_button.rect().center())
                check(f'settings footer hit {width}/{iteration}',QApplication.widgetAt(point) is save_button)
                check(f'settings correct title {width}/{iteration}',settings.windowTitle()=='应用设置')
                close=next(b for b in settings.findChildren(QPushButton) if b.toolTip()=='关闭设置')
                check(f'settings X reachable {width}/{iteration}',close.text()=='×' and QApplication.widgetAt(close.mapToGlobal(close.rect().center())) is close)
                check(f'settings parent containment {width}/{iteration}',
                    window.frameGeometry().contains(settings.frameGeometry()))
                if iteration==0:settings.grab().save(str(out/f'settings-{width}x{height}.png'))
                QTest.mouseClick(save_button,Qt.LeftButton);QTest.qWait(180)
                check(f'settings save click closed {width}/{iteration}',not settings.isVisible())
                settings.deleteLater()
                download=ModelDownloadDialog(window.workshop_page.root,next(x for x in MODELS if x.key=='sensevoice'),window)
                download.show();QTest.qWait(80)
                check(f'download footer hit {width}/{iteration}',QApplication.widgetAt(download.close_button.mapToGlobal(download.close_button.rect().center())) is download.close_button)
                if iteration==0:download.grab().save(str(out/f'download-{width}x{height}.png'))
                QTest.keyClick(download,Qt.Key_Escape);QTest.qWait(80)
                check(f'download Esc closed {width}/{iteration}',not download.isVisible())
                download.deleteLater()
