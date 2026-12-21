"""Shape export admission and bounds. Compatibility covers old two-field linear keys."""
from dataclasses import asdict

import pytest

from twobyteasr.exports.cuda_shape_layers import stack, travel
from twobyteasr.projects.studio_project import VideoClip
from twobyteasr.timeline.content_shapes import new_layer


@pytest.fixture
def graph():
    base = VideoClip('movie', 'base', source_out_ms=6000, timeline_out_ms=6000)
    shape = VideoClip('shape', 'generated', source_out_ms=6000, timeline_out_ms=6000,
                      effects=dict(contentLayer=new_layer(1920, 1080, 'ellipse')))
    base.validate()
    shape.validate()
    return dict(video_tracks=[dict(id='V2', z_index=2, clips=[asdict(shape)]),
                              dict(id='V1', z_index=1, clips=[asdict(base)])],
                media_pool=[dict(asset_id='base'), dict(asset_id='generated',
                    video_metadata=dict(width=1920, height=1080, generator=dict(kind='shape')))])


def test_paint_order_and_bounds(graph):
    base, layers = stack(graph, 1920, 1080)
    assert base['id'] == 'movie' and [x['id'] for x in layers] == ['shape']
    clip = layers[0]
    assert not travel(clip, 1920, 1080)
    clip['effects']['video_keyframes'] = dict(position_x=[[0, .25], [6000, .75, 'linear']])
    assert travel(clip, 1920, 1080)[-2:] == (2886, 1086)
    clip['effects']['video_keyframes']['position_x'][-1][1] = 5
    assert not travel(clip, 1920, 1080)
    assert stack(graph, 1280, 720) is None


@pytest.mark.parametrize('index, effect', [(1, {'object_masks': [{}]}), (1, {'colorGradeV1': {}}),
    (0, {'blendMode': 'multiply'}), (0, {'chromaKey': {'enabled': True}}), (0, {'trackMatte': {}}),
    (0, {'fxStack': [{}]}), (0, {'layer3d': {}}), (0, {'contentLayer': {'kind': 'text'}})])
def test_unsupported_layers_keep_reference_route(graph, index, effect):
    graph['video_tracks'][index]['clips'][0]['effects'].update(effect)
    assert stack(graph, 1920, 1080) is None


def test_single_texture_pipeline_accepts_parallel_tracks_only_at_disjoint_times(graph):
    from copy import deepcopy
    from twobyteasr.exports.cuda_shape_layers import sequential_stack

    original = graph['video_tracks'][0]['clips'][0]
    second = deepcopy(original)
    second.update(id='second', timeline_in_ms=6000, timeline_out_ms=12000)
    graph['video_tracks'].append(dict(id='V3', z_index=3, clips=[second]))
    base, items = sequential_stack(graph, 1920, 1080)
    assert [item['id'] for item in items] == ['shape', 'second']
    second['timeline_in_ms'] -= 1
    assert sequential_stack(graph, 1920, 1080) is None
    assert len(stack(graph, 1920, 1080)[1]) == 2


def test_animated_path_uses_full_bezier_hull_and_rejects_ink_that_can_spread(graph):
    from twobyteasr.timeline import content_shapes
    from twobyteasr.exports.cuda_shape_layers import path_region
    shape = graph['video_tracks'][0]['clips'][0]
    item = shape['effects']['contentLayer']['doc']['items'][0]
    path = content_shapes.source_to_path(item['paths'][0])
    source = content_shapes.set_path_key(dict(path, type='path'), 0, path)
    path['pts'][0][2] = 300
    item['paths'] = [content_shapes.set_path_key(source, 1000, path)]
    assert path_region(shape, 1920, 1080)[0] == 296
    item['stroke']['on'] = True
    assert path_region(shape, 1920, 1080) is None
