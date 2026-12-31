"""M1 (2026-12-10): a shape layer (``effects['contentLayer']``) in the picture outputs.

The paused preview, the playback thread, the colour snapshot and both export decoders show the drawn
picture and the clip's own effects act on it (M1-2, M1-6); pictures are kept by document, moment and
size, a failed one is never kept and is drawn again (M1-7, M1-9); the export needs the kernel; only the
CPU effect route takes such a clip and the nest digest follows the drawing (M1-8); the shape generator
places a clip carrying a drawing.

``BoxRenderer`` stands in for the kernel (``twobyte_gpu.render_shapes``) so this file checks the
plumbing without a built module: it fills each rectangle of the moment's description, no smoothing.
The kernel itself is tested in ``test_tb_vector_engine.py``; ``test_shape_layer_parity_with_kernel``
below repeats the parity check with it when the built module has ``render_shapes``.
"""
from __future__ import annotations

import json
import os
from fractions import Fraction

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PIL import Image  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import FILM_PAINTERS, all_painters, assert_same, clip, exported, graph_of, paused, write_movie  # noqa: E402
from twobyteasr.playback import content_layer  # noqa: E402
from twobyteasr.timeline import content_shapes as cs  # noqa: E402

PICTURE = 160, 120
MS = 400
HALF = dict(scale_x=.5, scale_y=.5)


class BoxRenderer:
    """Fills each ``rect`` of the description with its item's fill colour, straight BGRA."""

    def __init__(self):
        self.calls = 0
        self.fail = 0           # the next ``fail`` calls raise

    def __call__(self, text, width, height, layout):
        assert layout == 'bgra_straight'
        self.calls += 1
        if self.fail:
            self.fail -= 1
            raise RuntimeError('test: drawing failed')
        frame = json.loads(text)
        sx, sy = width / frame['size'][0], height / frame['size'][1]
        out = np.zeros((height, width, 4), np.uint8)
        for item in frame['items']:
            if item['fill'] is None:
                continue
            r, g, b, a = item['fill']['color']
            for path in item['paths']:
                if path['type'] != 'rect':
                    continue
                x0, x1 = (round((path['cx'] + side * path['w'] / 2) * sx) for side in (-1, 1))
                y0, y1 = (round((path['cy'] + side * path['h'] / 2) * sy) for side in (-1, 1))
                out[max(0, y0):max(0, y1), max(0, x0):max(0, x1)] = [round(b*255), round(g*255), round(r*255), round(a*255)]
        return out.tobytes()


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('shape-parity')
    blank = folder / 'blank.png'
    Image.new('RGBA', PICTURE, (0, 0, 0, 0)).save(blank)
    return write_movie(folder / 'pattern.mkv'), blank


@pytest.fixture
def boxes():
    renderer = BoxRenderer()
    content_layer.forget()
    content_layer.renderer = renderer
    try:
        yield renderer
    finally:
        content_layer.renderer = None
        content_layer.forget()


def drawing(*items, size=PICTURE):
    return cs.clean(dict(kind='shape', doc=dict(version=1, size=list(size), items=list(items))))


def red_box(color='#ff2010', **extra):
    return dict(id='box', paths=[dict(type='rect', cx=60, cy=50, w=80, h=60)], fill=dict(color=color), **extra)


def stacked(movie, blank, effects=None, transform=None, **values):
    """V1 the film, V2 the transparent picture with ``effects``."""
    return graph_of(movie, [clip('v'), clip('s', effects, transform, asset_id='s', **values)], pictures={'s': blank})


def test_shape_layer_agrees_in_all_painters_and_shows(media, boxes):
    movie, blank = media
    graph = stacked(movie, blank, {cs.KEY: drawing(red_box())}, HALF)
    pictures = all_painters(graph, MS, FILM_PAINTERS)
    assert_same(pictures)
    plain = exported(stacked(movie, blank, None, HALF), MS)
    shown = np.abs(pictures['exported'] - plain).sum(-1) > 60
    assert shown.sum() > 500, 'the red box is drawn'
    box = pictures['exported'][shown]
    assert np.median(box[:, 0]) > 230 and np.median(box[:, 2]) < 40, 'and it is red'


def masked():
    """A still rectangle cutout that keeps the left half of the picture (as the puppet parity test uses)."""
    from dataclasses import replace
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .5, 1.)), 5000), use='cutout')
    return {'object_masks': [mask.to_dict()]}


def cropped():
    from twobyteasr.playback.layer_crop import DEFAULT
    return {'crop': dict(DEFAULT, right=40.)}


@pytest.mark.parametrize('extra', [lambda: {'blendMode': 'multiply'}, masked, cropped], ids=['blend', 'mask', 'crop'])
def test_the_clips_effects_act_on_the_drawn_picture(media, boxes, extra):
    movie, blank = media
    base = {cs.KEY: drawing(red_box())}
    turned = dict(HALF, rotation=10.)
    graph = stacked(movie, blank, dict(base, **extra()), turned)
    if 'object_masks' in extra():                   # masks: the mask scenes; the colour snapshot draws none
        from tests.layer_parity import exported_film, playing
        pictures = dict(paused=paused(graph, MS, masked=True), playing=playing(graph, MS, masked=True),
                        exported=exported(graph, MS), exported_film=exported_film(graph, MS))
    else:
        pictures = all_painters(graph, MS, FILM_PAINTERS)
    assert_same(pictures)
    without = exported(stacked(movie, blank, base, turned), MS)
    assert np.abs(pictures['exported'] - without).mean() > .1, 'the effect changes the drawn picture'


def test_an_animated_layer_agrees_at_one_moment_and_changes_with_time(media, boxes):
    movie, blank = media
    moving = drawing(red_box(keys={'fill.opacity': [[0, 0., 'linear'], [800, 1., 'linear']]}))
    graph = stacked(movie, blank, {cs.KEY: moving}, HALF)
    pictures = all_painters(graph, MS, FILM_PAINTERS)
    assert_same(pictures)
    assert np.abs(paused(graph, 80) - paused(graph, 720)).mean() > .5, 'the paused preview follows the playhead'


def test_pictures_are_kept_by_document_moment_and_size(boxes):
    effects = {cs.KEY: drawing(red_box())}
    source = QImage(*PICTURE, QImage.Format.Format_ARGB32)
    source.fill(0)
    first = content_layer.layer_picture(source, effects, 0)
    again = content_layer.layer_picture(source, dict(effects), 900)
    assert again is first and boxes.calls == 1, 'a still layer is drawn once'
    edited = {cs.KEY: drawing(red_box('#00ff00'))}
    assert content_layer.layer_picture(source, edited, 0) is not first and boxes.calls == 2
    undone = {cs.KEY: json.loads(json.dumps(effects[cs.KEY]))}      # what undo puts back: an equal, new value
    assert content_layer.layer_picture(source, undone, 0) is first and boxes.calls == 2, 'undo finds the old picture'
    small = QImage(80, 60, QImage.Format.Format_ARGB32)
    assert content_layer.layer_picture(small, effects, 0).size() == small.size() and boxes.calls == 3
    assert content_layer.frame_key(effects, 0) == content_layer.frame_key(undone, 123)
    assert content_layer.frame_key({}, 0) is None and content_layer.frame_key({cs.KEY: {'kind': 'shape'}}, 0) == ('invalid',)


def test_a_failed_picture_is_never_kept_and_is_drawn_again(boxes):
    effects = {cs.KEY: drawing(red_box())}
    source = QImage(*PICTURE, QImage.Format.Format_ARGB32)
    source.fill(0)
    boxes.fail = 1
    assert content_layer.layer_picture(source, effects, 0) is source, 'the decoded picture stays'
    failed = content_layer.frame_key(effects, 0)
    assert failed[0] == 'failed'
    assert content_layer.cache_key(None, effects, 0) is not None and content_layer.cache_key(None, effects, 0) != (None, failed)
    drawn = content_layer.layer_picture(source, effects, 0)
    assert drawn is not source and boxes.calls == 2, 'the next look draws again'
    assert content_layer.frame_key(effects, 0)[0] != 'failed'
    assert content_layer.cache_key('puppet-key', effects, 0) == ('puppet-key', content_layer.frame_key(effects, 0))


def test_the_export_stops_when_the_kernel_is_missing(monkeypatch):
    content_layer.forget()
    monkeypatch.setattr(content_layer, 'renderer', None)
    monkeypatch.setattr(content_layer, 'module', lambda *_: None)
    effects = {cs.KEY: drawing(red_box())}
    result = ((PICTURE[0], PICTURE[1], bytes(PICTURE[0] * PICTURE[1] * 4)), dict(source_opaque=True))
    with pytest.raises(content_layer.Unavailable, match='动效内核'):
        content_layer.frame_bytes(result, effects, 0.)
    source = QImage(*PICTURE, QImage.Format.Format_ARGB32)
    assert content_layer.layer_picture(source, effects, 0) is source, 'the preview keeps the decoded picture'
    assert not content_layer.available()
    assert content_layer.frame_bytes(result, {}, 0.) is result


def test_export_frame_bytes_carry_the_drawn_picture(boxes):
    effects = {cs.KEY: drawing(red_box())}
    result = ((PICTURE[0], PICTURE[1], bytes(PICTURE[0] * PICTURE[1] * 4)), dict(source_opaque=True, exclusive_bgra=True))
    (width, height, data), receipt = content_layer.frame_bytes(result, effects, 0.)
    assert (width, height) == PICTURE and not receipt['source_opaque'] and not receipt['exclusive_bgra']
    pixels = np.frombuffer(data, np.uint8).reshape(height, width, 4)
    assert tuple(pixels[50, 60]) == (16, 32, 255, 255) and tuple(pixels[5, 5]) == (0, 0, 0, 0)


def test_only_the_cpu_effect_route_takes_a_shape_clip(tmp_path, monkeypatch):
    """Like the puppet: the CUDA effect route, the native windows and the direct filter layout refuse a
    clip whose only effect is a drawing, because their key whitelists lack ``contentLayer``; the
    effect stream's key list has it, so the export goes through ``keyed_frames``."""
    from twobyteasr.exports import cuda_effect_route, native_frame_windows
    from twobyteasr.exports.effect_stream import has_video_effects
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    why = ("a shape layer is drawn only by keyed_frames (exports/effect_frames.py); keep 'contentLayer' out "
           "of this route's whitelist")
    source = tmp_path / 'clip.mp4'
    source.write_bytes(b'not decoded: _stream_shape is replaced')
    shape = (1920, 1080, Fraction(30), 1, Fraction(60), True, (1, 1, 1, 1))
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *arguments: shape)
    monkeypatch.setattr('twobyteasr.exports.chroma_siting.left_of_film', lambda *_: 1)
    monkeypatch.setattr(cuda_effect_route, '_failed', {})
    monkeypatch.setattr(cuda_effect_route, '_fixed_disk', lambda path: True)
    if os.name == 'nt':
        import ctypes
        monkeypatch.setattr(ctypes.windll.kernel32, 'GetDriveTypeW', lambda anchor: 3)
    monkeypatch.delenv(cuda_effect_route.SWITCH, raising=False)
    drawn = {cs.KEY: drawing(red_box(), size=(1920, 1080))}

    def graph(effects, transform=None):
        row = dict(id='clip', asset_id='asset', source_in_ms=0, source_out_ms=30000, timeline_in_ms=0,
                   timeline_out_ms=30000, playback_rate=1., enabled=True, transform=transform or {}, effects=effects)
        return dict(width=1920, height=1080, fps=60, audio_mix=[], video_tracks=[dict(id='V1', z_index=1, enabled=True, clips=[row])],
                    media_pool=[dict(asset_id='asset', canonical_source=str(source),
                                     video_metadata=dict(width=1920, height=1080, fps=60, has_video=True))])

    def job(item):
        return RenderJob(str(source), '', str(tmp_path / 'out.mp4'), RenderSettings(encoder='h264_nvenc', fps=60, audio_codec='aac'),
                         video_graph=item, start_seconds=0, duration_seconds=10)

    def cuda(item):
        try:
            return cuda_effect_route.eligible(job(item), item, 'ffmpeg.exe')
        except cuda_effect_route.Unsupported as error:
            return error.code

    turned = dict(rotation=5.)
    assert isinstance(cuda(graph({}, turned)), dict), 'control: the CUDA route takes the clip without the drawing'
    assert cuda(graph(drawn, turned)) == 'effects', f'the CUDA effect route took a shape clip: {why}'
    plain, shaped = graph({}), graph(drawn)
    assert native_frame_windows.candidate(job(plain), plain, str(source)) is not None
    assert native_frame_windows.candidate(job(shaped), shaped, str(source)) is None, f'the native windows took a shape clip: {why}'
    assert direct_video_layout(plain) is not None
    assert direct_video_layout(shaped) is None, f'the direct FFmpeg filter layout took a shape clip: {why}'
    assert not has_video_effects(plain) and has_video_effects(shaped)


def test_the_nest_digest_follows_the_drawing_and_the_kernel(media, boxes):
    from twobyteasr.exports.nested_render import _digest
    movie, blank = media
    one = stacked(movie, blank, {cs.KEY: drawing(red_box())})
    two = stacked(movie, blank, {cs.KEY: drawing(red_box('#00ff00'))})
    plain = stacked(movie, blank, None)
    assert len({_digest(one), _digest(two), _digest(plain)}) == 3
    assert _digest(one) == _digest(stacked(movie, blank, {cs.KEY: drawing(red_box())}))
    with_test_renderer = _digest(one)
    content_layer.renderer = None
    assert _digest(one) != with_test_renderer, 'what draws the shapes is part of the digest'


def test_the_shape_generator_places_a_clip_carrying_a_drawing(tmp_path):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    QApplication.instance() or QApplication([])
    (tmp_path / 'main.mp4').write_bytes(b'x')
    project = SubtitleProject(media=StudioMedia(path=str(tmp_path / 'main.mp4'), display_name='main.mp4', duration_ms=30_000,
                                                fingerprint='main', width=640, height=360), cues=[StudioCue('cue', 0, 1_000, '你好')])
    project.validate()
    adjustment = GeneratorSpec('adjustment', width=640, height=360).asset(tmp_path)
    assert 'shape' not in adjustment.video_metadata['generator'], 'other kinds keep their descriptors'
    with pytest.raises(ValueError):
        GeneratorSpec('matte', shape='rect')
    stack = QUndoStack()
    stack.push(CreateGeneratorCommand(project, GeneratorSpec('shape', width=640, height=360, shape='ellipse'), 2_000, '',
                                      directory=tmp_path))
    placed = [(track, item) for track in project.video_tracks for item in track.clips if cs.KEY in item.effects]
    assert len(placed) == 1
    layer = cs.layer_of(placed[0][1].effects)
    assert layer['doc']['size'] == [640., 360.] and layer['doc']['items'][0]['paths'][0]['type'] == 'ellipse'
    assert 'fxLayer' not in placed[0][1].effects
    asset = next(a for a in project.media_pool if a.asset_id == placed[0][1].asset_id)
    assert asset.display_name == '形状图层' and asset.video_metadata['generator']['shape'] == 'ellipse'
    from twobyteasr.studio.media_pool_view import asset_kind
    assert asset_kind(asset) == 'shape'
    stack.undo()
    assert not any(cs.KEY in item.effects for track in project.video_tracks for item in track.clips)


def test_shape_layer_parity_with_kernel(media):
    """The same parity check with the real kernel (anti-aliased edges, so a looser per-pixel bound)."""
    if content_layer.module() is None:
        pytest.skip('the built twobyte_gpu has no render_shapes yet (python -X utf8 scripts/build_native_engine.py)')
    content_layer.forget()
    movie, blank = media
    ring = dict(paths=[dict(type='ellipse', cx=80, cy=60, rx=50, ry=40), dict(type='ellipse', cx=80, cy=60, rx=25, ry=20)],
                fill=dict(color='#2080ff', rule='evenodd'), stroke=dict(on=True, width=4, color='#ffffff'))
    graph = stacked(movie, blank, {cs.KEY: drawing(red_box(), ring)}, dict(HALF, rotation=-8.))
    pictures = all_painters(graph, MS, FILM_PAINTERS)
    assert_same(pictures)
