"""The fan of recent projects is dealt onto the library's shelf (2026-12-20).

User: 「我希望圖二進入工程庫加載完後 這些卡片能順暢的鋪開到應到的位置並且其它也流暢的夾在出來」.
"""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication

from twobyteasr.studio import hub_shelf, library_arrival
from twobyteasr.studio.loading_faces import RecentFan
from twobyteasr.studio.studio_loading import LIBRARY_TASKS, StudioLoadingView

from tests.test_hub_shelf_20261220 import TOTAL, _close, _open_library, _spin, shelf_library  # noqa: F401


class Layer:
    def __init__(self, width=0, height=0):
        self.width, self.height, self.layers, self.at, self.came_from = width, height, [], {}, {}

    def picture(self, image):
        self.layers.append(Layer(image.width(), image.height()))
        return self.layers[-1]

    def group(self, width=0, height=0):
        self.layers.append(Layer(width, height))
        return self.layers[-1]

    turntable = group

    def put(self, **values):
        self.at.update(values)
        return self

    def play(self, _tween, _delay=0, **spans):
        for key, span in spans.items():
            self.came_from[key], self.at[key] = span if isinstance(span, tuple) else (self.now(key), span)
        return self

    def now(self, name):
        return self.at.get(name, 1.0 if name in ('opacity', 'scale') else 0.0)


class Stage(Layer):
    made = []
    broken = False

    def __init__(self):
        super().__init__()
        self.released, self.device = False, self
        Stage.made.append(self)

    @classmethod
    def acquire(cls, *_a, **_k):
        return cls()

    def show(self):
        if Stage.broken:
            raise OSError('device lost')

    def wait(self):
        pass

    commit = wait

    def release(self):
        self.released = True


def _picture(colour):
    image = QImage(64, 36, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    return image


@pytest.fixture
def arrival(shelf_library, monkeypatch):  # noqa: F811
    Stage.made.clear()
    monkeypatch.setattr(Stage, 'broken', False)
    monkeypatch.setattr(library_arrival.compositor, 'Stage', Stage)
    monkeypatch.setattr(library_arrival.compositor, 'window_rect', lambda *_a, **_k: (0, 0, 1700, 900))
    page = _open_library()
    view = StudioLoadingView(page)
    view.setGeometry(page.rect())
    model = page.project_shelf.shelf
    paths = [model.path(row) for row in range(4)] + ['Z:/gone/elsewhere.2byteproj']
    view.set_mode(library=True, entries=[
        dict(path=path, name=f'p{i}', cover_image=_picture('#4080c0'), count=3, edited='') for i, path in enumerate(paths)])
    view.show()
    view.raise_()
    _spin()
    made = library_arrival.LibraryArrival(view, lambda: page.studio_empty)
    made.page_under, made.paths = page, paths
    yield made
    made.finish()
    _close(page)


def _in_sight(view):
    port = view.viewport().rect()
    return [row for row in range(view.shelf.rowCount()) if view.visualRect(view.shelf.index(row)).intersects(port)]


def test_each_card_lands_with_its_picture_on_the_shelfs_picture(arrival):
    assert arrival.leave()
    cards = list(arrival.cards)
    _spin(1)
    page, shelf = arrival.page_under, arrival.page_under.project_shelf
    inside = RecentFan.cover_in_picture(arrival.view.fan.card_width())
    landed = 0
    for entry, holder, turning, _own in cards:
        if entry['path'] not in arrival.paths[:4]:
            assert holder.at['opacity'] == 0.0                  # its project is not on the shelf: it goes
            continue
        cover, scale = shelf.cover_rect(entry['path']), holder.at['scale']
        corner = cover.topLeft() - page.mapToGlobal(QPoint())
        assert holder.at['x'] + inside.x() * scale == pytest.approx(corner.x(), abs=1)
        assert holder.at['y'] + inside.y() * scale == pytest.approx(corner.y(), abs=1)
        assert inside.width() * scale == pytest.approx(cover.width(), abs=1)
        assert turning.at['angle'] == 0.0                       # upright when it lies there
        landed += 1
    assert landed == 4
    assert len({round(holder.came_from['x']) for _e, holder, _t, _p in cards if 'x' in holder.came_from}) == 4


def test_everything_in_sight_comes_in_once(arrival):
    assert arrival.leave()
    _spin(1)
    shelf = arrival.page_under.project_shelf
    seen = {shelf.shelf.path(row) for row in _in_sight(shelf)}
    assert 4 < len(seen) < TOTAL and set(arrival.others) == seen - set(arrival.paths)
    for name in ('side', 'tray', 'detail'):
        assert arrival.layers[name].layers and arrival.layers[name].at['opacity'] == 1.0
        assert (arrival.layers[name].came_from['x'], arrival.layers[name].came_from['y']) != (
            arrival.layers[name].at['x'], arrival.layers[name].at['y'])


def test_the_dealt_cards_have_their_pictures_before_the_shelf_has_read_them(arrival):
    shelf = arrival.page_under.project_shelf
    assert shelf.shelf._slots.get(arrival.paths[0]) is None or shelf.shelf._slots[arrival.paths[0]].shaped is None
    assert arrival.leave()
    _spin(1)
    slot = shelf.shelf._slots[arrival.paths[0]]
    assert slot.shaped.toImage().pixelColor(slot.shaped.width() // 2, slot.shaped.height() // 2) == QColor('#4080c0')
    # The project's own picture, once read, is not replaced by the small one again.
    own = slot.shaped = QPixmap.fromImage(_picture('#c04040'))
    shelf.shelf.lend_cover(arrival.paths[0], _picture('#4080c0'), shelf)
    assert slot.shaped is own


def test_a_picture_read_meanwhile_comes_up_on_its_card(arrival):
    assert arrival.leave()
    _spin(1)
    path, (card, _place) = next(iter(arrival.others.items()))
    before = len(card.layers)
    shelf = arrival.page_under.project_shelf.shelf
    shelf.set_name(path, '后来读到的名字')
    _spin(10)
    assert len(card.layers) == before + 1 and card.layers[-1].came_from['opacity'] == 0.0


@pytest.mark.parametrize('kind', [QEvent.Type.Resize, QEvent.Type.Wheel, QEvent.Type.KeyPress])
def test_it_gives_way_when_the_page_is_used(arrival, kind):
    assert arrival.leave()
    _spin(1)
    arrival.eventFilter(arrival.window, SimpleNamespace(type=lambda: kind))
    assert Stage.made[0].released and not arrival.running() and not arrival.watched


def test_the_loading_page_just_goes_when_there_is_no_library_under_it(arrival):
    arrival.page = lambda: None
    assert arrival.leave()
    _spin(1)
    assert arrival.layers['still'].at['opacity'] == 0.0 and not arrival.others
    arrival._settle()
    arrival.finish()
    assert Stage.made[0].released


def test_list_view_gets_the_pictures_on_its_small_ones(arrival):
    page = arrival.page_under
    page.project_list_view_button.click()
    _spin()
    assert arrival.leave()
    entry, holder, _turning, picture = arrival.cards[0]
    _spin(1)
    assert entry['path'] in arrival.others                      # the row itself comes in like the others
    assert holder.at['scale'] < .5 and picture.at['opacity'] == 0.0


def test_the_view_plays_it_only_for_a_library_that_was_opened(arrival, monkeypatch):
    view = arrival.view
    view.library_page = lambda: arrival.page_under.studio_empty
    monkeypatch.setattr('twobyteasr.studio.loading_motion.usable', lambda _view: True)
    assert not view.play_exit()                                 # cancelled on the way: nothing to deal onto
    view.library_steps.set_state(set(LIBRARY_TASKS))
    view.picked_project = lambda: arrival.paths[0]
    assert not view.play_exit()                                 # goes on into that project
    view.picked_project = lambda: ''
    monkeypatch.setattr(Stage, 'broken', True)
    assert not view.play_exit() and Stage.made[-1].released     # no compositor: the plain fade
    monkeypatch.setattr(Stage, 'broken', False)
    assert view.play_exit() and view.arrival.running()
    view.arrival.finish()


def test_the_details_never_lie_over_the_picture(shelf_library):  # noqa: F811
    """The rows of other projects were counted from a card they had already squeezed."""
    page = _open_library(1700, 760)
    try:
        detail = page.shelf_detail
        row = next(r for r in range(TOTAL) if '蓝色星原' in str(page.project_shelf.shelf.record(r).get('source_media')))
        page.project_shelf.setCurrentIndex(page.project_shelf.shelf.index(row))
        _spin()
        assert detail.cover_box.geometry().bottom() < detail.name_label.geometry().top()
        assert detail.card.height() >= detail.card.sizeHint().height()
        shown = [r for r in detail.same_rows if r.isVisible()]
        assert shown and shown[-1].geometry().bottom() <= detail.same_card.rect().bottom()
    finally:
        _close(page)


def test_an_unread_picture_leaves_a_quiet_place_not_a_black_one(shelf_library):  # noqa: F811
    from twobyteasr.design.tray_colours import tray_colours
    page = _open_library()
    try:
        shelf = page.project_shelf
        record = dict(shelf.shelf.record(0), cover_path='preview/not-read-yet.jpg')
        shelf.shelf.cover_wanted = None
        painted = QImage(200, 120, QImage.Format.Format_RGB32)
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter
        painter = QPainter(painted)
        shelf.itemDelegate()._cover(painter, QRectF(0, 0, 200, 120), record, 0, tray_colours(), hub_shelf.COVER_RADIUS,
                                    False, chips=False)
        painter.end()
        assert painted.pixelColor(100, 60) == QColor(tray_colours().well)
    finally:
        _close(page)
