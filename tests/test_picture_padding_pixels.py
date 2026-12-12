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


def changes(media, transform, effects, left_out, *, pad=None, others=(), attribute=None):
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
    for ms in MOMENTS:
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


@pytest.mark.parametrize('use', ('cover', 'replace', 'grade', 'cutout'))
@pytest.mark.parametrize('invert', (False, True))
@pytest.mark.parametrize('kind', ('rect', 'ellipse', 'pen', 'bitmap'))
def test_object_mask(media, kind, invert, use):
    record = bitmap_mask(use=use, invert=invert) if kind == 'bitmap' else box_mask(kind, use=use, invert=invert)
    assert_unchanged(media, VideoTransform(**PLACED), dict(object_masks=[record]), 'object_masks')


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


def test_space(media):
    effects = dict(layer3d=dict(enabled=True, position_z=-.2, rotation_x=25., rotation_y=-40.))
    assert_unchanged(media, VideoTransform(**PLACED), effects, 'transform')


def test_track_matte(media):
    """The padded picture as the matte of another layer: a matte is taken from the canvas."""
    mark = dict(matteSource=dict(id='m', hidden=True, dismissed=False))
    held = clip('c', dict(trackMatte=dict(v=1, source='m', use='alpha', invert=False)), dict(position_x=.5, scale_x=.95, scale_y=.95))
    assert_unchanged(media, VideoTransform(**PLACED), mark, 'transform', others=[held])
