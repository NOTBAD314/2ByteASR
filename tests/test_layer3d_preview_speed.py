"""The paused 3D preview's speed work (2026-12-10, user: "operating the 3D preview is still very laggy").

What each shortcut must keep: the same pictures and the same scene text, nothing the Qt thread waits
for while another thread opens the graphics adapter. The timing itself is measured in the real window
(``scripts/measure_layer3d_interaction_headed.py``).
"""
import json
import math
import sys
import threading
import time

import numpy as np
import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPolygonF
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback import gpu_engine, gpu_scene, space_composer, space_gizmo
from twobyteasr.playback.video_compositor import VideoCompositionScene, layer_geometry
from twobyteasr.timeline import layer3d
from twobyteasr.timeline.video_keyframes import sampled_transform

PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied
WIDTH, HEIGHT = 320, 180


@pytest.fixture(scope='module', autouse=True)
def app():
    return QApplication.instance() or QApplication(sys.argv[:1])


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    gpu_engine.shutdown()
    space_composer._opened.clear()
    yield
    gpu_engine.shutdown()
    space_composer._opened.clear()


# ---- the adapter opening on another thread

def test_the_quick_answers_do_not_wait_while_the_adapter_opens(monkeypatch):
    """The 0.78 s pause in the report: the Qt thread asked ``backend_choice`` while a worker held the lock opening the adapter."""
    entered, release = threading.Event(), threading.Event()

    class Engine:
        def __init__(self, **_options):
            entered.set()
            release.wait(10)

        def adapter(self):
            return dict(name='fake', backend='none', device_type='Cpu')

        def texture_stats(self):
            return {}

    monkeypatch.setattr(gpu_engine, 'module', lambda: type('Module', (), dict(Engine=Engine)))
    gpu_engine.configure('auto')
    opened = []
    worker = threading.Thread(target=lambda: opened.append(gpu_engine.shared()), daemon=True)
    worker.start()
    try:
        assert entered.wait(5)
        began = time.perf_counter()
        assert gpu_engine.backend_choice() == 'auto'
        assert gpu_engine.status()['engine'] is False             # not open yet, and said so at once
        assert time.perf_counter()-began < .5
    finally:
        release.set()
        worker.join(5)
    assert isinstance(opened[0], Engine) and gpu_engine.shared() is opened[0]
    assert gpu_engine.status()['adapter']['name'] == 'fake'


# ---- the scene text

def test_the_scene_text_is_what_asdict_gave():
    layers = [gpu_scene.flat_card('base', 'k:base', 0, 0, 1074, 604)]
    for index in range(3):
        layers.append(gpu_scene.Layer(
            id=f'clip:{index}', content=gpu_scene.Card('k:clip', [1., 2., 3., 4.]), is_3d=True, opacity=.5,
            blend='screen', transform=gpu_scene.Transform(position=[1., 2., 3.], orientation=[0., 0., .1, .99],
                                                          rotation=[1., 2., 3.]),
            carry=[float(value) for value in range(16)] if index == 1 else None))
    layers.append(gpu_scene.Layer(id='camera', is_3d=True, transform=gpu_scene.Transform(),
                                  content=gpu_scene.Camera(mode='two_node', point_of_interest=[1., 2., 3.], far=5.)))
    layers.append(gpu_scene.Layer(id='null', content=gpu_scene.Null()))
    scene = gpu_scene.Scene(1074, 604, layers, background=[0., 0., 0., 1.], active_camera='camera',
                            view=gpu_scene.View(world=[1.]*16, projection=dict(kind='perspective', near=1., far=2.)))
    for each in (scene, gpu_scene.Scene(16, 16)):
        assert each.to_json() == json.dumps(each.to_dict(), ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    with pytest.raises(ValueError):
        gpu_scene.Scene(16, 16, background=[float('nan'), 0., 0., 0.]).to_json()


# ---- the handle

def rings_drawn(centre, hot, cached):
    image = QImage(400, 300, PREMULTIPLIED)
    image.fill(0)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    (space_gizmo._paint_rings if cached else space_gizmo._draw_rings)(painter, QPointF(*centre), hot)
    painter.end()
    return image


@pytest.mark.parametrize('hot', [None, space_gizmo.Hit(space_gizmo.TURN, 'y'), space_gizmo.Hit(space_gizmo.MOVE, 'x')])
def test_the_kept_rings_are_the_rings(hot):
    for centre in ((200., 150.), (180.25, 140.75), (90.5, 80.)):
        assert rings_drawn(centre, hot, True) == rings_drawn(centre, hot, False), centre
    kept = len(space_gizmo._RINGS)
    rings_drawn((210., 160.), hot, True)                # another place, the same look: nothing new drawn
    assert len(space_gizmo._RINGS) == kept


def turned(degrees):
    angle = math.radians(degrees)
    return (math.cos(angle), math.sin(angle))


def test_everything_the_handle_paints_is_inside_its_bounds():
    outline = QPolygonF([QPointF(260, 40), QPointF(380, 60), QPointF(370, 250), QPointF(250, 230)])
    handles = [space_gizmo.shape(None, (300., 170.), (640, 360))]
    handles += [space_gizmo.Shape((320.25, 180.5), ((turned(start), 1.), (turned(start+100), 1.), (turned(start+225), 1.)))
                for start in range(0, 360, 45)]
    for handle in handles:
        for hot in (None, space_gizmo.Hit(space_gizmo.MOVE, 'z'), space_gizmo.Hit(space_gizmo.TURN, 'x')):
            for edge in (None, outline):
                image = QImage(640, 360, PREMULTIPLIED)
                image.fill(0)
                painter = QPainter(image)
                space_gizmo.paint(painter, handle, hot, edge)
                painter.end()
                alpha = np.frombuffer(image.constBits(), dtype=np.uint8).reshape(360, 640, 4)[:, :, 3]
                rows, columns = np.nonzero(alpha)
                inside = space_gizmo.bounds(handle, edge).toAlignedRect()
                assert rows.size and inside.left() <= columns.min() and columns.max() <= inside.right()
                assert inside.top() <= rows.min() and rows.max() <= inside.bottom()


# ---- the flat layers under a dragged 3D layer

@pytest.fixture
def engine():
    if gpu_engine.shared() is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")
    return gpu_engine.shared()


def picture(width, height, colour):
    image = QImage(width, height, PREMULTIPLIED)
    image.fill(QColor(*colour))
    painter = QPainter(image)
    painter.fillRect(width//4, height//4, width//2, height//2, QColor(255, 255, 255))
    painter.end()
    return image


def layer(identity, image, *, space=None, **transform):
    effects = {} if space is None else {layer3d.KEY: dict(enabled=True, **space)}
    values = dict(dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., fit_mode='contain'), **transform)
    return dict(clip_id=identity, image=image, effects=effects, transform=sampled_transform(values, effects, 0))


def composed(layers, composer):
    frame = composer.frame(WIDTH, HEIGHT, opaque=True)
    target = QImage(WIDTH, HEIGHT, PREMULTIPLIED)
    target.fill(QColor(0, 0, 0))
    for item in layers:
        local, matrix = layer_geometry(WIDTH, HEIGHT, item, item['image'].width(), item['image'].height())
        frame.add(item, item['image'], local, matrix, opacity=item['transform'].get('opacity', 1.))
    report = frame.finish(target)
    assert report['engine'], report
    return target


def test_flat_layers_under_a_dragged_3d_layer_are_painted_once(engine, monkeypatch):
    under = layer('under', picture(WIDTH, HEIGHT, (40, 80, 220)), scale_x=.9, scale_y=.9)
    composer = space_composer.Composer('test')
    first = [under, layer('card', picture(160, 90, (200, 40, 40)), space=dict(rotation_y=10.), scale_x=.5, scale_y=.5)]
    composed(first, composer)
    assert composer._base[1] is None        # seen once, as each playback frame is: the engine compares the bytes, as before
    composed(first, composer)               # seen twice: kept under a number from now on
    assert composer._base[1] is not None
    painted = []
    paint_flat = space_composer.paint_flat
    monkeypatch.setattr(space_composer, 'paint_flat', lambda painter, record, **rest: painted.append(record['id']) or paint_flat(painter, record, **rest))
    for turn in (20., 35., 50.):            # the card turns; the picture under it stays as it was
        card = layer('card', picture(160, 90, (200, 40, 40)), space=dict(rotation_y=turn), scale_x=.5, scale_y=.5)
        again = composed([under, card], composer)
        assert painted == []
        assert again == composed([under, card], space_composer.Composer('other'))     # what a fresh painter draws
        painted.clear()
    moved = dict(under, transform=dict(under['transform'], position_x=.45))
    assert composed([moved, card], composer) == composed([moved, card], space_composer.Composer('other'))
    assert painted[0] == 'under'
    painted.clear()
    changed = layer('under', picture(WIDTH, HEIGHT, (40, 180, 60)), scale_x=.9, scale_y=.9)
    drawn = composed([changed, card], composer)
    assert painted[0] == 'under' and drawn.pixelColor(20, 20).green() > 150


# ---- the monitor asks for a render, not a Qt paint

class Owner(QWidget):
    def __init__(self):
        super().__init__()
        self.published = []

    def publish_compositor_overlay(self, slot, image, rect, **options):
        self.published.append((slot, image.size(), options.get('source_bounds')))
        return True


def test_a_redraw_goes_straight_to_the_render_when_the_player_shows_the_pictures(monkeypatch):
    owner = Owner()
    owner.resize(640, 360)
    scene = VideoCompositionScene(owner)
    scene.resize(640, 360)
    owner.show()
    scene.show()
    assert scene.isVisible()
    painted = []
    monkeypatch.setattr(scene, 'update', lambda *args: painted.append(args))
    scene._redraw_now()
    scene._redraw_now()
    assert scene._render_timer.isActive() and scene._render_dirty and not painted
    alone = VideoCompositionScene()             # no player behind it: Qt paints the pictures
    alone.resize(640, 360)
    alone.show()
    monkeypatch.setattr(alone, 'update', lambda *args: painted.append(args))
    alone._redraw_now()
    assert painted and not alone._render_timer.isActive()
    alone.hide()
    owner.hide()


def test_only_the_corner_with_the_3d_handle_is_sent():
    owner = Owner()
    scene = VideoCompositionScene(owner)
    scene.resize(640, 360)
    raster = QImage(640, 360, PREMULTIPLIED)
    raster.fill(0)
    scene._handle_raster = raster
    assert scene._handle_bounds(raster) == raster.rect()              # no 3D handle: all of it
    scene._space_handle = handle = space_gizmo.shape(None, (500., 90.), (640, 360))
    area = scene._handle_bounds(raster)
    assert area == space_gizmo.bounds(handle).toAlignedRect().intersected(raster.rect())
    assert area.width()*area.height() < raster.width()*raster.height()/2
    scene._selected_clip_id = 'c'
    scene._layer_polygons['c'] = QPolygonF(QRectF(20, 20, 600, 320))
    outline = scene._layer_polygons['c']
    assert scene._handle_bounds(raster) == space_gizmo.bounds(handle, outline).toAlignedRect().intersected(raster.rect())
    other = QImage(640, 360, PREMULTIPLIED)
    assert scene._handle_bounds(other) == other.rect()                # not the raster drawn last: all of it
