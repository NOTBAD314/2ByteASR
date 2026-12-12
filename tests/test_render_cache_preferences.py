"""Open the advanced page, save its quality setting and clear only unused preview files."""
import os
import time
from pathlib import Path
from uuid import uuid4
from PySide6.QtWidgets import QApplication

def test_advanced_preview_setting_and_lease_safe_clear(tmp_path):
    from twobyteasr.app.application_settings_ui import ApplicationSettingsDialog
    from twobyteasr.app.application_settings import _store_compositor_choice
    from twobyteasr.playback.render_cache_settings import configure
    from twobyteasr.projects.studio_project import studio_data_root
    from twobyteasr.storage.storage_service import StorageService
    app=QApplication.instance() or QApplication([])
    def open_settings():
        d=ApplicationSettingsDialog(None,{},tmp_path,browse=lambda *a:None,clear_recent=lambda:None,reset_layout=lambda:None)
        d.resize(960,720);d.show()
        assert d.ensure_section('高级设置')
        app.processEvents()
        return d
    def wait(widget):
        until=time.monotonic()+4
        while widget.busy and time.monotonic()<until:
            app.processEvents()
            time.sleep(.005)
        assert not widget.busy and widget.label.text()
    configure({})
    first=open_settings()
    try:
        assert first.render_cache_profile.currentData()=='preview'
        assert not first.render_cache_usage.auto.isChecked()          # 2026-12-11: automatic rendering is opt-in
        first.render_cache_profile.setCurrentIndex(first.render_cache_profile.findData('exact'))
        first.render_cache_usage.auto.setChecked(True)
        runtime={}
        _store_compositor_choice(first,runtime)
        assert runtime['performance']['render_cache_profile']=='exact'
        assert runtime['performance']['render_cache_auto'] is True
        from twobyteasr.playback.render_cache_settings import automatic
        assert automatic()
        wait(first.render_cache_usage)
    finally:first.hide();first.deleteLater()
    second=open_settings()
    try:
        assert second.render_cache_profile.currentData()=='exact' and second.render_cache_usage.auto.isChecked()
        ui=second.render_cache_usage
        wait(ui)
        store=StorageService()
        root=studio_data_root()/'render-cache'
        paths=[]
        for _ in range(2):
            key=uuid4().hex+uuid4().hex
            path=root/key[:2]/(key+'.preview.mkv')
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(b'example')
            assert store.register(path,'render',producer='studio_render_cache')
            paths.append(path)
        with store.lease(paths[0]):
            ui.button.click();wait(ui)
            assert paths[0].exists() and not paths[1].exists()
            assert ' · ' in ui.label.text()
            if out:=os.environ.get('TWOBYTEASR_CACHE_SETTINGS_PICTURE'):
                from PySide6.QtTest import QTest
                QTest.qWait(650)  # let the page crossfade and busy indicator finish
                assert second.grab().save(str(Path(out)))
        ui.button.click();wait(ui)
        assert not paths[0].exists()
    finally:
        configure({});second.hide();second.deleteLater();app.processEvents()
