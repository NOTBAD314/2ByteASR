"""Path operators and gradients of the kernel (``tb-vector``) against formulas written out here (M4-2).

Every expected value comes from this file's own numpy: the repeater's matrices from Skottie
(``Repeater.cpp``) and After Effects' opacity steps, pucker & bloat and round corners' cut points from
lottie-web, zig zag and twist from sampling the curves, offsets from distances, booleans from counting
turns on a grid. Nothing is compared with numbers the kernel made before. Skipped with the reason when
the engine module is not built; a module without ``shape_outlines`` is from before 2026-12-11.
"""
from __future__ import annotations

import json
import math
import threading
import time

import numpy as np
import pytest

from twobyteasr.playback import gpu_engine


@pytest.fixture(scope='module')
def native():
    gpu_engine.shutdown()
    loaded = gpu_engine.module()
    status = gpu_engine.status()
    gpu_engine.shutdown()
    if loaded is None:
        pytest.skip(f"the engine module is not built: {status['error']}")
    if not hasattr(loaded, 'shape_outlines'):
        pytest.skip('the engine module was built before path operators; rebuild it: python -X utf8 scripts/build_native_engine.py')
    return loaded


RECT = dict(type='rect', cx=100, cy=80, w=80, h=50)
ELLIPSE = dict(type='ellipse', cx=90, cy=110, rx=60, ry=35)
STAR = dict(type='star', cx=120, cy=100, points=5, outer=70, inner=30, rotation=12)
OPEN = dict(type='path', closed=False, pts=[[20, 30, 20, 30, 60, -20], [120, 60, 70, 110, 170, 10], [190, 150, 190, 150, 190, 150]])
BLOB = dict(type='path', closed=True, pts=[[40, 40, 20, 70, 80, 0], [150, 60, 110, 20, 180, 110], [70, 150, 120, 170, 20, 130]])
SOURCES = [RECT, ELLIPSE, STAR, OPEN, BLOB]
IDS = ['rect', 'ellipse', 'star', 'open', 'blob']


def frame(paths, ops=(), size=(240, 240), fill=(1, 0, 0, 1), rule='nonzero', **item):
    entry = dict(paths=list(paths), ops=list(ops), fill=dict(color=list(fill), rule=rule) if fill else None, **item)
    return json.dumps(dict(v=1, size=list(size), items=[entry]))


def copies(native, paths, ops, **more):
    return json.loads(native.shape_outlines(frame(paths, ops, **more)))[0]


def contours(native, paths, ops=(), **more):
    """All contours of the single copy, as (closed, n x 6 array)."""
    found = copies(native, paths, ops, **more)
    assert len(found) == 1
    return [(c['closed'], np.array(c['pts'], float)) for region in found[0]['regions'] for c in region]


def cubics(closed, rows):
    """n x 4 x 2: the curves between the vertices."""
    following = np.roll(rows, -1, 0) if closed else rows[1:]
    these = rows if closed else rows[:-1]
    return np.stack([these[:, 0:2], these[:, 4:6], following[:, 2:4], following[:, 0:2]], 1)


def bezier(curve, t):
    t = np.asarray(t, float)[..., None]
    u = 1-t
    return u**3*curve[0]+3*u*u*t*curve[1]+3*u*t*t*curve[2]+t**3*curve[3]


def sampled(closed, rows, steps=200):
    return np.concatenate([bezier(curve, np.linspace(0, 1, steps, endpoint=False)) for curve in cubics(closed, rows)]
                          + ([] if closed else [rows[-1:, 0:2]]))


def distances(points, line):
    """Of each point to the polyline."""
    a, b = line[:-1], line[1:]
    ab = b-a
    length = np.maximum((ab**2).sum(1), 1e-18)
    out = []
    for p in points:
        t = np.clip(((p-a)*ab).sum(1)/length, 0, 1)
        out.append(np.sqrt(((a+ab*t[:, None]-p)**2).sum(1).min()))
    return np.array(out)


def loop(points):
    return np.concatenate([points, points[:1]])


def turns(lines, points):
    """Winding numbers of closed polylines at points."""
    total = np.zeros(len(points), int)
    for line in lines:
        a, b = loop(line)[:-1], loop(line)[1:]
        for (ax, ay), (bx, by) in zip(a, b):
            side = (bx-ax)*(points[:, 1]-ay)-(by-ay)*(points[:, 0]-ax)
            total += ((ay <= points[:, 1]) & (by > points[:, 1]) & (side > 0)).astype(int)
            total -= ((ay > points[:, 1]) & (by <= points[:, 1]) & (side < 0)).astype(int)
    return total


def area(points):
    x, y = points.T
    return float((x*np.roll(y, -1)-y*np.roll(x, -1)).sum()/2)


# ---------------------------------------------------------------- repeater

@pytest.mark.parametrize('above', [False, True])
def test_a_repeaters_copies_stand_where_skottie_puts_them(native, above):
    op = dict(type='repeater', copies=4, offset=.5, anchor=[100, 80], position=[30, -8], scale=[.9, 1.2], rotation=17,
              start_opacity=.9, end_opacity=.3, above=above)
    (closed, plain), = contours(native, [STAR])
    found = copies(native, [STAR], [op])
    assert len(found) == 4

    def translate(x, y):
        return np.array([[1, 0, x], [0, 1, y], [0, 0, 1.]])
    for place, copy in enumerate(found):
        index = place if above else 3-place             # the order they are painted in
        t = index+.5
        angle = math.radians(17*t)
        turn = np.array([[math.cos(angle), -math.sin(angle), 0], [math.sin(angle), math.cos(angle), 0], [0, 0, 1]])
        matrix = translate(t*30+100, t*-8+80) @ turn @ np.diag([.9**t, 1.2**t, 1]) @ translate(-100, -80)
        points = np.c_[plain.reshape(-1, 2), np.ones(plain.size//2)] @ matrix.T
        np.testing.assert_allclose(np.array(copy['regions'][0][0]['pts']), points[:, :2].reshape(-1, 6), atol=1e-9)
        assert copy['opacity'] == pytest.approx(.9+(.3-.9)/4*index)


def test_a_part_of_a_copy_fades_in_and_a_thousand_is_the_most(native):
    assert [round(c['opacity'], 6) for c in copies(native, [RECT], [dict(type='repeater', copies=2.3)])] == [.3, 1, 1]
    assert len(copies(native, [RECT], [dict(type='repeater', copies=1e6)])) == native.SHAPE_MAX_COPIES == 1000
    twice = [dict(type='repeater', copies=40, position=[2, 0]), dict(type='repeater', copies=40, position=[0, 2])]
    assert len(copies(native, [RECT], twice)) == 40*25, 'the second makes as many rounds as fit'
    started = time.perf_counter()
    picture = native.render_shapes(frame([STAR], [dict(type='repeater', copies=1000, position=[.2, .1], rotation=3, anchor=[120, 100])],
                                         stroke=dict(color=[1, 1, 1, 1], width=2)), 1920, 1080)
    assert time.perf_counter()-started < 10
    assert len(picture) == 1920*1080*4


# ---------------------------------------------------------------- pucker & bloat, round corners

@pytest.mark.parametrize('amount', [-.7, -.2, .35, 1.])
@pytest.mark.parametrize('source', SOURCES, ids=IDS)
def test_pucker_and_bloat_is_lottie_webs(native, source, amount):
    (closed, plain), = contours(native, [source])
    (after, got), = contours(native, [source], [dict(type='pucker', amount=amount)])
    centre = plain[:, 0:2].mean(0)
    expected = np.concatenate([plain[:, 0:2]+(centre-plain[:, 0:2])*amount, plain[:, 2:4]+(centre-plain[:, 2:4])*-amount,
                               plain[:, 4:6]+(centre-plain[:, 4:6])*-amount], 1)
    if not closed:              # the first incoming and last outgoing handle of an open path lead nowhere
        expected[0, 2:4], expected[-1, 4:6] = got[0, 2:4], got[-1, 4:6]
    assert after == closed
    np.testing.assert_allclose(got, expected, atol=1e-9)


def test_round_corners_cuts_where_lottie_web_does_and_draws_circles(native):
    triangle = dict(type='path', closed=True, pts=[[x, y]*3 for x, y in ((20, 20), (200, 40), (90, 180))])
    for source, radius in ((RECT, 12.), (RECT, 500.), (triangle, 25.), (STAR, 9.)):
        corners = contours(native, [source])[0][1][:, 0:2]
        (closed, got), = contours(native, [source], [dict(type='round', radius=radius)])
        cuts = []
        for before, corner, after in zip(np.roll(corners, 1, 0), corners, np.roll(corners, -1, 0)):
            lengths = [np.hypot(*(other-corner)) for other in (before, after)]
            for other, length in zip((before, after), lengths):     # both alike: lottie-web's differ past half the shorter
                cuts.append(corner+(other-corner)*min(*lengths, 2*radius)/2/length)
        cuts = np.array(cuts)
        assert closed
        assert all(np.hypot(*(cuts-point).T).min() < 2e-2 for point in got[:, 0:2]), 'no vertex but the cuts'
        assert all(np.hypot(*(got[:, 0:2]-cut).T).min() < 2e-2 for cut in cuts), 'every cut is a vertex'
    # 90 degrees and equal cuts: a quarter circle of the same radius.
    (_closed, got), = contours(native, [RECT], [dict(type='round', radius=12.)])
    arcs = [curve for curve in cubics(True, got) if np.hypot(*(curve[3]-curve[0])) < 17.5]
    assert len(arcs) == 4
    for curve in arcs:
        corner = np.array([max(curve[:, 0]) if curve[:, 0].mean() > 100 else min(curve[:, 0]),
                           max(curve[:, 1]) if curve[:, 1].mean() > 80 else min(curve[:, 1])])
        middle = corner+np.sign([100, 80]-corner)*12
        radii = np.hypot(*(bezier(curve, np.linspace(0, 1, 50))-middle).T)
        assert abs(radii-12).max() < .01


# ---------------------------------------------------------------- zig zag, twist, wiggle

def steps_along(curve, parts):
    """(points, unit tangents, length) at equal lengths along one curve, the two ends included."""
    t = np.linspace(0, 1, 20001)
    line = bezier(curve, t)
    along = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
    at = np.interp(np.linspace(0, along[-1], parts+1), along, t)
    tangents = bezier(curve, np.minimum(1, at+1e-5))-bezier(curve, np.maximum(0, at-1e-5))
    return bezier(curve, at), tangents/np.hypot(*tangents.T)[:, None], along[-1]


@pytest.mark.parametrize('source', SOURCES, ids=IDS)
def test_zig_zag_pushes_points_at_equal_lengths_to_either_side(native, source):
    ridges, size = 4, 7.
    closed, plain = contours(native, [source])[0]
    (after, got), = contours(native, [source], [dict(type='zigzag', size=size, ridges=ridges)])
    stretches = [steps_along(curve, ridges+1) for curve in cubics(closed, plain)]
    points, tangents = [], []
    for index, (p, tangent, _length) in enumerate(stretches):
        points += list(p[:-1])
        corner = tangent[0]
        if closed or index:
            corner = stretches[index-1][1][-1]+tangent[0]
            corner = corner/np.hypot(*corner)
        tangents += [corner, *tangent[1:-1]]
    if not closed:
        points.append(stretches[-1][0][-1])
        tangents.append(stretches[-1][1][-1])
    points, tangents = np.array(points), np.array(tangents)
    sign = np.where(np.arange(len(points)) % 2 == 0, 1, -1)[:, None]
    expected = points+np.stack([-tangents[:, 1], tangents[:, 0]], 1)*size*sign
    assert after == closed and len(got) == len(expected)
    np.testing.assert_allclose(got[:, 0:2], expected, atol=2e-2)
    np.testing.assert_allclose(got[:, 2:4], got[:, 0:2], err_msg='corners, not waves')
    smooth = contours(native, [source], [dict(type='zigzag', size=size, ridges=ridges, smooth=True)])[0][1]
    np.testing.assert_allclose(smooth[:, 0:2], got[:, 0:2], atol=1e-9)
    assert np.abs(smooth[1:-1, 2:4]-smooth[1:-1, 0:2]).sum(1).min() > 0


@pytest.mark.parametrize('angle', [-200., 45., 720.])
@pytest.mark.parametrize('source', [RECT, ELLIPSE, OPEN], ids=['rect', 'ellipse', 'open'])
def test_twist_turns_each_point_by_its_distance(native, source, angle):
    centre = np.array([110., 90.])
    closed, plain = contours(native, [source])[0]
    (_closed, got), = contours(native, [source], [dict(type='twist', angle=angle, center=list(centre))])
    reach = np.hypot(*(plain[:, 0:2]-centre).T).max()
    flat = sampled(closed, plain, 1500)-centre
    turn = np.radians(angle)*np.hypot(*flat.T)/reach
    expected = centre+np.stack([flat[:, 0]*np.cos(turn)-flat[:, 1]*np.sin(turn), flat[:, 0]*np.sin(turn)+flat[:, 1]*np.cos(turn)], 1)
    drawn = sampled(closed, got, 8)
    assert distances(drawn, loop(expected) if closed else expected).max() < .06


def splitmix(x):
    mask = (1 << 64)-1
    x = (x+0x9e3779b97f4a7c15) & mask
    x = ((x ^ (x >> 30))*0xbf58476d1ce4e5b9) & mask
    x = ((x ^ (x >> 27))*0x94d049bb133111eb) & mask
    return x ^ (x >> 31)


def noise(seed, index, time_):
    step = math.floor(time_)
    f = time_-step
    a, b, c, d = ((splitmix(splitmix(splitmix(seed) ^ index) ^ ((step+k) & ((1 << 64)-1))) >> 11)/2**53*2-1 for k in (-1, 0, 1, 2))
    value = .5*(2*b+(c-a)*f+(2*a-5*b+4*c-d)*f*f+(3*b-a-3*c+d)*f**3)
    return min(1, max(-1, value))


def test_wiggle_moves_every_point_by_its_own_noise(native):
    detail, size, speed, at, phase, seed, correlation = 3, 9., 2.5, 1.37, 40., 12, .25
    op = dict(type='wiggle', detail=detail, size=size, speed=speed, time=at, phase=phase, seed=seed, correlation=correlation, smooth=False)
    for source in (RECT, OPEN):
        closed, plain = contours(native, [source])[0]
        got = contours(native, [source], [op])[0][1][:, 0:2]
        curves = cubics(closed, plain)
        points = [p for curve in curves for p in steps_along(curve, detail+1)[0][:-1]]
        points = np.array(points if closed else [*points, curves[-1][3]])
        t = at*speed+phase/360
        top = (1 << 64)-1
        shared = np.array([noise(seed, top, t), noise(seed, top-1, t)])
        own = np.array([[noise(seed, 2*i, t+i*.37), noise(seed, 2*i+1, t+i*.61)] for i in range(len(points))])
        np.testing.assert_allclose(got, points+(shared*correlation+own*(1-correlation))*size, atol=2e-2)
        assert np.abs(got-points).max() <= size+1e-6


# ---------------------------------------------------------------- offset

@pytest.mark.parametrize('amount', [6., 18., -7.])
@pytest.mark.parametrize('source', [RECT, ELLIPSE, STAR, BLOB], ids=['rect', 'ellipse', 'star', 'blob'])
def test_an_offset_outline_is_its_amount_away(native, source, amount):
    plain = sampled(*contours(native, [source])[0], 120)
    got = [sampled(closed, rows, 40) for closed, rows in contours(native, [source], [dict(type='offset', amount=amount, join='round')])]
    assert got
    for outline in got:
        away = distances(outline, loop(plain))
        assert abs(away-abs(amount)).max() < .06
        inside = turns([plain], outline) != 0
        assert inside.all() if amount < 0 else not inside.any()
    if source in (RECT, ELLIPSE) and amount > 0:         # Steiner: a convex outline grown by r
        around = np.hypot(*np.diff(loop(plain), axis=0).T).sum()
        assert abs(area(got[0])) == pytest.approx(abs(area(plain))+around*amount+math.pi*amount**2, rel=2e-3)


def test_offset_joins_and_copies(native):
    def corner(**more):
        return contours(native, [RECT], [dict(type='offset', amount=10, **more)])
    assert sorted(map(tuple, corner(join='miter')[0][1][:, 0:2].tolist())) == [(50, 45), (50, 115), (150, 45), (150, 115)]
    assert len(corner(join='bevel')[0][1]) == 8
    assert len(corner(join='miter', miter=1.2)[0][1]) == 8, 'past the limit a mitre is cut off'
    rings = corner(copies=3)
    widths = sorted(float(np.ptp(rows[:, 0])) for _closed, rows in rings)
    assert widths == [100, 120, 140]


# ---------------------------------------------------------------- merge paths

def path(*points, closed=True):
    return dict(type='path', closed=closed, pts=[[*p]*3 if len(p) == 2 else list(p) for p in points])


def circle(x, y, r):
    return dict(type='ellipse', cx=x, cy=y, rx=r, ry=r)


def box(x0, y0, x1, y1):
    return dict(type='rect', cx=(x0+x1)/2, cy=(y0+y1)/2, w=x1-x0, h=y1-y0)


PENTAGRAM = path(*[(120+90*math.sin(math.radians(144*k)), 120-90*math.cos(math.radians(144*k))) for k in range(5)])
EIGHT = path((40, 120, 40, 60, 40, 180), (200, 120, 200, 180, 200, 60))
LOOPED = path((60, 60, 60, 60, 260, 220), (180, 60, -20, 220, 180, 60))
CUSP = path((60, 60, 60, 60, 180, 200), (180, 60, 60, 200, 180, 60))
HARD = {
    'the same twice': [circle(120, 120, 80), circle(120, 120, 80)],
    'the same, turned round': [circle(120, 120, 80), dict(circle(120, 120, 80), reverse=True)],
    'touching from outside': [circle(60, 120, 50), circle(160, 120, 50)],
    'touching from inside': [circle(120, 120, 80), circle(160, 120, 40)],
    'a shared edge': [box(20, 40, 120, 200), box(120, 80, 220, 180)],
    'an edge flush inside': [box(20, 40, 180, 200), box(20, 80, 100, 160)],
    'corner to corner': [box(20, 20, 120, 120), box(120, 120, 220, 220)],
    'a star over itself': [PENTAGRAM, circle(120, 120, 60)],
    'a figure eight': [EIGHT, box(30, 100, 210, 140)],
    'a curve with a loop': [LOOPED, circle(120, 130, 50)],
    'a cusp': [CUSP, box(80, 80, 160, 200)],
    'nearly the same': [circle(120, 120, 80), circle(120.001, 120, 80)],
    'three': [circle(90, 100, 60), circle(150, 100, 60), circle(120, 150, 60)],
    'an open path': [path((30, 40), (200, 60), (120, 200), closed=False), circle(120, 100, 40)],
    'a line through it': [circle(120, 120, 80), path((20, 120), (220, 120))],
    'a ring and a bar': [circle(120, 120, 90), dict(circle(120, 120, 50), reverse=True, part=True), box(10, 100, 230, 140)],
}


@pytest.mark.parametrize('rule', ['nonzero', 'evenodd'])
@pytest.mark.parametrize('mode', ['add', 'subtract', 'intersect', 'exclude'])
@pytest.mark.parametrize('name', HARD)
def test_merged_paths_cover_what_they_should(native, name, mode, rule):
    """The painted picture against turns counted on the inputs, a pixel away from every outline."""
    paths = HARD[name]
    picture = np.frombuffer(native.render_shapes(frame(paths, [dict(type='merge', mode=mode)], rule=rule), 240, 240), np.uint8)
    alpha = picture.reshape(240, 240, 4)[..., 3]
    regions, lines = [], []
    for source in paths:
        line = sampled(*contours(native, [source])[0], 60)
        lines.append(line)
        if source.get('part'):
            regions[-1].append(line)
        else:
            regions.append([line])
    y, x = np.mgrid[2:240:4, 2:240:4]
    points = np.stack([x.ravel()+.5, y.ravel()+.5], 1).astype(float)
    inside = np.array([turns(region, points) for region in regions])
    inside = inside % 2 != 0 if rule == 'evenodd' else inside != 0
    expected = dict(add=inside.any(0), subtract=inside[0] & ~inside[1:].any(0), intersect=inside.all(0),
                    exclude=inside.sum(0) % 2 == 1)[mode]
    far = np.min([distances(points, loop(line)) for line in lines], 0) > 1.
    got = alpha[y.ravel(), x.ravel()] > 127
    assert far.sum() > 1000
    assert not (got != expected)[far].any(), points[far & (got != expected)][:5]


def test_merging_keeps_curves_and_exact_areas(native):
    disc, square = circle(120, 120, 60), box(120, 60, 220, 180)
    areas, vertices = {}, {}
    for mode in ('add', 'subtract', 'intersect', 'exclude'):
        found = contours(native, [disc, square], [dict(type='merge', mode=mode)])
        areas[mode] = sum(area(sampled(closed, rows, 400)) for closed, rows in found)
        vertices[mode] = sum(len(rows) for _closed, rows in found)
    half = abs(area(sampled(*contours(native, [disc])[0], 400)))/2
    assert areas['intersect'] == pytest.approx(half, abs=.05)
    assert areas['subtract'] == pytest.approx(half, abs=.05)
    assert areas['add'] == pytest.approx(half+12000, abs=.05)
    assert areas['exclude'] == pytest.approx(12000, abs=.1)
    assert max(vertices.values()) <= 16, vertices
    only = copies(native, [disc, square], [dict(type='merge', mode='merge')])[0]['regions']
    assert [len(region) for region in only] == [2], 'one path of both outlines, nothing cut'


# ---------------------------------------------------------------- gradients

def ramp(native, gradient, at, size=200, **item):
    entry = dict(paths=[dict(type='rect', cx=100, cy=100, w=160, h=100)], fill=dict(gradient=gradient), **item)
    picture = native.render_shapes(json.dumps(dict(v=1, size=[200, 200], items=[entry])), size, size, 'rgba_premul')
    return np.frombuffer(picture, np.uint8).reshape(size, size, 4)[at[:, 1].astype(int), at[:, 0].astype(int)].astype(float)


def test_a_gradient_follows_the_css_line_and_a_radial_one_its_circle(native):
    colours = np.array([[1, 0, 0, 1], [0, .5, 1, .4], [.2, 1, 0, 1]])
    places = [0., .3, 1.]
    stops = [[place, list(colour)] for place, colour in zip(places, colours)]
    at = np.array([[x+.5, y+.5] for x in range(24, 180, 13) for y in range(54, 150, 9)])

    def expected(t):
        straight = np.stack([np.interp(t, places, colours[:, k]) for k in range(4)], 1)
        mixed = straight[:, :3]*straight[:, 3:]
        return np.concatenate([mixed, straight[:, 3:]], 1)*255
    for angle in (0, 35, 90, 180, 250):
        turn = math.radians(angle)
        along = np.array([math.sin(turn), -math.cos(turn)])
        length = abs(160*math.sin(turn))+abs(100*math.cos(turn))
        t = np.clip(((at-100) @ along)/length+.5, 0, 1)
        assert abs(ramp(native, dict(stops=stops, angle=angle), at)-expected(t)).max() < 3, angle
    t = np.clip(np.hypot(*(at-100).T)/80, 0, 1)
    assert abs(ramp(native, dict(type='radial', stops=stops), at)-expected(t)).max() < 3
    t = np.clip((at[:, 0]-30)/50, 0, 1)
    assert abs(ramp(native, dict(stops=stops, angle=90, box=[30, 0, 50, 10]), at)-expected(t)).max() < 3


# ---------------------------------------------------------------- the same picture every time

EVERYTHING = [dict(type='round', radius=8), dict(type='zigzag', size=4, ridges=6, smooth=True), dict(type='twist', angle=40, center=[120, 100]),
              dict(type='wiggle', size=5, detail=3, speed=2, time=1.3, seed=7), dict(type='offset', amount=3, join='round'),
              dict(type='pucker', amount=.1), dict(type='repeater', copies=3.5, position=[20, 6], rotation=8, end_opacity=.2),
              dict(type='merge', mode='add')]
EXTRA = [dict(type='wave', size=3, wavelength=50), dict(type='roughen', size=1, detail=2),
         dict(type='bend', amount=.2, center=[120, 120]), dict(type='mirror', center=[120, 120]),
         dict(type='scatter', x=3, y=4), dict(type='trim_op', end=.9)]


@pytest.mark.parametrize('ops', [EVERYTHING, EXTRA])
def test_the_same_frame_gives_the_same_bytes_on_any_thread(native, ops):
    text = frame([STAR, ELLIPSE], ops, stroke=dict(color=[0, 0, 1, .5], width=3, dash=[9, 4]))
    first = bytes(native.render_shapes(text, 480, 480))
    assert any(first)
    results = []

    def draw():
        results.append(bytes(native.render_shapes(text, 480, 480)))
    threads = [threading.Thread(target=draw) for _ in range(4)]
    [thread.start() for thread in threads]
    [thread.join(60) for thread in threads]
    assert len(results) == 4 and all(result == first for result in results)
    for kind in native.SHAPE_OPERATORS:
        assert kind in {op['type'] for op in EVERYTHING + EXTRA}


def test_a_frame_without_operators_is_drawn_as_before(native):
    item = dict(paths=[STAR, ELLIPSE], fill=dict(color=[1, .5, 0, .8]), stroke=dict(color=[0, 0, 0, 1], width=5),
                trim=dict(start=.1, end=.7, mode='individual'))
    with_none, empty = (json.dumps(dict(v=1, size=[240, 240], items=[dict(item, **more)])) for more in ({}, dict(ops=[])))
    assert bytes(native.render_shapes(with_none, 240, 240)) == bytes(native.render_shapes(empty, 240, 240))
    assert native.SHAPES_VERSION == 1


def test_wrong_operators_are_refused_by_name(native):
    for ops, part in (([dict(type='spin')], r'items\[0\]\.ops\[0\]\.type'), ([dict(type='round', radius=1, size=2)], 'unknown field "size"'),
                      ([dict(type='round', radius=1), dict(type='offset')], r'ops\[1\].*missing field "amount"')):
        with pytest.raises(ValueError, match=part):
            native.render_shapes(frame([RECT], ops), 20, 20)


def test_extra_effect_geometry(native):
    line = dict(type='path', closed=False, pts=[[0, 50, 0, 50, 0, 50], [100, 50, 100, 50, 100, 50]])
    def vertices(**op):
        return contours(native, [line], [op])[0][1][:, :2]
    wave = vertices(type='wave', size=8, wavelength=100)
    assert wave[[0, 8, 16, 24, 32], 1] == pytest.approx([50, 58, 50, 42, 50], abs=.02)
    bent = vertices(type='bend', center=[50, 50], amount=.4)
    assert bent[[0, 8, 16], 1] == pytest.approx([50, 40, 50], abs=.02)
    trimmed = vertices(type='trim_op', start=.2, end=.7, offset=.05)
    np.testing.assert_allclose(trimmed[[0, -1]], [[25, 50], [75, 50]], atol=.02)
    mirrored = copies(native, [line], [dict(type='mirror', center=[100, 50])])
    assert len(mirrored) == 2 and mirrored[1]['regions'][0][0]['pts'][0][:2] == pytest.approx([200, 50])
    for op in [dict(type='roughen', size=7, detail=10), dict(type='scatter', x=12, y=8)]:
        a = vertices(**op, seed=3)
        assert np.array_equal(a, vertices(**op, seed=3)) and not np.array_equal(a, vertices(**op, seed=4))
        if op['type'] == 'roughen':
            assert len(a) == 11 and 0 < np.abs(a[:, 1]-50).max() <= 7
        else:
            np.testing.assert_allclose(a[-1]-a[0], [100, 0])


def test_trim_before_and_after_repeater(native):
    repeat = dict(type='repeater', copies=2, position=[100, 0], above=True)
    cut = dict(type='trim_op', start=0, end=.5, mode='individual')
    before = copies(native, [RECT], [cut, repeat])
    after = copies(native, [RECT], [repeat, cut])
    assert not before[0]['regions'][0][0]['closed'] and before[1]['regions'][0]
    assert after[0]['regions'][0][0]['closed'] and not after[1]['regions'][0]
