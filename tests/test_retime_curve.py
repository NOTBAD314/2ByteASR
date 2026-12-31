"""Independent 70-digit quadrature oracle for the non-persistent curve experiment."""
from decimal import Decimal as D, localcontext
from fractions import Fraction as F

import pytest

from twobyteasr.timeline.retime_curve import Curve, MAX_WIDTH


def decimal(x):
    q = F(str(x))
    return D(q.numerator) / D(q.denominator)


def reference(knots, time):
    """Simpson is exact for cubic speed. Never evaluate the production antiderivative."""
    total = D(0)
    for (x, v, shape), (y, w, _) in zip(knots, knots[1:]):
        x, y, v, w = map(decimal, (x, y, v, w))
        if time <= x:
            break
        stop = min(y, time)

        def speed(t):
            u = (t - x) / (y - x)
            if shape == 'linear':
                return (1-u)*v + u*w
            # Cubic Bezier, repeated endpoint velocities.
            return (1-u)**3*v + 3*u*(1-u)**2*v + 3*u**2*(1-u)*w + u**3*w

        total += (stop - x) * (speed(x) + 4*speed((x+stop)/2) + speed(stop)) / 6
    return total


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
@pytest.mark.parametrize('rate', ['0.5', '0.75', '1.25', '1.5', '2', '4', '8'])
def test_constant_exact(shape, rate):
    curve = Curve([(0, rate, shape), (21600000, rate, shape)], source_start=113)
    for t in (0, F(1001, 24), F(1001, 30), F(50, 3), F(215999999, 10), 21600000):
        source = 113 + t*F(rate)
        assert curve.source(t) == source
        assert curve.inverse(source).point() == t


@pytest.mark.parametrize('shape', ['linear', 'smooth'])
def test_local_slow_motion_against_independent_quadrature(shape):
    knots = [(0, 1, 'linear'), (997, 1, shape), (1234, '.125', 'linear'),
             (2357, '.125', shape), (2903, 4, 'smooth'), (3101, 1, 'linear')]
    curve = Curve(knots)
    with localcontext() as ctx:
        ctx.prec = 70
        points = {F(0), F(3101)}
        for (a, _, _), (b, _, _) in zip(knots, knots[1:]):
            points.update(a + F(b-a)*u for u in (0, F(1, 10**8), F(2, 7), F(1, 2), F(99999999, 10**8), 1))
        previous = -1
        for t in sorted(points):
            s = curve.source(t)
            assert s > previous
            previous = s
            assert abs(reference(knots, decimal(t)) - decimal(s)) < D('1e-60')
            inv = curve.inverse(s)
            assert not inv.hold and inv.lo <= t <= inv.hi and inv.hi-inv.lo <= MAX_WIDTH
        # Start from arbitrary source points, independent of the forward samples.
        for target in (D('1000.012345'), D('1345.67'), D('2111.5')):
            inv = curve.inverse(target)
            assert reference(knots, decimal(inv.lo)) <= target <= reference(knots, decimal(inv.hi))
            assert inv.hi - inv.lo <= F(1, 10**9)
            assert abs(reference(knots, decimal(inv.point())) - target) <= D('2e-9')


def test_slice_inside_smooth_and_hold():
    knots = [(0, 2, 'smooth'), (1000, 0, 'linear'), (1300, 0, 'smooth'),
             (1700, 0, 'smooth'), (2200, 1, 'linear')]
    curve = Curve(knots)
    match = curve.inverse(1000)
    assert match.hold and (match.lo, match.hi) == (1000, 1700)
    with pytest.raises(ValueError, match='freeze'):
        match.point()
    cut = F(7777, 13)
    left = curve.window(0, cut)
    right = curve.window(cut, 1421)
    assert left.source(cut) == right.source(0)
    assert right.inverse(1000).hi == 1421-cut
    assert right.inverse(1000).lo == 1000-cut
    assert curve.window(1700, 2200).inverse(1000).point() == 0
    with localcontext() as ctx:
        ctx.prec = 70
        for t in [cut, 700, 999, 1000, 1080, 1421]:
            assert abs(decimal(right.source(t-cut)) - reference(knots, decimal(t))) < D('1e-60')
            inv = right.inverse(right.source(t-cut))
            assert inv.lo <= t-cut <= inv.hi
    with pytest.raises(ValueError):
        left.inverse(1000)
    with pytest.raises(ValueError):
        right.source(1422-cut)


def test_zero_velocity_at_a_single_knot_is_not_a_freeze():
    curve = Curve([(0, 1, 'smooth'), (100, 0, 'smooth'), (200, 1, 'linear')])
    assert curve.inverse(50).point() == 100
    for source in (50 - F(1, 10**30), 50 + F(1, 10**30)):
        inv = curve.inverse(source)
        assert curve.source(inv.lo) <= source <= curve.source(inv.hi)
        assert not inv.hold and inv.hi-inv.lo <= MAX_WIDTH


@pytest.mark.parametrize('points', [[], [(0, 1, 'linear')], [(0, 1, 'smooth'), (0, 1, 'smooth')],
                                    [(2, 1, 'linear'), (1, 1, 'linear')], [(0, -1, 'linear'), (1, 1, 'linear')],
                                    [(0, 1, 'unsafe'), (1, 1, 'linear')], [(0, float('nan'), 'linear'), (1, 1, 'linear')]])
def test_invalid_curves(points):
    with pytest.raises(ValueError):
        Curve(points)
