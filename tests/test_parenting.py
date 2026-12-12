"""Parents: a child keeps its place when bound or released, and follows everything its parent does."""
import math
import random
from types import SimpleNamespace

import pytest

from twobyteasr.playback.video_compositor import layer_geometry
from twobyteasr.timeline import layer_placement, parenting

WIDTH, HEIGHT = 1920, 1080
ASPECT = WIDTH/HEIGHT


def clip(identity, transform=None, effects=None, **values):
    from twobyteasr.projects.studio_project import VideoClip, VideoTransform
    return VideoClip(**dict(dict(id=identity, asset_id='a', source_in_ms=0, source_out_ms=10000, timeline_in_ms=0,
                                 timeline_out_ms=10000, transform=VideoTransform(**(transform or {})),
                                 effects=effects or {}), **values))


def project(*clips, size=(WIDTH, HEIGHT), source=(1280, 720)):
    tracks = [SimpleNamespace(id=f'V{number}', name=f'V{number}', clips=[item], locked=False, enabled=True)
              for number, item in enumerate(clips, 1)]
    return SimpleNamespace(video_tracks=tracks, media=SimpleNamespace(width=size[0], height=size[1]), studio_state={},
                           media_pool=[SimpleNamespace(asset_id='a', video_metadata=dict(width=source[0], height=source[1]))])


def find(film, identity):
    return next(item for track in film.video_tracks for item in track.clips if item.id == identity)


def corners(film, identity, ms=0, size=(WIDTH, HEIGHT)):
    """Where the picture's four corners are on the canvas, through the function every painter uses."""
    from twobyteasr.timeline.video_keyframes import sampled_transform
    item = find(film, identity)
    source_ms = item.source_in_ms+(ms-item.timeline_in_ms)*item.playback_rate
    transform = sampled_transform(dict(vars(item.transform)), item.effects, source_ms)
    rig = parenting.Family.of(film).rig(item.effects.get(parenting.KEY))
    local, matrix = layer_geometry(*size, dict(transform=parenting.carried(transform, rig, ms), effects=item.effects), 1280, 720)
    return [matrix.map(x, y) for x, y in ((local.left(), local.top()), (local.right(), local.top()),
                                          (local.right(), local.bottom()), (local.left(), local.bottom()))]


def same(first, second, tolerance=.02):
    return all(math.dist(a, b) <= tolerance for a, b in zip(first, second))


def keyed(**curves):
    return {'video_keyframes': {name: [[ms, value, 'linear'] for ms, value in points] for name, points in curves.items()}}


# ---- one geometry

@pytest.mark.parametrize('seed', range(12))
def test_the_pure_placement_is_the_painters_geometry(seed):
    pick = random.Random(seed)
    transform = dict(position_x=pick.uniform(-1, 2), position_y=pick.uniform(-1, 2), scale_x=pick.uniform(.1, 3),
                     scale_y=pick.uniform(.1, 3), rotation=pick.uniform(-720, 720), anchor_x=pick.random(),
                     anchor_y=pick.random(), fit_mode=pick.choice(('contain', 'cover', 'stretch')))
    effects = {}
    if seed % 3 == 1:
        effects['crop'] = dict(left=10, right=5, top=20, bottom=0, zoom_to_fill=True)
    if seed % 3 == 2:
        effects['fxLayer'] = 'adjustment'
    source = pick.choice(((1280, 720), (720, 1280), (0, 0)))
    local, matrix = layer_geometry(WIDTH, HEIGHT, dict(transform=transform, effects=effects), *source)
    placed = layer_placement.placement(ASPECT, transform, effects, *source)
    for u, v in ((0, 0), (1, 0), (1, 1), (0, 1), (.3, .7)):
        expected = matrix.map(local.x()+u*local.width(), local.y()+v*local.height())
        x, y = layer_placement.point(placed, u, v)
        assert math.dist(expected, (x*HEIGHT, y*HEIGHT)) < .01


# ---- following

def test_binding_changes_no_pixel_position_and_no_value_of_the_child():
    film = project(clip('parent', dict(position_x=.3, scale_x=.5, scale_y=.5, rotation=20)),
                   clip('child', dict(position_x=.8, position_y=.2, scale_x=.25, scale_y=.25, rotation=-15)))
    before, values = corners(film, 'child'), dict(vars(find(film, 'child').transform))
    parenting.bind(film, 'child', 'parent', 0)
    assert same(corners(film, 'child'), before)
    assert vars(find(film, 'child').transform) == values
    assert find(film, 'child').effects[parenting.KEY]['kind'] == 'clip'


def test_a_child_moves_with_its_parent():
    film = project(clip('parent'), clip('child', dict(position_x=.8, scale_x=.25, scale_y=.25)))
    parenting.bind(film, 'child', 'parent', 0)
    before = corners(film, 'child')
    find(film, 'parent').transform.position_x += .1
    find(film, 'parent').transform.position_y -= .2
    assert same(corners(film, 'child'), [(x+.1*WIDTH, y-.2*HEIGHT) for x, y in before])


def test_a_child_turns_around_the_parents_anchor():
    film = project(clip('parent', dict(scale_x=.5, scale_y=.5)), clip('child', dict(position_x=.75, scale_x=.1, scale_y=.1)))
    parenting.bind(film, 'child', 'parent', 0)
    before = corners(film, 'child')
    find(film, 'parent').transform.rotation = 90
    # A quarter turn clockwise about the middle of the canvas, in pixels.
    assert same(corners(film, 'child'), [(WIDTH/2-(y-HEIGHT/2), HEIGHT/2+(x-WIDTH/2)) for x, y in before])


def test_a_child_grows_with_its_parent():
    film = project(clip('parent'), clip('child', dict(position_x=.6, position_y=.6, scale_x=.1, scale_y=.1)))
    parenting.bind(film, 'child', 'parent', 0)
    before = corners(film, 'child')
    find(film, 'parent').transform.scale_x = find(film, 'parent').transform.scale_y = 2
    assert same(corners(film, 'child'), [(WIDTH/2+2*(x-WIDTH/2), HEIGHT/2+2*(y-HEIGHT/2)) for x, y in before])


def test_opacity_is_not_inherited():
    film = project(clip('parent', dict(opacity=.2)), clip('child', dict(opacity=.9)))
    parenting.bind(film, 'child', 'parent', 0)
    rig = parenting.Family.of(film).rig(find(film, 'child').effects[parenting.KEY])
    assert parenting.carried(dict(opacity=.9), rig, 0)['opacity'] == .9


def test_an_animated_parent_carries_its_child_at_every_moment():
    film = project(clip('parent', effects=keyed(position_x=[(0, .5), (1000, .9)])),
                   clip('child', dict(position_x=.2, scale_x=.2, scale_y=.2)))
    before = corners(film, 'child', 500)
    parenting.bind(film, 'child', 'parent', 500)
    assert same(corners(film, 'child', 500), before)
    assert same(corners(film, 'child', 1000), [(x+.2*WIDTH, y) for x, y in before])
    assert same(corners(film, 'child', 0), [(x-.2*WIDTH, y) for x, y in before])


def test_the_parents_own_clock_places_the_child():
    """A parent that starts later, from the middle of its source, at double speed."""
    film = project(clip('parent', effects=keyed(position_y=[(2000, .5), (4000, .7)]), source_in_ms=2000, source_out_ms=6000,
                        timeline_in_ms=1000, timeline_out_ms=3000, playback_rate=2.), clip('child'))
    parenting.bind(film, 'child', 'parent', 1000)
    before = corners(film, 'child', 1000)
    assert same(corners(film, 'child', 1500), [(x, y+.1*HEIGHT) for x, y in before])
    assert same(corners(film, 'child', 9000), [(x, y+.2*HEIGHT) for x, y in before]), 'the last key holds after the parent ends'


def test_moving_the_parents_anchor_with_compensation_leaves_the_child_alone():
    from twobyteasr.studio.anchor_compensation import compensate
    film = project(clip('parent', dict(scale_x=.5, scale_y=.5, rotation=30)), clip('child', dict(position_x=.8)))
    parenting.bind(film, 'child', 'parent', 0)
    before = corners(film, 'child'), corners(film, 'parent')
    parent = find(film, 'parent')
    values, _curves, _drifts = compensate(dict(vars(parent.transform)), {}, (.1, .9), (WIDTH, HEIGHT), (1280, 720))
    for name, value in values.items():
        setattr(parent.transform, name, value)
    assert same(corners(film, 'parent'), before[1], .5) and same(corners(film, 'child'), before[0], .5)


# ---- chains

def test_three_generations_multiply():
    film = project(clip('root'), clip('middle', dict(position_x=.7)), clip('leaf', dict(position_x=.9, scale_x=.1, scale_y=.1)))
    parenting.bind(film, 'leaf', 'middle', 0)
    parenting.bind(film, 'middle', 'root', 0)
    before = corners(film, 'leaf')
    find(film, 'root').transform.position_x += .1
    find(film, 'middle').transform.position_y += .1
    assert same(corners(film, 'leaf'), [(x+.1*WIDTH, y+.1*HEIGHT) for x, y in before])


def test_binding_below_a_parent_that_is_already_being_carried_does_not_jump():
    film = project(clip('root'), clip('middle', dict(position_x=.7)), clip('leaf', dict(position_x=.9, scale_x=.1, scale_y=.1)))
    parenting.bind(film, 'middle', 'root', 0)
    find(film, 'root').transform.rotation = 40
    find(film, 'root').transform.scale_x = find(film, 'root').transform.scale_y = 1.5
    before = corners(film, 'leaf')
    parenting.bind(film, 'leaf', 'middle', 0)
    assert same(corners(film, 'leaf'), before)
    find(film, 'root').transform.position_x += .1
    assert same(corners(film, 'leaf'), [(x+.1*WIDTH, y) for x, y in before])


def test_the_world_transform_of_every_ancestor_is_available():
    film = project(clip('root', dict(position_x=.6)), clip('middle'), clip('leaf'))
    parenting.bind(film, 'middle', 'root', 0)
    parenting.bind(film, 'leaf', 'middle', 0)
    rig = parenting.Family.of(film).rig(find(film, 'leaf').effects[parenting.KEY])
    worlds = parenting.resolve_world_transforms(rig, 0, ASPECT)
    assert len(worlds) == 2                                     # nearest first
    assert math.dist(layer_placement.point(worlds[1], .5, .5), (.6*ASPECT, .5)) < 1e-6


@pytest.mark.parametrize('child,parent', [('a', 'a'), ('a', 'b'), ('a', 'c')])
def test_a_loop_is_refused(child, parent):
    film = project(clip('a'), clip('b'), clip('c'))
    parenting.bind(film, 'b', 'a', 0)
    parenting.bind(film, 'c', 'b', 0)
    with pytest.raises(ValueError, match='循环'):
        parenting.bind(film, child, parent, 0)
    assert parenting.KEY not in find(film, 'a').effects
    assert not parenting.Family.of(film).may_adopt(child, parent)


def test_a_loop_in_a_damaged_project_is_ignored():
    rest = dict(transform={})
    film = project(clip('a', effects={parenting.KEY: dict(kind='clip', clip_id='b', rest=rest)}),
                   clip('b', effects={parenting.KEY: dict(kind='clip', clip_id='a', rest=rest)}))
    assert corners(film, 'a') and corners(film, 'b')


@pytest.mark.parametrize('raw', [None, 5, {}, dict(kind='clip'), dict(kind='planet', clip_id='a'), dict(kind='clip', clip_id='gone'),
                                 dict(kind='clip', clip_id='parent', rest=dict(transform=dict(scale_x='x'), carried=[1, 2])),
                                 dict(kind='mask_anchor', clip_id='parent', mask_id='gone')])
def test_a_parent_that_cannot_be_read_changes_nothing(raw):
    film = project(clip('parent'), clip('child', dict(position_x=.8), {parenting.KEY: raw}))
    free = project(clip('parent'), clip('child', dict(position_x=.8)))
    assert same(corners(film, 'child'), corners(free, 'child'))


# ---- letting go

def test_release_keeps_the_picture_where_it_is():
    film = project(clip('parent'), clip('child', dict(position_x=.8, position_y=.3, scale_x=.2, scale_y=.3, rotation=10)))
    parenting.bind(film, 'child', 'parent', 0)
    parent = find(film, 'parent').transform
    parent.position_x, parent.rotation, parent.scale_x, parent.scale_y = .6, 75, .5, .5
    before = corners(film, 'child')
    parenting.release(film, 'child', 0)
    assert parenting.KEY not in find(film, 'child').effects
    assert same(corners(film, 'child'), before)


def test_release_carries_the_childs_own_keyframes_along():
    film = project(clip('parent'), clip('child', dict(scale_x=.2, scale_y=.2), dict(
        keyed(position_x=[(0, .2), (1000, .8)], position_y=[(0, .5), (500, .7)], rotation=[(0, 0), (1000, 90)],
              scale_x=[(0, .2), (1000, .4)]))))
    parenting.bind(film, 'child', 'parent', 0)
    parent = find(film, 'parent').transform
    parent.position_x, parent.rotation, parent.scale_x, parent.scale_y = .4, 30, 1.5, 1.5
    before = {ms: corners(film, 'child', ms) for ms in (0, 250, 500, 750, 1000)}
    parenting.release(film, 'child', 500)
    for ms, expected in before.items():
        assert same(corners(film, 'child', ms), expected, .6), ms


def test_release_without_rotation_keeps_each_curves_own_keys_and_easing():
    film = project(clip('parent'), clip('child', effects={'video_keyframes': {'position_x': [[0, .2, 'ease_in'], [1000, .8, 'hold']]}}))
    parenting.bind(film, 'child', 'parent', 0)
    find(film, 'parent').transform.position_x = .6
    parenting.release(film, 'child', 0)
    curve = find(film, 'child').effects['video_keyframes']['position_x']
    assert [(ms, ease) for ms, _value, ease in curve] == [(0, 'ease_in'), (1000, 'hold')]
    assert [value for _ms, value, _ease in curve] == pytest.approx([.3, .9])


def test_changing_parents_does_not_jump():
    film = project(clip('one'), clip('two', dict(position_x=.1, rotation=50)), clip('child', dict(position_x=.8, scale_x=.2, scale_y=.2)))
    parenting.bind(film, 'child', 'one', 0)
    find(film, 'one').transform.rotation = -35
    before = corners(film, 'child')
    parenting.bind(film, 'child', 'two', 0)
    assert same(corners(film, 'child'), before)
    find(film, 'two').transform.position_y += .1
    assert same(corners(film, 'child'), [(x, y+.1*HEIGHT) for x, y in before])


def test_children_of_removed_clips_are_released_where_they_stood():
    film = project(clip('parent'), clip('child', dict(position_x=.8, scale_x=.2, scale_y=.2)))
    parenting.bind(film, 'child', 'parent', 0)
    find(film, 'parent').transform.position_x = .7
    before, old = corners(film, 'child'), parenting.Family.of(film)
    film.video_tracks[0].clips = []
    assert parenting.release_orphans(film, old, 0) == ['child']
    assert same(corners(film, 'child'), before) and parenting.KEY not in find(film, 'child').effects


def test_a_locked_child_is_refused():
    film = project(clip('parent'), clip('child'))
    film.video_tracks[1].locked = True
    with pytest.raises(ValueError, match='锁定'):
        parenting.bind(film, 'child', 'parent', 0)


def test_a_new_canvas_shape_moves_no_child_of_an_untouched_parent():
    film = project(clip('parent', dict(position_x=.3, rotation=30, scale_x=.5, scale_y=.5)), clip('child', dict(position_x=.8)))
    parenting.bind(film, 'child', 'parent', 0)
    bound = corners(film, 'child', size=(1080, 1920))
    parenting.release(film, 'child', 0)
    assert same(bound, corners(film, 'child', size=(1080, 1920)))


# ---- a tracked object as the parent

def mask(boxes, identity='m', kind='rect'):
    return dict(id=identity, use='none', feather=0, expand=0, invert=False, start_ms=0, end_ms=10000,
                keys=[dict(ms=ms, manual=False, shape=dict(kind=kind, coords=box)) for ms, box in boxes])


def test_a_child_follows_the_tracked_object():
    film = project(clip('film', effects=dict(object_masks=[mask([(0, (.1, .4, .3, .6)), (1000, (.5, .5, .7, .7))])])),
                   clip('arrow', dict(position_x=.2, position_y=.3, scale_x=.1, scale_y=.1)))
    before = corners(film, 'arrow')
    parenting.bind(film, 'arrow', 'film', 0, mask_id='m')
    assert find(film, 'arrow').effects[parenting.KEY]['kind'] == 'mask_anchor'
    assert same(corners(film, 'arrow'), before)
    assert same(corners(film, 'arrow', 1000), [(x+.4*WIDTH, y+.1*HEIGHT) for x, y in before])
    assert same(corners(film, 'arrow', 500), [(x+.2*WIDTH, y+.05*HEIGHT) for x, y in before])
    assert same(corners(film, 'arrow', 5000), corners(film, 'arrow', 1000)), 'the last position holds'


def test_a_child_grows_with_the_tracked_object_unless_told_not_to():
    boxes = [(0, (.4, .4, .6, .6)), (1000, (.3, .3, .7, .7))]
    film = project(clip('film', effects=dict(object_masks=[mask(boxes)])), clip('label', dict(scale_x=.1, scale_y=.1)))
    before = corners(film, 'label')
    parenting.bind(film, 'label', 'film', 0, mask_id='m')
    assert same(corners(film, 'label', 1000), [(WIDTH/2+2*(x-WIDTH/2), HEIGHT/2+2*(y-HEIGHT/2)) for x, y in before])
    parenting.bind(film, 'label', 'film', 0, mask_id='m', follow_size=False)
    assert same(corners(film, 'label', 1000), before)


def test_the_tracked_object_moves_with_its_own_clip():
    film = project(clip('film', effects=dict(object_masks=[mask([(0, (.1, .4, .3, .6))])])), clip('arrow', dict(scale_x=.1, scale_y=.1)))
    parenting.bind(film, 'arrow', 'film', 0, mask_id='m')
    before = corners(film, 'arrow')
    find(film, 'film').transform.position_x += .25
    assert same(corners(film, 'arrow'), [(x+.25*WIDTH, y) for x, y in before])


def test_a_clip_cannot_follow_an_object_in_its_own_picture():
    film = project(clip('film', effects=dict(object_masks=[mask([(0, (.1, .4, .3, .6))])])))
    with pytest.raises(ValueError, match='循环'):
        parenting.bind(film, 'film', 'film', 0, mask_id='m')


def test_frames_where_the_object_was_lost_are_bridged():
    track = parenting.anchor_curves(mask([(0, (.1, .1, .3, .3)), (500, (0, 0, 0, 0)), (1000, (.5, .1, .7, .3))]))
    assert parenting.anchor_at(track, 500)[0] == pytest.approx(.4)


def test_tracking_jitter_is_smoothed_and_steady_movement_is_not_delayed():
    def track(noise):
        return parenting.anchor_curves(mask([(index*40, (.1+index*.005+noise(index), .4, .3+index*.005+noise(index), .6))
                                             for index in range(50)]))
    steady = track(lambda index: 0.)
    for index in range(50):
        assert parenting.anchor_at(steady, index*40)[0] == pytest.approx(.2+index*.005, abs=1e-6)
    shaky = track(lambda index: .002*(-1)**index)
    middle = [parenting.anchor_at(shaky, index*40)[0]-(.2+index*.005) for index in range(5, 45)]
    assert max(map(abs, middle)) < .0007


# ---- what the rig is made of

def test_a_rig_is_plain_data_detached_from_the_project():
    import json
    import marshal
    film = project(clip('parent', effects=keyed(position_x=[(0, .5), (1000, .9)])), clip('child'))
    parenting.bind(film, 'child', 'parent', 0)
    rig = parenting.Family.of(film).rig(find(film, 'child').effects[parenting.KEY])
    assert json.loads(json.dumps(rig)) == marshal.loads(marshal.dumps(rig)) == rig
    before = parenting.carry(rig, 700, ASPECT)
    find(film, 'parent').transform.position_y = 3
    find(film, 'parent').effects['video_keyframes']['position_x'][1][1] = 0
    assert parenting.carry(rig, 700, ASPECT) == before


def test_a_parent_being_dragged_carries_its_children_before_the_edit_is_stored():
    film = project(clip('parent', effects=keyed(position_x=[(0, .5), (1000, .9)])), clip('child'))
    parenting.bind(film, 'child', 'parent', 0)
    live = parenting.Family.of(film, live={'parent': dict(position_x=.7)})
    moved = parenting.carry(live.rig(find(film, 'child').effects[parenting.KEY]), 0, ASPECT)
    assert layer_placement.point(moved, 0, 0) == pytest.approx((.2*ASPECT, 0))
