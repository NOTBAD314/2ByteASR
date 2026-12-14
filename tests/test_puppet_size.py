"""The size a puppet is drawn at: the hooks' ``scale`` and the size it is shown at in an export; and the canvas
background around a puppet.

Fake painters stand in for the engine except where a test says so; the engine's own are skipped without
``tools/node`` (``tests/test_puppet_engine_parity.py`` builds the core pack the same way). A picture drawn
smaller has to stand on the same spot: pictures of the two sizes are compared over the whole canvas.
"""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import SIZE, clip, graph_of, playing, write_movie, write_picture  # noqa: E402
from tests.puppet_fakes import Counting, Mirror, binding, hooks_may_warn, installed, quiet_hooks  # noqa: E402,F401
from tests.test_puppet_engine_parity import pack  # noqa: E402,F401
from tests.test_puppet_preview_hook import playing_worker, soon  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 1.                          # of 255, the mean over the canvas


class Figure:
    """Like the engine: draws at the size asked, whatever it is, and reads no pixel of the request. A round
    body with a checked shirt and two dark eyes on nothing, ``MARGIN`` of the picture left clear around it."""
    identity = 'fake-figure:1'
    MARGIN = .12
    reads_pixels = False            # ``installed`` takes the factory: see ``figure``

    def __init__(self, side=1200):
        y, x = np.mgrid[0:side, 0:side].astype(np.float32)/side
        radius = np.hypot(x-.5, y-.5)/(.5-self.MARGIN)
        self.texture = np.zeros((side, side, 4), np.uint8)
        check = ((x*24).astype(int)+(y*24).astype(int)) % 2
        for channel, (low, high) in enumerate(((60, 110), (90, 160), (190, 240))):
            self.texture[..., channel] = np.where(check, high, low)-(40*y).astype(np.uint8)
        for eye in (.38, .62):
            self.texture[np.hypot(x-eye, y-.4) < .04] = (30, 20, 20, 0)
        self.texture[..., 3] = (np.clip((1-radius)*side/4, 0, 1)*255).astype(np.uint8)

    def render(self, request):
        import cv2
        height, width = request.pixels.shape[:2]
        shrinking = width < self.texture.shape[1]
        return cv2.resize(self.texture, (width, height), interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR)

    def close(self):
        pass


def figure(fake):
    """A painter factory that says, as the engine's does, that its painter reads no pixels."""
    def factory(purpose):
        return fake
    factory.reads_pixels = False
    return factory


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('puppet-size')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'picture.png')


def mean_difference(first, second):
    return float(np.abs(first.astype(np.int16)-second.astype(np.int16)).mean())


def picture_of(size=(160, 120), fmt=QImage.Format_ARGB32):
    """A picture with a colour ramp: a smaller copy of it is told from a cut or a shift."""
    width, height = size
    x, y = np.meshgrid(np.linspace(20, 230, width), np.linspace(20, 230, height))
    pixels = np.stack([x, y, 250-x, np.full_like(x, 255)], -1).astype(np.uint8)
    return QImage(pixels.tobytes(), width, height, width*4, QImage.Format_ARGB32).copy().convertToFormat(fmt)


def values(image):
    image = image.convertToFormat(QImage.Format_ARGB32)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.width(), 4).astype(np.int16)


# ---------------------------------------------------------------- a smaller request

@pytest.mark.parametrize('fmt', [QImage.Format_ARGB32, QImage.Format_ARGB32_Premultiplied], ids=['straight', 'premultiplied'])
def test_a_smaller_picture_is_asked_for_and_handed_back(fmt):
    from twobyteasr.playback import puppet_layer
    image, fake = picture_of(fmt=fmt), Counting(Mirror())
    with installed(lambda purpose: fake):
        whole = puppet_layer.layer_picture(image, binding(), 400.)
        same = puppet_layer.layer_picture(image, binding(), 400., scale=1.)
        half = puppet_layer.layer_picture(image, binding(), 400., scale=.5)
        speck = puppet_layer.layer_picture(image, binding(), 400., scale=.0001)
    assert [seen.shape for seen in fake.requests] == [(120, 160, 4), (120, 160, 4), (60, 80, 4), (1, 1, 4)]
    assert whole == same, 'scale 1 is the picture as it always was'
    assert (half.width(), half.height(), half.format()) == (80, 60, fmt)
    assert (speck.width(), speck.height()) == (1, 1)
    mirrored = values(image.flipped(Qt.Orientation.Horizontal).scaled(80, 60))
    assert np.abs(values(half)-mirrored).max() <= 3, 'the painter got the whole picture, smaller'


def test_a_smaller_frame_is_asked_for_in_the_export():
    from twobyteasr.playback import puppet_layer
    data = values(picture_of()).astype(np.uint8).tobytes()
    result, fake = ((160, 120, data), {'source_opaque': True}), Counting(Mirror())
    with installed(lambda purpose: fake):
        whole = puppet_layer.frame_bytes(result, binding(), 400.)
        same = puppet_layer.frame_bytes(result, binding(), 400., scale=1.)
        (width, height, pixels), receipt = puppet_layer.frame_bytes(result, binding(), 400., scale=.35)
    assert [seen.shape for seen in fake.requests] == [(120, 160, 4), (120, 160, 4), (42, 56, 4)]
    assert whole[0][:2] == same[0][:2] == (160, 120) and bytes(whole[0][2]) == bytes(same[0][2])
    assert (width, height, len(pixels)) == (56, 42, 56*42*4) and receipt['source_opaque'] is False


def test_a_painter_that_reads_no_pixels_gets_the_smaller_size_and_no_copy(monkeypatch):
    from twobyteasr.playback import puppet_layer
    from twobyteasr.puppet import picture
    asked, original = [], picture.puppet_picture

    def noted(pixels, *arguments, **named):
        asked.append((pixels.shape, pixels.strides[:2]))
        return original(pixels, *arguments, **named)
    monkeypatch.setattr(picture, 'puppet_picture', noted)
    with installed(figure(Figure(200))):
        image = puppet_layer.layer_picture(picture_of(), binding(), 0., scale=.5)
        (width, height, _), _ = puppet_layer.frame_bytes(((160, 120, bytes(160*120*4)), {}), binding(), 0., scale=.25)
    assert asked == [((60, 80, 4), (0, 0)), ((30, 40, 4), (0, 0))]
    assert (image.width(), image.height(), width, height) == (80, 60, 40, 30)


def test_a_layer_whose_painter_drew_nothing_keeps_its_own_picture():
    from twobyteasr.playback import puppet_layer

    class Nothing(Mirror):
        def render(self, request):
            return None
    image, result = picture_of(), ((160, 120, bytes(160*120*4)), {})
    with installed(lambda purpose: Nothing()):
        assert puppet_layer.layer_picture(image, binding(), 0., scale=.5) is image
        assert puppet_layer.frame_bytes(result, binding(), 0., scale=.5) is result
    assert puppet_layer.layer_picture(image, {}, 0., scale=.5) is image
    assert puppet_layer.frame_bytes(result, {}, 0., scale=.5) is result


def lone(movie, picture, effects, scale=1., **values):
    """V1 the film, V2 the bound picture; ``scale``: what the playback thread asks of its puppet."""
    return graph_of(movie, [clip('v'), clip('p', effects, dict(scale_x=.8, scale_y=.8, rotation=12.), asset_id='p',
                                            layer=dict(puppet_scale=scale), **values)], pictures={'p': picture})


def cut(use, **values):
    """An object mask over the left part of the picture."""
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    return replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .55, 1.)), 5000), use=use, **values).to_dict()


@pytest.mark.parametrize('masks', [None, dict(use='cutout', feather=6., expand=4), dict(use='blur', strength=32)],
                         ids=['plain', 'cutout', 'blur'])
def test_a_smaller_picture_stands_on_the_same_spot_while_playing(tmp_path, media, masks):
    movie, _ = media
    picture = write_picture(tmp_path/'large.png', (801, 597))
    effects = dict(binding(), **(dict(object_masks=[cut(**masks)]) if masks else {}))
    with installed(figure(Figure())):
        whole = playing(lone(movie, picture, effects), 400, masked=bool(masks))
        small = playing(lone(movie, picture, effects, .5), 400, masked=bool(masks))
    assert mean_difference(whole, playing(lone(movie, picture, {}), 400)) > 10, 'the figure shows'
    assert not np.array_equal(whole, small)
    assert mean_difference(whole, small) <= LIMIT


def test_the_mask_cache_knows_the_size_of_the_puppet(media):
    """The masked picture is kept by the puppet's frame; a smaller one of the same frame is another picture."""
    movie, picture = media
    effects = dict(binding(), object_masks=[cut('cutout')])
    fake = Counting(Mirror())
    with installed(lambda purpose: fake), playing_worker(lone(movie, picture, effects), masked=True) as draw:
        assert draw(400) is not None and draw() is not None
        assert [seen.shape for seen in fake.requests] == [(120, 160, 4)], 'the same frame again is kept'
        worker = draw.worker
        with worker.condition:
            worker.state = dict(worker.state, layers=[dict(layer, puppet_scale=.5) for layer in worker.state['layers']])
        assert draw() is not None
    assert [seen.shape for seen in fake.requests] == [(120, 160, 4), (60, 80, 4)]


def test_a_subject_in_front_of_the_captions_is_cut_at_the_smaller_size(media):
    """The mask that raises a subject above the captions is laid over the picture the hook handed back."""
    movie, picture = media
    effects, rasters = dict(binding(), object_masks=[cut('foreground', feather=3., expand=2)]), []
    for scale in (1., .5):
        sent = []
        with installed(lambda purpose: Mirror()), playing_worker(
                lone(movie, picture, effects, scale), masked=True, sink=lambda raster: sent.append(raster.copy())) as draw:
            assert draw(400) is not None and draw() is not None
            soon(lambda: sent and values(sent[-1])[..., 3].max() == 255)
        rasters.append(values(sent[-1]))
    whole, small = rasters
    assert whole.shape == small.shape == (SIZE[1], SIZE[0], 4) and whole[..., 3].max() == 255
    assert mean_difference(whole, small) <= 2*LIMIT       # 160 x 120 drawn 216 high: half of it is soft
    assert np.abs(whole[..., 3].sum()-small[..., 3].sum())/whole[..., 3].sum() < .01, 'as much of the subject'


# ---------------------------------------------------------------- the canvas background under a puppet

def background_monitor(graph, ms):
    """The paused preview as ``set_composition`` sets it up for layers above mpv's own picture: the scene itself
    decides (``_raster_plan``) whether the canvas background is laid."""
    from types import SimpleNamespace
    from tests.layer_parity import _frame, preview_layers, rgb_of
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    layers = preview_layers(graph, ms)
    scene = VideoCompositionScene()
    scene.resize(*SIZE)
    scene.set_canvas_background(graph.get('canvas_background'))
    scene._layers, scene._paused = layers, True
    scene._composes_base, scene._backdrop = scene._raster_plan(layers, None)
    frames = {layer['clip_id']: _frame(layer) for layer in layers}
    scene._players = {key: SimpleNamespace(image=image, pts_ms=pts, generation=1, frame_age_ms=0)
                      for key, (image, pts) in frames.items()}
    scene._render_composition()
    laid, picture = scene._backdrop is not None, rgb_of(scene._rendered_frames[0])
    scene._players = {}
    scene.close()
    return laid, picture


def background_playing(graph, ms, background):
    """The playback thread with the background the monitor handed it (``state['background']``)."""
    import threading
    from tests.layer_parity import _frame, preview_layers, rgb_of
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    layers, delivered, ready = preview_layers(graph, ms), [], threading.Event()
    worker = VideoCompositionWorker(lambda image, rect, context: (delivered.append(image.copy()), ready.set()))
    try:
        worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=True, project_ms=ms, layers=layers,
                              background=background))
        for layer in layers:
            image, pts = _frame(layer)
            worker.receive(layer['clip_id'], PipeFrame(1, 1, layer['path'], layer['source_ms'], pts, image.width(),
                                                       image.height(), memoryview(bytes(image.constBits()))))
        assert ready.wait(5)
    finally:
        worker.close()
        worker.thread.join(2)
    return rgb_of(delivered[-1])


@pytest.mark.parametrize('mode', ['color', 'blur'])
def test_the_canvas_background_shows_around_a_puppet_that_fills_the_canvas(tmp_path, media, mode):
    """The picture's rectangle covers the whole canvas, the figure in it does not: the background belongs
    around it in the monitor as it is in the film."""
    from tests.layer_parity import exported, exported_film
    from twobyteasr.playback.canvas_background import normalized
    movie, _ = media
    picture = write_picture(tmp_path/'wide.png', SIZE)
    setting = normalized(dict(mode=mode, colors=['#204080', '#c06020'], dim=20))

    def filling(effects):
        return graph_of(movie, [clip('p', effects, asset_id='p')], pictures={'p': picture}, canvas_background=setting)
    with installed(figure(Figure())):
        laid, shown = background_monitor(filling(binding()), 400)
        film, still = exported_film(filling(binding()), 400), exported(filling(binding()), 400)
        played = background_playing(filling(binding()), 400, setting)
    assert laid, 'a puppet never covers the canvas'
    if mode == 'color':
        assert np.abs(film[4, 4]-np.array([0x20, 0x40, 0x80])).max() <= 24, 'the film has the background in its corner'
    for name, got in (('paused', shown), ('playing', played), ('still', still)):
        assert mean_difference(got, film) <= .35, name
    assert background_monitor(filling({}), 400)[0] is False, 'an ordinary picture that covers the canvas keeps its fast path'


# ---------------------------------------------------------------- the export's size

FULL_HD = 1920, 1080
FIT = 1080/3000                     # of a 3000 x 3000 picture fitted into 1080 lines
LOW = dict(scale_x=400/1080, scale_y=400/1080)      # such a picture shown 400 lines high


def bound_clip(effects=None, transform=None, **values):
    return clip('p', dict(binding(), **(effects or {})), transform or {}, asset_id='p', **values)


def scale_keys(*points):
    return dict(video_keyframes={name: [[ms, value, 'linear'] for ms, value in points] for name in ('scale_x', 'scale_y')})


def densely(item, size, canvas=FULL_HD, step=1.):
    """The largest scale of a clip, looked at every ``step`` ms with the exporter's own sampling."""
    from twobyteasr.playback.puppet_size import side_scale
    from twobyteasr.timeline import parenting
    from twobyteasr.timeline.video_keyframes import sampled_transform
    begin, largest = item['timeline_in_ms'], 0.
    for index in range(int((item['timeline_out_ms']-begin)/step)):
        stamp = begin+index*step
        source = item['source_in_ms']+(stamp-begin)*item['playback_rate']
        placed = parenting.at(sampled_transform(item['transform'], item['effects'], source), stamp)
        largest = max(largest, side_scale(dict(effects=item['effects'], transform=placed), *size, *canvas))
    return largest


def carried(child, *parents):
    """``child`` following the first of ``parents``, which follows the next one: its ancestors are inside its transform,
    as the export has them."""
    from twobyteasr.exports.video_export import export_tracks
    from twobyteasr.timeline import parenting
    graph = graph_of('film.mkv', [*parents, child], pictures=None)
    graph['media_pool'].append(dict(asset_id='p', canonical_source='p.png', video_metadata=dict(width=3000, height=3000)))
    for item, parent in zip((child, *parents), parents):
        item['effects'][parenting.KEY] = dict(kind='clip', clip_id=parent['id'], rest={})
    return next(item for track in export_tracks(graph['video_tracks'], graph['media_pool']) for item in track['clips']
                if item['id'] == 'p')


def carried_by(parent_effects):
    return carried(bound_clip(transform=LOW), clip('parent', parent_effects))


MOVING = {
    'shown 400 lines high': lambda: bound_clip(transform=LOW),
    'growing': lambda: bound_clip(scale_keys((0, .2), (900, 1.5))),
    'largest in the middle': lambda: bound_clip(scale_keys((100, .1), (430, .9), (480, .1))),
    'a key outside the clip': lambda: bound_clip(scale_keys((500, .2), (4000, 1.4))),
    'faster': lambda: bound_clip(scale_keys((0, .2), (1900, .8)), source_out_ms=2000, playback_rate=2.),
    'elastic': lambda: bound_clip(dict(scale_keys((0, .2), (300, .6)), video_keyframe_modifiers=dict(
        scale=dict(kind='elastic', amplitude=2., frequency=3., decay=2.)))),
    'bounce': lambda: bound_clip(dict(scale_keys((0, .9), (10, .9), (200, .3)), video_keyframe_modifiers=dict(
        scale=dict(kind='bounce', gravity=4., elasticity=.9, jumps=4)))),
    'wiggle without keys': lambda: bound_clip(dict(video_keyframe_modifiers=dict(
        scale=dict(kind='wiggle', amplitude=.8, frequency=6.))), LOW),
    'loop on and on': lambda: bound_clip(dict(scale_keys((0, .2), (200, .3)), video_keyframe_modifiers=dict(
        scale=dict(kind='loop', mode='continue')))),
    'cut and enlarged': lambda: bound_clip(dict(crop=dict(left=30, right=30, top=30, bottom=30, zoom_to_fill=True)), LOW),
    'stretched': lambda: bound_clip(transform=dict(LOW, fit_mode='stretch')),
    'a parent that grows': lambda: carried_by(scale_keys((0, .5), (700, 2.))),
}


@pytest.mark.parametrize('name', MOVING)
def test_the_size_asked_is_the_largest_the_clip_is_shown_at(name):
    from twobyteasr.playback.puppet_size import export_scale
    item = MOVING[name]()
    shown = densely(item, (3000, 3000))
    asked = export_scale(item, 3000, 3000, *FULL_HD)
    assert shown < .72, 'the case leaves something to save'
    assert shown <= asked <= 1.25*shown*1.01, (shown, asked)        # the clip's end itself is no frame of it


def looping(points, mode='cycle', group='scale', **record):
    """Scale keys (or the curves ``points`` maps) that play again after the last one."""
    keyed = dict(video_keyframes=points) if isinstance(points, dict) else scale_keys(*points)
    return dict(keyed, video_keyframe_modifiers={group: dict(kind='loop', mode=mode, **record)})


def span(begin, end, source_in=None):
    """The times of a clip on the timeline; a still picture's source runs on with it."""
    start = begin if source_in is None else source_in
    return dict(timeline_in_ms=begin, timeline_out_ms=end, source_in_ms=start, source_out_ms=start+end-begin)


PULSE = (0, .2), (500, .6), (1000, .2)
TURNING = dict(rotation=[[0, 0., 'linear'], [1000, 90., 'linear']])
THIN = dict(scale_x=.1, scale_y=.35)
STRETCHED = dict(scale_x=3., scale_y=1.)
BEYOND_ITS_KEYS = {
    'the right half of a pulsing clip': lambda: bound_clip(looping(PULSE), **span(240_000, 480_000)),
    'back and forth': lambda: bound_clip(looping(PULSE[:2], 'pingpong'), **span(240_000, 480_000)),
    'a fast pulse': lambda: bound_clip(looping([(at/4, value) for at, value in PULSE]), **span(60_000, 120_000)),
    'the last keys only': lambda: bound_clip(looping(((0, .7), (900, .2), *((at+1000, value) for at, value in PULSE)), keys=3),
                                             **span(240_000, 480_000)),
    'growing and starting over': lambda: bound_clip(looping(((0, .1), (600, .12), (1000, .6))), **span(240_000, 480_000)),
    'a child under a pulsing parent': lambda: carried(bound_clip(transform=LOW, **span(10_000, 250_000, 0)),
                                                      clip('parent', looping(PULSE), **span(0, 250_000))),
    'two pulses that seldom meet': lambda: carried(
        bound_clip(looping(((0, .1), (450, .1), (500, .4), (550, .1), (1000, .1))), **span(240_000, 480_000)),
        clip('parent', looping(((0, .5), (330, .5), (385, 1.6), (440, .5), (770, .5))), **span(0, 480_000))),
    'turning under a stretched parent': lambda: carried(bound_clip(dict(video_keyframes=TURNING), THIN),
                                                        clip('parent', transform=STRETCHED)),
    'spinning under a stretched parent': lambda: carried(
        bound_clip(dict(video_keyframes=dict(rotation=[[0, 0., 'linear'], [240_000, 360.*240, 'linear']])), THIN, **span(0, 240_000)),
        clip('parent', transform=STRETCHED, **span(0, 240_000))),
    'swaying under a stretched parent': lambda: carried(
        bound_clip(dict(video_keyframe_modifiers=dict(rotation=dict(kind='wiggle', amplitude=90., frequency=2.))), THIN),
        clip('parent', transform=STRETCHED)),
}


@pytest.mark.parametrize('name', BEYOND_ITS_KEYS)
def test_the_largest_size_is_found_where_no_key_of_the_clip_is(name):
    """Keys that repeat after the last one, on the clip or a parent, and a turn that brings the longer side into the
    direction a parent stretches."""
    from twobyteasr.playback.puppet_size import export_scale
    item = BEYOND_ITS_KEYS[name]()
    shown = densely(item, (3000, 3000), step=10.)
    asked = export_scale(item, 3000, 3000, *FULL_HD)
    assert shown < .72, 'the case leaves something to save'
    assert shown <= asked <= 1.25*shown*1.03, (shown, asked)


def random_loops(seed):
    """A clip cut after its keys, alone or under one or two parents whose keys end before it starts. Half of them last a
    whole number of rounds, so evenly spaced looks would all meet the same moment of a round."""
    import random
    chance = random.Random(seed)

    def effects(low, high):
        length = chance.choice((200, 250, 400, 500, 700, 1000, 1500, chance.randrange(180, 2500)))
        times = sorted({0, length, *(chance.randrange(1, length) for _ in range(chance.randrange(4)))})
        easing = lambda: chance.choice(('linear', 'linear', 'ease-in-out', 'ease-out', 'hold'))  # noqa: E731
        curves = {name: [[at, chance.uniform(low, high), easing()] for at in times] for name in ('scale_x', 'scale_y')}
        if chance.random() < .7:
            curves['scale_y'] = [list(point) for point in curves['scale_x']]
        result = looping(curves, chance.choice(('cycle', 'pingpong')), keys=chance.choice((0, 0, 0, 2)))
        if chance.random() < .3:
            curves['rotation'] = [[0, 0., 'linear'], [chance.randrange(300, 5000), chance.uniform(90, 900), 'linear']]
            result['video_keyframe_modifiers']['rotation'] = dict(kind='loop', mode=chance.choice(('cycle', 'continue')))
        return result, length
    own, length = effects(.05, .4)
    begin = chance.randrange(3000, 20_000)
    lasting = 240*length if chance.random() < .5 else chance.randrange(800, 60_000)
    turned = dict(rotation=chance.uniform(-180, 180))
    child = bound_clip(own if chance.random() < .7 else None, dict(turned, scale_x=.2, scale_y=chance.uniform(.1, .3)),
                       **span(begin, begin+min(lasting, 120_000)))
    parents = [clip(f'parent {number}', effects(.4, 1.2)[0], dict(rotation=chance.uniform(-180, 180)), **span(0, 200_000))
               for number in range(chance.randrange(3))]
    return carried(child, *parents)


def test_random_loops_are_never_drawn_smaller_than_they_are_shown():
    from twobyteasr.playback.puppet_size import export_scale
    for seed in range(40):
        item = random_loops(seed)
        shown = densely(item, (3000, 3000), step=40.)
        assert shown <= export_scale(item, 3000, 3000, *FULL_HD), (seed, shown)


def test_a_size_that_does_not_change_is_worked_out_exactly():
    from twobyteasr.playback.puppet_size import export_scale, largest_shown, moments
    def shown(item):
        return largest_shown(item, moments(item)[0], 3000, 3000, *FULL_HD)
    assert shown(bound_clip(transform=LOW)) == pytest.approx(400/3000)
    assert export_scale(bound_clip(transform=LOW), 3000, 3000, *FULL_HD) == pytest.approx(500/3000)
    assert shown(bound_clip(scale_keys((0, .2), (900, 1.5)))) == pytest.approx(1.5*FIT)
    assert export_scale(bound_clip(), 700, 1000, *FULL_HD) == 1., 'shown at 1080 lines: larger than the picture'
    assert export_scale(bound_clip(transform=dict(scale_x=.75, scale_y=.75)), 700, 1000, *FULL_HD) == 1., 'next to nothing to save'


def test_a_layer_in_space_keeps_its_pictures_size():
    from twobyteasr.playback.puppet_size import export_scale
    from twobyteasr.timeline import layer3d
    assert export_scale(bound_clip({layer3d.KEY: dict(enabled=True)}, LOW), 3000, 3000, *FULL_HD) == 1.


def test_a_long_clip_with_many_keys_is_looked_at_a_bounded_number_of_times():
    import math
    from twobyteasr.playback import puppet_size
    hour = 3_600_000
    points = [(at, 1+.5*math.sin(at/7000)) for at in range(0, hour, 400)]
    item = bound_clip(scale_keys(*points), source_out_ms=hour, timeline_out_ms=hour)
    stamps, _meeting = puppet_size.moments(item)
    assert len(stamps) < 1200
    assert puppet_size.largest_shown(item, stamps, 3000, 3000, *FULL_HD) == pytest.approx(
        max(value for _at, value in points)*FIT, rel=1e-3)


def film_frames(graph, times, *, canvas=FULL_HD, start=0, guards=False):
    """Frames of the film painter (``keyed_frames``) at ``times``, one decoder and one size for all of them, on a
    plan that begins at ``start`` ms, as a section of a parallel export does. ``guards``: what stands in front of the
    captions instead of the picture."""
    from contextlib import closing
    from fractions import Fraction
    from tests.layer_parity import rgb_of
    from twobyteasr.exports.effect_frames import keyed_frames
    from twobyteasr.exports.video_export import export_tracks
    from copy import deepcopy
    graph = dict(graph, width=canvas[0], height=canvas[1],
                 video_tracks=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool']))
    clips = [dict(item, track_id=track['id']) for track in graph['video_tracks'] for item in track['clips']]
    plan = dict(width=canvas[0], height=canvas[1], fps=Fraction(25), start=Fraction(start, 1000), clips=clips,
                assets={asset['asset_id']: asset for asset in graph['media_pool']}, indexes={})
    indices = [round((ms-start)*25/1000) for ms in times]
    with closing(keyed_frames(plan, graph, guards, None, indices)) as frames:
        return [values(guard) if guards else rgb_of(picture) for picture, guard in frames]


@pytest.fixture(scope='module')
def stills(tmp_path_factory):
    """Pictures by size: only their size matters to a painter that reads no pixels."""
    from PIL import Image
    folder, made = tmp_path_factory.mktemp('stills'), {}

    def still(size):
        if size not in made:
            made[size] = folder/f'{size[0]}x{size[1]}.png'
            Image.new('RGBA', size, (90, 200, 90, 255)).save(made[size], compress_level=1)
        return made[size]
    return still


CASES = {
    'a large figure shown small': ((3000, 3000), dict(transform=LOW), (500, 500)),
    'a large figure that grows': ((3000, 3000), dict(effects=scale_keys((0, .2), (900, 1.5))), (2025, 2025)),
    'a figure shown at its own size': ((700, 1000), dict(transform=dict(scale_x=.95, scale_y=.95)), (700, 1000)),
}


@pytest.mark.parametrize('name', CASES)
def test_the_film_asks_for_the_size_shown_and_looks_the_same(media, stills, monkeypatch, name):
    from twobyteasr.playback import puppet_size
    size, moving, asked = CASES[name]
    movie, _ = media
    graph = graph_of(movie, [clip('v'), bound_clip(moving.get('effects'), moving.get('transform'))], pictures={'p': stills(size)})
    fake = Counting(Figure(1500))
    with installed(figure(fake)):
        small = film_frames(graph, (0, 480, 960))
        assert {seen.shape[1::-1] for seen in fake.requests} == {asked}, 'one size for the whole clip'
        monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
        fake.requests.clear()
        whole = film_frames(graph, (0, 480, 960))
        assert {seen.shape[1::-1] for seen in fake.requests} == {size}
    plain = film_frames(dict(graph, video_tracks=graph['video_tracks'][:1]), (0, 480, 960))
    for before, after, film in zip(whole, small, plain):
        assert mean_difference(before, film) > .5, 'the figure shows'
        assert mean_difference(before, after) <= LIMIT


@pytest.mark.parametrize('blur', [0, 20, 60])
@pytest.mark.parametrize('lines', [400, 100, 40])
def test_a_background_blurred_from_the_puppet_looks_the_same(media, stills, monkeypatch, lines, blur):
    """The canvas background is made from the lowest picture: a small puppet alone on the canvas fills all of it."""
    from twobyteasr.playback import puppet_size
    movie, _ = media
    item = bound_clip(transform=dict(scale_x=lines/1080, scale_y=lines/1080))
    graph = graph_of(movie, [item], pictures={'p': stills((3000, 3000))}, canvas_background=dict(mode='blur', blur=blur, dim=0))
    fake = Counting(Figure(1500))
    with installed(figure(fake)):
        small, = film_frames(graph, (480,))
        asked = fake.requests[0].shape[1]
        monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
        whole, = film_frames(graph, (480,))
    assert asked <= 1250, 'still far fewer pixels than the picture has'
    assert mean_difference(small, whole) <= LIMIT


@pytest.mark.parametrize('mode', ['color', 'blur'])
def test_a_thin_puppet_shown_small_still_has_its_background(media, stills, monkeypatch, mode):
    """``canvas_background`` takes a picture of less than 4 pixels for an adjustment layer's stand-in."""
    from twobyteasr.playback import puppet_size
    movie, _ = media
    graph = graph_of(movie, [bound_clip(transform=dict(scale_x=.1, scale_y=.1))], pictures={'p': stills((3000, 40))},
                     canvas_background=dict(mode=mode, colors=['#204080', '#c06020'], blur=60, dim=0))

    class Ramp(Figure):
        """The same at every size, which a checked figure a few rows high is not."""
        def render(self, request):
            height, width = request.pixels.shape[:2]
            drawn = np.full((height, width, 4), 255, np.uint8)
            drawn[..., 0] = 40+180*(np.arange(width)+.5)/width
            return drawn
    with installed(figure(Ramp(8))):
        small, = film_frames(graph, (480,))
        monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
        whole, = film_frames(graph, (480,))
    assert whole[0].max() > 60, 'the background shows above the picture'
    assert mean_difference(small, whole) <= LIMIT


def test_every_section_of_an_export_asks_for_the_same_size(media, stills):
    """Sections of a parallel export share one plan; the size comes from the clip, not from the frames drawn."""
    movie, _ = media
    item = bound_clip(scale_keys((0, .2), (500, .7), (900, .3)))
    graph = graph_of(movie, [clip('v'), item], pictures={'p': stills((3000, 3000))})
    fake = Counting(Figure(300))
    with installed(figure(fake)):
        film_frames(graph, (0, 40))
        film_frames(graph, (840, 880), start=800)
        film_frames(graph, (480,), start=480)
    assert {seen.shape for seen in fake.requests} == {(945, 945, 4)} and len(fake.requests) == 5


# ---------------------------------------------------------------- what keeps the picture's own size

def redaction(kind):
    from twobyteasr.media.redaction import normalize_redactions
    return dict(redactions=normalize_redactions([dict(kind=kind, color='#112233', strength=.5, start_ms=0, end_ms=10000,
                                                      keyframes=[dict(t=0, x=.1, y=.25, w=.6, h=.5)])]))


def look(tool, **settings):
    return dict(looksV1=dict(version=1, strength=1., tools={tool: settings}))


SMALLER = {
    'cut out, soft and grown': lambda: dict(object_masks=[cut('cutout', feather=12., expand=9)]),
    'blurred by a mask': lambda: dict(object_masks=[cut('blur')]),
    'mosaic by a mask': lambda: dict(object_masks=[cut('mosaic')]),
    'redaction blur': lambda: redaction('blur'),
    'chroma key': lambda: dict(chromaKey=dict(enabled=True, color='#C88238', similarity=.22, smoothness=.15)),
    'soft crop': lambda: dict(crop=dict(left=10., right=30., top=0., bottom=0., feather=20.)),
    'grade': lambda: dict(colorGradeV1=dict(version=1, saturation=-.6, contrast=.4, exposure=.3)),
    'bloom': lambda: look('bloom', threshold=.15, amount=.9),
    'colour effect': lambda: dict(fxStack=[dict(id='contrast', enabled=True)]),
    'an effect that is off': lambda: dict(fxStack=[dict(id='vhs', enabled=False)]),
}


@pytest.mark.parametrize('name', SMALLER)
def test_an_effect_that_may_work_on_the_smaller_picture_looks_the_same(media, stills, monkeypatch, name):
    from twobyteasr.playback import puppet_size
    movie, _ = media
    graph = graph_of(movie, [clip('v'), bound_clip(SMALLER[name]())], pictures={'p': stills((2000, 2000))})
    fake = Counting(Figure(1500))
    with installed(figure(fake)):
        small, = film_frames(graph, (480,))
        monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
        whole, = film_frames(graph, (480,))
    assert [seen.shape for seen in fake.requests] == [(1350, 1350, 4), (2000, 2000, 4)]
    assert np.abs(small-whole)[:, 420:1500].mean() <= LIMIT, 'over the picture itself, not only the canvas'


def test_what_counts_in_pixels_keeps_the_pictures_own_size():
    from twobyteasr.playback.puppet_size import export_scale
    from twobyteasr.timeline import layer3d
    for effects in (redaction('pixelate'), look('grain', amount=.5), look('object'), dict(fxStack=[dict(id='vhs', enabled=True)]),
                    dict(fxStack=[dict(id='contrast', enabled=True), dict(id='mosaic')]), dict(colorShadersV1=dict(any=1)),
                    dict(colorOfxFiltersV1=dict(any=1)), {layer3d.KEY: dict(enabled=True)}):
        assert export_scale(bound_clip(effects, LOW), 3000, 3000, *FULL_HD) == 1., effects
    fade = dict(start_ms=0, end_ms=200, role='in', curve='linear')
    moves = dict(fade, curve='look', look=dict(id='push'), transition_id='t')
    assert export_scale(bound_clip(transform=LOW, envelopes=[fade]), 3000, 3000, *FULL_HD) < 1., 'a plain fade moves nothing'
    assert export_scale(bound_clip(transform=LOW, envelopes=[moves]), 3000, 3000, *FULL_HD) == 1.
    off = dict(look('grain', on=False))
    assert export_scale(bound_clip(off, LOW), 3000, 3000, *FULL_HD) < 1.


def test_a_subject_in_front_of_the_captions_is_cut_at_the_smaller_size_in_the_film(media, stills, monkeypatch):
    from twobyteasr.playback import puppet_size
    movie, _ = media
    graph = graph_of(movie, [clip('v'), bound_clip(dict(object_masks=[cut('foreground', feather=12., expand=9)]))],
                     pictures={'p': stills((2000, 2000))})
    fake = Counting(Figure(1500))
    with installed(figure(fake)):
        small, = film_frames(graph, (480,), guards=True)
        monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
        whole, = film_frames(graph, (480,), guards=True)
    assert [seen.shape for seen in fake.requests] == [(1350, 1350, 4), (2000, 2000, 4)]
    assert whole[..., 3].max() == 255, 'the subject stands in front of the captions'
    assert np.abs(small-whole)[:, 420:1500].mean() <= LIMIT


# ---------------------------------------------------------------- the same three figures through the engine

def engine_puppet(width, height, body):
    """A puppet whose stage (a quarter of margin on each side) has the shape of a ``width`` x ``height`` picture
    and whose texture fits it pixel for pixel: a round figure with a checked shirt, one pin that moves."""
    import io
    from PIL import Image
    from twobyteasr.puppet import store
    from twobyteasr.puppet.document import new_document
    wide, high = round(width/1.5), round(height/1.5)
    y, x = np.mgrid[0:high, 0:wide].astype(np.float32)
    radius = np.hypot((x-wide/2)/(wide/2), (y-high/2)/(high/2))
    check = ((x*12/wide).astype(int)+(y*12/high).astype(int)) % 2
    rgba = np.stack([np.where(check, 200, 120)-60*y/high, np.where(check, 120, 80), np.where(check, 60, 160),
                     np.clip((.94-radius)*min(wide, high)/2, 0, 1)*255], -1).astype(np.uint8)
    rgba[rgba[..., 3] == 0] = 0
    buffer = io.BytesIO()
    Image.fromarray(rgba, 'RGBA').save(buffer, format='PNG', compress_level=1)
    document = new_document(puppet_id=body, name='大小对照', width=wide, height=high, texture_sha=store.put_texture(buffer.getvalue()))
    document['meshes'] = [dict(id='m0', part='p0', vertices=[], uvs=[], triangles=[],
                               generator=dict(kind='alpha_contour', threshold=128, spacing=round(high/18), simplify=2))]
    tip = wide*.7, high*.3
    document['pins'] = [dict(id='tip', mesh='m0', position=list(tip), kind='position'),
                        dict(id='base', mesh='m0', position=[wide*.4, high*.8], kind='fixed')]
    moves = {'pin:tip.x': [[0, tip[0], 'linear'], [1000, tip[0]+wide*.12, 'linear']],
             'pin:tip.y': [[0, tip[1], 'linear'], [1000, tip[1]-high*.08, 'linear']]}
    return dict(puppet=dict(id=body, doc=store.put_document(document), fps=25., keys=moves))


@pytest.mark.parametrize('name', CASES)
def test_the_engine_draws_the_size_shown_and_the_film_looks_the_same(pack, media, stills, monkeypatch, capsys, name):
    """The acceptance of the smaller request with the real engine; what one frame costs before and after is printed."""
    import time
    from twobyteasr.playback import puppet_layer, puppet_size
    size, moving, asked = CASES[name]
    movie, _ = media
    effects = dict(engine_puppet(*size, 'p-size'), **moving.get('effects', {}))
    graph = graph_of(movie, [clip('v'), clip('p', effects, moving.get('transform') or {}, asset_id='p')],
                     pictures={'p': stills(size)})
    times, sizes, original = [], [], puppet_layer.frame_bytes

    def timed(*arguments, **named):
        began = time.perf_counter()
        result = original(*arguments, **named)
        if puppet_layer.drawn(arguments[0], result):
            times.append((time.perf_counter()-began)*1000)
            sizes.append(result[0][:2])
        return result
    monkeypatch.setattr(puppet_layer, 'frame_bytes', timed)
    frames = tuple(range(0, 1000, 80))

    def drawn():
        times.clear(), sizes.clear()
        pictures = film_frames(graph, frames)
        assert len(times) == len(frames), 'the engine drew every frame'
        return pictures, float(np.median(times[1:])), set(sizes)
    small, after, shapes = drawn()
    assert shapes == {asked}
    monkeypatch.setattr(puppet_size, 'export_scale', lambda *arguments: 1.)
    whole, before, shapes = drawn()
    assert shapes == {size}
    worst = max(mean_difference(one, other) for one, other in zip(whole, small))
    with capsys.disabled():
        print(f'\n{name}: {size[0]}x{size[1]} {before:.1f} ms -> {asked[0]}x{asked[1]} {after:.1f} ms a frame, '
              f'mean difference {worst:.3f} of 255')
    assert mean_difference(whole[0], whole[-1]) > 1, 'the puppet moves'
    assert worst <= LIMIT
