"""An adjustment layer moves the picture below it, the same way in all four painters."""
import numpy as np
import pytest
from PySide6.QtGui import QImage, QPainter, QTransform
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import adjustment_transform as adjust
from tests.layer_parity import SIZE, all_painters, assert_same, clip, exported, graph_of, rgb_of, write_movie

KINDS = dict(effect={'fxLayer': 'adjustment', 'fxStack': []}, grade={'colorAdjustmentV1': True})


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('adjust')/'pattern.mkv')


def layered(movie, effects, transform=None, **values):
    return graph_of(movie, [clip('base'), clip('adjust', effects, transform, **values)])


@pytest.mark.parametrize('kind', KINDS)
def test_an_untouched_layer_changes_nothing(movie, kind):
    plain = exported(graph_of(movie, [clip('base')]), 400)
    assert np.array_equal(exported(layered(movie, KINDS[kind]), 400), plain)
    for edge in adjust.EDGES:
        assert np.array_equal(exported(layered(movie, dict(KINDS[kind], adjustmentTransform=dict(edge_mode=edge))), 400), plain)


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('edge', adjust.EDGES)
def test_four_painters_agree_for_every_edge(movie, kind, edge):
    effects = dict(KINDS[kind], adjustmentTransform=dict(edge_mode=edge))
    move = dict(position_x=.62, position_y=.44, scale_x=.85, scale_y=.85, rotation=9, anchor_x=.4)
    pictures = all_painters(layered(movie, effects, move), 400)
    assert_same(pictures, mean=.05, worst=3)


@pytest.mark.parametrize('kind', KINDS)
def test_half_opacity_keeps_half_of_the_picture_below(movie, kind):
    move = dict(position_x=.7)
    below = exported(graph_of(movie, [clip('base')]), 400)
    full = exported(layered(movie, KINDS[kind], move), 400)
    half = exported(layered(movie, KINDS[kind], dict(move, opacity=.5)), 400)
    assert np.abs(half-(below+full)/2).max() <= 2
    assert_same(all_painters(layered(movie, KINDS[kind], dict(move, opacity=.5)), 400), mean=.1, worst=3)


def test_a_full_replacement_leaves_no_ghost(movie):
    """Moved right by 30 %, the left strip is the edge colour and not the old picture."""
    picture = exported(layered(movie, KINDS['effect'], dict(position_x=.8)), 400)
    shift = round(SIZE[0]*.3)
    assert not picture[:, :shift-1].any()
    below = exported(graph_of(movie, [clip('base')]), 400)
    assert np.abs(picture[:, shift+1:]-below[:, 1:-shift]).max() <= 1


def test_edge_modes_fill_the_gap_as_named(movie):
    below = exported(graph_of(movie, [clip('base')]), 400)
    shift = round(SIZE[0]*.25)

    def strip(edge):
        effects = dict(KINDS['grade'], adjustmentTransform=dict(edge_mode=edge))
        return exported(layered(movie, effects, dict(position_x=.75)), 400)[:, :shift]
    assert np.abs(strip('mirror')-below[:, :shift][:, ::-1]).max() <= 1
    assert np.abs(strip('tile')-below[:, -shift:]).max() <= 1
    assert np.abs(strip('clamp')-below[:, :1]).max() <= 1
    assert not strip('black')[:, :-1].any()


@pytest.mark.parametrize('kind', KINDS)
def test_grade_effects_and_transform_work_together(movie, kind):
    effects = dict(KINDS[kind], colorGradeV1=dict(version=1, exposure=.5, saturation=-.4),
                   adjustmentTransform=dict(edge_mode='mirror'))
    pictures = all_painters(layered(movie, effects, dict(scale_x=1.3, scale_y=1.3, rotation=-6)), 400)
    assert_same(pictures, mean=.3)


MOVE = {'video_keyframes': {'position_x': [[0, .2, 'linear'], [800, .8, 'linear']]}}


@pytest.mark.parametrize('kind', KINDS)
def test_shutter_smears_a_moving_layer_the_same_everywhere(movie, kind):
    sharp = dict(KINDS[kind], **MOVE, adjustmentTransform=dict(edge_mode='mirror'))
    smeared = dict(sharp, adjustmentTransform=dict(edge_mode='mirror', shutter_angle=360))
    pictures = all_painters(layered(movie, smeared), 400)
    assert_same(pictures, mean=.1, worst=3)
    plain = exported(layered(movie, sharp), 400)

    def sharpness(picture):
        return np.abs(np.diff(picture.astype(float), axis=1)).max(axis=-1).max()
    assert sharpness(pictures['exported']) < .5*sharpness(plain)
    # Standing still there is nothing to smear.
    assert np.array_equal(exported(layered(movie, smeared), 960), exported(layered(movie, sharp), 960))


def test_sample_count_does_not_depend_on_the_output_size():
    from twobyteasr.timeline.video_keyframes import sampled_transform
    effects = dict(MOVE, adjustmentTransform=dict(shutter_angle=180))

    def pose(offset):
        return dict(transform=sampled_transform({}, effects, 400+offset))
    samples = adjust.motion_samples(pose, effects, 40, 16/9)
    assert 2 < len(samples) <= adjust.MOST_SAMPLES
    places = [sample['transform']['position_x'] for sample in samples]
    assert np.mean(places) == pytest.approx(.5) and places == sorted(places)
    assert places[-1]-places[0] < .6*20/800       # half of one 40 ms frame
    assert adjust.motion_samples(pose, {}, 40, 16/9) is None


def test_control_layer_is_never_drawn_but_keeps_its_box(movie):
    control = dict(KINDS['effect'], affectBelow=False, colorGradeV1=dict(version=1, exposure=2))
    assert adjust.is_control(control) and not adjust.is_control(KINDS['effect'])
    assert not adjust.is_control({'affectBelow': False})
    canvas = QImage(20, 10, QImage.Format_ARGB32_Premultiplied)
    canvas.fill(0xff336699)
    before = rgb_of(canvas)
    from twobyteasr.playback import color_grading_engine as color
    with QPainter(canvas) as painter:
        color.adjustment(painter, {'colorAdjustmentV1': True, 'affectBelow': False, 'colorGradeV1': {'exposure': 2}}, 0)
    assert np.array_equal(rgb_of(canvas), before)
    from twobyteasr.exports.video_export import _without_control_layers
    tracks = _without_control_layers([dict(clips=[clip('a'), clip('b', control)]), dict(clips=[clip('c', KINDS['effect'])])])
    assert [[item['id'] for item in track['clips']] for track in tracks] == [['a'], ['c']]
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    scene = VideoCompositionScene()
    scene.resize(*SIZE)
    scene.set_control_layer(dict(clip_id='null', track_id='V2', transform=dict(scale_x=.5, scale_y=.5), effects=control))
    scene._selected_clip_id = 'null'
    scene._render_composition()
    box, matrix = scene._layer_frames['null']
    assert matrix.mapRect(box).getRect() == pytest.approx((SIZE[0]/4, SIZE[1]/4, SIZE[0]/2, SIZE[1]/2))
    assert not scene._rendered_frames[1].isNull()
    scene.close()


def test_a_moved_layer_is_exported_only_while_it_lasts(movie):
    from twobyteasr.exports.effect_stream import split_effects
    still = layered(movie, KINDS['effect'], timeline_in_ms=200, source_in_ms=200, timeline_out_ms=600, source_out_ms=600)
    assert split_effects(still, 0, 25, 25, False)[1] == []
    still['video_tracks'][1]['clips'][0]['transform'] = dict(scale_x=1.2, scale_y=1.2)
    clean, spans, _ = split_effects(still, 0, 25, 25, False)
    assert spans == [(5, 15)]
    assert [item['id'] for track in clean['video_tracks'] for item in track['clips']] == ['base']


def test_settings_are_made_safe_and_defaults_are_not_stored():
    assert adjust.stored(None) is None and adjust.stored(dict(edge_mode='black', shutter_angle=0)) is None
    assert adjust.settings({adjust.KEY: dict(edge_mode='?', shutter_angle='x')}) == adjust.DEFAULT
    assert adjust.stored(dict(shutter_angle=900))['shutter_angle'] == 360


def test_shrinking_averages_instead_of_skipping_pixels():
    stripes = np.zeros((200, 200, 4), np.uint8)
    stripes[..., 3] = 255
    stripes[:, ::5, :3] = 255
    image = QImage(stripes.data, 200, 200, 800, QImage.Format_ARGB32_Premultiplied)
    small = adjust.warp(image, [QTransform.fromScale(.2, .2)], 'tile')
    values = rgb_of(small)
    assert values.std() < 12 and values.mean() == pytest.approx(51, abs=3)


# ---- a generated layer is one frame for its whole length

def _one_frame_scene(source_ms):
    """The canvas with a film frame and a generated adjustment layer whose only frame is at 0 ms."""
    from types import SimpleNamespace
    from PySide6.QtGui import QImage
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    QApplication.instance() or QApplication([])
    scene = VideoCompositionScene()
    scene.resize(160, 90)
    layers = [dict(clip_id='film', source_ms=source_ms, transform={}, effects={}),
              dict(clip_id='adjust', source_ms=source_ms, transform={}, effects={'fxLayer': 'adjustment'}, one_frame=True)]
    film, empty = (QImage(160, 90, QImage.Format_ARGB32) for _ in range(2))
    film.fill(0xff336699), empty.fill(0)
    scene._layers, scene._composes_base, scene._paused, scene._selected_clip_id = layers, True, True, 'adjust'
    scene._players = dict(film=SimpleNamespace(image=film, pts_ms=source_ms, generation=1, frame_age_ms=5000),
                          adjust=SimpleNamespace(image=empty, pts_ms=0, generation=1, frame_age_ms=5000, frame_end_ms=0,
                                                 performance_snapshot=lambda: dict(state='READY')))
    return scene


def test_paused_canvas_keeps_a_generated_layer_and_its_box():
    scene = _one_frame_scene(4000)
    scene._render_composition()
    assert 'adjust' in scene._layer_frames and scene._selected_frame()[0]['clip_id'] == 'adjust'
    scene._players = {}


def test_play_does_not_wait_for_another_frame_of_a_generated_layer():
    from types import SimpleNamespace
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    scene = _one_frame_scene(4000)
    scene._base_layer = None
    page = SimpleNamespace(video_compositor=scene, _silent_preview_selected=True)
    assert StudioPlaybackFlowMixin._playback_buffers_ready(page, include_audio=False)
    scene._layers[1].pop('one_frame')
    assert not StudioPlaybackFlowMixin._playback_buffers_ready(page, include_audio=False)
    scene._players = {}


def test_playback_thread_animates_a_generated_layer_by_the_films_clock():
    from types import SimpleNamespace
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker as Worker
    effects = {'fxLayer': 'adjustment', 'video_keyframes': {'position_x': [[0, 0., 'linear'], [1000, 1., 'linear']]}}
    film = dict(clip_id='film', source_ms=10_300, playback_rate=2.)
    layer = dict(clip_id='adjust', source_ms=300, one_frame=True, keyframe_source=({}, effects), effects=effects)
    frames = SimpleNamespace(pts_ms=10_500), SimpleNamespace(pts_ms=0)
    state = dict(project_ms=5000)
    ahead = Worker._clock(state, list(zip((film, layer), frames)))-state['project_ms']
    assert ahead == 100                              # 200 ms of a film that runs at 2x
    assert Worker._sample(layer, frames[1], ahead)['transform']['position_x'] == pytest.approx(.4)
