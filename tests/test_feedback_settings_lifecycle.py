import json
from pathlib import Path
from PySide6.QtWidgets import QApplication, QWidget, QDialog
from twobyteasr.app import application_settings as settings


def test_invalid_numeric_preference_does_not_prevent_settings_open(tmp_path, monkeypatch):
    path = tmp_path / 'studio-settings.json'
    path.write_text(json.dumps({'studio_preferences': {'autosave_interval_seconds': 'broken',
                                                       'recent_project_count': [], 'other': 42}}))
    original = path.read_bytes()
    monkeypatch.setattr(settings, 'studio_settings_path', lambda: path)
    prefs = settings.read_studio_preferences()
    assert prefs['autosave_interval_seconds'] == 60
    assert prefs['recent_project_count'] == 9
    assert prefs['other'] == 42
    assert path.read_bytes() == original


def test_repair_save_backs_up_original_and_preserves_unknown_fields(tmp_path, monkeypatch):
    path=tmp_path/'settings.json'
    original=json.dumps({'studio_preferences':{'autosave_interval_seconds':'bad','other':42},'unrelated':{'keep':True}}).encode()
    path.write_bytes(original)
    monkeypatch.setattr(settings,'studio_settings_path',lambda:path)
    preferences, repaired=settings._preferences_snapshot()
    assert repaired==['autosave_interval_seconds']
    settings._write_settings_json(lambda payload:payload.update(studio_preferences=preferences))
    backups=list(tmp_path.glob('settings.json.before-repair-*'))
    assert len(backups)==1 and backups[0].read_bytes()==original
    actual=json.loads(path.read_text('utf8'))
    assert actual['unrelated']=={'keep':True} and actual['studio_preferences']['other']==42
    assert actual['studio_preferences']['autosave_interval_seconds']==60


def test_settings_constructor_cannot_reenter_or_duplicate():
    from twobyteasr.app.settings_lifecycle import owned_settings, retain
    app = QApplication.instance() or QApplication([])
    owner = QWidget(); calls=[]
    @owned_settings('test')
    def opening(parent):
        calls.append('created')
        assert opening(parent) is False
        dialog = QDialog(parent)
        retain(parent, dialog, 'test')
        dialog.show()
        return dialog
    dialog = opening(owner)
    assert opening(owner) is False
    assert calls == ['created']
    dialog.close(); dialog.deleteLater(); owner.deleteLater()


def test_settings_report_accepts_input_without_dismissing_settings(tmp_path, monkeypatch):
    from time import monotonic
    from zipfile import ZipFile
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog, QLineEdit, QPushButton
    from twobyteasr.app import window_constraints
    from twobyteasr.diagnostics import editor_diagnostics

    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(editor_diagnostics, 'install_early', lambda: None)
    diagnostics = tmp_path / 'diagnostics'
    diagnostics.mkdir()
    monkeypatch.setattr(editor_diagnostics, 'root_dir', lambda: diagnostics)
    # QTest is driving a private desktop. Exercise the shared fallback when a
    # native Windows move cannot be negotiated on an inactive desktop.
    monkeypatch.setattr(window_constraints, '_start_system_move', lambda _: False)
    target = tmp_path / 'diagnostics.zip'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(target), 'ZIP'))
    owner = QWidget()
    owner.resize(1150, 850)
    owner.show()
    prefs, _ = settings._preferences_snapshot()
    dialog = settings._new_dialog(owner, owner, prefs, (), clear_recent=None, reset_layout=None)
    snapshots = []
    errors = []

    def drag(widget):
        title = widget.chrome.title_areas[-1] if widget is dialog else widget.chrome.title_bar
        initial = widget.pos()
        point = QPoint(22, max(6, title.height() // 2))
        QTest.mousePress(title, Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseMove(title, point + QPoint(45, 32))
        QTest.mouseRelease(title, Qt.MouseButton.LeftButton, pos=point)
        assert widget.pos() != initial

    def interact():
        report = None
        try:
            path = dialog.root_edit
            path.setText('unsaved settings')
            drag(dialog)
            button = next(button for button in dialog.findChildren(QPushButton) if '导出诊断' in button.text())
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            report = owner._support_dialog
            button.click()  # a repeat request must reuse this dialog
            assert owner._support_dialog is report
            assert isinstance(report.description, QLineEdit)
            search = report.description
            QTest.mouseClick(search, Qt.MouseButton.LeftButton)
            QTest.keyClicks(search, 'report input')
            snapshots.append((search.text(), dialog.isVisible(), dialog.root_edit.text()))
            assert search.text() == 'report input'
            drag(report)
            scope_index = report.scope.currentIndex()
            QTest.keyClick(report.scope, Qt.Key_Down)
            assert report.scope.currentIndex() != scope_index
            popup = report.more.menu()
            popup.popup(report.more.mapToGlobal(QPoint(0, report.more.height())))
            QTest.mouseClick(report.details_mode, Qt.MouseButton.LeftButton)
            assert report.details_mode.isChecked()
            popup.close()
            if app.platformName() == 'windows':
                assert report.grab().save(str(tmp_path / 'report-from-settings.png'))
            QTest.mouseClick(report.export, Qt.MouseButton.LeftButton)
            deadline = monotonic() + 5
            while report._exporting and monotonic() < deadline:
                QTest.qWait(10)
            with ZipFile(target) as bundle:
                assert bundle.testzip() is None and 'manifest.json' in bundle.namelist()
            QTest.keyClick(report, Qt.Key_Escape)
            snapshots.append((report.isVisible(), dialog.isVisible(), dialog.root_edit.text()))
            QTest.qWait(20)
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            report = owner._support_dialog
            QTest.mouseClick(report.chrome.buttons.close_button, Qt.MouseButton.LeftButton)
            assert dialog.isVisible() and owner._support_dialog is None
        except Exception as exc:
            errors.append(exc)
        finally:
            if report is not None and report.isVisible():
                report.close()
            dialog.done(QDialog.DialogCode.Rejected)

    QTimer.singleShot(0, dialog, interact)
    dialog.exec()
    if errors:
        raise errors[0]
    assert snapshots == [('report input', True, 'unsaved settings'), (False, True, 'unsaved settings')]
    assert dialog._modal_backdrop is None
    owner.close()
