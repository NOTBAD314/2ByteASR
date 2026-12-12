"""Layers in space: the stored values, their keys, the matrices, and parents in three dimensions.

The matrices are compared with the compositing engine's own (skipped when the engine module is
not built); everything else needs neither the engine nor a graphics card.
"""
import json
import math
import random
from types import SimpleNamespace

import pytest

from twobyteasr.playback import gpu_engine, gpu_scene
from twobyteasr.timeline import layer3d, layer_placement, parenting, space_math
from twobyteasr.timeline.video_keyframes import sampled_transform

WIDTH, HEIGHT = 1920, 1080
ASPECT = WIDTH/HEIGHT
SOURCE = (1280, 720)


def clip(identity, transform=None, effects=None, **values):
    from twobyteasr.projects.studio_project import VideoClip, VideoTransform
    return VideoClip(**dict(dict(id=identity, asset_id='a', source_in_ms=0, source_out_ms=10000, timeline_in_ms=0,
                                 timeline_out_ms=10000, transform=VideoTransform(**(transform or {})),
                                 effects=effects or {}), **values))


def project(*clips, size=(WIDTH, HEIGHT)):
    tracks = [SimpleNamespace(id=f'V{number}', name=f'V{number}', clips=[item], locked=False, enabled=True)
              for number, item in enumerate(clips, 1)]
    return SimpleNamespace(video_tracks=tracks, media=SimpleNamespace(width=size[0], height=size[1]), studio_state={},
                           media_pool=[SimpleNamespace(asset_id='a', video_metadata=dict(width=SOURCE[0], height=SOURCE[1]))])


def find(film, identity):
    return next(item for track in film.video_tracks for item in track.clips if item.id == identity)


def deep(**values):
    """Effects of a 3D layer."""
    keys = values.pop('keys', None)
    stored = dict(enabled=True, **values)
    if keys:
        stored['keys'] = {name: [[ms, value, 'linear'] for ms, value in points] for name, points in keys.items()}
    return {layer3d.KEY: stored}


def corners(film, identity, ms=0):
    """The picture's four corners in canvas pixels and depth, parents included."""
    item = find(film, identity)
    source_ms = item.source_in_ms+(ms-item.timeline_in_ms)*item.playback_rate
    transform = sampled_transform(dict(vars(item.transform)), item.effects, source_ms)
    rig = parenting.Family.of(film).rig(item.effects.get(parenting.KEY))
    carry = parenting.space_matrix_of(parenting.carried(transform, rig, ms), WIDTH, HEIGHT)
    return layer3d.corners(WIDTH, HEIGHT, transform, item.effects, *SOURCE, carry)


def same(first, second, tolerance=.02):
    return all(math.dist(a, b) <= tolerance for a, b in zip(first, second))


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    return loaded


# ---- flat layers are untouched

def test_a_flat_layer_is_sampled_exactly_as_before():
    transform = dict(position_x=.3, rotation=20.)
    assert sampled_transform(transform, {}, 500) is transform
    assert sampled_transform(transform, {layer3d.KEY: dict(enabled=False, position_z=3.)}, 500) is transform
    keyed = {'video_keyframes': {'position_x': [[0, .2, 'linear'], [1000, .4, 'linear']]}}
    assert sampled_transform(transform, keyed, 500) == dict(position_x=pytest.approx(.3), rotation=20.)


@pytest.mark.parametrize('seed', range(8))
def test_a_flat_layers_place_in_space_is_its_place_on_the_canvas(seed):
    rng = random.Random(seed)
    transform = dict(position_x=rng.uniform(0, 1), position_y=rng.uniform(0, 1), scale_x=rng.uniform(.2, 2),
                     scale_y=rng.uniform(.2, 2), rotation=rng.uniform(-400, 400), anchor_x=rng.random(), anchor_y=rng.random(),
                     fit_mode=rng.choice(('contain', 'cover', 'stretch')))
    flat = layer_placement.placement(ASPECT, transform, {}, *SOURCE)
    placed = layer3d.placement(ASPECT, transform, {}, *SOURCE)
    # Depth has its own scale (the mean of the two sizes); everything a flat picture shows is the same.
    assert placed[10] == pytest.approx(math.sqrt(abs(flat[0]*flat[3]-flat[1]*flat[2])))
    assert [*placed[:10], 1., *placed[11:]] == pytest.approx(space_math.from_2d(flat), abs=1e-12)


def test_switching_3d_on_moves_nothing():
    transform = dict(position_x=.3, position_y=.6, scale_x=.5, scale_y=.4, rotation=33., anchor_x=.2, anchor_y=.9)
    flat = layer3d.corners(WIDTH, HEIGHT, transform, {}, *SOURCE)
    lifted = sampled_transform(transform, deep(), 0)
    assert layer3d.is_space(lifted) and not layer3d.is_space(transform)
    assert same(layer3d.corners(WIDTH, HEIGHT, lifted, deep(), *SOURCE), flat, 1e-9)
    assert all(abs(corner[2]) < 1e-9 for corner in flat)


# ---- stored values and keys

def test_rotations_keep_their_whole_turns_and_the_orientation_goes_the_short_way():
    effects = deep(position_z=.25, keys=dict(rotation_y=[(0, 0.), (1000, 720.)], position_z=[(0, 0.), (1000, 2.)]))
    effects[layer3d.KEY]['keys']['orientation'] = [[0, list(space_math.from_euler(0, 0, 0)), 'linear'],
                                                   [1000, list(space_math.from_euler(0, 270, 0)), 'linear']]
    space = sampled_transform({}, effects, 250)[layer3d.SPACE]
    assert space['ry'] == pytest.approx(180.) and space['z'] == pytest.approx(.5) and space['rx'] == 0.
    # 270 degrees one way is 90 the other; a quarter of the way is 22.5 degrees back.
    assert space_math.point(space_math.from_quaternion(space['q']), 1, 0, 0) == pytest.approx(
        space_math.point(space_math.rotation_y(-22.5), 1, 0, 0), abs=1e-9)
    assert sampled_transform({}, effects, -50)[layer3d.SPACE]['ry'] == 0.
    assert sampled_transform({}, effects, 5000)[layer3d.SPACE]['ry'] == 720.


def test_a_key_eases_the_segment_it_starts():
    effects = deep()
    effects[layer3d.KEY]['keys'] = dict(position_z=[[0, 0., 'hold'], [1000, 1., 'linear']])
    assert sampled_transform({}, effects, 999)[layer3d.SPACE]['z'] == 0.


@pytest.mark.parametrize('raw', [None, 3, {}, dict(enabled=False, position_z=1.), dict(enabled=0)])
def test_anything_that_is_not_an_enabled_3d_layer_is_flat(raw):
    assert layer3d.cleaned(raw) is None
    assert sampled_transform(dict(rotation=1.), {layer3d.KEY: raw}, 0) == dict(rotation=1.)


def test_damaged_values_are_made_safe_rather_than_refused():
    stored = layer3d.cleaned(dict(enabled=True, position_z='far', rotation_x=float('nan'), rotation_y=1e9,
                                  orientation=[0, 0, 0, 0],
                                  keys=dict(position_z=[[10, 1.], 'rubbish', [5, float('inf')], [0, 2., 'easeIn'], [10, 3.]],
                                            orientation=[[0, [0, 0, 0, 0]], [20, [0, 2, 0, 0]]], unknown=[[0, 1]])))
    assert stored == dict(enabled=True, position_z=0., rotation_x=0., rotation_y=36000., orientation=[0., 0., 0., 1.],
                          keys=dict(position_z=[[0., 2., 'easeIn'], [10., 3., 'linear']],
                                    orientation=[[20., [0., 1., 0., 0.], 'linear']]))
    json.dumps(stored)
    broken = {layer3d.KEY: dict(enabled=True, keys=dict(position_z=[['x']]))}
    assert sampled_transform({}, broken, 0)[layer3d.SPACE] == layer3d.FLAT


# ---- the same numbers as the engine

@pytest.mark.parametrize('seed', range(10))
def test_matrices_agree_with_the_engine(native, seed):
    rng = random.Random(seed)
    transform = dict(position_x=rng.uniform(0, 1), position_y=rng.uniform(0, 1), scale_x=rng.uniform(.2, 2),
                     scale_y=rng.uniform(.2, 2), rotation=rng.uniform(-400, 400), anchor_x=rng.random(), anchor_y=rng.random())
    effects = deep(position_z=rng.uniform(-1, 1), rotation_x=rng.uniform(-400, 400), rotation_y=rng.uniform(-400, 400),
                   orientation=list(space_math.from_euler(rng.uniform(-180, 180), rng.uniform(-180, 180), rng.uniform(-180, 180))))
    lifted = sampled_transform(transform, effects, 0)
    carry = space_math.multiply(space_math.translation(30, -20, 50), space_math.rotation_y(rng.uniform(-80, 80)),
                                space_math.scaling(1.5, 1.5, 1.5))
    rect, position, rotation, orientation = layer3d.card(WIDTH, HEIGHT, lifted, effects, *SOURCE)
    layer = gpu_scene.Layer('one', gpu_scene.Card('t', rect), is_3d=True, carry=list(carry),
                            transform=gpu_scene.Transform(position=position, rotation=rotation, orientation=orientation))
    told = native.describe_scene(gpu_scene.Scene(WIDTH, HEIGHT, [layer]).to_json())
    world = told['world_matrices'][0]
    left, top, wide, high = rect
    engine = [space_math.point(world, x, y) for x, y in ((left, top), (left+wide, top), (left+wide, top+high), (left, top+high))]
    assert same(layer3d.corners(WIDTH, HEIGHT, lifted, effects, *SOURCE, carry), engine, 1e-6)
    assert len(told['view_projection']) == 16


def test_the_default_camera_shows_depth_zero_at_canvas_scale(native):
    told = native.describe_scene(gpu_scene.Scene(WIDTH, HEIGHT).to_json())
    for x, y in ((0, 0), (WIDTH, HEIGHT), (480, 900)):
        clip_x, clip_y, _depth, w = space_math.projected(told['view_projection'], x, y, 0.)
        assert ((clip_x/w+1)/2*WIDTH, (1-clip_y/w)/2*HEIGHT) == pytest.approx((x, y), abs=1e-6)
    far = space_math.projected(told['view_projection'], 0, 0, 2000.)
    assert 0 < (far[0]/far[3]+1)/2*WIDTH < WIDTH/2, 'further away is nearer the middle'


def test_turns_agree_with_the_engine(native):
    rng = random.Random(3)
    for _ in range(40):
        angles = [rng.uniform(-720, 720) for _ in range(3)]
        assert space_math.from_euler(*angles) == pytest.approx(native.quat_from_euler(*angles), abs=1e-9) or \
            space_math.from_euler(*angles) == pytest.approx([-value for value in native.quat_from_euler(*angles)], abs=1e-9)
        start, end = (space_math.from_euler(*[rng.uniform(-180, 180) for _ in range(3)]) for _ in range(2))
        fraction = rng.random()
        ours, theirs = space_math.slerp(start, end, fraction), native.slerp(start, end, fraction)
        assert abs(sum(a*b for a, b in zip(ours, theirs))) == pytest.approx(1., abs=1e-9)


def test_a_matrix_gives_back_its_turn_and_its_scale():
    rng = random.Random(5)
    for _ in range(40):
        turn = space_math.from_euler(*[rng.uniform(-180, 180) for _ in range(3)])
        factors = [rng.uniform(.2, 3) for _ in range(3)]
        matrix = space_math.multiply(space_math.translation(5, 6, 7), space_math.from_quaternion(turn), space_math.scaling(*factors))
        found, scale = space_math.turn_of(matrix)
        assert abs(sum(a*b for a, b in zip(found, turn))) == pytest.approx(1., abs=1e-9)
        assert scale == pytest.approx(factors, abs=1e-9)
        inverse = space_math.affine_inverse(matrix)
        assert space_math.multiply(matrix, inverse) == pytest.approx(space_math.IDENTITY, abs=1e-9)


# ---- parents in space

def test_binding_in_space_moves_nothing_and_changes_no_value_of_the_child():
    film = project(clip('parent', dict(position_x=.3, scale_x=.5, scale_y=.5, rotation=20), deep(position_z=.4, rotation_y=35.)),
                   clip('child', dict(position_x=.8, position_y=.2, scale_x=.25, scale_y=.25, rotation=-15),
                        deep(position_z=-.2, rotation_x=50.)))
    before, values, stored = corners(film, 'child'), dict(vars(find(film, 'child').transform)), dict(find(film, 'child').effects[layer3d.KEY])
    ref = parenting.bind(film, 'child', 'parent', 0)
    assert same(corners(film, 'child'), before, 1e-6)
    assert vars(find(film, 'child').transform) == values and find(film, 'child').effects[layer3d.KEY] == stored
    assert ref['rest']['space'] == dict(z=.4, rx=0., ry=35., q=[0., 0., 0., 1.])
    assert parenting.ref_of(json.loads(json.dumps(ref))) == ref, 'the reference survives the project file'


def test_a_child_follows_its_parent_away_from_the_viewer_and_around_a_corner():
    film = project(clip('parent', dict(scale_x=.5, scale_y=.5), deep()),
                   clip('child', dict(position_x=.75, scale_x=.1, scale_y=.1), deep()))
    parenting.bind(film, 'child', 'parent', 0)
    before = corners(film, 'child')
    find(film, 'parent').effects = deep(position_z=.5)
    assert same(corners(film, 'child'), [(x, y, z+.5*HEIGHT) for x, y, z in before], 1e-6)
    # The parent turns a quarter about its upright axis: what was to its right is now behind it.
    find(film, 'parent').effects = deep(rotation_y=90.)
    centre = [sum(values)/4 for values in zip(*corners(film, 'child'))]
    assert centre == pytest.approx([WIDTH/2, HEIGHT/2, -.25*WIDTH], abs=1e-6)


def test_an_animated_parent_carries_its_child_at_every_moment():
    film = project(clip('parent', None, deep(keys=dict(rotation_x=[(0, 0.), (1000, 90.)], position_z=[(0, 0.), (1000, 1.)]))),
                   clip('child', dict(position_y=.25, scale_x=.2, scale_y=.2), deep()))
    parenting.bind(film, 'child', 'parent', 0)
    centre = [sum(values)/4 for values in zip(*corners(film, 'child', 1000))]
    # A quarter of the canvas above the parent's middle; tipped a quarter turn about X that is towards the viewer.
    assert centre == pytest.approx([WIDTH/2, HEIGHT/2, HEIGHT-.25*HEIGHT], abs=1e-6)


def test_three_generations_and_binding_below_a_carried_parent_do_not_jump():
    film = project(clip('grand', dict(position_x=.4), deep(rotation_y=20., position_z=.3)),
                   clip('parent', dict(position_x=.6, scale_x=.5, scale_y=.5, rotation=10.)),      # a flat link in the chain
                   clip('child', dict(position_y=.3, scale_x=.2, scale_y=.2), deep(rotation_x=15.)))
    parenting.bind(film, 'parent', 'grand', 0)
    find(film, 'grand').effects = deep(rotation_y=70., position_z=-.2)      # the grandparent has moved on
    before = corners(film, 'child')
    ref = parenting.bind(film, 'child', 'parent', 0)
    assert 'carried_in_space' in ref['rest']
    assert same(corners(film, 'child'), before, 1e-6)
    find(film, 'grand').effects = deep(rotation_y=70., position_z=.8)
    assert same(corners(film, 'child'), [(x, y, z+HEIGHT) for x, y, z in before], 1e-6)
    assert parenting.ref_of(json.loads(json.dumps(ref))) == ref


def test_a_flat_child_is_carried_as_it_always_was_whatever_its_parent_is():
    from twobyteasr.playback.video_compositor import layer_geometry

    def flat_corners(film):
        item = find(film, 'child')
        rig = parenting.Family.of(film).rig(item.effects.get(parenting.KEY))
        local, matrix = layer_geometry(WIDTH, HEIGHT, dict(transform=parenting.carried(dict(vars(item.transform)), rig, 0),
                                                           effects=item.effects), *SOURCE)
        return [matrix.map(x, y) for x, y in ((local.left(), local.top()), (local.right(), local.bottom()))]

    def film_with(parent_effects):
        film = project(clip('parent', dict(position_x=.3, rotation=20), parent_effects), clip('child', dict(position_x=.8, scale_x=.25)))
        parenting.bind(film, 'child', 'parent', 0)
        parent = find(film, 'parent')
        parent.transform.position_x, parent.transform.rotation = .5, 80
        return film

    plain = film_with({})
    lifted = film_with(deep(position_z=.5, rotation_y=40.))
    assert flat_corners(lifted) == flat_corners(plain)


def test_flat_families_keep_the_references_they_always_had():
    film = project(clip('grand', dict(position_x=.4)), clip('parent', dict(position_x=.6)), clip('child'))
    parenting.bind(film, 'parent', 'grand', 0)
    find(film, 'grand').transform.rotation = 30
    ref = parenting.bind(film, 'child', 'parent', 0)
    assert set(ref['rest']) == {'transform', 'carried'}


def test_release_in_space_keeps_the_picture_where_it_is():
    film = project(clip('parent', None, deep()),
                   clip('child', dict(position_x=.8, position_y=.3, scale_x=.2, scale_y=.3, rotation=400.),
                        deep(position_z=.1, rotation_x=30., rotation_y=-500.)))
    parenting.bind(film, 'child', 'parent', 0)
    parent = find(film, 'parent')
    parent.transform.position_x, parent.transform.scale_x, parent.transform.scale_y = .6, .5, .5
    parent.effects = deep(position_z=.7, rotation_y=75., rotation_x=-20.)
    before = corners(film, 'child')
    parenting.release(film, 'child', 0)
    child = find(film, 'child')
    assert parenting.KEY not in child.effects
    assert same(corners(film, 'child'), before, 1e-6)
    # The parent's turn went into the orientation; the child's own rotations kept their whole turns.
    assert child.transform.rotation == 400. and child.effects[layer3d.KEY]['rotation_y'] == -500.
    assert child.effects[layer3d.KEY]['orientation'] != [0., 0., 0., 1.]
    json.dumps(child.effects)


def test_release_in_space_carries_the_childs_own_keys_along():
    keys = deep(keys=dict(position_z=[(0, 0.), (2000, 1.)], rotation_y=[(0, 0.), (2000, 360.)]))
    keys['video_keyframes'] = {'position_x': [[0, .2, 'easeIn'], [1000, .9, 'linear']], 'scale_x': [[0, .2, 'linear'], [2000, .4, 'linear']]}
    film = project(clip('parent', None, deep()), clip('child', dict(scale_y=.2), keys))
    parenting.bind(film, 'child', 'parent', 0)
    parent = find(film, 'parent')
    parent.transform.scale_x = parent.transform.scale_y = .5
    parent.effects = deep(position_z=.3, rotation_y=60.)
    moments = (0, 400, 1000, 1500, 2000)
    before = [corners(film, 'child', ms) for ms in (0, 1000, 2000)]
    parenting.release(film, 'child', 0)
    child = find(film, 'child')
    assert [same(corners(film, 'child', ms), was, 1e-6) for ms, was in zip((0, 1000, 2000), before)] == [True]*3
    assert [point[0] for point in child.effects['video_keyframes']['position_x']] == [0, 1000, 2000]
    assert [point[0] for point in child.effects[layer3d.KEY]['keys']['position_z']] == [0, 1000, 2000]
    assert child.effects['video_keyframes']['position_x'][0][2] == 'easeIn'
    assert child.effects[layer3d.KEY]['keys']['rotation_y'] == [[0, 0., 'linear'], [2000, 360., 'linear']]
    assert moments and layer3d.cleaned(child.effects[layer3d.KEY]) is not None


# ---- the project file

def test_a_project_file_keeps_3d_layers_and_drops_what_is_not_one(tmp_path):
    from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoTrack,
                                                     load_project, save_project)
    stored = deep(position_z=.4, rotation_y=-400., orientation=[0., 3., 0., 4.], keys=dict(rotation_x=[(0, 0.), (2000, 720.)]))
    film = SubtitleProject(
        media=StudioMedia(path='D:/video/game.mp4', duration_ms=12000),
        cues=[StudioCue(id='cue-1', start_ms=100, end_ms=2200, text='one', speaker_id='S01')],
        media_pool=[MediaAsset(asset_id='a', canonical_source='D:/video/game.mp4', duration_ms=12000)],
        video_tracks=[VideoTrack(id='V1', name='V1', clips=[clip('card', None, stored), clip('off', None, {layer3d.KEY: dict(enabled=False, position_z=9.)}),
                                                            clip('plain')])])
    loaded = load_project(save_project(film, tmp_path/'film'))
    effects = {item.id: item.effects for item in loaded.video_tracks[0].clips}
    assert effects['card'][layer3d.KEY] == dict(enabled=True, position_z=.4, rotation_x=0., rotation_y=-400., orientation=[0., .6, 0., .8],
                                                keys=dict(rotation_x=[[0., 0., 'linear'], [2000., 720., 'linear']]))
    assert layer3d.KEY not in effects['off'] and layer3d.KEY not in effects['plain']
