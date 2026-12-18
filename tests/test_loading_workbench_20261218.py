"""Loading animation A: the workbench comes in piece by piece, from where the click was."""
import json

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QWidget
import pytest

from twobyteasr.studio import loading_motion, loading_workbench as bench
from twobyteasr.studio.studio_loading import TASKS, StudioLoadingView

OUTLINE = dict(size=[1320, 880], top=[0, 0, 1320, 53], list=[0, 53, 290, 502], monitor=[295, 53, 600, 502],
               picture=[295, 135, 600, 338], tools=[900, 53, 420, 502], bar=[0, 560, 1320, 124],
               timeline=[0, 684, 1320, 196])


@pytest.fixture(autouse=True)
def app(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(bench, '_known', None)
    monkeypatch.setattr(bench, '_store', lambda: tmp_path / 'cache' / 'workbench-outline.json')
    return app


@pytest.fixture
def view():
    host = QWidget()
    host.resize(1320, 880)
    surface = StudioLoadingView(host)
    surface.set_mode(library=False)
    surface.sync_geometry()
    surface.fit_card()
    host.show()
    surface.show()
    yield surface
    host.close()


def test_the_outline_comes_back_and_a_broken_file_does_not_matter(monkeypatch):
    window, page = QWidget(), QWidget()
    monkeypatch.setattr(bench, 'measure', lambda *_a: dict(OUTLINE))
    bench.remember(window, page)
    assert json.loads(bench._store().read_text('utf8')) == OUTLINE
    monkeypatch.setattr(bench, '_known', None)
    assert bench.recall(1320, 880) == OUTLINE
    for broken in ('{', '[]', '{"size": [1]}', '{"size": 3}'):
        bench._store().write_text(broken, 'utf8')
        monkeypatch.setattr(bench, '_known', None)
        assert bench.recall(1320, 880) == bench.default_outline(1320, 880)


@pytest.mark.parametrize('width,height', [(1320, 880), (1920, 1080), (1100, 700), (2560, 1400)])
def test_the_outline_fills_any_window_without_a_gap(width, height):
    for outline in (bench.default_outline(width, height), bench.fit(OUTLINE, width, height)):
        left, monitor, tools = (QRect(*outline[name]) for name in ('list', 'monitor', 'tools'))
        bar, rows = QRect(*outline['bar']), QRect(*outline['timeline'])
        assert monitor.x() - (left.x() + left.width()) == tools.x() - (monitor.x() + monitor.width()) == bench.GUTTER
        assert tools.x() + tools.width() == width == bar.width() == rows.width()
        assert bar.y() + bar.height() == rows.y() and rows.y() + rows.height() == height
        assert monitor.contains(QRect(*outline['picture']))


def test_a_part_lights_up_only_in_its_own_place(view):
    view.steps_view.set_outline(dict(OUTLINE))
    other = QPixmap(300, 400)
    assert not view.steps_view.light('list', other) and not view.steps_view.lit
    assert view.steps_view.light('list', QPixmap(290, 502)) and 'list' in view.steps_view.lit
    view.steps_view.darken()
    assert not view.steps_view.lit


def test_the_view_takes_the_real_layout_and_then_shows_the_real_parts(view):
    asked = []

    def part(name):
        asked.append(name)
        if name == 'outline':
            return dict(OUTLINE)
        if name == 'playhead':
            return 767.0, '00:00:00.000'
        return QPixmap(*OUTLINE[name][2:])
    view.part_source = part
    view.light_parts({'创建工作台界面'})
    assert not asked                                    # the page still has another project's layout, or none
    view.light_parts({'创建工作台界面', '建立时间轴'})
    assert view.steps_view.outline == OUTLINE and set(view.steps_view.lit) == {'tools', 'bar', 'timeline'}
    assert view.bar.geometry() == QRect(bench.HEADER, 684, 1320 - bench.HEADER, 196)
    view.light_parts({'创建工作台界面', '建立时间轴', '准备字幕'})
    assert 'list' in view.steps_view.lit and asked.count('outline') == 1
    assert view.bar.x_at(1.0) == pytest.approx(767 - bench.HEADER, abs=1.5)


def test_a_part_that_cannot_be_drawn_does_not_stop_the_opening(view):
    def part(_name):
        raise RuntimeError('gone')
    view.part_source = part
    view.light_parts(set(TASKS))
    assert not view.steps_view.lit


def test_the_playhead_is_as_high_as_the_timeline_under_the_apps_style(app):
    old = app.styleSheet()
    app.setStyleSheet('QProgressBar {height:14px; border-radius:7px;}')
    try:
        host = QWidget()
        bar = bench.Playhead(host)
        for height in (261, 120, 300):
            bar.set_place(QRect(228, 10, 900, height))
            assert bar.geometry() == QRect(228, 10, 900, height)
        assert bar.x_at(0) < bar.x_at(.5) < bar.x_at(1) <= 900 / 2
        host.close()
    finally:
        app.setStyleSheet(old)


class Layer:
    def __init__(self, stage, width=10, height=10):
        self.stage, self.width, self.height, self.layers, self.at = stage, width, height, [], {}
        self.came_from = {}

    def picture(self, image):
        self.layers.append(Layer(self.stage, image.width(), image.height()))
        return self.layers[-1]

    def fill(self, _colour, width, height):
        self.layers.append(Layer(self.stage, width, height))
        return self.layers[-1]

    def group(self):
        return self.fill(None, 1, 1)

    def drop(self, layer):
        self.layers.remove(layer)

    def clear(self):
        self.layers.clear()

    def put(self, **values):
        self.at.update(values)
        return self

    def play(self, _tween, _delay=0, **values):
        self.at.update({key: value[1] if isinstance(value, tuple) else value for key, value in values.items()})
        self.came_from.update({key: value[0] for key, value in values.items() if isinstance(value, tuple)})
        return self

    def now(self, name):
        return self.at.get(name, 1.0)


class Stage(Layer):
    made = []

    def __init__(self):
        super().__init__(None, 1320, 880)
        self.shown = self.released = False
        self.device = self
        Stage.made.append(self)

    @classmethod
    def acquire(cls, *_a, **_k):
        return cls()

    def show(self):
        self.shown = True

    def wait(self):
        pass

    commit = wait

    def release(self):
        self.released = True


@pytest.fixture
def motion(view, monkeypatch):
    Stage.made.clear()
    monkeypatch.setattr(loading_motion.compositor, 'Stage', Stage)
    monkeypatch.setattr(loading_motion.compositor, 'window_rect', lambda *_a, **_k: (0, 0, 1320, 880))
    view.motion = loading_motion.OpeningMotion(view)
    yield view.motion
    view.motion.finish()


def test_the_cover_starts_on_what_was_clicked_and_lands_in_the_monitor(view, motion):
    window = view.window()
    clicked = QRect(window.mapToGlobal(QPoint(1100, 40)), QRect(0, 0, 120, 34).size())
    assert motion.enter(None, clicked)
    cover = motion.groups['cover']
    start, box, place = cover.came_from, view.cover.picture_rect(), view.cover.pos()
    assert cover.at['scale'] == 1.0
    assert cover.at['x'] == pytest.approx(place.x() + box.x()) and cover.at['y'] == pytest.approx(place.y() + box.y())
    middle = start['x'] + box.width() * start['scale'] / 2, start['y'] + box.height() * start['scale'] / 2
    assert middle == pytest.approx((1160, 57), abs=1)
    assert Stage.made[0].shown and view.bar.carried


def test_the_stage_is_always_given_back(view, motion):
    assert motion.enter(None, None)
    stage = Stage.made[0]
    assert motion.left_ms() > 0
    assert motion.leave((767.0, '00:00:00.000')) and motion.leaving
    motion._fade_away((767.0, '00:00:00.000'))
    motion.finish()
    assert stage.released and not motion.running() and not view.bar.carried

    again = loading_motion.OpeningMotion(view)
    assert again.enter(None, None)
    again.give_way()                                    # a failure: its message is in the view under the stage
    again.finish()
    assert Stage.made[1].released

    resized = loading_motion.OpeningMotion(view)
    assert resized.enter(None, None)
    view.window().resize(1200, 800)
    QApplication.processEvents()
    assert Stage.made[2].released and not resized.running()


def test_a_compositor_that_fails_leaves_the_still_view(view, motion, monkeypatch):
    def broken(self, *_a):
        raise OSError('device lost')
    monkeypatch.setattr(Stage, 'show', broken)
    assert not motion.enter(None, None)
    assert Stage.made[0].released and not view.bar.carried
