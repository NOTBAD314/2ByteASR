# SPDX-License-Identifier: GPL-3.0-only
"""Headed normal MainWindow audit, explicitly requested under an owned profile."""
import json
import os
from pathlib import Path
import sys

def run(spec,output,legacy,pipeline):
    os.environ.pop('QT_QPA_PLATFORM',None)
    from PySide6.QtCore import QSettings,QTimer,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication,QMessageBox,QDialog,QPushButton,QScrollArea
    from .ui import MainWindow,_register_bundled_fonts,_app_font
    from .theme_manager import apply_application_theme
    from .i18n import save_language
    from .optional_models import readiness,confirm_license,_consent_path
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output/'qsettings'))
    app=QApplication.instance() or QApplication([]);app.setStyle('Fusion')
    apply_application_theme(app);_register_bundled_fonts();app.setFont(_app_font())
    window=MainWindow([],legacy,pipeline,legacy.run_startup_self_test())
    window.resize(1320,820);window.show();QTest.qWait(900)
    result=dict(frozen=bool(getattr(sys,'frozen',False)),executable=sys.executable,screenshots=[],checks=[],
                actual_main_window=True,states={key:readiness(key) for key in ('diarizen','vibevoice_1_5b','vibevoice_7b')})
    def check(name,passed):
        result['checks'].append(dict(name=name,passed=bool(passed)))
        if not passed:raise AssertionError(name)
    def shot(widget,name):
        path=output/(name+'.png');widget.grab().save(str(path));result['screenshots'].append(str(path))
    try:
        consent=_consent_path();saved=consent.read_bytes() if consent.is_file() else None
        consent.unlink(missing_ok=True)
        def cancel_license():
            dialog=QApplication.activeModalWidget()
            if isinstance(dialog,QMessageBox):
                shot(dialog,'actual-diarizen-license-cancel');dialog.button(QMessageBox.StandardButton.Cancel).click()
        QTimer.singleShot(250,cancel_license)
        try:
            check('actual first license cancellation',not confirm_license(window))
            check('cancel writes no consent',not consent.exists())
        finally:
            if saved is not None:consent.write_bytes(saved)
        for language in ('zh','en','ja'):
            save_language(language)
            window._open_model_workshop();QTest.qWait(400)
            page=window.workshop_page
            check(language+' one family card',sum(card.model.key=='vibevoice' for card in page._cards.values())==1)
            for key in ('vibevoice_1_5b','vibevoice_7b'):
                page._view_variant('vibevoice',key);page._view_model('vibevoice');QTest.qWait(300)
                shot(window,language+'-workshop-'+key)
                check(language+' displayed actual version '+key,page._cards['vibevoice'].version_combo.currentData()==key)
                card=page._cards['vibevoice'];ancestor=card.parentWidget()
                while ancestor is not None and not isinstance(ancestor,QScrollArea):ancestor=ancestor.parentWidget()
                if ancestor is not None:
                    viewport=ancestor.viewport();point=card.action.mapTo(viewport,card.action.rect().topRight())
                    check(language+' version action within viewport '+key,point.x()<=viewport.width())
            page._view_model('diarizen');QTest.qWait(250);shot(window,language+'-workshop-diarizen')
            def about():
                dialog=next((w for w in QApplication.topLevelWidgets() if w.objectName()=='applicationSettings' and w.isVisible()),None)
                if isinstance(dialog,QDialog):
                    timer.stop()
                    dialog.navigation.setCurrentRow(dialog.navigation.count()-1);QTest.qWait(150);shot(dialog,language+'-about')
                    button=next((b for b in dialog.findChildren(QPushButton) if b.objectName()=='openOptionalModelLicenses'),None)
                    check(language+' optional license entry',button is not None)
                    check(language+' optional license button enabled',button.isEnabled())
                    ancestor=button.parentWidget()
                    while ancestor is not None:
                        if isinstance(ancestor,QScrollArea):ancestor.ensureWidgetVisible(button,0,50);break
                        ancestor=ancestor.parentWidget()
                    QTest.qWait(150);shot(dialog,language+'-about-licenses')
                    def licenses():
                        current=next((w for w in QApplication.topLevelWidgets() if isinstance(w,QDialog) and w.isVisible() and w is not dialog),None)
                        (output/(language+'-modal-widgets.json')).write_text(json.dumps([dict(name=w.objectName(),kind=type(w).__name__,visible=w.isVisible()) for w in QApplication.topLevelWidgets()]),'utf8')
                        if current is not None:
                            shot(current,language+'-license-originals');current.reject()
                            result['checks'].append(dict(name=language+' actual license dialog',passed=True))
                    QTimer.singleShot(250,licenses)
                    QTest.mouseClick(button,Qt.MouseButton.LeftButton)
                    QTest.qWait(300)
                    dialog.reject()
            timer=QTimer();timer.timeout.connect(about);timer.start(300)
            window._open_application_settings();timer.stop()
        for language in ('zh','en','ja'):
            check(language+' actual license dialog verified',any(item['name']==language+' actual license dialog' for item in result['checks']))
        result['passed']=all(item['passed'] for item in result['checks'])
    except BaseException as exc:result.update(passed=False,error=str(exc))
    finally:window.close();app.processEvents()
    (output/'ui-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    return 0 if result['passed'] else 1
