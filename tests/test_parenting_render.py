"""A carried layer looks the same on the paused canvas, while playing, in the scopes and in the film."""
import numpy as np
import pytest

from twobyteasr.timeline import parenting

from .layer_parity import SIZE, all_painters, assert_same, clip, exported, graph_of, write_movie


@pytest.fixture(scope='module')
def movie(tmp_path_factory):
    return write_movie(tmp_path_factory.mktemp('parents')/'film.mkv')


def hang(graph, child, parent, ms=0, **options):
    """Bind inside a graph of plain dicts, as a stored project would hold it."""
    family = parenting.Family(graph['video_tracks'], graph['media_pool'])
    family.clips[child]['effects'][parenting.KEY] = family.reference(parent, ms, graph['width']/graph['height'], **options)
    return graph


def keyed(**curves):
    return {'video_keyframes': {name: [[ms, value, 'linear'] for ms, value in points] for name, points in curves.items()}}


def small(identity='child', **transform):
    return clip(identity, {}, dict(dict(scale_x=.3, scale_y=.3, position_x=.7, position_y=.3), **transform))


def test_a_child_of_a_turning_parent_is_the_same_in_every_painter(movie):
    graph = graph_of(movie, [clip('base'), clip('parent', keyed(rotation=[(0, 0), (800, 80)], position_x=[(0, .4), (800, .6)]),
                                                dict(scale_x=.5, scale_y=.5)), small()])
    free = exported(graph, 400)
    pictures = all_painters(hang(graph, 'child', 'parent'), 400)
    assert_same(pictures)
    assert np.abs(pictures['exported']-free).mean() > 4, 'the child did not move'


def test_the_main_picture_can_be_a_child(movie):
    graph = hang(graph_of(movie, [clip('base'), clip('null', dict(keyed(scale_x=[(0, 1), (800, .5)], scale_y=[(0, 1), (800, .5)]),
                                                                  fxLayer='adjustment', affectBelow=False))]), 'base', 'null')
    pictures = all_painters(graph, 800)
    assert_same(pictures)
    assert not pictures['exported'][:20].any(), 'the main picture should have shrunk to half'


def test_a_control_layer_carries_without_being_drawn(movie):
    null = clip('null', dict(keyed(position_x=[(0, .5), (800, .7)]), fxLayer='adjustment', affectBelow=False))
    moved = graph_of(movie, [clip('base'), small(position_x=.9), null])
    graph = hang(graph_of(movie, [clip('base'), small(), null]), 'child', 'null')
    pictures = all_painters(graph, 800)
    assert_same(pictures)
    assert np.abs(pictures['exported']-exported(moved, 800)).mean() < .2


def test_an_adjustment_layer_can_be_a_child_with_an_open_shutter(movie):
    graph = graph_of(movie, [clip('base'), clip('null', dict(keyed(rotation=[(0, 0), (800, 160)]), fxLayer='adjustment', affectBelow=False)),
                             clip('look', dict(fxLayer='adjustment', adjustmentTransform=dict(edge_mode='mirror', shutter_angle=360)))])
    still = exported(graph, 400)
    pictures = all_painters(hang(graph, 'look', 'null'), 400)
    assert_same(pictures)
    sharp = exported(hang(graph_of(movie, [clip('base'), graph['video_tracks'][1]['clips'][0],
                                           clip('look', dict(fxLayer='adjustment', adjustmentTransform=dict(edge_mode='mirror')))]),
                          'look', 'null'), 400)
    assert np.abs(pictures['exported']-still).mean() > 4
    assert 1 < np.abs(pictures['exported']-sharp).mean(), 'the parent moves during the shutter'


def test_an_effect_on_a_child_is_drawn_where_the_parent_put_it(movie):
    blur = dict(fxStack=[dict(id='gaussian_blur', enabled=True, params={})])
    graph = graph_of(movie, [clip('base'), clip('parent', keyed(position_x=[(0, .3), (800, .5)]), dict(scale_x=.4, scale_y=.4)),
                             clip('child', blur, dict(scale_x=.3, scale_y=.3, position_x=.6))])
    from twobyteasr.playback.video_effects_catalog import CATALOG
    if 'gaussian_blur' not in CATALOG:
        blur['fxStack'][0]['id'] = next(key for key in CATALOG if 'blur' in key)
    assert_same(all_painters(hang(graph, 'child', 'parent'), 800), mean=.6)


def test_a_child_follows_a_tracked_object(movie):
    boxes = [(0, (.1, .4, .3, .6)), (800, (.5, .4, .7, .6))]
    tracked = dict(object_masks=[dict(id='m', use='none', feather=0, expand=0, invert=False, start_ms=0, end_ms=1000, keys=[
        dict(ms=ms, manual=False, shape=dict(kind='rect', coords=box)) for ms, box in boxes])])
    graph = hang(graph_of(movie, [clip('base', tracked), small(position_x=.2)]), 'child', 'base', mask_id='m')
    pictures = all_painters(graph, 800)
    assert_same(pictures)
    assert np.abs(pictures['exported']-exported(graph_of(movie, [clip('base'), small(position_x=.6)]), 800)).mean() < .2


def test_the_playback_thread_moves_a_still_child_between_two_syncs(movie):
    """A picture without frames of its own has to be drawn again when only its parent moves."""
    import threading
    from PySide6.QtGui import QImage
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_decode_pipe import PipeFrame
    from .layer_parity import decoded, preview_layers, rgb_of
    null = clip('null', dict(keyed(position_x=[(0, .5), (800, .9)]), fxLayer='adjustment', affectBelow=False))
    graph = hang(graph_of(movie, [null, dict(small(), layer=dict(one_frame=True))]), 'child', 'null')
    drawn, ready = [], threading.Event()

    def publish(image, rect, context):
        drawn.append((image.copy(), rect))
        ready.set()
    worker = VideoCompositionWorker(publish)
    try:
        for ms in (0, 800):
            layers = preview_layers(graph, ms)
            worker.configure(dict(size=SIZE, display_rect=(0, 0, *SIZE), base=False, project_ms=ms, layers=layers))
            if not ms:
                image = decoded(graph, layers[0]).convertToFormat(QImage.Format_ARGB32)
                worker.receive('child', PipeFrame(1, 1, layers[0]['path'], 0, 0, image.width(), image.height(),
                                                  memoryview(bytes(image.constBits()))))
            assert ready.wait(5), ms
            ready.clear()
    finally:
        worker.close()
        worker.thread.join(2)
    assert drawn[-1][1].x()-drawn[0][1].x() == pytest.approx(.4*SIZE[0], abs=2)


def test_the_film_takes_the_parents_from_the_whole_project(movie):
    """A range export drops clips outside the range and masks without a use; their children still follow."""
    from twobyteasr.exports.timeline_media import export_range_graph
    null = clip('null', dict(keyed(position_x=[(0, .5), (400, .7)]), fxLayer='adjustment', affectBelow=False), timeline_out_ms=400,
                source_out_ms=400)
    graph = hang(graph_of(movie, [clip('base'), small(), null]), 'child', 'null')
    graph['video_tracks'] = parenting.freeze_tracks(graph['video_tracks'], graph['media_pool'])
    part = export_range_graph(graph, .6, .3)
    assert [track['clips'][0]['id'] for track in part['video_tracks']] == ['base', 'child']
    assert np.abs(exported(part, 800)-exported(graph_of(movie, [clip('base'), small(position_x=.9)]), 800)).mean() < .2


def test_a_clip_whose_parent_is_gone_keeps_the_fast_export():
    graph = graph_of('film.mkv', [clip('base', {parenting.KEY: dict(kind='clip', clip_id='gone', rest={})})])
    tracks = parenting.freeze_tracks(graph['video_tracks'], graph['media_pool'])
    assert tracks[0]['clips'][0]['effects'] == {} and parenting.FOLLOW not in tracks[0]['clips'][0]['transform']


def test_a_project_is_captured_with_its_rigs(tmp_path, movie):
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    import copy
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'rig', width=SIZE[0], height=SIZE[1]))
    project.validate()
    first = project.video_tracks[0].clips[0]
    other = copy.deepcopy(project.video_tracks[0])
    other.id, other.z_index, other.clips[0].id = 'V2', 2, 'overlay'
    project.video_tracks.append(other)
    other.clips[0].effects = dict(fxLayer='adjustment', affectBelow=False)
    parenting.bind(project, first.id, 'overlay', 0)
    graph = capture_video_graph(project)
    (only,) = [item for track in graph['video_tracks'] for item in track['clips']]
    rig, _ms = only['transform'][parenting.FOLLOW]
    assert [link['clip_id'] for link in rig] == ['overlay']
    assert parenting.FOLLOW not in vars(first.transform)
