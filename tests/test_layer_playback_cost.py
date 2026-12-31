"""A mask, a cutout or a picture above the film costs its work once, not once per film frame (2026-12-23).

User: 「抠出图层落到新轨道后工作台变卡，套用对象蒙版后也卡」. The counts below do not depend on how busy
the computer is: pictures drawn, masks worked out, pictures given to the player, plans built.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import threading
import time
from dataclasses import replace
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image, ImageFilter
from PySide6.QtGui import QImage

from twobyteasr.playback import video_composition_worker as vcw
from twobyteasr.playback.video_decode_pipe import PipeFrame
from twobyteasr.timeline import object_masks as om

W, H = 192, 108


def figure(width=W, height=H, dx=0.):
    rows, columns = np.ogrid[:height, :width]
    x, y = columns/width-.5-dx, rows/height-.5
    return (np.clip((1-(x/.2)**2-(y/.35)**2)*4+.4, 0, 1)*255).astype(np.uint8)


def pixels(seed, width=W, height=H, alpha=255):
    data = np.random.default_rng(seed).integers(0, 256, (height, width, 4), np.uint8)
    data[:, :, 3] = alpha
    return data


def packed(data, pts=0, path='p', opaque=False):
    height, width = data.shape[:2]
    return PipeFrame(1, 1, path, pts, pts, width, height, memoryview(data.tobytes()), opaque=opaque)


def still_layer(clip, mask=None, **more):
    effects = dict(more.pop('effects', {}))
    if mask is not None:
        effects['object_masks'] = [mask.to_dict()]
    return dict(clip_id=clip, path=clip, generation=1, decode_epoch=1, source_ms=0, one_frame=True, source_w=W, source_h=H,
                transform=more.pop('transform', {}), effects=effects, **more)


def film_layer(**more):
    return dict(clip_id='film', path='film', generation=1, decode_epoch=1, source_ms=0, source_w=W, source_h=H,
                transform={}, effects=more.pop('effects', {}), **more)


class Player:
    """A worker, and what the player was given."""

    def __init__(self, kind=None):
        from twobyteasr.studio.object_mask_ui import MaskFrameWorker
        self.given, self.arrived = [], threading.Condition()
        self.worker = (kind or MaskFrameWorker)(self.take)

    def take(self, image, rect, context):
        with self.arrived:
            self.given.append((QImage(image), rect, dict(context)))
            self.arrived.notify_all()

    def wait(self, count, seconds=3.):
        with self.arrived:
            assert self.arrived.wait_for(lambda: len(self.given) >= count, seconds), (len(self.given), count)

    def close(self):
        self.worker.close()
        self.worker.thread.join(2)


@pytest.fixture
def player():
    player = Player()
    yield player
    player.close()


def composition(layers, base=False, size=(W, H), **more):
    return dict(size=size, display_rect=(0, 0, *size), base=base, project_ms=0, layers=layers, **more)


def cutout():
    return replace(om.ObjectMask.new(0, om.Shape.bitmap(figure()), 3_600_000), use='cutout', feather=1.5)


def ticking_clock():
    """The film's clock as the worker reads it, running in real time."""
    began = time.perf_counter()
    return SimpleNamespace(generation=1, _paused=False, _presentation_held=False, _playback_rate=1.,
                           precise_presentation_ms=lambda: (time.perf_counter()-began)*1000)


@pytest.mark.parametrize('pictures', [1, 2])
def test_a_still_above_the_film_is_drawn_once_however_many_frames_the_film_has(player, monkeypatch, pictures):
    """The film's own clock asks for a picture per frame. Before: each one was drawn, copied and uploaded again."""
    from twobyteasr.studio import object_mask_ui
    masked, regions = [], []
    monkeypatch.setattr(object_mask_ui, '_picture', lambda *a, _f=object_mask_ui._picture, **k: masked.append(1) or _f(*a, **k))
    monkeypatch.setattr(om, '_region', lambda *a, _f=om._region, **k: regions.append(1) or _f(*a, **k))
    om._static_region.cache_clear()
    layers = [still_layer(f'cut{n}', cutout(), timeline_in_ms=0, timeline_out_ms=60_000) for n in range(pictures)]
    player.worker.configure(composition(layers, still_clock=(ticking_clock(), 1, 60., 60_000)))
    for n in range(pictures):
        player.worker.receive(f'cut{n}', packed(pixels(n), path=f'cut{n}'))
    player.wait(12)
    keys = {image.cacheKey() for image, _, context in player.given if len(context['layers']) == pictures}
    assert len(keys) == 1                                       # one picture object: the player's thread uploads it once
    assert len(masked) == pictures and len(regions) == 1        # the mask once per picture, its alpha once for all
    assert player.worker.still_count >= 8 and player.worker.replay.bytes == 0


@pytest.mark.parametrize('change', ['transform', 'mask', 'size', 'frame'])
def test_a_still_is_drawn_again_when_something_it_is_made_of_changes(player, change):
    mask, clock = cutout(), ticking_clock()
    layer = still_layer('cut', mask, timeline_in_ms=0, timeline_out_ms=60_000)
    state = composition([layer], still_clock=(clock, 1, 60., 60_000))
    player.worker.configure(state)
    player.worker.receive('cut', packed(pixels(1), path='cut'))
    player.wait(3)
    before = player.given[-1][0]
    if change == 'transform':
        state = dict(state, layers=[dict(layer, transform=dict(scale_x=1.7, scale_y=1.7))])
    elif change == 'mask':
        state = dict(state, layers=[dict(layer, effects=dict(object_masks=[replace(mask, feather=6.).to_dict()]))])
    elif change == 'size':
        state = dict(state, size=(W*2, H*2), display_rect=(0, 0, W*2, H*2))
    else:
        state = dict(state, layers=[dict(layer, generation=2)])
    player.worker.configure(state)
    if change == 'frame':
        player.worker.receive('cut', replace(packed(pixels(2), path='cut'), generation=2))
    seen = len(player.given)
    player.wait(seen+6)
    after, rect, _ = player.given[-1]
    assert after.cacheKey() != before.cacheKey() or change == 'size' and rect.width() == 2*W


def reference(layers, frames, base, monkeypatch, size=(W, H)):
    """The same picture with every layer drawn from its source, as it always was."""
    from twobyteasr.studio.object_mask_ui import MaskFrameWorker
    with monkeypatch.context() as patch:
        patch.setattr(vcw, 'still_key', lambda *a: None)
        other = Player(MaskFrameWorker)
        try:
            other.worker.configure(composition(layers, base=base, size=size))
            with other.worker.condition:
                other.worker.frames = dict(frames)
                other.worker.dirty = True
                other.worker.condition.notify()
            other.wait(1)
            return array(other.given[-1][0])
        finally:
            other.close()


def array(image):
    image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*4].astype(int)


def test_stills_over_a_running_film_are_placed_once_and_look_the_same(player, monkeypatch):
    """The film changes with every frame; the cutout and the turned picture above it are only laid on."""
    from twobyteasr.studio import object_mask_ui
    logo = still_layer('logo', transform=dict(scale_x=.4, scale_y=.4, position_x=.8, position_y=.3, rotation=17., opacity=.6))
    layers = [film_layer(), still_layer('cut', cutout(), transform=dict(scale_x=.9, scale_y=.9)), logo]
    own = np.dstack((pixels(8)[:, :, :3], figure()))
    parts = dict(cut=packed(pixels(7), path='cut'), logo=packed(own, path='logo'))
    # The expected pictures first: they are drawn with the still layers taken for moving ones.
    films = [packed(pixels(20+n), pts=n*16, path='film', opaque=True) for n in range(6)]
    expected = reference(layers, dict(parts, film=films[-1]), True, monkeypatch)
    masked = []
    monkeypatch.setattr(object_mask_ui, '_picture', lambda *a, _f=object_mask_ui._picture, **k: masked.append(1) or _f(*a, **k))
    player.worker.configure(composition(layers, base=True))
    for clip, frame in parts.items():
        player.worker.receive(clip, frame)
    for n, film in enumerate(films):
        player.worker.receive('film', film)
        with player.arrived:
            assert player.arrived.wait_for(lambda: any(
                row['pts_ms'] == n*16 for _, _, context in player.given for row in context['layers'] if row['clip_id'] == 'film'), 3)
    assert player.worker.placed.drawn == 2 and len(masked) == 1
    difference = np.abs(array(player.given[-1][0])-expected)
    assert difference.max() <= 1, difference.max()
    assert 0 < player.worker.placed.bytes <= vcw.PLACED_BYTES
    assert player.worker.replay.bytes == 0                      # cheap to draw: neither hashed nor kept


def test_a_moving_layer_is_not_kept_and_the_room_for_stills_is_bounded():
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform
    store = vcw.PlacedStills(limit=40_000)
    picture = QImage(100, 100, QImage.Format_ARGB32)
    picture.fill(0xff336699)
    for step in range(5):                                       # another place each time
        assert store.get('moving', ('at', step), (200, 200)) is None and not store.wanted('moving')
    for clip in ('a', 'b'):
        assert store.get(clip, 'same', (200, 200)) is None
        assert store.get(clip, 'same', (200, 200)) is None and store.wanted(clip)
        store.draw(clip, picture, QRectF(0, 0, 90, 90), QTransform(), (200, 200))
    assert store.drawn == 1 and store.bytes <= 40_000           # there is room for one of the two
    store.keep({'a': 'same'})
    assert set(store.entries) == {'a'}
    store.keep({})
    assert store.bytes == 0


def test_the_film_stays_with_the_player_under_a_cutout_and_more_pictures(monkeypatch):
    """One more picture beside a cutout made the app decode and paint the whole film for every frame."""
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio.object_mask_ui import MaskCompositionScene
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    scene = MaskCompositionScene(owner)
    scene._paused = False
    film = dict(film_layer(), mask_forced_base=True, transition_active=True)
    above = [still_layer('cut', cutout()), still_layer('logo'), still_layer('more')]
    for count in (1, 2, 3):
        assert scene._raster_plan([film, *above[:count]], film)[0] is False
    masked = replace(cutout(), use='blur')
    own = dict(film, effects=dict(object_masks=[masked.to_dict()]))
    assert scene._raster_plan([own, *above], own)[0] is True                     # its own pixels change
    blended = dict(above[1], effects=dict(blendMode='multiply'))
    assert scene._raster_plan([film, above[0], blended], film)[0] is True        # needs the film under it
    fading = dict(above[1], transition_active=True)
    assert scene._raster_plan([film, above[0], fading], film)[0] is True
    owner.deleteLater()
    app.processEvents()


def test_the_key_of_a_kept_picture_reads_the_contours_of_a_mask_once(monkeypatch):
    from twobyteasr.playback import frame_replay
    dumped = []
    monkeypatch.setattr(frame_replay.json, 'dumps', lambda value, _f=frame_replay.json.dumps, **k: dumped.append(len(_f(value, **k))) or _f(value, **k))
    keys = tuple(om.Key(ms, om.Shape.bitmap(figure(dx=ms/10_000)), manual=ms == 0) for ms in range(0, 2000, 100))
    records = [replace(cutout(), use='mosaic', keys=keys).to_dict()]
    ring = frame_replay.FrameReplay()

    def key(pts, records):
        layer = dict(film_layer(), effects=dict(object_masks=records), transition_fx=dict(effects=dict(object_masks=records)))
        frame = packed(pixels(3), pts=pts)
        return ring.key(composition([layer, layer], base=True), [(layer, frame), (layer, frame)], pts)
    found = {key(pts, records) for pts in range(0, 160, 16)}
    assert len(found) == 10 and None not in found
    assert sum(size > 3000 for size in dumped) == 1             # the contours, once for ten pictures
    assert key(0, records) in found
    moved = [dict(records[0], feather=9.)]
    assert key(0, moved) not in found                           # an edit replaces the list: another key


@pytest.mark.parametrize('radius', [1, 2, 7, 16, 43, 80])
@pytest.mark.parametrize('shape', [(61, 83), (61, 83, 3), (200, 40, 4)])
def test_the_fast_box_blur_is_pillows_to_the_bit(radius, shape):
    data = np.random.default_rng(radius).integers(0, 256, shape, np.uint8)
    data[:, :shape[1]//2] = data[:, :shape[1]//2] // 200 * 255
    expected = np.asarray(Image.fromarray(data).filter(ImageFilter.BoxBlur(radius)))
    np.testing.assert_array_equal(om.box_blur(data, radius), expected)


def test_contour_distances_are_scipys_exact_ones():
    from scipy.ndimage import distance_transform_edt
    for solid in (figure(700, 500) > 127, np.random.default_rng(4).random((300, 500)) > .02, figure(1500, 900) > 127):
        solid = np.pad(solid, 1)
        np.testing.assert_array_equal(om._edge_distance(solid), distance_transform_edt(solid))
        np.testing.assert_array_equal(om._edge_distance(~solid), distance_transform_edt(~solid))


def test_a_large_cutout_keeps_its_own_resolution_after_an_in_between_frame():
    """The distance field shrank the shared crop: a key frame of a 4K mask was soft once a frame between keys had been drawn."""
    wide = om.Shape.bitmap(np.pad(np.full((20, 1700), 255, np.uint8), 2))
    om._alpha_crop.cache_clear()
    om._distance_crop.cache_clear()
    size = om._alpha_crop(wide).size
    assert size[0] > 1536
    om._distance_crop(wide)
    assert om._alpha_crop(wide).size == size


def test_edge_colours_are_cleaned_as_before():
    def old(rgb, alpha):
        soft, core = (alpha > 0) & (alpha < 255), alpha >= 240
        average = lambda plane: np.asarray(Image.fromarray(plane).filter(ImageFilter.BoxBlur(2)))  # noqa: E731
        weight = average(core.astype(np.uint8)*255)[soft].astype(np.float32)
        mix = (1-alpha[soft].astype(np.float32)/255)*np.minimum(1, weight/48)
        output = rgb.copy()
        for i in range(3):
            channel = rgb[:, :, i]
            near = average(np.where(core, channel, 0).astype(np.uint8))[soft]*(255/np.maximum(1, weight))
            output[:, :, i][soft] = np.clip(np.rint(channel[soft]*(1-mix)+near*mix), 0, 255)
        return output
    rgb, alpha = pixels(5, 300, 200)[:, :, :3], figure(300, 200)
    np.testing.assert_array_equal(om.decontaminate_edge(rgb, alpha), old(rgb, alpha))
    solid = np.full_like(alpha, 255)
    assert om.decontaminate_edge(rgb, solid) is rgb


def test_the_first_look_at_an_added_file_does_not_reset_playback(monkeypatch):
    """About three seconds after a cutout or a picture was added the plan was rebuilt and the player seeked, also while playing."""
    from twobyteasr.playback import playback_plan
    from twobyteasr.studio import studio_media_availability as availability
    resets = []
    monkeypatch.setattr(playback_plan, 'invalidate_playback_plan', lambda project, reason: resets.append(reason))
    film = SimpleNamespace(asset_id='f', canonical_source='film.mp4', offline=False, relink_state='linked')
    added = SimpleNamespace(asset_id='c', canonical_source='cut.mkv', offline=False, relink_state='linked')
    seen = dict(status='available', signature=[1, 2], identity=dict(has_video=True))
    project = SimpleNamespace(media_pool=[film, added], _media_availability={'film.mp4': dict(seen)})
    page = SimpleNamespace(project=project, media_pool_panel=SimpleNamespace(refresh=lambda: None),
                           timeline=SimpleNamespace(playhead_ms=0), _sync_multitrack_preview_at=lambda ms: None,
                           ensure_active_subtitle_renderer=lambda **k: None, _studio_trace=lambda *a, **k: None)
    owner = SimpleNamespace(page=page, refresh=lambda **k: None, banner=SimpleNamespace(isVisible=lambda: False))
    apply = lambda rows: availability.StudioMediaAvailability.apply(owner, project, tuple(rows), rows)  # noqa: E731
    apply({'cut.mkv': dict(seen, signature=[3, 4])})
    assert resets == [] and 'cut.mkv' in project._media_availability
    apply({'cut.mkv': dict(seen, signature=[5, 6])})            # another file under the same name
    assert resets == ['media_availability']
    lost = SimpleNamespace(asset_id='x', canonical_source='lost.png', offline=False, relink_state='linked')
    project.media_pool.append(lost)
    apply({'lost.png': dict(status='offline', reason='missing')})
    assert lost.offline and len(resets) == 1
    apply({'lost.png': dict(seen, signature=[7, 8])})           # it came back: the player has to take it up
    assert len(resets) == 2 and not lost.offline
