"""Still pictures in the four-painter parity harness (``tests/layer_parity.py``) and the fake puppet
renderers (``tests/puppet_fakes.py``) the puppet hook tests compare against.

No renderer is installed here, so these tests do not need ``twobyteasr.puppet.picture``.
"""
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

from tests.layer_parity import (FILM_PAINTERS, FPS, SIZE, all_painters, assert_same, clip, exported, graph_of,
                                paused, playing, preview_layers, write_movie, write_picture)
from tests.puppet_fakes import Counting, Hanging, Mirror, Raising, Stamp, Stepper, WrongSize, baked, binding


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('pictures')
    return write_movie(folder/'pattern.mkv'), write_picture(folder/'picture.png')


def rgba_of(path):
    with Image.open(path) as image:
        return np.asarray(image.convert('RGBA'))


def with_picture(movie, picture, transform=None):
    return graph_of(movie, [clip('v'), clip('p', asset_id='p', transform=transform)], pictures={'p': picture})


def test_movie_graphs_are_unchanged(media):
    from twobyteasr.exports.timeline_media import TIME_CONTRACT
    movie, _ = media
    graph = graph_of(movie, [clip('v')])
    assert graph == dict(media_time_contract=TIME_CONTRACT, width=SIZE[0], height=SIZE[1], duration_ms=1000, fps=FPS,
                         audio_mix=[], media_pool=[dict(asset_id='a', canonical_source=str(movie),
                                                        video_metadata=dict(width=SIZE[0], height=SIZE[1], fps=FPS))],
                         video_tracks=[dict(id='V1', z_index=1, enabled=True, clips=[clip('v')])])
    layer, = preview_layers(graph, 400)
    assert 'one_frame' not in layer
    assert layer['fps'] == FPS and (layer['source_w'], layer['source_h']) == SIZE and layer['source_ms'] == 400


def test_picture_layer_is_one_frame_with_its_own_size(media):
    movie, picture = media
    graph = with_picture(movie, picture)
    assert graph['media_pool'][1] == dict(asset_id='p', canonical_source=str(picture), duration_ms=5000,
                                          video_metadata=dict(width=160, height=120, fps=30., has_video=True))
    film, still = preview_layers(graph, 400)
    assert 'one_frame' not in film and film['fps'] == FPS
    assert still['one_frame'] is True
    assert (still['source_w'], still['source_h']) == (160, 120) and still['fps'] == 30.0
    assert still['source_path'] == str(picture) and still['source_ms'] == 400


def test_picture_layers_agree_without_puppet(media):
    movie, picture = media
    pictures = all_painters(with_picture(movie, picture, dict(scale_x=.5, scale_y=.5)), 400, FILM_PAINTERS)
    assert set(pictures) == {'paused', 'playing', 'snapshot', 'exported', 'exported_film'}
    assert_same(pictures)
    assert np.abs(pictures['exported']-exported(graph_of(movie, [clip('v')]), 400)).mean() > 2, 'the picture is not drawn'


def test_masked_painters_match_plain_without_masks(media):
    movie, picture = media
    graph = with_picture(movie, picture, dict(scale_x=.5, scale_y=.5))
    for paint in (paused, playing):
        difference = np.abs(paint(graph, 400, masked=True)-paint(graph, 400))
        assert difference.mean() <= .35, (paint.__name__, float(difference.mean()))


def request(pixels, frame=13, fps=25.):
    return SimpleNamespace(binding=binding(fps=fps)['puppet'], frame=frame, fps=fps, time_ms=frame*1000/fps,
                           pixels=pixels, purpose='preview')


def test_fakes_are_pure(media, tmp_path):
    from twobyteasr.puppet.clip_binding import binding as bound_puppet
    _, picture = media
    original = np.ascontiguousarray(rgba_of(picture)[..., [2, 1, 0, 3]])      # BGRA, as the hook hands it over
    pixels = original.copy()
    pixels.flags.writeable = False
    asked = request(pixels)
    stamped = original.copy()
    stamped[60:120, 40:80] = (0, 0, 255, 255)
    for fake, expected in ((Mirror(), original[:, ::-1]), (Stepper(), np.roll(original, 100, axis=1)),
                           (Stamp((0, 0, 255, 255), box=(.25, .5, .5, 1.)), stamped)):
        result = fake.render(asked)
        assert result is not pixels and result.dtype == np.uint8 and result.shape == pixels.shape, fake.identity
        assert np.array_equal(result, expected), fake.identity
    assert np.array_equal(pixels, original)
    assert np.array_equal(Stepper().render(request(pixels, frame=8)), original)        # a whole turn
    assert bound_puppet(binding(fps=25)) == dict(binding(fps=25)['puppet'], fps=25.0)
    assert 'fps' not in binding()['puppet'] and bound_puppet(binding()) is not None

    mirrored = write_picture(tmp_path/'mirrored.png', transform=lambda rgba: rgba[:, ::-1])
    assert np.array_equal(rgba_of(baked(picture, Mirror(), 0)), rgba_of(mirrored))
    stepped = baked(picture, Stepper(), 520, fps=25.)                           # frame 13: 100 pixels right
    assert np.array_equal(rgba_of(stepped), np.roll(rgba_of(picture), 100, axis=1))
    assert stepped != picture and np.array_equal(rgba_of(picture), original[..., [2, 1, 0, 3]])


def test_counting_and_failing_fakes(media):
    _, picture = media
    pixels = np.ascontiguousarray(rgba_of(picture)[..., [2, 1, 0, 3]])
    counted = Counting(Mirror())
    assert counted.identity == Mirror.identity
    assert np.array_equal(counted.render(request(pixels)), pixels[:, ::-1])
    seen, = counted.requests
    assert (seen.frame, seen.time_ms, seen.purpose, seen.shape) == (13, 520., 'preview', (120, 160, 4))
    assert seen.thread == 'MainThread'
    with pytest.raises(RuntimeError):
        Raising().render(request(pixels))
    assert WrongSize().render(request(pixels)).shape == (120, 80, 4)
    hanging = Hanging()
    hanging.release.set()
    assert hanging.render(request(pixels)) is None
