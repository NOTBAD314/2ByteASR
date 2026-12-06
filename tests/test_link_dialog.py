import json
import time
from pathlib import Path
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication,QWidget
from PySide6.QtTest import QTest
from twobyteasr.app.link_download_controller import LinkDownloadController
from twobyteasr.media.link_catalog import video_catalog


def catalog():
    return video_catalog(dict(id="BaW_jenozKc",title="标题 <b>保持原文</b>",duration=10,language="en",
        formats=[dict(format_id="v",vcodec="avc1",acodec="none",height=360,fps=30,ext="mp4"),
                 dict(format_id="a",vcodec="none",acodec="aac",language="en",ext="m4a")],
        subtitles={"en":[dict(ext="json3",url="https://youtube.com/api/timedtext?lang=en")]}))


class Engine:
    tools=None
    def analyze(self,url,**options):
        time.sleep(.03)
        return catalog()


@pytest.fixture
def dialog(tmp_path):
    app=QApplication.instance() or QApplication([])
    host=QWidget()
    controller=LinkDownloadController(host,engine=Engine(),storage=tmp_path/"queue.json")
    controller.show()
    yield controller.dialog
    controller.shutdown();controller.dialog.close();host.close();app.processEvents()


def test_parse_selection_and_no_model_gate(dialog):
    dialog.url.setText("https://youtu.be/BaW_jenozKc")
    dialog.parse()
    deadline=time.monotonic()+3
    while dialog.catalog is None:
        assert time.monotonic()<deadline
        QTest.qWait(30)
    assert dialog.add_button.isEnabled()
    assert dialog.checked_tracks()
    assert dialog.mode.currentData()=="both"
    assert dialog.primary.currentData()
    assert dialog.title.text().startswith("标题 <b>保持原文</b>")
    assert dialog.title.textFormat()==Qt.TextFormat.PlainText
    dialog.mode.setCurrentIndex(dialog.mode.findData("subtitles"))
    assert not dialog.video_format.isEnabled() and dialog.tracks.isEnabled()


def test_close_discards_late_analysis_without_destroyed_widget_callback(dialog):
    dialog.url.setText("https://youtu.be/BaW_jenozKc")
    dialog.parse()
    dialog.close()
    QTest.qWait(300)
    assert dialog.catalog is None
    assert not dialog.isVisible()


def test_current_target_requires_live_session(dialog):
    dialog.set_catalog(catalog())
    target=dialog.import_target()
    assert target["kind"]=="new" and target["project_id"]==""
    assert not target["confirmed_media"]
    assert dialog.cookie.text()=="" and not dialog.advanced.isChecked()


def test_proxy_is_restored_with_or_without_the_window_and_credentials_stay_in_memory(tmp_path, monkeypatch):
    from twobyteasr.app import link_download_controller as lc

    app = QApplication.instance() or QApplication([])
    settings = tmp_path / "studio.json"
    monkeypatch.setattr(lc, "studio_settings_path", lambda: settings)
    host = QWidget()
    controller = LinkDownloadController(host, engine=Engine(), storage=tmp_path / "queue.json")
    try:
        lc.save_link_preferences({"proxy": "127.0.0.1:7890"})
        assert controller.network() == {"proxy": "http://127.0.0.1:7890", "cookie_file": ""}
        controller.show("settings")
        dialog = controller.dialog
        assert dialog.advanced.isChecked()
        assert dialog.proxy.text() == "http://127.0.0.1:7890"
        dialog.advanced.setChecked(False)
        assert controller.network()["proxy"] == ""
        assert lc.link_preferences()["proxy"] == ""
        dialog.advanced.setChecked(True)
        assert controller.network()["proxy"] == "http://127.0.0.1:7890"
        assert lc.link_preferences()["proxy"] == "http://127.0.0.1:7890"
        dialog.proxy.setText("socks5h://localhost:1080")
        dialog.proxy.editingFinished.emit()
        assert lc.link_preferences()["proxy"] == "socks5h://localhost:1080"
        dialog.proxy.setText("http://user:secret@proxy.test:8080")
        dialog.proxy.editingFinished.emit()
        assert controller.network()["proxy"] == "http://user:secret@proxy.test:8080"
        assert lc.link_preferences()["proxy"] == ""
        assert "secret" not in settings.read_text(encoding="utf-8")
    finally:
        controller.shutdown()
        host.close()
        app.processEvents()


def wait_for_browser_result(controller):
    deadline = time.monotonic() + 3
    while controller._browser_active:
        assert time.monotonic() < deadline
        QTest.qWait(25)


@pytest.mark.parametrize("has_project", [False, True])
def test_browser_analysis_failure_is_visible_and_does_not_retry(dialog, monkeypatch, has_project):
    from unittest.mock import Mock
    from twobyteasr.media.link_download import LinkDownloadError

    controller = dialog.controller
    dialog.close()
    monkeypatch.setattr(controller, "context", lambda: {"project_id": "studio" if has_project else ""})
    analyze = Mock(side_effect=LinkDownloadError("HTTP 403"))
    monkeypatch.setattr(controller.engine, "analyze", analyze)
    url = catalog()["url"]
    assert controller.receive_browser({"url": url, "mode": "both"})
    wait_for_browser_result(controller)
    assert dialog.isVisible() and dialog.pages.currentIndex() == 0
    assert url == dialog.url.text() and "HTTP 403" in dialog.message.text()
    assert not dialog._auto_parse.isActive()
    analyze.assert_called_once()


def test_browser_offers_ambiguous_tracks_with_open_project(dialog, monkeypatch):
    controller = dialog.controller
    dialog.close()
    monkeypatch.setattr(controller, "context", lambda: {"project_id": "studio"})
    info = catalog()
    first = info["tracks"][0]
    info.update(language="", tracks=[first, dict(first, language="de", track_id="de")])
    dialog.preferences["languages"] = []
    monkeypatch.setattr(controller.engine, "analyze", lambda *args, **kwargs: info)
    assert controller.receive_browser({"url": info["url"], "mode": "both"})
    wait_for_browser_result(controller)
    assert dialog.isVisible() and dialog.pages.currentIndex() == 0
    assert dialog.catalog is info and dialog.tracks.topLevelItemCount() == 2
    assert "原语字幕" in dialog.message.text()
    assert not dialog.auto_import.isChecked()


def test_browser_task_shows_home_queue_and_reopens_on_background_failure(dialog, tmp_path, monkeypatch):
    import threading
    from twobyteasr.media.link_download import LinkDownloadError

    controller = dialog.controller
    dialog.close()
    dialog.directory.setText(str(tmp_path))
    release = threading.Event()

    def fail(*args, **kwargs):
        assert release.wait(3)
        raise LinkDownloadError("simulated download failure")

    monkeypatch.setattr(controller.engine, "download", fail, raising=False)
    try:
        assert controller.receive_browser({"url": catalog()["url"], "mode": "video"})
        wait_for_browser_result(controller)
        assert dialog.isVisible() and dialog.pages.currentIndex() == 1
        dialog.close()
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while not dialog.isVisible():
        assert time.monotonic() < deadline
        QTest.qWait(25)
    assert dialog.pages.currentIndex() == 1
    assert controller.queue.snapshots()[0]["state"] == "failed"
    assert "未完成" in dialog.message.text()
