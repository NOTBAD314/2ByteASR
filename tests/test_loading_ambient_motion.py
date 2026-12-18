"""The cover in the monitor place: one that is read late takes over softly and lets go of the old one."""
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtTest import QTest
import pytest
from twobyteasr.studio.studio_loading import StudioLoadingView


@pytest.fixture
def view(monkeypatch):
    app = QApplication.instance() or QApplication([])
    old = app.property('reduceMotion')
    app.setProperty('reduceMotion', False)
    monkeypatch.setenv('TWOBYTEASR_TRANSITIONS', '1')
    host = QWidget()
    host.resize(1100, 720)
    surface = StudioLoadingView(host)
    surface.set_mode(library=False)
    surface.sync_geometry()
    host.show()
    surface.show()
    app.processEvents()
    yield surface
    host.close()
    app.setProperty('reduceMotion', old)


def poster(colour):
    pic = QImage(320, 180, QImage.Format_RGB32)
    pic.fill(QColor(colour))
    return pic


def middle(view):
    shot = view.cover.grab().toImage()
    return shot.pixelColor(shot.width() // 2, shot.height() // 2)


def test_late_cover_takes_over_and_releases(view):
    view._show_poster_image(poster('#88B5FF'))
    cover = view.cover
    assert cover._fade.state() == cover._fade.State.Running
    QTest.qWait(cover.FADE_MS + 120)
    assert cover._prior is None and middle(view) == QColor('#88B5FF')
    view._show_poster_image(poster('#F09493'))
    assert middle(view).blue() > 240                    # still the one it had, not a cut
    QTest.qWait(cover.FADE_MS + 120)
    assert cover._prior is None and middle(view) == QColor('#F09493')
    view._show_poster_image(None)
    assert cover._prior is not None
    view.hide()
    assert cover._prior is None and cover._fade.state() != cover._fade.State.Running


def test_reduced_motion_is_immediate_and_static(view):
    QApplication.instance().setProperty('reduceMotion', True)
    view._show_poster_image(poster('#228855'))
    assert view.cover._prior is None and middle(view) == QColor('#228855')
    assert view.graphicsEffect() is None


def test_the_cover_is_whole_and_sharp(view):
    """Not blown up over the window: inside the monitor, in its own shape."""
    tall = QImage(180, 320, QImage.Format_RGB32)
    tall.fill(QColor('#446688'))
    view._show_poster_image(tall)
    box = view.cover.picture_rect()
    assert abs(box.width() / box.height() - 180 / 320) < .01
    assert view.cover.rect().contains(box.toAlignedRect().adjusted(1, 1, -1, -1))
    assert view.cover.geometry().width() < view.width() * .8
