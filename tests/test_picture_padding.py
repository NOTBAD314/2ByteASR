"""``timeline/picture_padding.py``, the numbers: a clip's values rewritten for a picture with margins.

The old picture's corners must land on the same canvas points, every stored fraction on the same
pixels, and nothing handed in may change. What the conversion looks like is in
``test_picture_padding_pixels.py``.
"""
from __future__ import annotations

import copy
import random
import re
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.media import redaction
from twobyteasr.playback import layer_crop
from twobyteasr.projects.studio_project import VideoTransform
from twobyteasr.timeline import layer3d, object_masks, parenting, picture_padding, space_math
from twobyteasr.timeline.layer_placement import placement, point
from twobyteasr.timeline.picture_padding import CannotPad, Padding, even, padded, padded_child
from twobyteasr.timeline.video_keyframes import sampled_transform

CANVASES = {'16:9': (1920, 1080), '9:16': (1080, 1920), '1:1': (1080, 1080)}
PICTURES = {'landscape': (1600, 901), 'portrait': (747, 1330), 'square': (1001, 1001)}
MOMENTS = (0, 210, 555, 1000, 1480, 4000)
CLOSE = 1e-6            # of the canvas


def pose(rng, fit='contain', most=3.):
    return VideoTransform(position_x=rng.uniform(-.5, 1.5), position_y=rng.uniform(-.5, 1.5),
                          scale_x=rng.uniform(.05, most), scale_y=rng.uniform(.05, most), rotation=rng.uniform(0, 360),
                          opacity=rng.random(), anchor_x=rng.random(), anchor_y=rng.random(), fit_mode=fit)


def keys(rng, low, high, count=3):
    stamps = sorted(rng.sample(range(0, 1500), count))
    return [[stamp, rng.uniform(low, high), rng.choice(('linear', 'ease-in-out', 'hold', 'bezier:0.2,0,0.1,1.3'))]
            for stamp in stamps]


def moving(rng):
    return {'video_keyframes': dict(scale_x=keys(rng, .1, 2.5), scale_y=keys(rng, .1, 2.5), position_x=keys(rng, -.2, 1.2),
                                    rotation=keys(rng, -200, 500))}


def clip(identity, size, transform, effects=None, start=0):
    return dict(id=identity, asset_id=f'of-{identity}', size=size, transform=transform, effects=effects or {},
                timeline_in_ms=start, source_in_ms=0, playback_rate=1.)


def media(clips):
    return [dict(asset_id=item['asset_id'], video_metadata=dict(width=item['size'][0], height=item['size'][1])) for item in clips]


def family(clips):
    return parenting.Family([dict(id=item['id'], clips=[item]) for item in clips], media(clips))


def canvas_points(clips, identity, ms, aspect, corners=((0, 0), (1, 0), (1, 1), (0, 1))):
    """Where points of a clip's picture are on the canvas (canvas units, with depth), parents included."""
    item = next(item for item in clips if item['id'] == identity)
    relatives = family(clips)
    transform = sampled_transform(dict(vars(item['transform'])), item['effects'], ms-item['timeline_in_ms'])
    rig = relatives.rig(item['effects'].get(parenting.KEY))
    if layer3d.is_space(transform):
        matrix = layer3d.placement(aspect, transform, item['effects'], *item['size'])
        if rig:
            matrix = space_math.multiply(parenting.carry_in_space(rig, ms, aspect), matrix)
        return [space_math.point(matrix, x, y) for x, y in corners]
    matrix = placement(aspect, transform, item['effects'], *item['size'])
    carry = parenting.carry(rig, ms, aspect)
    return [(*point(carry, *point(matrix, x, y)), 0.) for x, y in corners]


def pad_clip(clips, identity, pad, canvas):
    """The project after the picture of ``identity`` got its margins, as 「做成木偶」 changes it."""
    target = next(item for item in clips if item['id'] == identity)
    transform, effects = padded(target['transform'], target['effects'], pad, canvas)
    result = []
    for item in clips:
        if item is target:
            result.append(dict(item, transform=transform, effects=effects, size=pad.shown))
        else:
            result.append(dict(item, effects=padded_child(item['effects'], identity, pad, canvas, target['transform'],
                                                          target['effects'])))
    return result


def same_place(before, after, identity, pad, canvas, moments=MOMENTS, close=CLOSE):
    """Every clip's picture where it was; the padded one's old corners, not its new ones."""
    aspect = canvas[0]/canvas[1]
    inside = [(pad.x(x), pad.y(y)) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))]
    for item in before:
        for ms in moments:
            old = canvas_points(before, item['id'], ms, aspect)
            new = canvas_points(after, item['id'], ms, aspect, inside) if item['id'] == identity \
                else canvas_points(after, item['id'], ms, aspect)
            worst = max(abs(a-b) for first, second in zip(old, new) for a, b in zip(first, second))
            assert worst <= close*max(1., aspect), (item['id'], ms, worst)


# ---- the sheet

def test_even_margins_are_the_documents_stage():
    """The document of the same picture lays its stage around exactly this rectangle."""
    from twobyteasr.puppet.document import new_document
    for width in (1, 2, 3, 5, 6, 7, 10, 99, 101, 747, 1330, 1365, 1920, 4095):
        for height in (1, 2, 6, 10, 333, 901, 1080, 4096):
            for margin in (.25, .1, .333):
                pad = even(width, height, margin)
                stage = new_document(puppet_id='p', name='n', width=width, height=height, texture_sha='0'*64,
                                     margin=margin)['stage']
                assert (-pad.left, -pad.top, *pad.size) == (stage['x'], stage['y'], stage['width'], stage['height'])
    assert even(1000, 600) == Padding(1000, 600, 250, 150, 250, 150) and even(1000, 600).size == (1500, 900)


def test_shown_is_the_size_the_app_decodes_the_sheet_at():
    """A still longer than 4096 pixels is made smaller on import, so pixel lengths shrink with it."""
    from PIL import Image
    from twobyteasr.media.animated_gif import STILL_IMAGE_MAX_SIDE
    for size in ((1000, 600), (2731, 100), (2730, 4096), (3001, 2999), (4096, 4096), (4096, 7), (333, 3999)):
        pad = even(*size)
        sheet = Image.new('L', pad.size)
        if max(sheet.size) > STILL_IMAGE_MAX_SIDE:
            sheet.thumbnail((STILL_IMAGE_MAX_SIDE, STILL_IMAGE_MAX_SIDE))
        assert pad.shown == sheet.size, size


# ---- where the picture is

@pytest.mark.parametrize('fit', ('contain', 'cover', 'stretch'))
@pytest.mark.parametrize('canvas', CANVASES)
@pytest.mark.parametrize('picture', PICTURES)
def test_corners_stay_on_the_canvas(picture, canvas, fit):
    rng = random.Random(f'{picture}{canvas}{fit}')
    size, canvas = PICTURES[picture], CANVASES[canvas]
    for pad in (even(*size), Padding(*size, 10, 333, 47, 0)):
        for _ in range(6):
            for effects in ({}, moving(rng), {'layer3d': dict(enabled=True, position_z=rng.uniform(-1, 1), rotation_x=30., rotation_y=-70.)}):
                before = [clip('a', size, pose(rng, fit), effects)]
                after = pad_clip(before, 'a', pad, canvas)
                same_place(before, after, 'a', pad, canvas)
                new = after[0]['transform']
                assert isinstance(new, VideoTransform) and new.fit_mode == fit
                assert (new.position_x, new.position_y, new.rotation, new.opacity) == tuple(
                    getattr(before[0]['transform'], name) for name in ('position_x', 'position_y', 'rotation', 'opacity'))


@pytest.mark.parametrize('fit', ('contain', 'cover', 'stretch'))
@pytest.mark.parametrize('crop', (dict(left=10, right=25, top=5, bottom=30), dict(left=10), dict(), dict(left=10, feather=40),
                                  dict(left=10, right=25, top=5, bottom=30, feather=40), dict(left=49.7, right=49.7, top=10),
                                  dict(left=20, top=30, shape='ellipse', feather=20), dict(left=30, right=30, top=20, bottom=20, invert=True),
                                  dict(shape='pen', path=[[.1, .2], [.8, .1], [.7, .9]]),
                                  dict(shape='pen', feather=10, path=[[0, .2], [.8, .1], [.7, 1], [0, .8]])))
def test_filled_crop_stays_on_the_canvas(fit, crop):
    """铺满画布: fitted by what the crop leaves. The scale changes only where that is more of the picture than before."""
    rng = random.Random(str((fit, crop)))
    for size, canvas in ((PICTURES['landscape'], CANVASES['9:16']), (PICTURES['square'], CANVASES['16:9'])):
        pad = even(*size)
        before = [clip('a', size, pose(rng, fit, .4), dict(moving(rng), crop=dict(crop, zoom_to_fill=True)))]
        before[0]['effects']['video_keyframes'].update(scale_x=keys(rng, .1, .4), scale_y=keys(rng, .1, .4))
        after = pad_clip(before, 'a', pad, canvas)
        same_place(before, after, 'a', pad, canvas)
        assert after[0]['effects']['crop']['zoom_to_fill'] is True
        cut = layer_crop.of(after[0]['effects'])
        if cut.right-cut.left == pytest.approx(layer_crop.of(before[0]['effects']).span[0]/1.5, rel=2e-3) and cut.span[0] > .01:
            assert after[0]['transform'].scale_x == pytest.approx(before[0]['transform'].scale_x, rel=2e-3)


def test_a_filled_rectangle_keeps_its_switch_scale_and_anchor():
    old = VideoTransform(scale_x=.7, scale_y=.9, anchor_x=.2, anchor_y=.6)
    new, effects = padded(old, {'crop': dict(left=10., right=20., top=5., bottom=0., zoom_to_fill=True)}, even(1000, 600), (1920, 1080))
    assert new == old
    assert effects['crop'] == pytest.approx(dict(left=350/15, right=450/15, top=180/9, bottom=150/9, feather=0., zoom_to_fill=True))


@pytest.mark.parametrize('modifiers', (
    dict(scale=dict(kind='wiggle', amplitude=.4, seed=3)), dict(scale=dict(kind='elastic', amplitude=2.)),
    dict(scale=dict(kind='bounce')), dict(scale=dict(kind='loop', mode='pingpong')), dict(scale=dict(kind='loop', mode='continue')),
    dict(position=dict(kind='wiggle', amplitude=.2), rotation=dict(kind='elastic'))))
def test_modifiers_move_the_picture_as_before(modifiers):
    rng = random.Random(str(modifiers))
    effects = dict(moving(rng), video_keyframe_modifiers=modifiers)
    effects['video_keyframes'].update(scale_x=[[0, .5, 'linear'], [500, 1.5, 'linear']], scale_y=[[0, 1., 'linear'], [700, 2., 'linear']])
    size, canvas = PICTURES['portrait'], CANVASES['16:9']
    before = [clip('a', size, pose(rng), effects)]
    after = pad_clip(before, 'a', even(*size), canvas)
    same_place(before, after, 'a', even(*size), canvas, moments=range(0, 2000, 70))
    assert after[0]['effects']['video_keyframe_modifiers'] is modifiers


def test_picture_in_picture_keys():
    from twobyteasr.timeline.pip_keyframes import sample_transform
    rows = [dict(source_ms=0, curve='spring', position_x=.2, position_y=.3, scale_x=.4, scale_y=.5, rotation=350., opacity=1.),
            dict(source_ms=900, curve='linear', position_x=.8, rotation=20.)]          # left out: the field's default, scale 1
    size, canvas, pad = PICTURES['landscape'], CANVASES['1:1'], even(*PICTURES['landscape'])
    transform = VideoTransform(anchor_x=.3, anchor_y=.9)
    new, effects = padded(transform, {'pip_keyframes': rows}, pad, canvas)
    for ms in (0, 100, 450, 900, 2000):
        old_pose = sample_transform({'pip_keyframes': rows}, ms, transform)
        new_pose = sample_transform(effects, ms, new)
        first, second = (placement(1., values, {}, *sheet) for values, sheet in ((old_pose, size), (new_pose, pad.shown)))
        for x, y in ((0, 0), (1, 1), (1, 0)):
            assert point(second, pad.x(x), pad.y(y)) == pytest.approx(point(first, x, y), abs=CLOSE)
    assert [row['curve'] for row in effects['pip_keyframes']] == ['spring', 'linear']


def test_scale_past_the_limit_is_refused():
    pad = even(1000, 1000)
    padded(VideoTransform(scale_x=20/1.5), {}, pad, (1920, 1080))
    for transform, effects in (
            (VideoTransform(scale_x=13.4), {}), (VideoTransform(scale_y=19), {}),
            (VideoTransform(), {'video_keyframes': dict(scale_y=[[0, 1., 'linear'], [10, 14., 'linear']])}),
            (VideoTransform(), {'pip_keyframes': [dict(source_ms=0, scale_x=14.)]}),
            (VideoTransform(scale_x=12.), {'video_keyframe_modifiers': dict(scale=dict(kind='wiggle', amplitude=.5))}),
            (VideoTransform(), {'video_keyframe_modifiers': dict(scale=dict(kind='elastic', amplitude=3.)),
                                'video_keyframes': dict(scale_x=[[0, 1., 'linear'], [100, 12., 'linear']])})):
        with pytest.raises(CannotPad) as refused:
            padded(transform, effects, pad, (1920, 1080))
        assert refused.value.code == 'scale'


def test_a_scale_that_stays_may_be_at_the_limit():
    """A filled crop shows the same box with and without margins: nothing is written, so nothing can pass the limit."""
    crop, shake = dict(left=10., right=10., top=10., bottom=10., zoom_to_fill=True), {'video_keyframe_modifiers': {'scale': dict(kind='wiggle', amplitude=.5, frequency=2.)}}
    made, _effects = padded(VideoTransform(scale_x=15., scale_y=15.), dict(crop=crop, **shake), even(400, 300), (1920, 1080))
    assert (made.scale_x, made.scale_y) == (15., 15.)
    with pytest.raises(CannotPad):
        padded(VideoTransform(scale_x=15., scale_y=15.), shake, even(400, 300), (1920, 1080))


def test_an_adjustment_layer_is_the_canvas_not_a_picture():
    effects = {'fxLayer': 'adjustment', 'object_masks': [{'id': 'm'}], 'crop': dict(left=10)}
    old = VideoTransform(scale_x=2., anchor_x=.1)
    new, after = padded(old, effects, even(640, 480), (1920, 1080))
    assert new == old and new is not old and after == effects


# ---- parents

def people(rng, size_of, *, space=False, crop=None):
    """grandparent <- parent <- child, each moving, each bound while the others were already carried."""
    clips = [clip('grand', size_of['landscape'], pose(rng), moving(rng)),
             clip('parent', size_of['portrait'], pose(rng), dict(moving(rng), **({'crop': crop} if crop else {})), start=100),
             clip('child', size_of['square'], pose(rng), moving(rng), start=200),
             clip('other', size_of['square'], pose(rng), moving(rng))]
    if space:
        for item in clips[:space]:
            item['effects']['layer3d'] = dict(
                enabled=True, position_z=rng.uniform(-.5, .5), rotation_x=rng.uniform(-60, 60), rotation_y=rng.uniform(-60, 60),
                keys=dict(rotation_y=[[0, 0., 'linear'], [900, 50., 'linear']], position_z=[[0, 0., 'linear'], [700, .4, 'linear']]))
    return clips


def hang(clips, child, parent, ms, canvas, **mask):
    relatives = family(clips)
    link = relatives.reference(parent, ms, canvas[0]/canvas[1], **mask)
    item = next(item for item in clips if item['id'] == child)
    item['effects'] = dict(item['effects'], parentRef=link)


@pytest.mark.parametrize('space', (0, 1, 3, 4))
@pytest.mark.parametrize('crop', (None, dict(left=15, right=20, top=10, bottom=5, zoom_to_fill=True), dict(left=15, feather=30, zoom_to_fill=True)))
def test_parents_and_children_stay_where_they_are(space, crop):
    """Whichever of three generations gets the margins, and with 3D layers among them."""
    bound_to_a_moving_one = 0
    for seed in range(3):
        rng = random.Random(f'{seed}{space}{crop}')
        for canvas in CANVASES.values():
            clips = people(rng, PICTURES, space=space, crop=crop)
            hang(clips, 'parent', 'grand', 350, canvas)
            hang(clips, 'child', 'parent', 620, canvas)
            hang(clips, 'other', 'parent', 900, canvas)
            if space >= 3:
                assert 'space' in clips[2]['effects']['parentRef']['rest'] and 'carried_in_space' in clips[2]['effects']['parentRef']['rest']
            bound_to_a_moving_one += 'carried' in clips[2]['effects']['parentRef']['rest']
            for identity in ('grand', 'parent', 'child'):
                size = next(item['size'] for item in clips if item['id'] == identity)
                for pad in (even(*size), Padding(*size, 40, 300, 7, 11)):
                    before = copy.deepcopy(clips)
                    after = pad_clip(clips, identity, pad, canvas)
                    assert clips == before, 'nothing handed in is changed'
                    same_place(clips, after, identity, pad, canvas, close=1e-6 if not space else 4e-6)
    assert bound_to_a_moving_one


def test_the_crop_at_rest_may_differ_from_the_crop_now():
    """Bound while 铺满 was on, switched off later (and the other way round)."""
    canvas, rng = CANVASES['9:16'], random.Random(7)
    filled = dict(left=15, right=20, top=10, bottom=5, zoom_to_fill=True)
    for then, now in ((filled, None), (None, filled), (filled, dict(left=40)), (dict(filled, feather=20, left=0), filled)):
        clips = people(rng, PICTURES, crop=then)
        hang(clips, 'child', 'parent', 500, canvas)
        clips[1]['effects'] = {name: value for name, value in dict(clips[1]['effects'], crop=now).items() if value}
        pad = even(*clips[1]['size'])
        same_place(clips, pad_clip(clips, 'parent', pad, canvas), 'parent', pad, canvas)


def test_a_link_with_values_left_out():
    """A rest that names only some values stands for the defaults and the parent's own fit."""
    canvas, rng = CANVASES['16:9'], random.Random(3)
    for rest in ({}, dict(transform={}), dict(transform=dict(scale_x=.004, position_x=.1)), dict(transform=dict(fit_mode='stretch', anchor_x=.2))):
        clips = people(rng, PICTURES)
        clips[1]['transform'].fit_mode = 'cover'
        clips[2]['effects']['parentRef'] = dict(kind='clip', clip_id='parent', rest=rest, note='kept')
        pad = even(*clips[1]['size'])
        after = pad_clip(clips, 'parent', pad, canvas)
        same_place(clips, after, 'parent', pad, canvas, close=1e-6*300)     # a rest at 1 % scale magnifies the rounding
        assert after[2]['effects']['parentRef']['note'] == 'kept'


def test_other_links_are_left_alone():
    pad, transform = even(100, 100), VideoTransform()
    for effects in ({}, {'blendMode': 'screen'}, {'parentRef': dict(kind='clip', clip_id='b', rest={})}, {'parentRef': 'damaged'}):
        assert padded_child(effects, 'a', pad, (16, 9), transform, {}) is effects
    effects = {'parentRef': dict(kind='clip', clip_id='a', rest={})}
    assert padded_child(effects, 'a', pad, (16, 9), transform, {'fxLayer': 'adjustment'}) is effects


def tracked(*boxes, identity='m', kind='rect', **values):
    Key, Shape = object_masks.Key, object_masks.Shape
    made = tuple(Key(ms, Shape.box(kind, box)) for ms, box in boxes)
    return object_masks.ObjectMask(identity, made, **dict(dict(use='cover', start_ms=0, end_ms=5000), **values)).to_dict()


@pytest.mark.parametrize('sized', (True, False))
@pytest.mark.parametrize('space', (0, 3))
def test_children_of_a_mask_stay_on_it(sized, space):
    canvas = CANVASES['16:9']
    moving_mask = tracked((0, (.1, .2, .4, .5)), (40, (.12, .2, .42, .52)), (80, (.15, .22, .47, .5)), (900, (.5, .1, .9, .8)))
    for row in (moving_mask, tracked((0, (.2, .3, .5, .9))), tracked((0, (0., .3, .5, 1.)), feather=12.), tracked((0, (-.2, .3, .5, 1.3)), (300, (-.2, .3, .5, 1.3)))):
        rng = random.Random(5)
        clips = people(rng, PICTURES, space=space)
        clips[1]['effects']['object_masks'] = [tracked((0, (0, 0, 1, 1)), identity='first'), row]
        hang(clips, 'parent', 'grand', 350, canvas)
        hang(clips, 'child', 'parent', 450, canvas, mask_id='m', follow_size=sized)
        hang(clips, 'other', 'child', 700, canvas)
        for pad in (even(*clips[1]['size']), Padding(*clips[1]['size'], 40, 300, 7, 11)):
            after = pad_clip(clips, 'parent', pad, canvas)
            same_place(clips, after, 'parent', pad, canvas, close=4e-6)


AT_THE_BOTTOM = {
    'resting': tracked((0, (.2, .3, .5, 1.)), (700, (.2, .3, .5, 1.)), feather=12.),
    'resting in a corner': tracked((0, (.6, .5, 1., 1.)), expand=-9),
    'resting ellipse': tracked((0, (.2, .3, .7, 1.1)), kind='ellipse', feather=20.),
    'moving along': tracked((0, (.1, .3, .5, 1.)), (900, (.5, .1, .9, 1.)), feather=12.),
    'moving away': tracked((100, (.1, .3, .5, 1.)), (600, (.1, .3, .5, 1.)), (1400, (.5, .1, .9, .7)), edge=-40),
}


@pytest.mark.parametrize('sized', (True, False))
@pytest.mark.parametrize('space', (0, 3))
@pytest.mark.parametrize('name', AT_THE_BOTTOM)
def test_children_of_a_mask_that_is_drawn_on_stay_on_it(name, space, sized):
    """The outline goes on into the margin, so its middle and size are others."""
    canvas, rng = CANVASES['16:9'], random.Random(5)
    row = AT_THE_BOTTOM[name]
    clips = people(rng, PICTURES, space=space)
    clips[1]['effects']['object_masks'] = [row]
    hang(clips, 'parent', 'grand', 350, canvas)
    hang(clips, 'child', 'parent', 450, canvas, mask_id='m', follow_size=sized)
    changed_since = copy.deepcopy(clips)            # the mask was made larger after binding: the child has moved
    for key in changed_since[1]['effects']['object_masks'][0]['keys']:
        key['shape']['coords'][0] -= .15
    for project in (clips, changed_since):
        for pad in (even(*project[1]['size']), Padding(*project[1]['size'], 40, 300, 7, 11)):
            after = pad_clip(project, 'parent', pad, canvas)
            first, *others = after[1]['effects']['object_masks']
            assert first['id'] == 'm' and first['keys'][0]['shape'] != padded(
                VideoTransform(), {'object_masks': [dict(row, feather=0., expand=0, edge=0)]}, pad, canvas)[1]['object_masks'][0]['keys'][0]['shape']
            assert [object_masks.ObjectMask.from_dict(other).use for other in others] == ['none']*name.startswith('moving')
            assert all(not object_masks.ObjectMask.from_dict(other).active_at(ms) for other in others for ms in (0, 500, 90_000))
            same_place(project, after, 'parent', pad, canvas, close=4e-6)


def test_a_mask_that_moved_to_the_padded_clip():
    """``Family`` finds a mask that was cut out to a layer of its own there; the link still names the old layer."""
    canvas, rng = CANVASES['16:9'], random.Random(5)
    clips = people(rng, PICTURES)
    clips[1]['effects']['object_masks'] = [tracked((0, (.1, .2, .4, .5)), (900, (.5, .1, .9, .8)))]
    hang(clips, 'child', 'parent', 450, canvas, mask_id='m')
    clips[2]['effects']['parentRef']['clip_id'] = 'grand'
    pad, target = even(*clips[1]['size']), clips[1]
    assert family(clips).parent_of('child')['clip_id'] == 'parent'
    transform, effects = padded(target['transform'], target['effects'], pad, canvas)
    arguments = (clips[2]['effects'], 'parent', pad, canvas, target['transform'], target['effects'])
    assert padded_child(*arguments) is clips[2]['effects'], 'by the stored id it hangs on another clip'
    after = [clips[0], dict(target, transform=transform, effects=effects, size=pad.shown),
             dict(clips[2], effects=padded_child(*arguments, leads_to='parent')), clips[3]]
    same_place(clips, after, 'parent', pad, canvas)


def test_sheets_the_app_shows_smaller():
    canvas, rng = CANVASES['9:16'], random.Random(11)
    size = (4096, 3001)
    clips = people(rng, dict(PICTURES, portrait=size), crop=dict(left=15, right=20, top=10, bottom=5, zoom_to_fill=True))
    hang(clips, 'child', 'parent', 450, canvas)
    pad = even(*size)
    assert pad.shown == (4096, 3001) and pad.size == (6144, 4501)       # its shape is not quite the sheet's
    same_place(clips, pad_clip(clips, 'parent', pad, canvas), 'parent', pad, canvas, close=2e-6)


# ---- what lies on the picture

def test_crop_edges_and_soft_edge_keep_their_pixels():
    """Cut sides move, the others stay open; the soft edge keeps its length in pixels."""
    pad = even(1000, 600)                                   # the sheet is 1500 x 900
    _new, effects = padded(VideoTransform(), {'crop': dict(left=10., top=20., feather=50.)}, pad, (1920, 1080))
    crop = effects['crop']
    assert (crop['left'], crop['top']) == pytest.approx((350/15, 270/9)) and crop['right'] == crop['bottom'] == 0
    cut = layer_crop.of(effects)
    assert cut.feather*min(cut.span[0]*1500, cut.span[1]*900) == pytest.approx(.5*480)
    for raw in (dict(shape='ellipse'), dict(invert=True, left=5, feather=20)):      # the shape is measured from every side
        made = padded(VideoTransform(), {'crop': raw}, pad, (1920, 1080))[1]['crop']
        assert all(made[name] > 16 for name in layer_crop.EDGES)
    for raw in ({}, dict(left=0, feather=30), dict(shape='pen', path=[[.1, .1]])):
        assert 'crop' not in padded(VideoTransform(), {'crop': raw}, pad, (1920, 1080))[1], 'it cut nothing'


def test_a_pen_contour_past_the_border_leaves_the_border_hard():
    """Every pixel of the old picture is as far from the next one left out as it was, so the soft edge is the same."""
    from tests.test_picture_padding_pixels import AT_THE_BORDER, PAST_THE_BORDER
    from twobyteasr.playback.crop_shape import mask
    size = (400, 300)
    for pad in (even(*size), Padding(*size, 60, 33, 100, 41)):
        for path in (AT_THE_BORDER, PAST_THE_BORDER, dict(shape='pen', path=[[0, 0], [1, 0], [1, 1], [0, 1]]),
                     dict(shape='pen', path=[[0, .5], [.5, 0], [1, .5], [.5, 1]]), dict(shape='pen', path=[[.2, .2], [.8, .2, .8, .2, 1.8, .9], [.2, .7]])):
            for invert in (False, True):
                raw = dict(path, feather=70., invert=invert)
                made = padded(VideoTransform(), {'crop': raw}, pad, (1920, 1080))[1]['crop']
                planes = []
                for crop, sheet in ((raw, size), (made, pad.size)):
                    (x, y, right, bottom), part, outside = mask(layer_crop.of({'crop': crop}), *sheet)
                    plane = np.full(sheet[::-1], outside, np.int16)
                    plane[y:bottom, x:right] = part
                    planes.append(plane)
                inner = planes[1][pad.top:pad.top+size[1], pad.left:pad.left+size[0]]
                away = np.abs(planes[0]-inner)
                assert away.mean() < .35 and np.percentile(away, 99) <= 6, (path, invert, away.mean(), away.max())


def test_cells_and_blur_keep_their_size():
    """The strength is a whole number, so the size is the nearest one it can give: at most one pixel off."""
    for size in ((1000, 600), (417, 305), (1080, 1920), (4096, 3000)):
        pad = even(*size)
        share = pad.shown[0]/pad.size[0]
        for strength in (5, 20, 40, 73, 100):
            for kind, length in (('pixelate', redaction.pixel_block), ('blur', redaction.blur_radius)):
                box = dict(id='r', kind=kind, strength=strength, keyframes=[dict(t=0, x=.1, y=.2, w=.3, h=.4)])
                made, = padded(VideoTransform(), {'redactions': [box]}, pad, (16, 9))[1]['redactions']
                assert abs(length(made['strength'], *pad.shown)-length(strength, *size)*share) <= max(1, length(100, *size)/90)
        for strength in (4, 16, 32, 64):
            for use in ('mosaic', 'blur'):
                made, = padded(VideoTransform(), {'object_masks': [tracked((0, (.1, .2, .4, .5)), use=use, strength=strength)]}, pad, (16, 9))[1]['object_masks']
                assert abs(object_masks.effect_size(pad.shown, made['strength'], use)
                           - object_masks.effect_size(size, strength, use)*share) <= max(1, object_masks.effect_size(size, 64, use)/60)


def test_redaction_boxes_keep_their_pixels():
    pad = even(1000, 600)
    box = dict(id='r', kind='blur', note='kept', start_ms=100, end_ms=2000, keyframes=[dict(t=200, x=-.1, y=.2, w=.3, h=.4), dict(t=900, x=.5, y=.5, w=.5, h=.7)])
    made, = padded(VideoTransform(), {'redactions': [box]}, pad, (16, 9))[1]['redactions']
    assert (made['id'], made['note'], made['start_ms'], made['end_ms']) == ('r', 'kept', 100, 2000)
    for ms in (100, 200, 431, 900, 1999):
        x, y, wide, high = redaction.rect_at(redaction.normalize_redaction(box), ms)
        assert redaction.rect_at(made, ms) == pytest.approx((pad.x(x), pad.y(y), wide/1.5, high/1.5), abs=2e-6)
    assert padded(VideoTransform(), {'redactions': ['damaged', dict(kind='blur')]}, pad, (16, 9))[1]['redactions'] == ['damaged', dict(kind='blur')]


def test_a_solid_box_is_cut_to_the_old_picture():
    """It also paints transparent pixels. Out of the picture it is gone, and comes back as a box of its own."""
    pad = even(1000, 600)
    for frames in (
            [(0, .5, .5, .9, .3), (1000, .9, .2, .9, .9)], [(0, -.3, .2, .4, .5), (400, -.4, .2, .4, .5), (800, .8, .7, .5, .5)],
            [(0, 1., .2, .3, .3), (300, .2, .2, .3, .3), (700, -.3, .2, .3, .3), (1300, -.3, .2, .3, .3), (1500, .4, -.2, .2, .4)],
            [(0, -.9, -.9, 1., 1.), (977, .7, .9, 1., 1.)], [(0, 1., 0., .2, .2)],
            *([(500, *waiting, .3, .4), (1200, .3, .3, .3, .4)] for waiting in ((1., .3), (-.3, .3), (.3, 1.), (.3, -.4)))):
        box = dict(id='r', kind='solid', start_ms=0, end_ms=2000, keyframes=[dict(zip('txywh', row)) for row in frames])
        made = padded(VideoTransform(), {'redactions': [box]}, pad, (16, 9))[1]['redactions']
        assert len({row['id'] for row in made}) == len(made) and made[0]['id'] == 'r'
        for ms in (*range(0, 2000, 57), 399, 400, 401, 1999):
            if not redaction.active_redactions({'redactions': [box]}) or frames[0][0] == 500 and ms < 500:
                assert not any(redaction.rect_at(row, ms) for row in made), 'out of the picture not even a line'
            planes = [np.zeros((high, wide, 4), np.uint8) for wide, high in ((1000, 600), pad.size)]
            for plane, boxes in zip(planes, ([box], made)):
                redaction.apply_redactions_array(plane, ms, redaction.active_redactions({'redactions': boxes}), plane.shape[1], plane.shape[0])
            expected = np.pad(planes[0], ((pad.top, pad.bottom), (pad.left, pad.right), (0, 0)))
            # a side may be a pixel off, and a box that shrinks to nothing ends at the smallest one there
            # is (.002, three pixels here): nowhere do 5 x 5 pixels differ
            away = np.pad((expected != planes[1]).any(-1), 5).cumsum(0).cumsum(1)
            assert (away[5:, 5:]-away[:-5, 5:]-away[5:, :-5]+away[:-5, :-5]).max() < 25, (frames, ms)


def test_masks_keep_their_pixels():
    """Outline, bitmap and prompts on the very same pixels of the larger sheet, also where a side is in the middle of one."""
    Key, Shape, rng = object_masks.Key, object_masks.Shape, random.Random(1)
    for size in ((1002, 666), (417, 305)):
        pad = even(*size)
        blob = (np.random.default_rng(2).random(size[::-1]) > .5).astype(np.uint8)*200
        blob[:40], blob[:, -60:] = 0, 0
        smaller = blob[::2, ::2][:size[1]//2, :size[0]//2]
        shapes = [Shape.box('rect', (.25, .25, .75, .5)), Shape.box('ellipse', (.1, .2, .9, .7)), Shape.box('rect', (-.5, .2, .3, 1.4)),
                  Shape.pen([(.1, .1, .1, .1, .3, 0), (.9, .2, .8, .1, .9, .2), (.4, 1.2, .4, 1.2, .4, 1.2)]), Shape.bitmap(blob),
                  Shape.bitmap(np.zeros((8, 8), np.uint8)), *(Shape.box('rect', [rng.randrange(500)/1002, rng.randrange(300)/666, .9, .9]) for _ in range(9))]
        if size[0] % 2 == 0 and size[1] % 2 == 0:
            shapes.append(Shape.bitmap(smaller))
        for shape in shapes:
            prompts = ((.2, .3, .4, .5), ((.25, .35, 1), (.1, .9, 0)))
            mask = object_masks.ObjectMask('m', (Key(0, shape, prompts=prompts),), 'none', 3., -2, True, 0, 100, edge=5).to_dict()
            made = padded(VideoTransform(), {'object_masks': [mask]}, pad, (16, 9))[1]['object_masks'][0]
            assert {name: value for name, value in made.items() if name != 'keys'} == {name: value for name, value in mask.items() if name != 'keys'}
            new = object_masks.ObjectMask.from_dict(made).keys[0]
            first, second = object_masks.raster(shape, size), object_masks.raster(new.shape, pad.size)
            inner = second[pad.top:pad.top+size[1], pad.left:pad.left+size[0]].astype(int)
            away = np.abs(first-inner)          # the contour that leaves the picture is cut there: its curves get other steps
            assert (away > 3).mean() < 1e-4 or new.shape.kind == 'pen' and away.mean() < .1, (size, shape.kind, shape.coords)
            assert new.prompts[0] == pytest.approx((pad.x(.2), pad.y(.3), pad.x(.4), pad.y(.5)))
            assert new.prompts[1] == ((pad.x(.25), pad.y(.35), 1), (pad.x(.1), pad.y(.9), 0))


def test_a_mask_that_only_moves_still_only_moves():
    """Between two keys with the same pixels the painter moves the bitmap; others it melts into one another."""
    size, pad = (417, 305), even(417, 305)
    soft = np.clip(np.hypot(*np.ogrid[-50:51, -70:71])*-6+300, 0, 255).astype(np.uint8)
    rows = []
    for ms, (x, y) in ((0, (3, 4)), (500, (40, 31))):
        plane = np.zeros((152, 208), np.uint8)
        plane[y:y+101, x:x+141] = soft
        rows.append(object_masks.Key(ms, object_masks.Shape.bitmap(plane)))
    assert rows[0].shape.data == rows[1].shape.data
    made = padded(VideoTransform(), {'object_masks': [object_masks.ObjectMask('m', tuple(rows)).to_dict()]}, pad, (16, 9))[1]['object_masks']
    first, second = (key.shape for key in object_masks.ObjectMask.from_dict(made[0]).keys)
    assert first.data == second.data and first.crop != second.crop and first.size == pad.size


def test_only_a_soft_or_smaller_mask_is_drawn_on():
    """Others are cut off at the border of the picture as before, and so they keep their outline."""
    pad = even(400, 300)
    for values, drawn_on in ((dict(), False), (dict(expand=20), False), (dict(edge=30), False), (dict(invert=True), False),
                             (dict(feather=.5), True), (dict(expand=-1), True), (dict(edge=-1), True)):
        mask = tracked((0, (.2, .3, .9, 1.)), **values)
        made, = padded(VideoTransform(), {'object_masks': [mask]}, pad, (16, 9))[1]['object_masks']
        assert made['keys'][0]['shape']['coords'] == pytest.approx([pad.x(.2), pad.y(.3), pad.x(.9), 1. if drawn_on else pad.y(1.)])


def test_a_drawn_on_mask_that_only_moves_still_only_moves():
    pad, rows = even(400, 300), []
    for ms, x in ((0, 40), (500, 120)):
        plane = np.zeros((300, 400), np.uint8)
        plane[180:, x:x+90] = np.linspace(0, 255, 90)
        rows.append(object_masks.Key(ms, object_masks.Shape.bitmap(plane)))
    mask = object_masks.ObjectMask('m', tuple(rows), feather=9.).to_dict()
    made = padded(VideoTransform(), {'object_masks': [mask]}, pad, (16, 9))[1]['object_masks']
    first, second = (key.shape for key in object_masks.ObjectMask.from_dict(made[0]).keys)
    assert first.data == second.data and (first.crop[3], second.crop[3]) == (pad.size[1], pad.size[1])


# ---- the table

SKIP = ('acceptance', 'caption_style', 'caption_design', 'cover', 'design', 'glossary', 'local_models', 'providers', 'recognition')
HOLDER = r"(?:\b(?:\w+_)?effects|\['effects'\]|\.get\('effects'(?:, \{\})?\))(?: or (?:\{\}|\(\))\)+)?"
NAME = r"('[A-Za-z]\w*'|[A-Za-z_][\w.]*)"
READS = [re.compile(text) for text in (HOLDER+r"\.(?:get|pop|setdefault)\("+NAME+r"\s*[,)]", HOLDER+r"\["+NAME+r"\]", NAME+r" (?:not )?in \(*"+HOLDER)]
CONSTANT = re.compile(r"^([A-Z_][A-Z0-9_]*) = '(\w+)'", re.M)
IMPORT = re.compile(r"^\s*from \.*([\w.]*) import ([^\n(]+|\([^)]*\))", re.M)


def keys_read():
    """{key: file} of what the package reads from a clip's effects, by its name or by a constant.

    Captions and covers have ``effects`` of their own, so their packages are left out."""
    package = Path(picture_padding.__file__).parents[1]
    folders = [path for path in package.iterdir() if path.is_dir() and path.name not in SKIP]
    texts = {path: path.read_text(encoding='utf-8-sig') for folder in folders for path in folder.rglob('*.py')}
    constants = {path.stem: dict(CONSTANT.findall(text)) for path, text in texts.items()}
    found = {}
    for path, text in texts.items():
        if 'effects' not in text:
            continue
        known, modules = dict(constants[path.stem]), {}
        for module, names in IMPORT.findall(text):
            for words in (part.split() for part in names.strip('()').split(',') if part.strip()):
                given = constants.get(module.rpartition('.')[2], {})
                known.update({words[-1]: given[words[0]]} if words[0] in given else {})
                modules[words[-1]] = constants.get(words[0], {})
        for token in (token for read in READS for token in read.findall(text)):
            module, _dot, name = token.rpartition('.')
            key = token.strip("'") if token[0] == "'" else modules.get(module, {}).get(name) if module else known.get(token)
            if key:
                found.setdefault(key, f'{path.parent.name}/{path.name}')
    return found


# Read from something else that is called ``effects``: a caption's (ass_projection_batch), a drawn shape's (content_shapes).
OTHER = {'none', 'feather'}


def test_every_effect_of_a_clip_is_classified():
    """A new key has to be thought about: does the picture's size change what it means?"""
    found = keys_read()
    missing = {key: file for key, file in found.items() if key not in picture_padding.EFFECTS and key not in OTHER}
    assert not missing, f'say in picture_padding.EFFECTS what margins do to: {missing}'
    assert set(picture_padding.EFFECTS) == set(found)-OTHER, 'the search finds every key of the table'
    assert all(kind in (picture_padding.CONVERTED, picture_padding.INDEPENDENT, picture_padding.APPROXIMATE) and reason
               for kind, reason in picture_padding.EFFECTS.values())


def test_every_preset_and_tool_is_classified():
    from twobyteasr.playback.looks_engine import TOOLS
    from twobyteasr.playback.video_effects_catalog import CATALOG
    presets = {key for key, preset in CATALOG.items() if preset.kind == 'effect'}
    assert presets-picture_padding.SIZED_PRESETS == {       # these work on single pixels (emboss: on neighbours)
        'exposure', 'saturation', 'mono', 'sepia', 'invert', 'warm', 'cool', 'bleach', 'teal_orange', 'duotone', 'posterize', 'solarize',
        'shadows', 'highlights', 'fade_film', 'hue_rotate', 'cross_process', 'emboss'}
    assert set(TOOLS)-picture_padding.SIZED_TOOLS == {'primary', 'qualifier', 'aberration', 'grade', 'print', 'lut', 'fade'}
    assert picture_padding.SIZED_PRESETS < presets and picture_padding.SIZED_TOOLS < set(TOOLS)


def test_effects_that_will_look_different_are_named():
    preset, look = dict(id='vignette', enabled=True, params={}), dict(version=1, tools=dict(radial=dict(exposure=1.), print={}, leak=dict(on=False), grain=dict(amount=0.)))
    changed = picture_padding.changed_look
    assert changed({}) == changed(None) == [] == changed(dict(fxStack=[dict(preset, enabled=False)], looksV1=dict(look, on=False)))
    assert changed(dict(fxStack=[dict(id='exposure'), preset, dict(id='contrast'), preset, 'damaged', dict(id='sharpen'), dict(id='film_grain')])) == ['vignette', 'contrast']
    assert changed(dict(looksV1=look)) == ['radial']
    assert changed(dict(colorShadersV1=[dict(id='studio.sepia'), dict(id='studio.vignette'), dict(id='mine')], colorOfxFiltersV1=[dict(id='com.x.glow')])) \
        == ['studio.vignette', 'mine', 'com.x.glow']
    assert changed(dict(fxLayer='adjustment', fxStack=[preset], looksV1=look)) == [], 'an adjustment layer gets no margins'
    assert changed(dict(redactions=[{}], object_masks=[{}], crop=dict(left=5))) == [], 'these are converted'


def test_transitions_that_will_look_different_are_named():
    def seam(left, right, look=None, **more):
        return dict(edge='seam', left_clip_id=left, right_clip_id=right, **({'look': look} if look else {}), **more)
    changed = picture_padding.changed_seams
    assert changed('b', []) == changed('b', [seam('a', 'b'), seam('b', 'c', dict(id='push', direction='up'))]) == []
    assert changed('b', [seam('a', 'b', dict(id='glitch')), seam('b', 'c', dict(id='film_roll')), seam('c', 'd', dict(id='glitch'))]) == ['glitch', 'film_roll']
    assert changed('b', [seam('a', 'b', dict(id='glitch')), seam('b', 'c', dict(id='glitch'))]) == ['glitch'], 'once'
    assert changed('b', [seam('a', 'b', dict(id='linear_wipe'))]) == ['linear_wipe']
    assert changed('a', [seam('a', 'b', dict(id='linear_wipe'))]) == [], 'it only covers the earlier clip'
    assert changed('b', [seam('a', 'b', dict(id='of a later version')), seam('b', 'c', 'damaged')]) == ['of a later version', 'damaged']
    assert changed('b', [dict(edge='in', right_clip_id='b', look=dict(id='glitch')), dict(edge='out', left_clip_id='b')]) == []


def test_every_id_that_can_be_named_has_a_label():
    from twobyteasr.playback.looks_engine import TOOLS
    from twobyteasr.playback.video_effects_catalog import CATALOG
    from twobyteasr.plugins.shader_plugins import BUILTINS
    assert picture_padding.UNSEEN_PRESETS < picture_padding.SIZED_PRESETS < set(CATALOG) and picture_padding.UNSEEN_TOOLS < picture_padding.SIZED_TOOLS < set(TOOLS)
    assert {plugin.id for plugin in BUILTINS}-picture_padding.SINGLE_PIXEL_SHADERS == {'studio.vignette'}
    assert set(CATALOG) & set(TOOLS) & picture_padding.SIZED_TOOLS == {'bloom', 'vignette'}
    from twobyteasr.studio.studio_transition_ui import LOOK_TEXT
    seams = {key for key, preset in CATALOG.items() if preset.kind == 'transition'}
    assert not seams & set(LOOK_TEXT) and picture_padding.SAME_SEAMS < picture_padding.SAME_SEAMS_EARLIER < seams | set(LOOK_TEXT)


def test_other_effects_are_carried_over():
    effects = {name: {'some': [1, {'thing': name}]} for name, (kind, _reason) in picture_padding.EFFECTS.items()
               if kind != picture_padding.CONVERTED and name not in ('fxLayer', 'colorAdjustmentV1', 'video_keyframe_modifiers')}
    effects['unknown'] = ['from a later version']
    _new, made = padded(VideoTransform(), effects, even(100, 80), (16, 9))
    assert made == effects and made is not effects and all(made[name] is effects[name] for name in effects)
