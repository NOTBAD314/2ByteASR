"""``qt_affine`` gives the bits QTransform gives, the zeros' signs included, and the export route's poses are the painter's."""
from fractions import Fraction
import random
import struct

import pytest
from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QPainterPath, QTransform

from twobyteasr.exports import cuda_effect_route as route, qt_affine as affine


def bits(*values):
    return struct.pack(f'{len(values)}d', *values)


def moves(rng):
    """Positions and angles a clip can have, those Qt treats apart (none, right angles, nearly nothing) as often as the others."""
    return (rng.choice([(0., 0.), (960., 540.), (rng.uniform(-3000, 3000), rng.uniform(-3000, 3000)), (rng.randrange(1920) * .5, 3e-13)]),
            rng.choice([0., rng.uniform(-36000, 36000), rng.uniform(-1, 1), rng.choice([90., -90., 180., 270., -270., 360., 450.]), rng.uniform(-1e-8, 1e-8)]),
            rng.choice([(1., 1.), (rng.uniform(.01, 20), rng.uniform(.01, 20)), (1.25, 1.25), (1. + 1e-14, 1.), (-.4, .4), (.01, .01)]))


def test_every_step_gives_the_numbers_and_the_kind_of_qtransform():
    rng, kinds = random.Random(11), set()
    for _ in range(20000):
        (x, y), angle, (across, down) = moves(rng)
        theirs = QTransform()
        theirs.translate(x, y)
        theirs.rotate(angle)
        ours = affine.rotated(affine.translated(affine.IDENTITY, x, y, affine.NONE), angle)
        assert bits(*ours) == bits(*affine.of(theirs))
        how = affine.kind(ours)
        assert how == theirs.type().value
        left, top = rng.uniform(-2000, 2000), rng.choice([0., rng.uniform(-2000, 2000)])
        assert bits(*affine.mapped(ours, left, top, how)) == bits(*theirs.map(QPointF(left, top)).toTuple())
        theirs.translate(left, top)
        ours = affine.translated(ours, left, top, how)
        how = affine.kind(ours, affine.TRANSLATE, how)
        assert bits(*ours) == bits(*affine.of(theirs)) and how == theirs.type().value
        theirs.scale(across, down)
        ours = affine.scaled(ours, across, down, how)
        how = affine.kind(ours, affine.SCALE, how)
        assert bits(*ours) == bits(*affine.of(theirs)) and how == theirs.type().value
        theirs = QTransform.fromTranslate(1. / 65536, 1. / 65536) * theirs
        ours = affine.after_a_nudge(ours, 1. / 65536, how)
        how = affine.kind(ours, max(how, affine.TRANSLATE))
        assert bits(*ours) == bits(*affine.of(theirs)) and how == theirs.type().value
        back, possible = theirs.inverted()
        found = affine.inverted(ours, how)
        assert (found is not None) == possible and (not possible or bits(*found) == bits(*affine.of(back)))
        kinds.add(how)
    assert kinds == {affine.TRANSLATE, affine.SCALE, affine.ROTATE}
    assert affine.inverted((0., 0., 0., 1., 3., 4.), affine.SCALE) is None
    assert affine.inverted((1., 1., 1., 1., 3., 4.), affine.SHEAR) is None


def test_a_rectangle_is_mapped_as_a_path_and_as_a_box():
    """The two places where the route draws a rectangle's outline: a scaled one, and one Qt walks edge by edge."""
    rng = random.Random(3)
    for _ in range(3000):
        (x, y), angle, (across, down) = moves(rng)
        matrix = QTransform()
        matrix.translate(x, y)
        matrix.rotate(angle or 3.)
        matrix.scale(across, down)
        box = QRectF(rng.uniform(-900, 0), rng.uniform(-900, 0), rng.uniform(1, 3000), rng.uniform(1, 3000))
        path = QPainterPath()
        path.addRect(box)
        path = matrix.map(path)
        ours, kind = affine.of(matrix), matrix.type().value
        x, y, w, h = box.getRect()
        corners = [affine.mapped(ours, *corner, kind) for corner in ((x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y))]
        assert corners == [(path.elementAt(n).x, path.elementAt(n).y) for n in range(path.elementCount())]
        bounds = path.controlPointRect()
        top, bottom = min(y for _, y in corners), max(y for _, y in corners)
        assert (top, top + (bottom - top)) == (bounds.top(), bounds.bottom())


def test_a_placement_is_the_same_from_qts_objects_and_from_numbers():
    rng = random.Random(21)
    for _ in range(4000):
        (x, y), angle, (across, down) = moves(rng)
        matrix = QTransform()
        matrix.translate(x, y)
        matrix.rotate(angle)
        across, down = abs(across), abs(down)
        box = -.5 * 1920 * across, -.5 * 1080 * down, 1920 * across, 1080 * down
        found = []
        for given in ((QRectF(*box), matrix), (box, affine.of(matrix))):
            try:
                setup, fdx, fdy = route.placement(*given, 1920, 1080, 1920, 1080)
                found.append((bytes(setup), fdx, fdy))
            except route.Unsupported as error:
                found.append(str(error))
        assert found[0] == found[1]


@pytest.mark.parametrize('transform', [{}, dict(scale_x=1.3, scale_y=.7, rotation=12, anchor_x=.2), dict(fit_mode='cover', position_x=.2), dict(fit_mode='stretch', rotation=-90.)])
def test_the_pose_of_a_frame_is_where_every_painter_puts_the_clip(transform):
    from twobyteasr.playback.video_compositor import layer_geometry
    from twobyteasr.timeline.video_keyframes import sampled_transform
    keys = dict(position_x=[[500, .2, 'ease-out'], [9000, .9, 'linear']], rotation=[[500, 0, 'bezier:0.3,0.05,0.6,1'], [7000, 123, 'linear']],
                scale_y=[[500, 1, 'linear'], [4000, 2.5, 'hold'], [9000, .4, 'linear']], anchor_y=[[500, .1, 'linear'], [9000, 1, 'linear']])
    clip = dict(source_in_ms=500, source_out_ms=9500, timeline_in_ms=0, timeline_out_ms=9000, playback_rate=1., transform=transform, effects=dict(video_keyframes=keys))
    spec = dict(clip=clip, painted=Fraction(0), opens=Fraction(1, 2), rate=Fraction(30000, 1001), width=1920, height=1080)
    for index in range(0, 260, 7):
        box, matrix, source = route.frame_pose(spec, index)
        moved = dict(clip, transform=sampled_transform(transform, clip['effects'], source * 1000))
        local, placed = layer_geometry(1920, 1080, moved, 1920, 1080)
        assert bits(*box) == bits(*local.getRect()) and bits(*matrix) == bits(*affine.of(placed))


def test_no_picture_asks_qt():
    """Every call into Qt lets go of the interpreter lock, for which the other lanes then stand in line."""
    import sys
    keys = dict(rotation=[[0, 0, 'linear'], [9000, 90, 'linear']], scale_x=[[0, 1, 'linear'], [9000, 2, 'linear']])
    clip = dict(source_in_ms=0, source_out_ms=9000, timeline_in_ms=0, timeline_out_ms=9000, playback_rate=1., effects=dict(video_keyframes=keys))
    spec = dict(clip=clip, painted=Fraction(0), opens=Fraction(0), rate=Fraction(60), width=1920, height=1080)
    asked = []

    def look(_frame, event, what):
        if event == 'c_call' and ('PySide6' in (getattr(what, '__module__', '') or '') or 'PySide6' in type(getattr(what, '__self__', None)).__module__):
            asked.append(what)
    route.placement(*route.frame_pose(spec, 0)[:2], 1920, 1080, 1920, 1080)
    sys.setprofile(look)
    try:
        for index in (0, 100, 300):
            route.placement(*route.frame_pose(spec, index)[:2], 1920, 1080, 1920, 1080)
        QPointF(1, 2).x()
    finally:
        sys.setprofile(None)
    assert len(asked) == 1      # this test's own
