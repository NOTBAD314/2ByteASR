"""2026-11-27 fixes: a real blur behind the loading card, a library that does not rebuild for cover stamps,
and Studio modules loaded back to back while someone waits."""
import time
import os
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

APP = QApplication.instance() or QApplication([])


def test_gaussian_backdrop_keeps_scene_detail_and_softens_sharp_edges():
    from twobyteasr.design.soft_blur import gaussian_backdrop
    image = QImage(640, 360, QImage.Format.Format_RGB32)
    for x in range(640):
        for y in range(360):
            image.setPixelColor(x, y, QColor('#eeeeee' if x % 24 >= 12 else '#202020'))
    result = gaussian_backdrop(image).toImage()
    assert result.size() == image.size()
    for x, y in ((0, 0), (639, 0), (0, 359), (639, 359), (320, 180)):
        assert result.pixelColor(x, y).alpha() == 255
    assert result.pixelColor(42, 180).red() - result.pixelColor(30, 180).red() > 150
    assert 32 < result.pixelColor(35, 180).red() < result.pixelColor(36, 180).red() < 238


def test_gaussian_backdrop_of_nothing_is_empty():
    from twobyteasr.design.soft_blur import gaussian_backdrop
    assert gaussian_backdrop(QPixmap()).isNull()


@pytest.mark.parametrize('source, expected', [((1200, 2400), (320, 640)), ((96, 48), (96, 48))])
def test_backdrop_caps_either_axis_without_upscaling(source, expected):
    from twobyteasr.design.soft_blur import gaussian_backdrop
    image = QPixmap(*source)
    image.fill(QColor('#3050a0'))
    assert gaussian_backdrop(image).size() == QSize(*expected)


@pytest.mark.parametrize('width, height', [(1920, 1080), (2560, 1080), (900, 1200)])
def test_cover_crop_fills_without_distortion(width, height):
    from twobyteasr.design.soft_blur import cover_crop
    crop = cover_crop(QSize(640, 360), QSize(width, height))
    assert crop.width() / crop.height() == pytest.approx(width / height)
    assert (crop.center().x(), crop.center().y()) == pytest.approx((320, 180))
    assert crop.width() == pytest.approx(640) or crop.height() == pytest.approx(360)


def test_loading_view_keeps_its_cover_on_resize_and_clears_for_missing_cover(tmp_path):
    from twobyteasr.studio.studio_loading import StudioLoadingView
    host = QWidget()
    view = StudioLoadingView(host)
    project = tmp_path / 'project.2byteproj'
    cover = tmp_path / 'preview' / 'project-cover.jpg'
    cover.parent.mkdir()
    source = QPixmap(640, 360)
    source.fill(QColor('red'))
    assert source.save(str(cover))
    view._fill_poster(project, [])
    deadline = time.monotonic()+2
    while view.cover.cover.isNull() and time.monotonic()<deadline:
        QTest.qWait(5)
    first = view.cover.cover.cacheKey()
    assert view.cover.cover.size() == source.size()
    assert view.cover_pixmap.toImage().pixelColor(320, 180).red() > 250
    view.resize(950, 700)
    view.fit_card()
    assert view.cover.cover.cacheKey() == first
    view._fill_poster(tmp_path / 'missing' / project.name, [])
    assert view.cover.cover.isNull()
    view.close()


def test_library_signature_ignores_the_cover_file_stamp():
    from twobyteasr.studio.studio_hub import _library_display_signature
    seeded = {'path': 'a.2byteasr', 'name': 'A', 'cover_path': 'preview/project-cover.jpg', 'cue_count': 3}
    scanned = dict(seeded, cover_mtime_ns=1794242693208860100, cover_size=27650)
    assert _library_display_signature([seeded]) == _library_display_signature([scanned])
    assert _library_display_signature([seeded]) != _library_display_signature([dict(seeded, name='B')])


def test_preloader_loads_back_to_back_while_someone_waits():
    from twobyteasr.app.studio_module_preload import StudioModulePreloader
    calls, turns = [], []
    loader = StudioModulePreloader(importer=calls.append, modules=[f'qa_{i}' for i in range(6)],
                                   urgent=lambda: True)
    original = loader._step

    def counted():
        turns.append(len(calls))
        original()
    loader.timer.timeout.disconnect()
    loader.timer.timeout.connect(counted)
    done = []
    loader.ready.connect(lambda: done.append(True))
    loader.start()
    QTest.qWait(80)
    assert calls == [f'qa_{i}' for i in range(6)] and done == [True]
    assert len(turns) <= 3                      # several modules per turn, not one per 16 ms
    loader.deleteLater()

def test_late_direct_cover_cannot_replace_the_new_project(tmp_path, monkeypatch):
    import threading
    from twobyteasr.app import recent_project_checks as checks
    from twobyteasr.studio.studio_loading import StudioLoadingView
    gate, reading = threading.Event(), threading.Event()
    host = QWidget()
    view = StudioLoadingView(host)
    def read(path, hint):
        assert threading.current_thread() is not threading.main_thread()
        image = QImage(16, 16, QImage.Format.Format_RGB32)
        if str(path).endswith('old.2byteproj'):
            reading.set()
            gate.wait(2)
            image.fill(QColor('red'))
        else:
            image.fill(QColor('blue'))
        return '', image
    monkeypatch.setattr(checks, 'read_project_cover', read)
    try:
        view._fill_poster(tmp_path/'old.2byteproj', [])
        assert reading.wait(1)
        view._fill_poster(tmp_path/'new.2byteproj', [])
        until = time.monotonic()+2
        while view.cover_pixmap.isNull() and time.monotonic()<until:
            QTest.qWait(5)
        assert view.cover_pixmap.toImage().pixelColor(4,4) == QColor('blue')
        gate.set()
        while view._direct_cover_active and time.monotonic()<until:
            QTest.qWait(5)
        assert not view._direct_cover_active
        assert view.cover_pixmap.toImage().pixelColor(4,4) == QColor('blue')
    finally:
        gate.set()
        view.close()
