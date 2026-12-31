"""「正在打开工程库」 comes in piece by piece, and nothing of the way to the library goes dark (2026-12-21).

User: 「現在進入工程庫後明顯會先整體畫面變深 然後一下突然變亮」, 「現在是一個實色塊和那幾個工程一起放大 有點突兀和不協調」.
"""
import pytest
from PySide6.QtCore import QPoint, QPointF, QRect
from PySide6.QtGui import QPixmap
from PySide6.QtTest import QTest
from PySide6.QtCore import Qt

from twobyteasr.studio import library_arrival, library_entrance
from twobyteasr.studio.loading_faces import RecentFan
from twobyteasr.studio.studio_loading import LIBRARY_TASKS, StudioLoadingView

from tests.test_hub_shelf_20261220 import _close, _open_library, _spin, shelf_library  # noqa: F401
from tests.test_library_arrival_20261220 import Layer, Stage, _picture


class FullStage(Stage):
    def fill(self, colour, width, height):
        self.layers.append(Layer(width, height))
        self.layers[-1].colour = colour
        return self.layers[-1]


@pytest.fixture
def opening(shelf_library, monkeypatch):  # noqa: F811
    FullStage.made.clear()
    monkeypatch.setattr(Stage, 'broken', False)
    for module in (library_arrival, library_entrance):
        monkeypatch.setattr(module.compositor, 'Stage', FullStage)
        monkeypatch.setattr(module.compositor, 'window_rect', lambda *_a, **_k: (0, 0, 1700, 900))
    page = _open_library()
    view = StudioLoadingView(page)
    view.setGeometry(page.rect())
    view.set_mode(library=True, entries=[
        dict(path=f'Z:/p{i}.2byteproj', name=f'p{i}', cover_image=_picture('#4080c0'), count=3, edited='') for i in range(5)])
    view.show()
    view.raise_()
    _spin()
    motion = library_entrance.LibraryEntrance(view)
    motion.page_under = page
    yield motion
    motion.finish()
    _close(page)


def _enter(motion, origin=None):
    before = QPixmap(1700, 900)
    before.fill('#203040')
    assert motion.enter(before, origin)
    motion.view.motion = motion
    return FullStage.made[-1]


def test_the_cards_leave_the_picture_on_home_and_land_in_the_fan(opening):
    view, fan = opening.view, opening.view.fan
    home = QRect(view.mapToGlobal(QPoint(40, 200)), QPoint(view.mapToGlobal(QPoint(40, 200)) + QPoint(499, 299)))
    _enter(opening, home)
    holders = opening.groups['fan'].layers
    cards = fan.cards()
    assert len(holders) == len(cards) == 5
    cover, place = RecentFan.cover_in_picture(fan.card_width()), QPointF(fan.mapTo(view, QPoint()))
    for holder, card in zip(holders, cards):
        assert holder.at['x'] + holder.width / 2 == pytest.approx(card['centre'].x() + place.x(), abs=1)
        assert holder.at['y'] + holder.height / 2 == pytest.approx(card['centre'].y() + place.y(), abs=1)
        assert holder.at['scale'] == 1.0 and holder.layers[0].at['angle'] == card['angle']
        scale = holder.came_from['scale']
        assert scale * cover.width() >= home.width() - 1                 # it covers the picture it comes from
        assert holder.came_from['x'] + cover.center().x() * scale == pytest.approx(40 + 250, abs=1)
        assert holder.came_from['y'] + cover.center().y() * scale == pytest.approx(200 + 150, abs=1)
        assert holder.layers[0].came_from['angle'] == 0.0                # one straight deck
    assert fan.dealt is False


def test_from_a_button_the_fan_opens_in_its_place(opening):
    view, fan = opening.view, opening.view.fan
    _enter(opening, QRect(view.mapToGlobal(QPoint(5, 5)), QPoint(view.mapToGlobal(QPoint(5, 5)) + QPoint(119, 33))))
    middle = QPointF(fan.mapTo(view, QPoint())) + QPointF(fan.width() / 2, fan.height() / 2)
    for holder in opening.groups['fan'].layers:
        scale = holder.came_from['scale']
        assert .8 < scale < 1
        assert holder.came_from['x'] + holder.width * scale / 2 == pytest.approx(middle.x(), abs=1)


def test_the_ground_is_there_from_the_first_frame_and_everything_comes_by_itself(opening):
    stage = _enter(opening)
    ground = stage.layers[0]
    assert (ground.width, ground.height) == (1700, 900) and ground.colour == opening.view._surface_background
    assert 'opacity' not in ground.at and 'sx' not in ground.at                         # no block that grows or fades
    assert opening.groups['old'].came_from['opacity'] == 1.0 and opening.groups['old'].at['opacity'] == 0.0
    for name in ('panel', 'left'):
        part = opening.groups[name]
        assert part.at['opacity'] == 1.0 and 'scale' not in part.at
        assert (part.came_from['x'], part.came_from['y']) != (part.at['x'], part.at['y'])


def test_the_steps_go_on_while_it_moves(opening):
    _enter(opening)
    before = opening.groups['left'].layers[0]
    dropped = []
    opening.groups['left'].drop = lambda layer: (dropped.append(layer), opening.groups['left'].layers.remove(layer))
    opening.view.show_progress({'创建工作台界面'}, '建立工具面板')
    assert dropped == [before] and len(opening.groups['left'].layers) == 1


def test_it_waits_for_the_landing_and_ends_in_one_step(opening):
    stage = _enter(opening)
    assert opening.view.entrance_left_ms() > 400
    opening.finish()
    assert stage.released and not opening.running() and opening.view.entrance_left_ms() == 0
    stage = _enter(opening)
    QTest.mouseClick(opening.view.fan, Qt.MouseButton.LeftButton, pos=opening.view.fan.rect().center())
    assert stage.released                                       # the picked card has its ring in the view under it


def test_the_view_plays_it_for_the_library(opening, monkeypatch):
    from twobyteasr.studio import loading_motion
    view = opening.view
    before = QPixmap(1700, 900)
    monkeypatch.setattr(loading_motion, 'usable', lambda _view: False)
    assert view.play_entrance(before, None) is False            # the painted entrance stays
    monkeypatch.setattr(loading_motion, 'usable', lambda _view: True)
    assert view.play_entrance(before, None) is True
    assert isinstance(view.motion, library_entrance.LibraryEntrance)
    view.motion.finish()


def test_the_way_to_the_library_never_shows_through(opening):
    """The stage lies over the whole window with the page's own picture and goes at once: it is never faded."""
    view, page = opening.view, opening.page_under
    view.library_steps.set_state(set(LIBRARY_TASKS), '')
    arrival = library_arrival.LibraryArrival(view, lambda: page.studio_empty)
    assert arrival.leave()
    stage = FullStage.made[-1]
    _spin(1)
    ground = arrival.layers['ground']
    assert ground.at.get('opacity', 1.0) == 1.0
    under = page.studio_empty
    assert ground.layers[0].width == under.width() and ground.layers[0].height == under.height()
    arrival._settle()
    assert not stage.released
    for name in ('ground', 'side', 'tray', 'detail'):
        assert arrival.layers[name].at.get('opacity', 1.0) == 1.0
    final = stage.layers[-1]
    assert (final.width, final.height) == (under.width(), under.height()) and final.at['opacity'] == 1.0
    arrival.finish()
    assert stage.released


def test_library_then_project_without_a_second_transition(opening, monkeypatch):
    """The second request can take over before the library finishes animating."""
    from twobyteasr.studio import loading_motion
    view = opening.view
    _enter(opening)
    assert opening.running()
    view.set_mode(library=False, path="fixture.2byteproj")
    monkeypatch.setattr(loading_motion, 'usable', lambda _: False)
    assert not view.play_entrance(None, None)
    outline = dict(view.steps_view.outline, new_geometry=True)
    view.part_source = lambda name: outline if name == 'outline' else None
    view.light_parts({'建立时间轴'})
    assert view._outline_seen
    assert not opening.running() and view.motion is None
    assert not view.play_exit()
