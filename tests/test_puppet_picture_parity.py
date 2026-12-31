"""M1.1 acceptance (2026-12-10): a clip bound to a puppet looks the same in the paused preview, on the
playback thread, in the colour snapshot and in both export decoders; the clip's effects act on the
puppet's picture; without a renderer every output shows the still; no GPU or filter export route takes
a puppet clip.

"Drawn right" is checked against a reference: what the fake draws, baked into a PNG beforehand
(``tests/puppet_fakes.baked``) or written already moved (``shifted``), in the same project without a
puppet. "Effects on top" uses ``Stamp``: a block of colour where the effect acts must come out exactly
as if the picture had carried that block all along, and the effect must really change that block.
Shader plugins are not covered here (they need the plugin process); grade and Looks show that the
hook comes before ``color_image``.
"""
from __future__ import annotations

import logging
import os
from collections import Counter
from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication  # noqa: E402

from tests.layer_parity import (FILM_PAINTERS, all_painters, assert_same, clip, exported, exported_film,  # noqa: E402
                                graph_of, paused, playing, write_movie, write_picture)
from tests.puppet_fakes import Mirror, Stamp, Stepper, baked, binding, hooks_may_warn, installed, quiet_hooks  # noqa: E402,F401

LOGGER = 'twobyteasr.puppet.picture'
MS = 400
HALF = dict(scale_x=.5, scale_y=.5)
RED, GREEN, BLUE = (0, 0, 255, 255), (0, 255, 0, 255), (255, 0, 0, 255)      # BGRA, as Stamp takes them
CHROMA = {'chromaKey': dict(enabled=True, color='#00ff00', similarity=.32, smoothness=.1, spillSuppression=True)}


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    QApplication.instance() or QApplication([])
    folder = tmp_path_factory.mktemp('puppet-parity')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'picture.png')


def stacked(movie, picture, effects=None, **values):
    """V1 the film, V2 the picture at half size with ``effects``."""
    return graph_of(movie, [clip('v'), clip('p', effects, HALF, asset_id='p', **values)], pictures={'p': picture})


def shifted(picture, pixels):
    """A reference PNG: the test picture moved ``pixels`` to the right, wrapping round, as Stepper draws it."""
    return write_picture(picture.with_name(f'shifted-{pixels}.png'), transform=lambda rgba: np.roll(rgba, pixels, axis=1))


def mean_difference(first, second):
    return float(np.abs(first - second).mean())


def stamp_area(stamped, plain):
    """Canvas pixels where the stamped picture differs from the plain one: where the stamp shows."""
    return np.abs(stamped - plain).sum(-1) > 60


def test_mirror_agrees_in_all_four_pictures(media):
    movie, picture = media
    reference = exported(stacked(movie, baked(picture, Mirror(), MS)), MS)
    with installed(lambda purpose: Mirror()):
        pictures = all_painters(stacked(movie, picture, binding()), MS, FILM_PAINTERS)
    assert_same(dict(pictures, reference=reference))
    assert mean_difference(reference, exported(stacked(movie, picture), MS)) > 2, 'the reference shows the mirror'


def test_frame_dependent_puppet_agrees_away_from_zero(media):
    """520 ms at 25 fps is frame 13: Stepper moves the picture 100 pixels to the right."""
    movie, picture = media
    with installed(lambda purpose: Stepper()):
        pictures = all_painters(stacked(movie, picture, binding(fps=25)), 520, FILM_PAINTERS)
    reference = exported(stacked(movie, shifted(picture, 100)), 520)
    assert_same(dict(pictures, reference=reference))
    assert mean_difference(reference, exported(stacked(movie, picture), 520)) > 2, 'the reference shows the move'


def test_puppet_frame_is_the_nearest_not_the_one_before(media):
    """510 ms at 25 fps is frame 12.75: the nearest frame is 13 (100 pixels), not 12 (80 pixels)."""
    movie, picture = media
    with installed(lambda purpose: Stepper()):
        pictures = all_painters(stacked(movie, picture, binding(fps=25)), 510, FILM_PAINTERS)
    assert_same(dict(pictures, reference=exported(stacked(movie, shifted(picture, 100)), 510)))
    before = exported(stacked(movie, shifted(picture, 80)), 510)
    for name, got in pictures.items():
        assert mean_difference(got, before) > 2, (name, 'drew frame 12, the one before the source time')


def at_playhead(graph, ms):
    """``graph`` with only the clips under the playhead. The frame export hands ``effect_still`` no other
    (``resolve_frame_graph`` in ``save_project_frame``); ``layer_parity.exported`` passes the whole graph,
    and ``effect_still``'s receipts cannot take a clip the playhead is not in."""
    return dict(graph, video_tracks=[dict(track, clips=[item for item in track['clips']
                                                        if item['timeline_in_ms'] <= ms < item['timeline_out_ms']])
                                     for track in graph['video_tracks']])


def test_right_half_of_a_split_clip_uses_source_time(media):
    """Cut at 500 ms: at 760 ms the right half is at source 760 ms (frame 19, 60 pixels), not at its own
    260 ms (frame 7, 140 pixels)."""
    movie, picture = media
    graph = stacked(movie, picture, binding(fps=25), source_out_ms=500, timeline_out_ms=500)
    graph['video_tracks'][1]['clips'].append(clip('p2', binding(fps=25), HALF, asset_id='p',
                                                  source_in_ms=500, timeline_in_ms=500))
    painters = dict(FILM_PAINTERS, exported=lambda item, ms: exported(at_playhead(item, ms), ms))
    with installed(lambda purpose: Stepper()):
        pictures = all_painters(graph, 760, painters)
    assert_same(dict(pictures, reference=exported(stacked(movie, shifted(picture, 60)), 760)))
    clip_time = exported(stacked(movie, shifted(picture, 140)), 760)
    for name, got in pictures.items():
        assert mean_difference(got, clip_time) > 2, (name, 'drew the frame of the clip\'s own time')


def test_retimed_clip_uses_source_time(media):
    """Twice the speed: at 360 ms the clip is at source 720 ms (frame 18, 40 pixels), not at frame 9 (20 pixels)."""
    movie, picture = media
    graph = stacked(movie, picture, binding(fps=25), playback_rate=2., source_out_ms=2000)
    with installed(lambda purpose: Stepper()):
        pictures = all_painters(graph, 360, FILM_PAINTERS)
    assert_same(dict(pictures, reference=exported(stacked(movie, shifted(picture, 40)), 360)))
    timeline_time = exported(stacked(movie, shifted(picture, 20)), 360)
    for name, got in pictures.items():
        assert mean_difference(got, timeline_time) > 2, (name, 'drew the frame of the timeline time')


def solid_box():
    from twobyteasr.media.redaction import normalize_redactions
    return normalize_redactions([dict(kind='solid', color='#112233', start_ms=0, end_ms=10000,
                                      keyframes=[dict(t=0, x=.1, y=.25, w=.5, h=.5)])])


def crop_right():
    from twobyteasr.playback.layer_crop import DEFAULT
    return {'crop': dict(DEFAULT, right=40.)}


# name: (the effect, the stamp's colour, the stamp's box as fractions of the picture)
EFFECTS = {
    'crop': (crop_right, BLUE, (.65, .2, .92, .8)),                       # cut away: right 40 %
    'chroma': (lambda: CHROMA, GREEN, (.12, .35, .55, .6)),                # keyed out
    'redaction': (lambda: {'redactions': solid_box()}, BLUE, (.15, .3, .55, .7)),     # under a solid box
    'grade': (lambda: {'colorGradeV1': dict(version=1, saturation=-1.)}, RED, (.15, .3, .55, .6)),   # no colour left
    'look': (lambda: {'looksV1': dict(version=1, strength=1., tools=dict(print=dict(stock='silver', amount=1.)))},
             RED, (.15, .3, .55, .6)),                                     # the built-in black-and-white print
}


@pytest.mark.parametrize('name', EFFECTS)
def test_effects_apply_on_top_of_the_puppet(media, name):
    movie, picture = media
    effect, colour, box = EFFECTS[name]
    stamp = Stamp(colour, box)
    stamped = baked(picture, stamp, MS)
    with installed(lambda purpose: stamp):
        pictures = all_painters(stacked(movie, picture, dict(binding(), **effect())), MS, FILM_PAINTERS)
    reference = exported(stacked(movie, stamped, effect()), MS)
    assert_same(dict(pictures, reference=reference))
    without = exported(stacked(movie, stamped), MS)
    where = stamp_area(without, exported(stacked(movie, picture), MS))
    assert where.sum() > 300, int(where.sum())
    assert np.abs(reference - without).sum(-1)[where].mean() > 30, 'the effect changes the stamped block'
    # The block is a few per cent of the frame, so the whole-frame mean barely moves when the hook draws
    # nothing (chroma: .66 against assert_same's .35); on the block itself the gap is 31 and more.
    for painter, got in pictures.items():
        local = float(np.abs(got - reference)[where].mean())
        assert local < 3, (painter, 'differs from the reference on the stamped block', round(local, 2))


def with_mask(effects=None):
    """``effects`` plus a still rectangle cutout that keeps the left half of the picture."""
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    mask = replace(ObjectMask.new(0, Shape.box('rect', (0., 0., .5, 1.)), 5000), use='cutout')
    return dict(effects or {}, object_masks=[mask.to_dict()])


def test_object_mask_applies_on_top_of_the_puppet(media):
    """The colour snapshot draws no object masks, so it is not compared here."""
    movie, picture = media
    stamp = Stamp(BLUE, (.6, .3, .9, .7))
    stamped = baked(picture, stamp, MS)
    graph = stacked(movie, picture, with_mask(binding()))
    with installed(lambda purpose: stamp):
        pictures = dict(paused=paused(graph, MS, masked=True), playing=playing(graph, MS, masked=True),
                        exported=exported(graph, MS), exported_film=exported_film(graph, MS))
    reference = exported(stacked(movie, stamped, with_mask()), MS)
    assert_same(dict(pictures, reference=reference))
    without = exported(stacked(movie, stamped), MS)
    where = stamp_area(without, exported(stacked(movie, picture), MS))
    assert where.sum() > 300, int(where.sum())
    assert np.abs(reference - without).sum(-1)[where].mean() > 30, 'the mask removes the stamped block'


def test_unavailable_renderer_gives_the_still_everywhere(media, tmp_path, monkeypatch, caplog):
    """The default factory with an empty model folder: no core pack, so no painter. Every output shows the
    same picture as the project without a puppet, nothing raises, and each purpose says why, once per reason.
    On a slow machine the 0.5 s preview wait can run out before the factory answers 'not_installed', so a
    'timeout' is a fall-back reason too."""
    from twobyteasr import runtime_paths
    from twobyteasr.local_models import optional_components
    movie, picture = media
    (tmp_path/'models').mkdir()
    monkeypatch.setenv(runtime_paths.MODEL_ROOT_ENV, str(tmp_path/'models'))
    runtime_paths.reset_runtime_paths()
    caplog.set_level(logging.INFO, logger=LOGGER)
    try:
        assert optional_components.status('puppet-core-pack') != 'ready'
        plain = all_painters(stacked(movie, picture), MS, FILM_PAINTERS)
        with installed(None) as hook:
            hook.reset()
            bound = all_painters(stacked(movie, picture, binding()), MS, FILM_PAINTERS)
            states = {purpose: hook.lane_state(purpose) for purpose in hook.PURPOSES}
            identity = hook.renderer_identity()
    finally:
        monkeypatch.undo()
        runtime_paths.reset_runtime_paths()
    for name, got in bound.items():
        assert np.array_equal(got, plain[name]), (name, mean_difference(got, plain[name]))
    reasons = {'not_installed', 'timeout'}
    logged = Counter(record.args[:2] for record in caplog.records if record.name == LOGGER)    # (purpose, reason)
    messages = [record.getMessage() for record in caplog.records]
    assert max(logged.values(), default=0) <= 1, ('logged the same fall-back twice', messages)
    assert {reason for _purpose, reason in logged} <= reasons, ('an unexpected fall-back reason', messages)
    assert {purpose for purpose, _reason in logged} == set(states), ('a purpose did not say why', messages)
    assert states == {'preview': 'resting', 'export': 'resting'} and identity == 'none', (states, identity)


def test_gpu_and_filter_routes_never_take_a_puppet_clip(tmp_path, monkeypatch):
    """The CUDA effect route, the Vulkan/CUDA native windows and the direct FFmpeg filter layout refuse a
    clip whose only effect is a puppet, only because their key whitelists lack ``puppet``. Each check is
    called for real; the same clip without the puppet is taken, so the puppet is why it is refused.

    Both GPU routes also want the source on a fixed disk. That rule is not what this test locks, and the
    test root may sit on a network share, so the disk is answered as fixed: the CUDA route's ``_fixed_disk``
    is replaced, and for the native windows, which ask ``GetDriveTypeW`` inline, the call answers 3
    (DRIVE_FIXED). Their whitelist check comes before the disk check, so the refusal does not depend on it."""
    from twobyteasr.exports import cuda_effect_route, native_frame_windows
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    why = ("a clip bound to a puppet must go through keyed_frames (exports/effect_frames.py), the only export "
           "path that draws the puppet; keep 'puppet' out of this route's whitelist")
    source = tmp_path/'clip.mp4'
    source.write_bytes(b'not decoded: _stream_shape is replaced')
    shape = (1920, 1080, Fraction(30), 1, Fraction(60), True, (1, 1, 1, 1))      # an h264 BT.709 film, 30 s, 60 fps
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *arguments: shape)
    monkeypatch.setattr('twobyteasr.exports.chroma_siting.left_of_film', lambda *_: 1)
    monkeypatch.setattr(cuda_effect_route, '_failed', {})
    monkeypatch.setattr(cuda_effect_route, '_fixed_disk', lambda path: True)
    if os.name == 'nt':
        import ctypes
        monkeypatch.setattr(ctypes.windll.kernel32, 'GetDriveTypeW', lambda anchor: 3)
    monkeypatch.delenv(cuda_effect_route.SWITCH, raising=False)

    def graph(effects, transform=None):
        row = dict(id='clip', asset_id='asset', source_in_ms=0, source_out_ms=30000, timeline_in_ms=0,
                   timeline_out_ms=30000, playback_rate=1., enabled=True, transform=transform or {}, effects=effects)
        return dict(width=1920, height=1080, fps=60, audio_mix=[], video_tracks=[dict(id='V1', z_index=1, enabled=True, clips=[row])],
                    media_pool=[dict(asset_id='asset', canonical_source=str(source),
                                     video_metadata=dict(width=1920, height=1080, fps=60, has_video=True))])

    def job(item):
        return RenderJob(str(source), '', str(tmp_path/'out.mp4'), RenderSettings(encoder='h264_nvenc', fps=60, audio_codec='aac'),
                         video_graph=item, start_seconds=0, duration_seconds=10)

    def cuda(item):
        try:
            return cuda_effect_route.eligible(job(item), item, 'ffmpeg.exe')
        except cuda_effect_route.Unsupported as error:
            return error.code

    turned = dict(rotation=5.)              # the CUDA route needs something to draw
    assert isinstance(cuda(graph({}, turned)), dict), 'control: the CUDA route takes the clip without the puppet'
    assert cuda(graph(binding(), turned)) == 'effects', f'the CUDA effect route took a puppet clip: {why}'

    plain, bound = graph({}), graph(binding())
    assert native_frame_windows.candidate(job(plain), plain, str(source)) is not None, \
        'control: the native windows take the clip without the puppet'
    assert native_frame_windows.candidate(job(bound), bound, str(source)) is None, \
        f'the native (Vulkan/CUDA) windows took a puppet clip: {why}'

    assert direct_video_layout(plain) == dict(base=plain['video_tracks'][0]['clips'], layers=[]), \
        'control: the direct filter layout takes the clip without the puppet'
    assert direct_video_layout(bound) is None, f'the direct FFmpeg filter layout took a puppet clip: {why}'
