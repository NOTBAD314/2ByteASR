"""The same 3D layers through the three painters: the paused preview, the playback thread, the export.

They must show one picture. With the engine switched off they must show the picture the project
had before 3D existed.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import sys
import threading
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import gpu_engine, space_composer
from twobyteasr.timeline import layer3d
from twobyteasr.timeline.video_keyframes import sampled_transform

WIDTH, HEIGHT = 640, 360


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
    if space_composer._engine(True) is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")


def picture(colour):
    image = QImage(320, 180, QImage.Format.Format_ARGB32)
    image.fill(QColor(*colour))
    painter = QPainter(image)
    painter.fillRect(80, 45, 160, 90, QColor(250, 250, 250))
    painter.end()
    return image


def layers(space=True):
    def layer(identity, effects, **transform):
        effects = dict(effects)
        if not space:
            effects.pop(layer3d.KEY, None)
        values = dict(dict(position_x=.5, position_y=.5, scale_x=1., scale_y=1., rotation=0., opacity=1., fit_mode='contain'), **transform)
        return dict(clip_id=identity, track_id=identity, path='fixture', source_path='fixture', generation=1, decode_epoch=1,
                    source_ms=1000, fps=30., effects=effects, transform=sampled_transform(values, effects, 1000))
    deep = {layer3d.KEY: dict(enabled=True, position_z=.4, rotation_y=50., rotation_x=-15.)}
    return [layer('under', {}, scale_x=.9, scale_y=.9, rotation=5., opacity=.8),
            layer('card', deep, scale_x=.6, scale_y=.6, position_x=.45, opacity=.9),
            layer('over', dict(blendMode='multiply'), scale_x=.4, scale_y=.4, position_x=.7, position_y=.6)]


PICTURES = dict(under=(40, 150, 90), card=(200, 60, 50), over=(90, 110, 230))


def paused(stack):
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    scene = VideoCompositionScene()
    scene.resize(WIDTH, HEIGHT)
    scene._layers = stack
    scene._players = {name: SimpleNamespace(image=picture(colour), pts_ms=1000, generation=1, frame_age_ms=0)
                      for name, colour in PICTURES.items()}
    scene._render_composition()
    frame, report, outlines = scene._rendered_frames[0].copy(), dict(scene._space.last), dict(scene._layer_polygons)
    scene._players = {}
    scene.close()
    return frame, report, outlines


def playing(stack, step=0):
    """``step``: how far the playback thread has already reduced its 3D frames (0 whole, 1 half, 2 a quarter)."""
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        delivered.append((image.copy(), rect))
        if len(context['layers']) == len(stack):
            ready.set()

    worker = VideoCompositionWorker(publish)
    worker.pace.step = step
    try:
        worker.configure(dict(size=(WIDTH, HEIGHT), display_rect=(0, 0, WIDTH, HEIGHT), base=False, project_ms=1000, layers=stack))
        for name, colour in PICTURES.items():
            image = picture(colour)     # kept in a name: constBits() does not keep a temporary picture alive
            worker.receive(name, PipeFrame(1, 1, 'fixture', 1000, 1000, 320, 180, memoryview(bytes(image.constBits()))))
        assert ready.wait(10)
        image, rect = delivered[-1]
        return image, dict(worker.space.last), rect
    finally:
        worker.close()
        worker.thread.join(2)


def exported(stack, size=(WIDTH, HEIGHT)):
    from twobyteasr.exports.video_export import paint_layer
    composer = space_composer.Composer('export-test')
    target = QImage(*size, QImage.Format.Format_ARGB32_Premultiplied)
    target.fill(0)
    space = composer.frame(*size, opaque=False) if space_composer.wants(stack) else None
    painter = QPainter(target)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for layer in stack:
        paint_layer(painter, *size, picture(PICTURES[layer['clip_id']]), layer, space=space, source_ms=1000.)
    painter.end()
    if space is not None:
        space.finish(target)
    return target, dict(composer.last)


def difference(first, second):
    a, b = bytes(first.constBits()), bytes(second.constBits())
    assert len(a) == len(b)
    gaps = [abs(x-y) for x, y in zip(a, b)]
    return max(gaps), sum(gaps)/len(gaps)


def test_the_paused_preview_the_playback_thread_and_the_export_show_one_picture(engine):
    still, still_report, outlines = paused(layers())
    moving, moving_report, rect = playing(layers())
    file, file_report = exported(layers())
    assert still_report['engine'] and moving_report['engine'] and file_report['engine']
    assert rect.getRect() == (0, 0, WIDTH, HEIGHT), 'a frame with a layer in space is the whole canvas'
    assert difference(still, moving)[0] <= 1 and difference(still, file)[0] <= 1
    # It really is in space: narrower than the flat layer, and not what the flat painters draw.
    flat, _report, flat_outlines = paused(layers(space=False))
    assert outlines['card'].boundingRect().width() < .7*flat_outlines['card'].boundingRect().width()
    assert difference(still, flat)[1] > 1.


def test_the_export_at_full_size_is_the_preview_enlarged(engine):
    preview, _report = exported(layers())
    full, report = exported(layers(), size=(1280, 720))
    assert report['engine']
    shrunk = full.scaled(WIDTH, HEIGHT).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    assert difference(preview, shrunk)[1] < 2.5


def test_with_the_engine_off_all_three_show_the_picture_from_before_3d(monkeypatch):
    monkeypatch.setenv(gpu_engine.ENVIRONMENT_SWITCH, 'off')
    before, _report, _outlines = paused(layers(space=False))
    still, report, _outlines = paused(layers())
    moving, _report, _rect = playing(layers())
    file, _report = exported(layers())
    assert not report['engine']
    assert difference(still, before) == (0, 0.)
    assert difference(moving, before) == (0, 0.) and difference(file, exported(layers(space=False))[0]) == (0, 0.)
    assert gpu_engine.status()['loaded'] is False


def test_slow_3d_playback_is_drawn_smaller_and_shown_at_the_same_place(engine):
    from PySide6.QtCore import Qt
    whole, _report, place = playing(layers())
    for step, shrink in ((1, 2), (2, 4)):
        small, report, rect = playing(layers(), step=step)
        assert report['engine'] and (small.width(), small.height()) == (WIDTH//shrink, HEIGHT//shrink)
        assert rect == place, 'the player stretches it over the same rectangle'
        reduced = whole.scaled(small.size(), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        assert difference(small, reduced.convertToFormat(small.format()))[1] < 3., 'the same picture, only softer'
    # A film without 3D layers is never reduced, however slow the 3D frames before it were.
    flat, _report, flat_place = playing(layers(space=False))
    again, _report, again_place = playing(layers(space=False), step=2)
    assert again.size() == flat.size() and again_place == flat_place and difference(again, flat) == (0, 0.)


def test_a_project_without_3d_layers_never_reaches_the_composer(monkeypatch):
    def refuse(*_arguments, **_named):
        raise AssertionError('a flat frame was handed to the 3D composer')
    monkeypatch.setattr(space_composer.Composer, 'frame', refuse)
    paused(layers(space=False))
    playing(layers(space=False))
    exported(layers(space=False))


def test_a_3d_layer_is_sampled_for_every_frame_and_sent_down_the_painted_route():
    from twobyteasr.exports.effect_stream import has_video_effects
    from twobyteasr.exports.export_filtergraph import _default_geometry
    from twobyteasr.studio.video_keyframe_editor import sample_layer
    effects = {layer3d.KEY: dict(enabled=True, keys=dict(rotation_y=[[0, 0., 'linear'], [2000, 90., 'linear']]))}
    layer = dict(clip_id='card', source_ms=1000, effects=effects, transform=dict(position_x=.5))
    sampled = sample_layer(layer)
    assert sampled['transform'][layer3d.SPACE]['ry'] == pytest.approx(45.)
    assert sampled['keyframe_source'] == (layer['transform'], effects), 'the playback thread samples it again at each frame'
    assert sample_layer(dict(layer, effects={})) == dict(layer, effects={})

    clip = dict(id='card', effects=effects, transform={})
    graph = dict(video_tracks=[dict(id='V1', clips=[clip])], clip_transitions=[])
    assert has_video_effects(graph) and not _default_geometry(clip)
    assert not has_video_effects(dict(graph, video_tracks=[dict(id='V1', clips=[dict(clip, effects={})])]))
