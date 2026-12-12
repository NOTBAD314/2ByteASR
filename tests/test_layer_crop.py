"""Premiere-style crop: values, pixels in all four painters, and the export routes it must leave."""
import numpy as np
import pytest
from PySide6.QtCore import QRectF
from PySide6.QtGui import QImage

from twobyteasr.playback import layer_crop
from twobyteasr.playback.video_compositor import layer_geometry
from tests.layer_parity import SIZE, all_painters, assert_same, clip, exported, graph_of, pattern, write_movie


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('crop')/'pattern.mkv')


def crop(**values):
    return dict(layer_crop.DEFAULT, **values)


def test_values_are_made_safe_and_a_neutral_crop_is_not_stored():
    assert layer_crop.stored(None) is None
    assert layer_crop.stored(crop(feather=40)) is None
    assert layer_crop.normalized(dict(left='x', right=float('nan'), top=-4, bottom=140, feather=None)) == crop(bottom=100.)
    assert layer_crop.stored(crop(zoom_to_fill=True))['zoom_to_fill'] is True
    assert layer_crop.of({}) is None and layer_crop.of({'crop': {'left': 0}}) is None


def test_only_cut_edges_are_soft_and_soft_inwards():
    letterbox = layer_crop.of({'crop': crop(top=10, bottom=10, feather=50)})
    columns, rows = layer_crop.ramps(letterbox, 400, 200)
    assert (columns == 255).all()
    assert not rows[:20].any() and not rows[-20:].any()
    assert 0 < rows[25] < rows[40] < 255 and rows[100] == 255
    assert np.array_equal(rows, rows[::-1])


def test_a_cut_between_two_pixels_covers_the_pixel_in_part():
    columns, _ = layer_crop.ramps(layer_crop.of({'crop': crop(left=12.5)}), 20, 10)
    assert list(columns[:4]) == [0, 0, 128, 255]


def test_crop_multiplies_alpha_and_never_writes_the_decoders_pixels():
    pixels = np.full((40, 60, 4), 200, np.uint8)
    before = pixels.copy()
    image = QImage(pixels.data, 60, 40, 240, QImage.Format_ARGB32)
    result = layer_crop.picture(image, dict(effects={'crop': crop(left=50, feather=30)}))
    alpha = np.frombuffer(result.constBits(), np.uint8).reshape(40, 60, 4)[..., 3]
    assert np.array_equal(pixels, before)
    assert not alpha[:, :30].any() and alpha[0, -1] == 200
    assert layer_crop.picture(image, dict(effects={'crop': crop(left=50)}, crop_applied=True)) is image
    nothing = layer_crop.picture(image, dict(effects={'crop': crop(left=70, right=60)}))
    assert not np.frombuffer(nothing.constBits(), np.uint8).reshape(40, 60, 4)[..., 3].any()


@pytest.mark.parametrize('values', [dict(top=12, bottom=12), dict(left=30), dict(left=10, right=25, top=5, bottom=20)])
def test_zoom_puts_what_is_left_over_the_whole_canvas(values):
    effects = {'crop': crop(zoom_to_fill=True, **values)}
    local, matrix = layer_geometry(1920, 1080, dict(effects=effects), 1920, 1080)
    left = matrix.mapRect(layer_crop.visible(local, effects))
    assert left.adjusted(-.01, -.01, .01, .01).contains(QRectF(0, 0, 1920, 1080))
    assert min(left.width()/1920, left.height()/1080) == pytest.approx(1)
    assert left.center().x() == pytest.approx(960) and left.center().y() == pytest.approx(540)
    # The whole picture keeps its shape: nothing is stretched.
    assert local.width()/local.height() == pytest.approx(16/9)


def test_untouched_geometry_is_what_it_was():
    plain = layer_geometry(1280, 720, dict(transform=dict(scale_x=.5, rotation=20)), 640, 480)
    assert layer_geometry(1280, 720, dict(transform=dict(scale_x=.5, rotation=20), effects={'crop': crop(left=20)}), 640, 480) == plain


@pytest.mark.parametrize('effects,transform', [
    ({'crop': crop(left=20, top=10)}, {}),
    ({'crop': crop(left=20, bottom=15, feather=45)}, dict(scale_x=.7, scale_y=.7, position_x=.6, rotation=14, opacity=.8)),
    ({'crop': crop(top=14, bottom=14, zoom_to_fill=True)}, {}),
    ({'crop': crop(right=35, feather=20), 'colorGradeV1': {'version': 1, 'exposure': .4, 'saturation': .3}}, {}),
])
def test_four_painters_agree(movie, effects, transform):
    below = clip('base', {'colorGradeV1': {'version': 1, 'exposure': -1.5}})
    pictures = all_painters(graph_of(movie, [below, clip('top', effects, transform)]), 400)
    assert_same(pictures, mean=.6)
    uncropped = {name: value for name, value in effects.items() if name != 'crop'}
    for plain in ([below], [below, clip('top', uncropped, transform)]):
        assert np.abs(pictures['exported']-exported(graph_of(movie, plain), 400)).mean() > 1


def test_cropped_base_shows_the_black_canvas(movie):
    picture = exported(graph_of(movie, [clip('base', {'crop': crop(left=25)})]), 200)
    assert not picture[:, :SIZE[0]//4-1].any()
    assert np.array_equal(picture[:, SIZE[0]//4+1:], pattern(5).astype(np.int16)[:, SIZE[0]//4+1:])


def test_every_shortcut_lets_a_crop_go(movie):
    from twobyteasr.exports.adjustment_masks import fold_adjustment
    from twobyteasr.exports.effect_stream import has_video_effects, split_effects
    from twobyteasr.exports.export_filtergraph import _default_geometry, direct_video_layout
    from twobyteasr.exports.export_media import identity_video_graph
    plain, cropped = (graph_of(movie, [clip('base', effects)]) for effects in ({}, {'crop': crop(top=10)}))
    assert identity_video_graph(dict(plain, audio_mix=None), str(movie))
    assert not identity_video_graph(dict(cropped, audio_mix=None), str(movie))
    assert direct_video_layout(plain) and direct_video_layout(cropped) is None
    assert not _default_geometry(cropped['video_tracks'][0]['clips'][0])
    assert has_video_effects(cropped) and not has_video_effects(plain)
    clean, spans, _ = split_effects(cropped, 0, 25, 25, False)
    assert spans == [(0, 25)] and clean['video_tracks'] == []
    assert fold_adjustment(cropped) is cropped


def test_only_the_cropped_clip_is_painted(movie):
    from twobyteasr.exports.effect_stream import split_effects
    graph = graph_of(movie, [clip('one', source_out_ms=400, timeline_out_ms=400)])
    graph['video_tracks'][0]['clips'].append(clip('two', {'crop': crop(left=5)}, source_in_ms=400, timeline_in_ms=400))
    clean, spans, _ = split_effects(graph, 0, 25, 25, False)
    assert spans == [(10, 25)]
    assert [item['id'] for item in clean['video_tracks'][0]['clips']] == ['one']


def test_black_bars_are_found_and_a_dark_frame_gives_none():
    frame = np.full((1080, 1920, 3), 120, np.uint8)
    frame[:138] = frame[-138:] = 3
    found = layer_crop.detect_bars(frame)
    assert found['top'] == found['bottom'] == pytest.approx(139/1080*100, abs=.01)
    assert found['left'] == found['right'] == 0
    frame[60, 300:310] = 255        # noise inside a bar
    assert layer_crop.detect_bars(frame) == found
    assert layer_crop.detect_bars(np.zeros((90, 160, 3), np.uint8)) == layer_crop.DEFAULT
    assert layer_crop.detect_bars(np.full((90, 160, 3), 90, np.uint8)) == layer_crop.DEFAULT
