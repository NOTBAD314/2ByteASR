"""Drive the actual advanced settings dialog and atomic writer in a private profile."""
import json,os,sys
from pathlib import Path
from types import SimpleNamespace
def verify(out):
    from PySide6.QtCore import QTimer,Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (QApplication,QWidget,QCheckBox,QComboBox,QDialogButtonBox)
    from twobyteasr.app.application_settings import open_application_settings
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    from twobyteasr.storage.settings import save_runtime_settings,load_runtime_settings
    from twobyteasr.i18n import save_language,tr
    app=QApplication.instance() or QApplication([])
    home=QWidget();home.setWindowTitle('Isolated settings host');home.resize(960,660);home.show()
    home.advanced_disclosure=QWidget(home)
    for name in ('dialogue_coverage','expected_speakers','overwrite'):
        c=QComboBox(home);c.addItem('Auto','all_dialogue' if name=='dialogue_coverage' else 0)
        setattr(home,name,c)
    for name in ('review_track','jianying_txt','speaker_tracks','refresh_polish','refresh_group'):
        setattr(home,name,QCheckBox(home))
    home.legacy=SimpleNamespace(RUNTIME_SETTINGS=load_runtime_settings()[0])
    home._apply_saved_ai_configuration=lambda **kw:None
    report=[]
    for lang,before,after in [('zh',False,True),('en',True,False),('zh-Hant',False,True)]:
        if lang=="zh-Hant":del home.advanced_disclosure  # project-library entry, without Home controls
        save_language(lang)
        errors=[]
        def drive():
            dlg=getattr(home,"_application_settings_dialog",None) or app.activeModalWidget()
            if not isinstance(dlg,ApplicationSettingsDialog):dlg=next((v for v in app.allWidgets() if isinstance(v,ApplicationSettingsDialog) and v.isVisible()),None)
            if not isinstance(dlg,ApplicationSettingsDialog) or not dlg.isVisible():
                QTimer.singleShot(50,drive);return
            try:
                assert 'firered_full_pass_for_api' not in dlg.__dict__
                dlg.ensure_section('高级设置')
                QTest.qWait(420)
                switch=dlg.firered_full_pass_for_api
                from PySide6.QtWidgets import QScrollArea
                host=switch.parentWidget()
                while host is not None and not isinstance(host,QScrollArea):host=host.parentWidget()
                if host is not None:
                    host.ensureWidgetVisible(switch,20,75)
                    QTest.qWait(160)
                    assert host.viewport().rect().contains(switch.mapTo(host.viewport(),switch.rect().center()))
                assert dlg.rect().contains(switch.mapTo(dlg,switch.rect().center()))
                assert switch.isVisible() and switch.isChecked()==before
                assert switch.accessibleName()==tr('全片独立逐字复核')
                assert not any(c.objectName()=='fireredFullPassForApi' and c.window() is home for c in home.findChildren(QCheckBox))
                QTest.mouseClick(switch,Qt.LeftButton)
                assert switch.isChecked()==after
                dlg.grab().save(str(out/(lang+'.png')))
                report.append(dict(language=lang,label=switch.accessibleName(),before=before,after=after,
                                   title=dlg.windowTitle(),size=[dlg.width(),dlg.height()]))
                QTest.mouseClick(dlg.buttons.button(QDialogButtonBox.Save),Qt.LeftButton)
            except BaseException as exc:
                errors.append(repr(exc));dlg.done(0)
        QTimer.singleShot(170,drive)
        accepted=open_application_settings(home)
        assert not errors,errors
        assert accepted and load_runtime_settings()[0]['switches']['firered_full_pass_for_api'] is after
        home.legacy.RUNTIME_SETTINGS=load_runtime_settings()[0]
    home.close();return report
if __name__=='__main__':
    out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    os.environ['TWOBYTEASR_TEST_ROOT']=str(out/'private')
    from twobyteasr.test_isolation import install
    install()
    (out/'result.json').write_text(json.dumps(verify(out),ensure_ascii=False,indent=2),'utf8')
