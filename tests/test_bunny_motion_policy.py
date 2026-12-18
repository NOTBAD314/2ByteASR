import json
import time

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.app import application_settings
from twobyteasr.app.application_settings import effective_reduce_motion
from twobyteasr.design import ui_motion
from twobyteasr.design.bunny_mascot import BunnyMascot
from twobyteasr.storage import settings


def test_motion_preference_sources(tmp_path, monkeypatch):
    runtime = tmp_path / settings.SETTINGS_FILENAME
    monkeypatch.setattr(settings, "project_settings_path", lambda: runtime)
    monkeypatch.setattr(ui_motion, "system_reduced_motion", lambda: True)
    assert effective_reduce_motion({}) is True
    for invalid in ("{", "{}", '{"ui": {"reduce_motion": "false"}}'):
        runtime.write_text(invalid)
        assert effective_reduce_motion({}) is True
    for value in (True, False):
        runtime.write_text(json.dumps({"ui": {"reduce_motion": value}}))
        assert effective_reduce_motion({}) is value
        assert effective_reduce_motion({"reduce_motion": not value}) is not value


def test_mascot_follows_live_motion_policy(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    previous = app.property("reduceMotion")
    monkeypatch.setattr(ui_motion, "system_reduced_motion", lambda: True)
    # Cold start after losing the whole preview directory. Only the main
    # settings file still contains the user's explicit choice.
    runtime = tmp_path / settings.SETTINGS_FILENAME
    runtime.write_text(json.dumps({"ui": {"reduce_motion": False}}))
    monkeypatch.setattr(settings, "project_settings_path", lambda: runtime)
    monkeypatch.setattr(application_settings, "studio_settings_path",
                        lambda: tmp_path / "SubtitleStudioPreview" / "settings.json")
    app.setProperty("reduceMotion", effective_reduce_motion(application_settings.read_studio_preferences()))
    bunny = BunnyMascot(height=160, motion="swing")
    try:
        assert bunny.available
        bunny.enable_physics()
        steps = []
        advance = bunny.life.advance

        def measure(*args, **kwargs):
            result = advance(*args, **kwargs)
            steps.append(result[-1])
            return result

        monkeypatch.setattr(bunny.life, "advance", measure)
        bunny.show()
        assert QTest.qWaitForWindowExposed(bunny, 3000)
        deadline = time.monotonic() + 6
        while sum(steps) < 5 and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(.01)
        assert not bunny.reduced_motion and bunny._timer.isActive()
        assert sum(steps) >= 5
        first = bunny.grab().toImage()
        QTest.qWait(250)
        assert first != bunny.grab().toImage()
        print(app.platformName(), "frames", len(steps), "max_substeps", max(steps))
        app.setProperty("reduceMotion", True)
        assert bunny.reduced_motion and not bunny._timer.isActive()
        before = len(steps)
        QTest.qWait(120)
        assert len(steps) == before
        app.setProperty("reduceMotion", False)
        assert not bunny.reduced_motion and bunny._timer.isActive()
        QTest.qWait(300)
        assert sum(steps[before:]) > 0
        bunny.hide()
        app.setProperty("reduceMotion", None)
        assert bunny.reduced_motion
        app.setProperty("reduceMotion", False)
        assert not bunny._timer.isActive()
    finally:
        bunny.close()
        bunny.deleteLater()
        app.setProperty("reduceMotion", previous)
