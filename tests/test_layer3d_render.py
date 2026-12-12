"""3D layers from decoded media through every painter: paused monitor, playback thread, colour snapshot, film export."""
import numpy as np
import pytest

from twobyteasr.playback import gpu_engine, space_composer
from twobyteasr.timeline import layer3d, parenting

from .layer_parity import all_painters, assert_same, clip, exported, graph_of, write_movie


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('space')/'film.mkv')


@pytest.fixture(autouse=True)
def engine(monkeypatch):
    for name in (gpu_engine.ENVIRONMENT_SWITCH, gpu_engine.ENVIRONMENT_MODULE, gpu_engine.ENVIRONMENT_ADAPTER):
        monkeypatch.delenv(name, raising=False)
    if space_composer._engine(True) is None:
        pytest.skip(f"the engine cannot be used here: {gpu_engine.status()['error']}")


def deep(keys=None, **values):
    stored = dict(enabled=True, **values)
    if keys:
        stored['keys'] = {name: [[ms, value, 'linear'] for ms, value in points] for name, points in keys.items()}
    return {layer3d.KEY: stored}


def card(identity='card', effects=None, **transform):
    return clip(identity, effects if effects is not None else deep(),
                dict(dict(scale_x=.5, scale_y=.5, position_x=.55, position_y=.45), **transform))


def flat(graph):
    """The same film with 3D switched off everywhere."""
    for track in graph['video_tracks']:
        for item in track['clips']:
            item['effects'] = {key: value for key, value in item['effects'].items() if key != layer3d.KEY}
    return graph


def test_a_layer_turning_in_space_is_the_same_in_every_painter(movie):
    moving = deep(keys=dict(rotation_y=[(0, 0.), (800, 80.)], position_z=[(0, 0.), (800, .6)]), rotation_x=-20.)
    stack = lambda: [clip('base'), card(effects=moving), clip('label', {}, dict(scale_x=.2, scale_y=.2, position_x=.2, position_y=.8, opacity=.7))]
    pictures = all_painters(graph_of(movie, stack()), 400)
    assert_same(pictures, mean=.35, worst=40)
    assert np.abs(pictures['exported']-exported(flat(graph_of(movie, stack())), 400)).mean() > 2, 'the layer is not in space'


def test_a_layer_at_depth_zero_is_the_flat_film(movie):
    stack = lambda: [clip('base'), card(rotation=20., opacity=.8), clip('top', dict(blendMode='screen'), dict(scale_x=.3, scale_y=.3))]
    lifted = all_painters(graph_of(movie, stack()), 400)
    assert_same(lifted, mean=.35)
    assert np.abs(lifted['exported']-exported(flat(graph_of(movie, stack())), 400)).mean() < .35


def test_the_main_picture_can_lie_in_space(movie):
    pictures = all_painters(graph_of(movie, [clip('base', deep(rotation_y=35., position_z=.3)), card(effects={})]), 400)
    assert_same(pictures, mean=.35)
    assert (pictures['exported'][2:6, 2:6] == 0).all(), 'the canvas shows around a picture that has moved away'


def test_a_3d_child_of_a_3d_parent_is_the_same_in_every_painter(movie):
    def film():
        return graph_of(movie, [clip('base'),
                                card('parent', deep(keys=dict(rotation_y=[(0, 0.), (800, 70.)], position_z=[(0, 0.), (800, .5)]))),
                                clip('child', deep(rotation_x=25.), dict(scale_x=.2, scale_y=.2, position_x=.8, position_y=.25))])
    free = exported(film(), 400)
    graph = film()
    family = parenting.Family(graph['video_tracks'], graph['media_pool'])
    family.clips['child']['effects'][parenting.KEY] = family.reference('parent', 0, graph['width']/graph['height'])
    pictures = all_painters(graph, 400)
    assert_same(pictures, mean=.35)
    assert np.abs(pictures['exported']-free).mean() > .5, 'the child did not follow its parent'


def test_an_adjustment_layer_works_on_the_3d_layers_under_it(movie):
    from twobyteasr.playback import color_grading_engine as color
    grade = {color.ADJUSTMENT: True, color.GRADE: {'saturation': -1.}}      # everything under it loses its colour
    stack = lambda: [clip('base'), card(effects=deep(rotation_y=40.)), clip('grade', dict(grade)), card('above', deep(rotation_x=30.), position_x=.3)]
    pictures = all_painters(graph_of(movie, stack()), 400)
    assert_same(pictures, mean=.5)
    film = pictures['exported']
    grey = np.abs(film[..., 0]-film[..., 1])+np.abs(film[..., 1]-film[..., 2])
    assert (grey > 30).mean() > .02, 'the 3D layer above the adjustment layer keeps its colour'
    assert (grey <= 6).mean() > .5, 'the 3D layer and the base under it are grey'


@pytest.mark.parametrize('name', ['grade', 'vignette', 'chroma', 'crop'])
def test_a_3d_layer_keeps_its_own_grade_effects_key_and_crop(movie, name):
    """They are worked into the layer's picture before it is placed in space, in every painter alike."""
    from twobyteasr.playback import color_grading_engine as color
    extra = dict(grade={color.GRADE: {'saturation': -1.}},
                 vignette={'fxStack': [dict(id='vignette', enabled=True, params={})]},
                 chroma={'chromaKey': dict(enabled=True, color='#00FF00', similarity=.4, smoothness=.1)},
                 crop={'crop': dict(left=.2, right=.1, top=0., bottom=.3)})[name]
    stack = lambda effects: [clip('base'), card(effects=effects, rotation=10.)]
    pictures = all_painters(graph_of(movie, stack(dict(deep(rotation_y=40.), **extra))), 400)
    assert_same(pictures, mean=.35)
    bare = exported(graph_of(movie, stack(deep(rotation_y=40.))), 400)
    assert np.abs(pictures['exported']-bare).mean() > .02, f'{name} does nothing on a 3D layer'


def camera_clip(identity='camera', lens=None, space=None, keys=None, **transform):
    from twobyteasr.timeline import camera3d
    effects = camera3d.new_effects(480/270)
    effects[camera3d.KEY] = camera3d.cleaned(dict(effects[camera3d.KEY], **(lens or {})))
    moved = dict(effects[layer3d.KEY], **(space or {}))
    if keys:
        moved['keys'] = {name: [[ms, value, 'linear'] for ms, value in points] for name, points in keys.items()}
    effects[layer3d.KEY] = layer3d.cleaned(moved)
    return clip(identity, effects, dict(transform))


def test_a_new_camera_changes_no_painter(movie):
    stack = lambda *more: [clip('base'), card(effects=deep(rotation_y=40., position_z=.2)), *more]
    with_camera = all_painters(graph_of(movie, stack(camera_clip())), 400)
    assert_same(with_camera, mean=.35)
    assert np.abs(with_camera['exported']-exported(graph_of(movie, stack()), 400)).mean() < .1


def test_a_moving_camera_is_the_same_in_every_painter(movie):
    lens = dict(mode='one_node', keys=dict(focal_length=[[0, 35., 'linear'], [800, 85., 'linear']]))
    moving = camera_clip(lens=lens, keys=dict(rotation_y=[(0, -8.), (800, 8.)], position_z=[(0, -3.), (800, -2.)]))
    stack = lambda *more: [clip('base'), card(effects=deep(rotation_y=40.)), card('other', deep(position_z=.4), position_x=.25), *more]
    pictures = all_painters(graph_of(movie, stack(moving)), 400)
    assert_same(pictures, mean=.35, worst=60)
    assert np.abs(pictures['exported']-exported(graph_of(movie, stack()), 400)).mean() > 2, 'the camera is not in use'


def test_a_camera_on_a_turning_null_is_the_same_in_every_painter(movie):
    """The usual rig: the camera is the child of a control layer in the middle of the scene that turns."""
    def film(bound):
        null = clip('null', dict(deep(keys=dict(rotation_y=[(0, 0.), (800, 60.)])), fxLayer='adjustment', affectBelow=False))
        graph = graph_of(movie, [clip('base'), card(effects=deep()), card('side', deep(position_z=.5), position_x=.2), null, camera_clip()])
        if bound:
            family = parenting.Family(graph['video_tracks'], graph['media_pool'])
            family.clips['camera']['effects'][parenting.KEY] = family.reference('null', 0, graph['width']/graph['height'])
        return graph
    pictures = all_painters(film(True), 400)
    assert_same(pictures, mean=.35, worst=60)
    assert np.abs(pictures['exported']-exported(film(False), 400)).mean() > 2, 'the camera did not go round with its null'


def test_the_film_export_draws_a_keyed_3d_layer_through_the_whole_route(tmp_path):
    """Project -> export graph -> the frame-by-frame painter -> FFmpeg -> the finished file."""
    from PySide6.QtGui import QImage
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, VideoClip
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
    ffmpeg = ffmpeg_tool()
    if not ffmpeg.is_file():
        pytest.skip('bundled ffmpeg required')
    source = tmp_path/'red.mkv'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=160x90:r=10:d=2', '-c:v', 'ffv1', str(source)],
                          purpose='3d export fixture', check=True, timeout=20)
    film = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=2000, width=160, height=90))
    film.validate()
    asset = film.media_pool[0]
    asset.offline = False
    asset.video_metadata = dict(asset.video_metadata or {}, width=160, height=90, has_video=True, fps=10)
    # Edge-on at the start, facing the viewer one second in.
    film.video_tracks[0].clips = [VideoClip('card', asset.asset_id, 0, 2000, 0, 2000,
                                            effects=deep(keys=dict(rotation_y=[(0, 90.), (1000, 0.)])))]
    film.video_tracks[0].locked = False
    sequence_of(film).video_track_locked = False
    sync_linked_av_contract(film)
    ass = tmp_path/'empty.ass'
    ass.write_text(compile_ass(film), encoding='utf-8-sig')

    def frame_at(seconds):
        output = tmp_path/f'out{seconds}.mkv'
        job = RenderJob(str(source), str(ass), str(output),
                        RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=10,
                                       quality=0, pixel_format='yuv444p'),
                        start_seconds=seconds, duration_seconds=.3, video_graph=capture_video_graph(film))
        run_render_job(ffmpeg, job)
        target = tmp_path/f'frame{seconds}.png'
        run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-i', str(output), '-frames:v', '1', str(target)],
                              purpose='3d export frame', check=True, timeout=20)
        return QImage(str(target))

    def red_columns(image):
        return sum(image.pixelColor(x, 45).red() > 150 for x in range(image.width()))

    half, facing = frame_at(.5), frame_at(1.5)
    assert red_columns(facing) == 160, 'facing the viewer the picture fills the canvas'
    # Half way it is turned 45 degrees: foreshortened, with the canvas showing on both sides.
    assert 70 < red_columns(half) < 135, red_columns(half)
    assert half.pixelColor(2, 45).red() < 30 and half.pixelColor(157, 45).red() < 30
