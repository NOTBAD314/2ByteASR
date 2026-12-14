"""``timeline/picture_padding.py``, the pictures: the canvas before and after a picture gets its margins.

Drawn by the export's own painter (``layer_parity.exported``: decode, mosaics, object masks, crop,
geometry, parents, 3D), over a film, at two source times. Every comparison is made once more with
the conversion of the one property left out: that must show, or the comparison would prove nothing.
"""
from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest
from PIL import Image

from tests.layer_parity import SIZE, clip, exported, graph_of, write_movie
from twobyteasr.projects.studio_project import VideoTransform
from twobyteasr.timeline import object_masks, parenting
from twobyteasr.timeline.picture_padding import Padding, even, padded, padded_child

LIMIT = .35                     # of 255, the mean over the canvas
MOMENTS = (120, 700)
PICTURE = (417, 305)            # odd: 25 % margins are rounded
MOVING = dict(video_keyframes=dict(scale_x=[[0, .5, 'linear'], [900, 1.1, 'linear']], scale_y=[[0, .7, 'ease-in-out'], [900, .9, 'linear']],
                                   position_x=[[0, .35, 'linear'], [900, .6, 'linear']], rotation=[[0, 0., 'linear'], [900, 25., 'linear']]))
PLACED = dict(position_x=.47, position_y=.55, scale_x=.9, scale_y=.85, rotation=8., anchor_x=.3, anchor_y=.62)


def detailed():
    """Gradients, hard blocks, fine lines, half-transparent and transparent parts; opaque up to the border."""
    width, height = PICTURE
    x, y = np.meshgrid(np.linspace(0, 1, width), np.linspace(0, 1, height))
    rgba = np.stack([230-180*x, 60+170*y, 90+150*x*y, np.full_like(x, 255)], -1)
    rgba[40:110, 50:150, :3] = (250, 230, 40)
    rgba[60:80, 60:100, :3] = (200, 30, 160)
    rgba[180:260:6, 220:380, :3] = 20
    rgba[130:240, 30:120, 3] = 110
    rgba[210:290, 140:200, 3] = 255*np.linspace(0, 1, 60)
    rgba[20:60, 300:360, 3] = 0
    return rgba.astype(np.uint8)


@pytest.fixture(scope='module')
def media(tmp_path_factory):
    folder = tmp_path_factory.mktemp('padding')
    return write_movie(folder/'film.mkv', frames=25), folder


def sheet(folder, pad=None):
    """The picture as a PNG; with ``pad`` on its larger sheet, black and transparent around it."""
    target = folder/('picture.png' if pad is None else 'padded-'+'-'.join(map(str, (pad.left, pad.top, pad.right, pad.bottom)))+'.png')
    if not target.exists():
        rgba = detailed()
        if pad is not None:
            rgba = np.pad(rgba, ((pad.top, pad.bottom), (pad.left, pad.right), (0, 0)))
        Image.fromarray(rgba).save(target)
    return target


def drawn(media, picture, transform, effects, ms, others=()):
    """The film, the picture and what hangs on it."""
    movie, _folder = media
    clips = [clip('film'), clip('p', effects, dict(vars(transform)), asset_id='p'), *others]
    return exported(graph_of(movie, clips, pictures={'p': picture}), ms)


def changes(media, transform, effects, left_out, *, pad=None, others=(), moments=MOMENTS):
    """Per moment: |before - after| with everything converted, and with ``left_out`` kept as it was."""
    pad = pad or even(*PICTURE)
    held = deepcopy((transform, effects, others))
    new_transform, new_effects = padded(transform, effects, pad, SIZE)
    after = [dict(item, effects=padded_child(item['effects'], 'p', pad, SIZE, transform, effects)) for item in others]
    assert (transform, effects, others) == held, 'nothing handed in is changed'
    kept_transform, kept_effects, kept_others = new_transform, new_effects, after
    if left_out == 'transform':
        kept_transform = transform
    elif left_out == 'link':
        kept_others = others
    else:
        assert new_effects[left_out] != effects[left_out]
        kept_effects = dict(new_effects, **{left_out: effects[left_out]})
    _movie, folder = media
    results = []
    for ms in moments:
        before = drawn(media, sheet(folder), transform, effects, ms, others)
        results.append([np.abs(before-drawn(media, sheet(folder, pad), *args[:2], ms, args[2])).mean(-1)
                        for args in ((new_transform, new_effects, after), (kept_transform, kept_effects, kept_others))])
    return results


def assert_unchanged(media, transform, effects, left_out, **options):
    report = changes(media, transform, effects, left_out, **options)
    means = [(round(float(same.mean()), 3), round(float(spoiled.mean()), 3)) for same, spoiled in report]
    print(left_out, means)
    assert all(same <= LIMIT < spoiled for same, spoiled in means), means


def box_mask(kind='rect', **values):
    Key, Shape = object_masks.Key, object_masks.Shape
    boxes = (0, (.1, .15, .6, .7)), (900, (.35, .3, .95, .9))
    if kind == 'pen':
        keys = tuple(Key(ms, Shape.pen([(left, top, left, bottom, right, top), (right, top, left, top, right, bottom),
                                        (right, bottom, right, bottom, left, bottom)])) for ms, (left, top, right, bottom) in boxes)
    else:
        keys = tuple(Key(ms, Shape.box(kind, box)) for ms, box in boxes)
    return object_masks.ObjectMask('m', keys, **dict(dict(use='cover', feather=6., start_ms=0, end_ms=5000), **values)).to_dict()


def bitmap_mask(size=PICTURE, **values):
    """A painted blob whose pixels move on from the first key to the second; ``size`` may be smaller than the picture."""
    Key, Shape = object_masks.Key, object_masks.Shape
    width, height = size
    y, x = np.ogrid[:height, :width]

    def blob(cx, cy, wide):
        away = np.hypot((x/width-cx)/wide, (y/height-cy)/.3)
        return Shape.bitmap((255*np.clip((1-away)*6, 0, 1)*(np.abs(x/width-cx) > .02)).astype(np.uint8))
    keys = Key(0, blob(.35, .4, .25)), Key(400, blob(.5, .5, .25)), Key(900, blob(.6, .6, .35))
    return object_masks.ObjectMask('m', keys, **dict(dict(use='cover', feather=4., start_ms=0, end_ms=5000), **values)).to_dict()


# ---- transform and crop

def test_transform_and_keys(media):
    assert_unchanged(media, VideoTransform(**PLACED), {}, 'transform')
    assert_unchanged(media, VideoTransform(**PLACED), MOVING, 'video_keyframes')
    assert_unchanged(media, VideoTransform(**PLACED, fit_mode='cover'), {}, 'transform', pad=Padding(*PICTURE, 30, 0, 151, 77))


PEN = dict(shape='pen', path=[[.1, .2, .1, .4, .2, .0], [.85, .15, .6, .0, .95, .3], [.75, .9, .95, .9, .4, 1.1]])
AT_THE_BORDER = dict(shape='pen', path=[[0, 0], [.7, 0], [1, .45], [1, 1], [.35, 1], [.3, .8], [0, .7]])
PAST_THE_BORDER = dict(shape='pen', path=[[.3, .2, .1, .6, .6, -.5], [.8, .4, .9, -.4, 1.5, .6], [.7, .8, 1.4, .9, .5, 1.4], [.2, .9, .3, 1.3, -.3, .6]])
CROPS = {
    'rectangle': dict(left=15., right=20., top=10., bottom=25.),
    'soft rectangle': dict(left=15., right=20., top=10., bottom=25., feather=40.),
    'one soft side': dict(left=20., feather=50.),
    'filled': dict(left=15., right=20., top=10., bottom=25., zoom_to_fill=True),
    'filled, one soft side': dict(left=20., feather=50., zoom_to_fill=True),
    'ellipse': dict(shape='ellipse', left=10., right=5., top=5., bottom=10., feather=30.),
    'ellipse of the whole picture': dict(shape='ellipse', feather=0.),
    'inverted ellipse': dict(shape='ellipse', left=20., right=30., top=15., bottom=25., feather=30., invert=True),
    'inverted ellipse of the whole picture': dict(shape='ellipse', feather=50., invert=True),
    'inverted rectangle': dict(left=20., top=15., bottom=25., feather=30., invert=True),
    'pen': dict(PEN, feather=0.),
    'soft pen': dict(PEN, feather=35.),
    'filled pen': dict(PEN, feather=35., zoom_to_fill=True),
    'inverted pen': dict(PEN, feather=35., invert=True),
    'soft pen along the border': dict(AT_THE_BORDER, feather=60.),
    'soft pen past the border': dict(PAST_THE_BORDER, feather=60.),
    'inverted soft pen past the border': dict(PAST_THE_BORDER, feather=60., invert=True),
    'filled soft pen along the border': dict(AT_THE_BORDER, feather=60., zoom_to_fill=True),
}


@pytest.mark.parametrize('name', CROPS)
def test_crop(media, name):
    crop = CROPS[name]
    scale = dict(scale_x=.6, scale_y=.6) if crop.get('zoom_to_fill') else {}
    assert_unchanged(media, VideoTransform(**dict(PLACED, **scale)), dict(crop=crop), 'crop')


# ---- mosaics and object masks

def redactions(kind, **values):
    return [dict(id='r', kind=kind, strength=40, color='#2060C0', enabled=True, start_ms=0, end_ms=1000, keyframes=[
        dict(t=0, x=.1, y=.1, w=.4, h=.35), dict(t=900, x=.4, y=.45, w=.45, h=.4)], **values)]


def test_solid_redaction(media):
    assert_unchanged(media, VideoTransform(**PLACED), dict(redactions=redactions('solid')), 'redactions')


def test_solid_redaction_past_the_border(media):
    """It paints transparent pixels too: the part past the old border must not show on the margin."""
    box = redactions('solid')
    box[0]['keyframes'] = [dict(t=0, x=-.3, y=.2, w=.4, h=.5), dict(t=400, x=-.4, y=.2, w=.4, h=.5), dict(t=800, x=.8, y=.7, w=.5, h=.5)]
    assert_unchanged(media, VideoTransform(**PLACED), dict(redactions=box), 'redactions')


@pytest.mark.parametrize('key', (('x', 1.), ('x', -.3), ('y', 1.), ('y', -.4)), ids=('right', 'left', 'bottom', 'top'))
def test_solid_redaction_that_waits_at_the_border(media, key):
    """A box dragged out of the picture ends exactly at its border: nothing of it shows until it comes in."""
    inside = dict(x=.3, y=.3, w=.3, h=.4)
    box = [dict(redactions('solid')[0], keyframes=[dict(inside, **{'t': 500, key[0]: key[1]}), dict(inside, t=900)])]
    transform, effects, pad = VideoTransform(**PLACED), dict(redactions=box), even(*PICTURE)
    new_transform, new_effects = padded(transform, effects, pad, SIZE)
    plain = drawn(media, sheet(media[1]), transform, {}, 120)
    for ms in (120, 499, 500):
        assert (drawn(media, sheet(media[1]), transform, effects, ms) == plain).all(), 'it was not there'
        assert (drawn(media, sheet(media[1], pad), new_transform, new_effects, ms) == drawn(media, sheet(media[1], pad), new_transform, {}, ms)).all(), ms
    assert_unchanged(media, transform, effects, 'redactions', moments=(560, 700))


@pytest.mark.parametrize('use', ('cover', 'replace', 'grade', 'cutout'))
@pytest.mark.parametrize('invert', (False, True))
@pytest.mark.parametrize('kind', ('rect', 'ellipse', 'pen', 'bitmap'))
def test_object_mask(media, kind, invert, use):
    record = bitmap_mask(use=use, invert=invert) if kind == 'bitmap' else box_mask(kind, use=use, invert=invert)
    assert_unchanged(media, VideoTransform(**PLACED), dict(object_masks=[record]), 'object_masks')


def person(size=PICTURE, up=0.):
    """A painted figure cut off by the bottom of the picture, or standing ``up`` higher."""
    width, height = size
    y, x = (np.mgrid[:height, :width]+.5)/np.array([height, width])[:, None, None]
    y = y+up
    away = np.minimum(np.hypot((x-.45)/.13, (y-.35)/.2), np.hypot((x-.45)/.3, (y-1.05)/.55))
    return object_masks.Shape.bitmap((255*np.clip((1-away)*9, 0, 1)*(y < 1)).astype(np.uint8))


def contour(*points):
    return object_masks.Shape.pen([(x, y, *(last or (x, y)), *(after or (x, y))) for x, y, last, after in points])


def at_the_border():
    Shape = object_masks.Shape
    return {
        'person': person(), 'person on a smaller picture': person((208, 152)), 'lower half': Shape.box('rect', (0., .5, 1., 1.)),
        'corner': Shape.box('rect', (.62, -.2, 1., .45)), 'whole picture': Shape.box('rect', (0., 0., 1., 1.)),
        'ellipse': Shape.box('ellipse', (.15, .5, .75, 1.3)), 'ellipse that touches': Shape.box('ellipse', (.15, .3, .75, 1.)),
        'pen': contour((.2, 1., None, None), (.3, .4, (.1, .6), (.5, .2)), (.8, 1., (.7, .5), None)),
        'pen in a corner': contour((.5, 0., None, (.5, .5)), (1., .6, (.7, .6), None), (1., 0., None, None)),
    }


def still(shape, **values):
    return object_masks.ObjectMask('m', (object_masks.Key(0, shape),), **dict(dict(use='cover', start_ms=0, end_ms=5000), **values)).to_dict()


SOFT = {'feather 6': dict(feather=6.), 'feather 20': dict(feather=20.), 'expand -12': dict(expand=-12), 'edge -40': dict(edge=-40),
        'grown and soft': dict(expand=9, feather=12.)}


def assert_drawn_on(media, records, *, moments=MOMENTS, limit=LIMIT):
    """Unchanged with every mask; with the plain outline in its place at least one shows."""
    transform, pad, worst = VideoTransform(**PLACED), even(*PICTURE), 0.
    for record in records:
        new_transform, effects = padded(transform, dict(object_masks=[record]), pad, SIZE)
        plain = padded(transform, dict(object_masks=[dict(record, feather=0., expand=0, edge=0)]), pad, SIZE)[1]['object_masks'][0]
        outline = dict(object_masks=[dict(effects['object_masks'][0], keys=plain['keys'])])
        for ms in moments:
            before = drawn(media, sheet(media[1]), transform, dict(object_masks=[record]), ms)
            same, short = (float(np.abs(before-drawn(media, sheet(media[1], pad), new_transform, after, ms)).mean()) for after in (effects, outline))
            print({name: value for name, value in record.items() if name in ('use', 'feather', 'expand', 'edge', 'invert') and value}, ms, round(same, 3), round(short, 3))
            assert same <= limit, (record['use'], record['invert'], ms, same)
            worst = max(worst, short)
    return worst


@pytest.mark.parametrize('name', at_the_border())
def test_object_mask_that_ends_at_the_border(media, name):
    """The painter repeats a mask's last row past the picture, so a soft edge or a smaller outline spares the border."""
    records = [still(at_the_border()[name], **style, **values) for style in SOFT.values()
               for values in (dict(), dict(invert=True), dict(use='cutout'))]
    # The painter blurs in three passes and repeats the last row in each. Only at the tip of an ellipse, where
    # the rows above are much wider, is that visibly more than the last row repeated once (plain: .51).
    worst = assert_drawn_on(media, records, moments=MOMENTS[:1], limit=.41 if name == 'ellipse that touches' else LIMIT)
    assert worst > LIMIT or name == 'ellipse'


def test_object_mask_that_grows_to_the_border(media):
    """It ends six pixels above, and the nine it is grown by take it there."""
    for shape in (object_masks.Shape.box('rect', (.2, .4, .8, .98)), person(up=.02), person((208, 152), up=.02)):
        assert assert_drawn_on(media, [still(shape, **SOFT['grown and soft'], invert=invert) for invert in (False, True)], moments=MOMENTS[:1]) > LIMIT


def going(*rows, **values):
    made = tuple(object_masks.Key(ms, shape, ease=ease) for ms, shape, ease in rows)
    return object_masks.ObjectMask('m', made, **dict(dict(use='cover', feather=20., start_ms=0, end_ms=5000), **values)).to_dict()


def on_the_move():
    """Masks that touch the border at some of their keys. Both moments are between keys."""
    box = object_masks.Shape.box
    low, high, pen = (box('rect', (.1, top, .7, bottom)) for top, bottom in ((.5, 1.), (.1, .6))), None, at_the_border()['pen']
    low, high = low
    return {
        'along the border': going((0, low, 'ease-in-out'), (900, box('rect', (.4, .3, .95, 1.)), 'linear')),
        'along the border, ellipse': going((0, box('ellipse', (.1, .5, .6, 1.3)), 'linear'), (900, box('ellipse', (.4, .3, .9, 1.2)), 'linear')),
        'up after a rest': going((0, low, 'linear'), (400, low, 'ease-in'), (900, high, 'linear')),
        'down to a rest': going((0, high, 'ease-out'), (200, low, 'linear'), (1500, low, 'linear')),
        'a person up after a rest': going((0, person(), 'linear'), (400, person(), 'linear'), (900, person(up=.2), 'linear')),
        'a person along the border': going((0, person(), 'linear'), (900, person(up=-.1), 'linear')),
        'a pen contour up after a rest': going((0, pen, 'linear'), (400, pen, 'linear'), (900, contour((.2, .8, None, None), (.3, .2, (.1, .4), (.5, .0)), (.8, .8, (.7, .3), None)), 'linear')),
    }


@pytest.mark.parametrize('name', on_the_move())
def test_moving_object_mask_at_the_border(media, name):
    record = on_the_move()[name]
    assert assert_drawn_on(media, [record, dict(record, feather=0., expand=-12)]) > LIMIT or 'ellipse' in name


def waving(ms, size=PICTURE):
    """The person, a little further on, with an arm at the left side at every other key."""
    figure = object_masks.raster(person(size, up=-.0001*ms), size).copy()
    wide, high = size
    if ms % 200 == 0:
        figure[int(.5*high):int(.6*high), :int(.45*wide)] = 255
    return object_masks.Shape.bitmap(figure)


@pytest.mark.parametrize('style', (dict(feather=6.), dict(feather=20.), dict(expand=-8)), ids=('feather 6', 'feather 20', 'expand -8'))
def test_object_mask_that_touches_another_side_at_some_keys(media, style):
    """What stands on the bottom all the time keeps it covered, on the keys and between them, whatever its other sides do."""
    box, style = object_masks.Shape.box, dict(dict(feather=0.), **style)
    off_the_side = going((0, box('rect', (0., .5, .6, 1.)), 'linear'), (900, box('rect', (.3, .4, .9, 1.)), 'linear'), **style)
    along_both = going((0, box('rect', (0., .5, 1., 1.)), 'ease-in'), (900, box('rect', (.3, .5, 1., 1.)), 'linear'), **style)
    for record, moments in ((off_the_side, (0, 300, 600, 900)), (along_both, (0, 450, 800))):
        assert assert_drawn_on(media, [record], moments=moments) > LIMIT
    for size in (PICTURE, (208, 152)):
        tracked = going(*((ms, waving(ms, size), 'linear') for ms in range(0, 901, 100)), **style)
        assert assert_drawn_on(media, [tracked], moments=(200, 300)) > LIMIT
        # Between keys the painter melts one outline into the other by how deep inside each a pixel is. Drawn on, the
        # bottom is no edge to measure from, so a corner beside the body is covered that was not. The strip itself never shows.
        assert_drawn_on(media, [tracked], moments=(220, 250, 280, 450), limit=.65)
        pad = even(*PICTURE)
        before, after = (object_masks.ObjectMask.from_dict(record) for record in (
            tracked, padded(VideoTransform(), dict(object_masks=[tracked]), pad, SIZE)[1]['object_masks'][0]))
        for ms in range(0, 901, 20):
            held = before.alpha(ms, PICTURE).astype(int)
            now = after.alpha(ms, pad.size)[pad.top:pad.top+PICTURE[1], pad.left:pad.left+PICTURE[0]]
            assert ((held-now)[-4:] > 64).sum() < 10, (size, ms, 'a strip along the bottom shows')


def test_object_mask_made_on_a_smaller_picture(media):
    """Trackers work on a reduced picture; its margins are not whole pixels of that size."""
    for size in ((208, 152), (139, 101)):
        assert_unchanged(media, VideoTransform(**PLACED), dict(object_masks=[bitmap_mask(size)]), 'object_masks')


def inside(record_of, media, transform, ms):
    """Canvas pixels the box or mask reaches: where a solid one shows."""
    folder = media[1]
    plain, marked = (drawn(media, sheet(folder), transform, effects, ms) for effects in ({}, record_of))
    from scipy.ndimage import binary_dilation
    return binary_dilation(np.abs(plain-marked).sum(-1) > 0, iterations=2)


@pytest.mark.parametrize('kind', ('pixelate', 'blur'))
@pytest.mark.parametrize('key', ('redactions', 'object_masks'))
def test_cells_and_blur(media, key, kind):
    """Cells start at the sheet's corner, so inside the box they fall elsewhere; outside nothing changes."""
    transform = VideoTransform(**PLACED)
    if key == 'redactions':
        effects, solid = dict(redactions=redactions(kind)), dict(redactions=redactions('solid'))
    else:
        use = 'mosaic' if kind == 'pixelate' else 'blur'
        effects, solid = dict(object_masks=[box_mask(use=use)]), dict(object_masks=[box_mask()])
    for ms, (same, spoiled) in zip(MOMENTS, changes(media, transform, effects, key)):
        held = inside(solid, media, transform, ms)
        print(key, kind, ms, 'outside', round(float(same[~held].mean()), 3), 'inside', round(float(same[held].mean()), 2),
              'not converted', round(float(spoiled[~held].mean()), 2), round(float(spoiled[held].mean()), 2))
        assert same[~held].mean() <= LIMIT < spoiled[~held].mean()
        assert same[held].mean() < (6 if kind == 'pixelate' else LIMIT) and same[held].mean() < spoiled[held].mean()


# ---- other layers

def test_child(media):
    """A second picture that hangs on the first, or on a mask of it."""
    transform, effects = VideoTransform(**PLACED), dict(MOVING, object_masks=[box_mask(use='none')])
    clips = [dict(id='film', asset_id='a', transform=VideoTransform(), effects={}, timeline_in_ms=0, source_in_ms=0, playback_rate=1.),
             dict(id='p', asset_id='p', transform=transform, effects=effects, timeline_in_ms=0, source_in_ms=0, playback_rate=1.)]
    pool = [dict(asset_id='p', video_metadata=dict(width=PICTURE[0], height=PICTURE[1]))]
    for mask in ({}, dict(mask_id='m', follow_size=False), dict(mask_id='m')):
        link = parenting.Family([dict(id=item['id'], clips=[item]) for item in clips], pool).reference('p', 300, SIZE[0]/SIZE[1], **mask)
        child = clip('c', dict(parentRef=link), dict(position_x=.6, position_y=.4, scale_x=.3, scale_y=.3))
        if mask.get('follow_size', True) and mask:      # with even margins the sizes cancel out: the old link would do
            assert all(same.mean() <= LIMIT for same, _kept in changes(media, transform, effects, 'link', others=[child]))
        else:
            assert_unchanged(media, transform, effects, 'link', others=[child])


@pytest.mark.parametrize('name', ('person', 'lower half', 'corner', 'pen', *on_the_move()))
def test_child_of_a_mask_that_ends_at_the_border(media, name):
    """The mask's outline goes on into the margin; what hangs on the mask must not go along."""
    record = on_the_move()[name] if name in on_the_move() else still(at_the_border()[name], feather=20.)
    transform, effects = VideoTransform(**PLACED), dict(MOVING, object_masks=[record])
    clips = [dict(id='p', asset_id='p', transform=transform, effects=effects, timeline_in_ms=0, source_in_ms=0, playback_rate=1.)]
    pool = [dict(asset_id='p', video_metadata=dict(width=PICTURE[0], height=PICTURE[1]))]
    for sized in (False, True):
        link = parenting.Family([dict(id='p', clips=clips)], pool).reference('p', 300, SIZE[0]/SIZE[1], mask_id='m', follow_size=sized)
        child = clip('c', dict(parentRef=link), dict(position_x=.6, position_y=.4, scale_x=.3, scale_y=.3))
        report = changes(media, transform, effects, 'link', others=[child])
        assert all(same.mean() <= LIMIT for same, _kept in report), [float(same.mean()) for same, _kept in report]


def test_space(media):
    effects = dict(layer3d=dict(enabled=True, position_z=-.2, rotation_x=25., rotation_y=-40.))
    assert_unchanged(media, VideoTransform(**PLACED), effects, 'transform')


def test_track_matte(media):
    """The padded picture as the matte of another layer: a matte is taken from the canvas."""
    mark = dict(matteSource=dict(id='m', hidden=True, dismissed=False))
    held = clip('c', dict(trackMatte=dict(v=1, source='m', use='alpha', invert=False)), dict(position_x=.5, scale_x=.95, scale_y=.95))
    assert_unchanged(media, VideoTransform(**PLACED), mark, 'transform', others=[held])
