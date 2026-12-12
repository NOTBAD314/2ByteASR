"""Frames with 3D layers: the composer the paused preview, the playback thread and the export share.

Pixel checks use the real engine and are skipped where it is not built or no adapter opens; the
fallbacks are checked everywhere.
"""
import logging
import sys
import threading
import time

import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import gpu_engine, space_composer
from twobyteasr.playback.video_compositor import _BLEND_COMPOSITION_MODES, layer_geometry
from twobyteasr.timeline import layer3d, parenting
from twobyteasr.timeline.video_keyframes import sampled_transform

WIDTH, HEIGHT = 320, 180
PREMULTIPLIED = QImage.Format.Format_ARGB32_Premultiplied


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


@pytest.fixture
def engine():
    if gpu_engine.shared() is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")
    return gpu_engine.shared()


def picture(width, height, colour, alpha=255):
    image = QImage(width, height, PREMULTIPLIED)
    image.fill(QColor(*colour, alpha))
    painter = QPainter(image)
    painter.fillRect(width//4, height//4, width//2, height//2, QColor(255, 255, 255, alpha))
    painter.end()
    return image


def layer(identity, image, *, space=None, blend='normal', **transform):
    effects = {} if space is None else {layer3d.KEY: dict(enabled=True, **space)}
    if blend != 'normal':
        effects['blendMode'] = blend
    values = dict(dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., fit_mode='contain'), **transform)
    return dict(clip_id=identity, image=image, effects=effects, transform=sampled_transform(values, effects, 0))


def blank(opaque=True, size=(WIDTH, HEIGHT)):
    image = QImage(*size, PREMULTIPLIED)
    image.fill(QColor(0, 0, 0, 255) if opaque else QColor(0, 0, 0, 0))
    return image


def painted_flat(layers, opaque=True, size=(WIDTH, HEIGHT)):
    """The frame as the original painters draw it (3D ignored)."""
    target = blank(opaque, size)
    painter = QPainter(target)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    for item in layers:
        local, matrix = layer_geometry(WIDTH, HEIGHT, item, item['image'].width(), item['image'].height())
        painter.save()
        painter.setOpacity(item['transform'].get('opacity', 1.))
        painter.setCompositionMode(_BLEND_COMPOSITION_MODES[item['effects'].get('blendMode', 'normal')])
        painter.setTransform(matrix * QTransform.fromScale(size[0]/WIDTH, size[1]/HEIGHT), False)
        painter.drawImage(local, item['image'])
        painter.restore()
    painter.end()
    return target


def composed(layers, opaque=True, size=(WIDTH, HEIGHT), composer=None, stamp=None):
    composer = composer or space_composer.Composer('test')
    frame = composer.frame(WIDTH, HEIGHT, opaque=opaque)
    target = blank(opaque, size)
    for item in layers:
        local, matrix = layer_geometry(WIDTH, HEIGHT, item, item['image'].width(), item['image'].height())
        frame.add(item, item['image'], local, matrix * QTransform.fromScale(size[0]/WIDTH, size[1]/HEIGHT),
                  opacity=item['transform'].get('opacity', 1.), mode=_BLEND_COMPOSITION_MODES[item['effects'].get('blendMode', 'normal')], stamp=stamp)
    report = frame.finish(target)
    return target, report, frame


def difference(first, second):
    a, b = bytes(first.constBits()), bytes(second.constBits())
    assert len(a) == len(b)
    gaps = [abs(x-y) for x, y in zip(a, b)]
    return max(gaps), sum(gaps)/len(gaps)


def pixel(image, x, y):
    colour = image.pixelColor(int(x), int(y))
    return colour.red(), colour.green(), colour.blue(), colour.alpha()


RED, GREEN, BLUE = (200, 40, 40), (40, 180, 60), (40, 80, 220)


def test_frames_are_asked_for_only_when_a_layer_lies_in_space():
    flat = layer('a', picture(64, 36, RED))
    assert not space_composer.wants([flat]) and not space_composer.is_space(flat)
    assert space_composer.wants([flat, layer('b', picture(64, 36, RED), space={})])
    # The export hands over clips whose transform was never sampled.
    assert space_composer.wants([dict(transform={}, effects={layer3d.KEY: dict(enabled=True)})])
    assert not space_composer.wants([dict(transform={}, effects={layer3d.KEY: dict(enabled=False)})])


def test_a_3d_layer_at_depth_zero_is_where_the_flat_layer_was(engine):
    layers = [layer('under', picture(320, 180, BLUE)),
              layer('card', picture(160, 90, RED), space={}, scale_x=.5, scale_y=.5, position_x=.25, position_y=.75, opacity=.6),
              layer('over', picture(80, 45, GREEN, 160), scale_x=.25, scale_y=.25, position_x=.75, position_y=.25)]
    drawn, report, _frame = composed(layers)
    assert report['engine'] and report['space'] == 1 and not report['missing']
    worst, mean = difference(drawn, painted_flat(layers))
    assert worst <= 2 and mean < .05, (worst, mean)


def test_flat_layers_keep_their_blend_modes_over_3d_layers(engine):
    layers = [layer('card', picture(320, 180, BLUE), space={}),
              layer('multiply', picture(160, 90, GREEN, 200), blend='multiply', scale_x=.5, scale_y=.5, opacity=.7),
              layer('screen', picture(160, 90, RED), blend='screen', scale_x=.5, scale_y=.5, position_x=.7)]
    drawn, report, _frame = composed(layers)
    assert report['engine']
    worst, mean = difference(drawn, painted_flat(layers))
    assert worst <= 3 and mean < .1, (worst, mean)


def test_a_clear_frame_stays_clear_around_the_layers(engine):
    layers = [layer('card', picture(160, 90, RED), space={}, scale_x=.5, scale_y=.5)]
    drawn, _report, _frame = composed(layers, opaque=False)
    assert pixel(drawn, 5, 5) == (0, 0, 0, 0) and pixel(drawn, 160, 90)[3] == 255
    assert difference(drawn, painted_flat(layers, opaque=False))[0] <= 2


def test_further_away_is_smaller_and_behind(engine):
    near = layer('near', picture(160, 90, RED), space=dict(position_z=-.2), scale_x=.5, scale_y=.5)
    far = layer('far', picture(160, 90, GREEN), space=dict(position_z=1.), scale_x=.5, scale_y=.5)
    # The far layer is on the higher track; in space it is still behind.
    drawn, report, frame = composed([near, far])
    assert pixel(drawn, 160, 90)[:3] == (255, 255, 255) and pixel(drawn, 160, 60)[:3] == RED
    assert report['runs'] == 1
    wide = {name: frame.outlines[name].boundingRect().width() for name in ('near', 'far')}
    assert wide['far'] < 160 < wide['near']
    # A flat layer between them ends the group: what is under it is finished first, so track order wins again.
    between = layer('between', picture(8, 8, BLUE), scale_x=.02, scale_y=.02, position_x=.05, position_y=.05)
    drawn, report, _frame = composed([near, between, far])
    assert pixel(drawn, 160, 68)[:3] == GREEN and report['runs'] == 3


def test_a_turned_layer_is_foreshortened_and_outlined_where_it_is_drawn(engine):
    card = layer('card', picture(160, 90, RED), space=dict(rotation_y=60.), scale_x=.5, scale_y=.5)
    drawn, _report, frame = composed([card])
    box = frame.outlines['card'].boundingRect()
    assert 60 < box.width() < 110, box
    inside, outside = box.center(), (box.left()-6, box.center().y())
    assert pixel(drawn, inside.x(), inside.y())[3] == 255 and pixel(drawn, *outside)[:3] == (0, 0, 0)


def test_the_frame_may_be_smaller_than_the_canvas_the_geometry_is_in(engine):
    layers = [layer('under', picture(320, 180, BLUE)),
              layer('card', picture(160, 90, RED), space={}, scale_x=.5, scale_y=.5, position_x=.25)]
    drawn, report, frame = composed(layers, size=(160, 90))
    assert report['engine'] and (drawn.width(), drawn.height()) == (160, 90)
    assert difference(drawn, painted_flat(layers, size=(160, 90)))[1] < 1.5
    assert frame.outlines['card'].boundingRect().center().x() == pytest.approx(80, abs=.01), 'outlines are in canvas coordinates'


def test_a_3d_child_is_carried_by_its_parent_in_space(engine):
    rig = [dict(clip_id='parent', transform=dict(position_x=.5, position_y=.5, fit_mode='contain'),
                effects={layer3d.KEY: dict(enabled=True, position_z=1.)}, source=[0., 0.], clock=[0., 0., 1.],
                rest=dict(transform={}, space=dict(z=0., rx=0., ry=0., q=[0., 0., 0., 1.])), follow_size=True)]
    child = layer('child', picture(160, 90, RED), space={}, scale_x=.5, scale_y=.5)
    alone = composed([child])[2].outlines['child'].boundingRect().width()
    child['transform'] = parenting.carried(child['transform'], rig, 0.)
    carried = composed([child])[2].outlines['child'].boundingRect().width()
    assert carried < alone*.8


# ---- when the engine cannot be used

def test_with_the_switch_off_3d_layers_are_painted_flat_and_it_is_said_once(monkeypatch, caplog):
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, 'off')
    layers = [layer('under', picture(320, 180, BLUE)),
              layer('card', picture(160, 90, RED), space=dict(position_z=2., rotation_y=70.), scale_x=.5, scale_y=.5, opacity=.5),
              layer('over', picture(160, 90, GREEN), blend='multiply', scale_x=.5, scale_y=.5, position_x=.6)]
    composer = space_composer.Composer('test')
    with caplog.at_level(logging.WARNING, logger='twobyteasr.playback.space_composer'):
        first = composed(layers, composer=composer)
        second = composed(layers, composer=composer)
    assert not first[1]['engine'] and first[1]['reason']
    assert difference(first[0], painted_flat(layers)) == (0, 0.) and difference(second[0], first[0]) == (0, 0.)
    assert len([record for record in caplog.records if 'drawn flat' in record.getMessage()]) == 1
    assert gpu_engine.status()['loaded'] is False


def test_a_frame_the_engine_fails_on_is_painted_flat(engine, monkeypatch, caplog):
    class Failing:
        def __getattr__(self, name):
            return getattr(engine, name)

        def render_into(self, *_arguments, **_named):
            raise RuntimeError('the device was lost')

    monkeypatch.setattr(gpu_engine, '_engine', Failing())
    layers = [layer('under', picture(320, 180, BLUE)),
              layer('card', picture(160, 90, RED), space=dict(rotation_x=50.), scale_x=.5, scale_y=.5)]
    with caplog.at_level(logging.WARNING):
        drawn, report, _frame = composed(layers)
    assert not report['engine'] and 'device was lost' in report['reason']
    assert difference(drawn, painted_flat(layers)) == (0, 0.)


def test_the_qt_thread_never_waits_for_the_graphics_adapter(monkeypatch):
    opened = threading.Event()
    release = threading.Event()

    def slow():
        release.wait(5)
        opened.set()
        return None

    monkeypatch.setattr(gpu_engine, 'shared', slow)
    ready = threading.Event()
    composer = space_composer.Composer('preview', wait=False, ready=ready.set)
    layers = [layer('card', picture(160, 90, RED), space=dict(rotation_y=45.), scale_x=.5, scale_y=.5)]
    started = time.perf_counter()
    drawn, report, _frame = composed(layers, composer=composer)
    assert time.perf_counter()-started < 1. and not opened.is_set()
    assert not report['engine'] and difference(drawn, painted_flat(layers)) == (0, 0.)
    release.set()
    assert ready.wait(5), 'the painter is told when the engine has been opened, so it can draw the frame again'


def test_the_pace_steps_down_when_frames_are_late_and_back_up_only_when_there_is_room():
    pace = space_composer.Pace()
    assert pace.scale == 1. and pace.budget_ms == pytest.approx(16.67, abs=.01)
    for _ in range(200):                                    # one late frame in four: it keeps up well enough
        for frame in (30., 12., 12., 12.):
            assert pace.took(frame, max(frame, 16.7)) == 1.
    pace.reset()
    for _ in range(7):
        assert pace.took(30., 30.) == 1.
    assert pace.took(30., 30.) == .5                        # the eighth late frame of the last 24
    # At half size a frame takes 10 ms of the 33 ms between two pictures: faster, so it stays;
    # four times that would not fit, so it does not go back up either.
    for _ in range(200):
        assert pace.took(10., 33.) == .5
    # 6 ms would: after 45 such frames it is whole again.
    for _ in range(44):
        assert pace.took(6., 33.) == .5
    assert pace.took(6., 33.) == 1.
    # A long frame after which the thread still waited for the next picture is not late.
    for _ in range(50):
        assert pace.took(25., 33.) == 1.
    # Nor is a frame inside a 60 Hz frame, however little room is left.
    for _ in range(50):
        assert pace.took(16., 16.) == 1.
    # Each step has to pay: 40 ms -> 25 ms at a half -> 14 ms at a quarter, the smallest.
    for _ in range(8):
        pace.took(40., 40.)
    assert pace.scale == .5
    for _ in range(24):
        pace.took(25., 25.)
    assert pace.took(25., 25.) == .25
    for _ in range(100):
        assert pace.took(14., 16.7) == .25
    pace.reset()
    assert pace.scale == 1.


def test_the_pace_goes_back_when_a_smaller_frame_is_no_faster():
    """A software renderer on a small monitor: the time goes on something other than pixels."""
    pace = space_composer.Pace()
    for _ in range(8):
        pace.took(30., 30.)
    assert pace.scale == .5
    for _ in range(23):
        assert pace.took(28., 28.) == .5                    # on trial
    assert pace.took(28., 28.) == 1.                        # 28 ms is not a quarter less than 30 ms
    for _ in range(pace.REST-1):
        assert pace.took(30., 30.) == 1.                    # and it is not tried again for a while
    for _ in range(8):
        pace.took(30., 30.)
    assert pace.scale == .5


def test_a_still_picture_that_arrives_as_a_new_object_each_frame_is_sent_once(engine):
    """The playback thread wraps a decoder's frame in a new QImage every time it draws."""
    composer = space_composer.Composer('still-test')
    pixels = bytearray(bytes(picture(160, 90, RED).constBits()))

    def frame(stamp):
        wrapped = QImage(pixels, 160, 90, 160*4, PREMULTIPLIED)          # a new object around the same bytes
        before = engine.texture_stats()['uploads']
        shown, report, _frame = composed([layer('card', wrapped, space=dict(rotation_y=30.), scale_x=.5, scale_y=.5)],
                                         composer=composer, stamp=stamp)
        assert report['engine']
        return shown, engine.texture_stats()['uploads']-before

    first, sent = frame(7)
    assert sent == 1
    assert frame(7)[1] == 1, 'the engine has to see the bytes once before it can compare them'
    for _ in range(4):
        again, sent = frame(7)
        assert sent == 0 and difference(again, first) == (0, 0.)
    # The bytes change under the same stamp (its key colour was edited): sent again, and shown.
    pixels[:] = bytes(picture(160, 90, GREEN).constBits())
    changed, sent = frame(7)
    assert sent == 1 and difference(changed, first)[0] > 100
    assert frame(7)[1] == 0
    # The next frame of a film: sent without a look at what the last one held.
    assert frame(8)[1] == 1
    composer.release()
    assert composer._seen == {}
