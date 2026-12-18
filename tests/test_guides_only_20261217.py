"""2026-12-17 (user): the guide lines without the two rulers."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, QPointF, QRect, QSettings
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
from twobyteasr.studio import canvas_rulers_guides as module


@pytest.fixture
def page(monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = {}

    class Settings:
        def __init__(self, *_): pass
        def value(self, key, default=None): return store.get(key, default)
        def setValue(self, key, value): store[key] = value
    monkeypatch.setattr(module, "QSettings", Settings)
    page = QWidget()
    page.resize(900, 600)
    page.video = QWidget(page)
    page.video.setGeometry(100, 50, 640, 360)
    page.show()
    rulers = module.install_guides(page)
    rulers.bind(SubtitleProject(media=StudioMedia(path="", display_name="x", width=1920, height=1080)))
    page.store = store
    app.processEvents()
    yield page
    page.close()


def test_lines_only_hides_the_bars_and_keeps_the_lines(page):
    rulers, actions = page.canvas_guides, page.canvas_guides.actions
    actions["shown"].setChecked(True)
    actions["中心"].trigger()
    assert rulers.isVisible() and rulers.mask().contains(QPoint(300, 5))
    actions["guides_only"].trigger()
    assert rulers.requested and rulers.isVisible() and page.store[module.GUIDES_ONLY_KEY] is True
    assert not rulers.mask().contains(QPoint(300 - 60, 5)) and not rulers.mask().contains(QPoint(5, 60))
    middle = rulers.coordinate(next(line for line in rulers.guides if line.axis == "x"))
    assert rulers.mask().contains(QPoint(middle, 2)) and rulers.mask().contains(QPoint(middle, 200))
    image = rulers.grab().toImage()
    assert image.pixelColor(middle, 4).alpha() and image.pixelColor(middle, 4).blue() > 150      # the line reaches the top
    actions["guides_only"].trigger()
    assert rulers.mask().contains(QPoint(240, 5)) and page.store[module.GUIDES_ONLY_KEY] is False


def test_without_lines_nothing_covers_the_picture_and_one_can_be_added(page):
    rulers, actions = page.canvas_guides, page.canvas_guides.actions
    actions["guides_only"].trigger()            # also switches the display on
    assert rulers.requested and rulers.isHidden()
    rulers.panel.add_buttons["x"].click()
    assert rulers.isVisible() and [(line.axis, line.fraction) for line in rulers.guides] == [("x", .5)]
    rulers.panel.add_buttons["x"].click()
    assert len({line.fraction for line in rulers.guides}) == 2
    rulers.guides.clear()
    rulers.persist()
    assert rulers.isHidden()
    assert rulers.panel.only_switch.isChecked() and rulers.panel.shown_switch.isChecked()
