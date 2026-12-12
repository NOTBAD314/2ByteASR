"""The grid of looks and the thread that draws its thumbnails."""
import threading
import time

import numpy as np
import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import looks_catalog, looks_engine as looks
from twobyteasr.studio.looks_widgets import LookCanvas, LookGrid, LookPicture, LookRenderer, LookThumbnails, look_title

from .test_looks_engine import scene


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def wait(condition, seconds=10):
    end = time.monotonic()+seconds
    while not condition() and time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.005)
    assert condition()


def picture(size=(320, 180), **values):
    frame = scene(size)
    return LookPicture(np.dstack([frame, np.full(frame.shape[:2], 255, np.uint8)]), **values)


@pytest.fixture
def grid(app):
    widget = LookGrid(columns=3)
    widget.resize(420, 300)
    widget.show()
    yield widget
    widget.close()


def centre(grid, look_id):
    return grid.visualRect(grid.index_of(look_id)).center()


def test_the_grid_shows_names_in_order_and_reports_a_click(grid):
    grid.set_looks(looks_catalog.LOOKS[:9])
    assert grid.ids() == [look.id for look in looks_catalog.LOOKS[:9]]
    chosen = []
    grid.chosen.connect(chosen.append)
    QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=centre(grid, looks_catalog.LOOKS[4].id))
    assert chosen == [looks_catalog.LOOKS[4].id]


def test_three_columns_fill_the_width(grid):
    grid.set_looks(looks_catalog.LOOKS[:9])
    QApplication.processEvents()
    first, third, fourth = (grid.visualRect(grid.index_of(looks_catalog.LOOKS[number].id)) for number in (0, 2, 3))
    assert first.top() == third.top() < fourth.top()
    assert third.right() >= grid.viewport().width()-24


def test_the_star_marks_a_favourite_and_does_not_apply_the_look(grid):
    grid.set_looks(looks_catalog.LOOKS[:9], favourites=['desert'])
    chosen, starred = [], []
    grid.chosen.connect(chosen.append)
    grid.starred.connect(starred.append)
    QTest.mouseClick(grid.viewport(), Qt.LeftButton, pos=grid.star_rect(grid.index_of('teal-orange')).center().toPoint())
    assert starred == ['teal-orange'] and not chosen


def test_the_keyboard_walks_the_grid_and_return_applies(grid):
    grid.set_looks(looks_catalog.LOOKS[:9])
    chosen = []
    grid.chosen.connect(chosen.append)
    grid.set_current(looks_catalog.LOOKS[0].id)
    grid.setFocus()
    QTest.keyClick(grid, Qt.Key_Right)
    QTest.keyClick(grid, Qt.Key_Down)
    QTest.keyClick(grid, Qt.Key_Return)
    assert chosen == [looks_catalog.LOOKS[4].id]


def test_the_original_picture_can_be_the_first_cell(grid):
    grid.set_looks(looks_catalog.LOOKS[:4], original=True)
    assert grid.ids()[0] == 'none'
    assert grid.star_rect(grid.index_of('none')).isEmpty(), 'nothing to mark there'


def test_thumbnails_are_drawn_on_another_thread_from_this_picture(app):
    maker = LookThumbnails()
    found, threads = {}, set()
    original = looks.render

    def render(*args, **values):
        threads.add(threading.current_thread())
        return original(*args, **values)
    looks.render = render
    try:
        maker.drawn.connect(lambda look_id, image: found.__setitem__(look_id, image))
        maker.start(picture(), {look.id: looks_catalog.spec_of(look.id) for look in looks_catalog.LOOKS}, width=96)
        wait(lambda: len(found) == len(looks_catalog.LOOKS)+1)
    finally:
        looks.render = original
        maker.close()
    assert threading.main_thread() not in threads
    assert all(isinstance(image, QImage) and image.width() == 96 and image.height() == 54 for image in found.values())

    def pixels(image):
        image = image.convertToFormat(QImage.Format_RGB888)
        return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), -1)[:, :image.width()*3].astype(int)
    assert np.abs(pixels(found['none'])-pixels(found['silver'] if 'silver' in found else found['mono-punch'])).mean() > 4


def test_a_new_picture_stops_the_old_round(app):
    maker = LookThumbnails()
    found = []
    maker.drawn.connect(lambda look_id, image: found.append(image.width()))
    specs = {look.id: looks_catalog.spec_of(look.id) for look in looks_catalog.LOOKS}
    try:
        maker.start(picture(), specs, width=200)
        maker.start(picture(), {'desert': specs['desert']}, width=64)
        wait(lambda: found.count(64) == 2)
        assert 200 not in found[found.index(64):]
        assert len(found) < len(specs)
    finally:
        maker.close()


def test_a_look_that_cannot_be_drawn_leaves_its_cell_empty(app):
    maker = LookThumbnails()
    found = {}
    maker.drawn.connect(found.__setitem__)
    broken = dict(version=1, tools=dict(lut=dict(path='C:/missing/none.cube', sha256='0'*64)))
    try:
        maker.start(picture(), {'broken': broken, 'desert': looks_catalog.spec_of('desert')}, width=64)
        wait(lambda: 'desert' in found)
        assert found['broken'].isNull()
    finally:
        maker.close()


def test_only_the_newest_settings_are_drawn_large(app):
    """Dragging a slider asks faster than a picture is done."""
    renderer = LookRenderer()
    done = []
    renderer.rendered.connect(lambda image, spec: done.append(spec['strength']))
    frame = picture((640, 360))
    try:
        for step in range(1, 41):
            renderer.request(frame, dict(version=1, strength=step/40, tools=dict(diffusion={}, bloom={})))
        wait(lambda: done and done[-1] == 1.)
        assert len(done) < 20
    finally:
        renderer.close()


def test_an_error_is_reported_and_the_next_picture_still_comes(app):
    renderer = LookRenderer()
    done, errors = [], []
    renderer.rendered.connect(lambda image, spec: done.append(image))
    renderer.failed.connect(errors.append)
    try:
        renderer.request(picture(), dict(version=1, tools=dict(lut=dict(path='C:/missing/none.cube', sha256='0'*64))))
        wait(lambda: errors)
        renderer.request(picture(), looks_catalog.spec_of('desert'))
        wait(lambda: done)
    finally:
        renderer.close()


def test_the_divider_shows_before_on_the_left_and_after_on_the_right(app):
    canvas = LookCanvas()
    canvas.resize(400, 225)
    before, after = QImage(400, 225, QImage.Format_RGB32), QImage(400, 225, QImage.Format_RGB32)
    before.fill(Qt.red)
    after.fill(Qt.blue)
    canvas.set_pictures(before, after)
    canvas.show()
    shot = canvas.grab().toImage()
    assert shot.pixelColor(40, 110).blue() == 255
    canvas.set_compare(True)
    shot = canvas.grab().toImage()
    assert shot.pixelColor(40, 110).red() == 255 and shot.pixelColor(360, 110).blue() == 255
    QTest.mousePress(canvas, Qt.LeftButton, pos=QPoint(200, 110))
    QTest.mouseMove(canvas, QPoint(300, 110))
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=QPoint(300, 110))
    assert canvas.divider == pytest.approx(.75, abs=.02)
    assert canvas.grab().toImage().pixelColor(250, 110).red() == 255
    canvas.close()


def test_the_ring_is_drawn_where_the_radial_matte_ends(app):
    from PySide6.QtCore import QRectF
    values = dict(x=.4, y=.5, radius=.3, stretch=1.5, feather=.5)
    frame = np.full((200, 400, 3), 100, np.uint8)
    lit = looks.render(frame, dict(version=1, tools=dict(radial=dict(values, exposure=1.))), backend='numpy')[100, :, 0].astype(int)
    canvas = LookCanvas()
    canvas.set_ring(tuple(values[key] for key in ('x', 'y', 'radius', 'stretch', 'feather')))
    (outer, _), (inner, _) = canvas.ring_radii(QRectF(0, 0, 400, 200))
    assert lit[round(160+outer)+2] == 100 and lit[round(160+outer)-8] > 100
    assert lit[round(160+inner)-2] == lit[160] and lit[round(160+inner)+8] < lit[160]


def test_a_look_is_named_by_its_preset_and_says_when_it_was_changed(tmp_path):
    library = looks_catalog.Library(tmp_path/'custom_looks.json')
    spec = looks_catalog.spec_of('desert')
    assert look_title(spec, library) == '荒漠公路'
    assert look_title(dict(spec, strength=.5), library) == '荒漠公路', 'the strength is shown next to it'
    changed = dict(spec, tools=dict(spec['tools'], grain=dict(amount=.9)))
    assert look_title(changed, library) == '荒漠公路（已改）'
    assert look_title({key: value for key, value in changed.items() if key != 'preset'}, library) == '自定义外观'
    assert look_title(dict(changed, preset='gone-custom'), library) == '自定义外观'
    assert look_title(None, library) == ''
