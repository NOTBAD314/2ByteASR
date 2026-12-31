"""4x4 matrices and quaternions for layers in space, as plain tuples.

The conventions are the compositing engine's (``native/twobyte_engine``), so numbers made here can
be handed to it unchanged and ``tests/test_layer3d.py`` compares the two:

- a matrix is 16 numbers, column by column; points are columns, so ``multiply(a, b)`` applies
  ``b`` first;
- X points right, Y down, Z into the screen; a positive turn about Z is clockwise on screen;
- a quaternion is ``(x, y, z, w)``; Euler angles are degrees and combine as ``Rx * Ry * Rz``.

Only affine matrices are inverted here (layers and their parents); the camera's projection is
only ever applied.
"""
from __future__ import annotations

import math

IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)
NO_TURN = (0., 0., 0., 1.)


def multiply(*matrices):
    """``multiply(a, b, c)`` is ``a * b * c``: ``c`` is applied to a point first."""
    result = matrices[0]
    for right in matrices[1:]:
        result = tuple(sum(result[k*4+row]*right[column*4+k] for k in range(4))
                       for column in range(4) for row in range(4))
    return result


def translation(x, y, z=0.):
    return (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., float(x), float(y), float(z), 1.)


def scaling(x, y, z=1.):
    return (float(x), 0., 0., 0., 0., float(y), 0., 0., 0., 0., float(z), 0., 0., 0., 0., 1.)


def rotation_x(degrees):
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (1., 0., 0., 0., 0., cos, sin, 0., 0., -sin, cos, 0., 0., 0., 0., 1.)


def rotation_y(degrees):
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (cos, 0., -sin, 0., 0., 1., 0., 0., sin, 0., cos, 0., 0., 0., 0., 1.)


def rotation_z(degrees):
    cos, sin = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return (cos, sin, 0., 0., -sin, cos, 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)


def from_2d(matrix):
    """Qt's six numbers ``(a, b, c, d, e, f)`` as a matrix that leaves Z alone."""
    a, b, c, d, e, f = matrix
    return (float(a), float(b), 0., 0., float(c), float(d), 0., 0., 0., 0., 1., 0., float(e), float(f), 0., 1.)


def is_identity(matrix, tolerance=1e-7):
    return all(abs(value-rest) <= tolerance for value, rest in zip(matrix, IDENTITY))


def point(matrix, x, y, z=0.):
    """An affine matrix applied to a point."""
    return (matrix[0]*x+matrix[4]*y+matrix[8]*z+matrix[12],
            matrix[1]*x+matrix[5]*y+matrix[9]*z+matrix[13],
            matrix[2]*x+matrix[6]*y+matrix[10]*z+matrix[14])


def projected(matrix, x, y, z=0.):
    """Any matrix applied to a point: ``(x, y, z, w)`` before the division by ``w``."""
    return tuple(matrix[row]*x+matrix[4+row]*y+matrix[8+row]*z+matrix[12+row] for row in range(4))


def affine_inverse(matrix):
    a, b, c, d, e, f, g, h, i = (matrix[0], matrix[4], matrix[8], matrix[1], matrix[5], matrix[9],
                                 matrix[2], matrix[6], matrix[10])
    size = a*(e*i-f*h)-b*(d*i-f*g)+c*(d*h-e*g)
    if not math.isfinite(size) or abs(size) < 1e-18:
        raise ValueError('a flat layer has no inverse')
    rows = ((e*i-f*h)/size, (c*h-b*i)/size, (b*f-c*e)/size,
            (f*g-d*i)/size, (a*i-c*g)/size, (c*d-a*f)/size,
            (d*h-e*g)/size, (b*g-a*h)/size, (a*e-b*d)/size)
    x, y, z = matrix[12], matrix[13], matrix[14]
    moved = [-(rows[row*3]*x+rows[row*3+1]*y+rows[row*3+2]*z) for row in range(3)]
    return (rows[0], rows[3], rows[6], 0., rows[1], rows[4], rows[7], 0., rows[2], rows[5], rows[8], 0.,
            moved[0], moved[1], moved[2], 1.)


def resized(matrix, factor):
    """The same movement measured in units ``factor`` times smaller (canvas heights -> pixels)."""
    return (*matrix[:12], matrix[12]*factor, matrix[13]*factor, matrix[14]*factor, matrix[15])


# ---- quaternions

def normalised(quaternion):
    """A unit quaternion; anything unusable is no turn at all."""
    try:
        x, y, z, w = (float(value) for value in quaternion)
    except (TypeError, ValueError):
        return NO_TURN
    length = math.sqrt(x*x+y*y+z*z+w*w)
    if not math.isfinite(length) or length < 1e-12:
        return NO_TURN
    if abs(length-1.) < 1e-9:
        return x, y, z, w                        # divided once more it was another number in its last place
    return x/length, y/length, z/length, w/length


def quaternion_product(first, second):
    """The turn ``second`` followed by the turn ``first`` (the same order as matrices)."""
    ax, ay, az, aw = first
    bx, by, bz, bw = second
    return (aw*bx+ax*bw+ay*bz-az*by, aw*by-ax*bz+ay*bw+az*bx, aw*bz+ax*by-ay*bx+az*bw, aw*bw-ax*bx-ay*by-az*bz)


def from_euler(x, y, z):
    """The quaternion of ``Rx * Ry * Rz``, angles in degrees."""
    def about(axis, degrees):
        half = math.radians(degrees)/2
        turn = [0., 0., 0., math.cos(half)]
        turn[axis] = math.sin(half)
        return tuple(turn)
    return normalised(quaternion_product(quaternion_product(about(0, x), about(1, y)), about(2, z)))


def to_euler(quaternion):
    """(x, y, z) degrees with ``from_euler(x, y, z)`` the same turn. Y stays within ±90°."""
    matrix = from_quaternion(quaternion)
    sine = max(-1., min(1., matrix[8]))
    if abs(sine) > 1.-1e-9:              # looking straight along X: X and Z turn about the same line
        return (math.degrees(math.atan2(matrix[6], matrix[5])), math.degrees(math.asin(sine)), 0.)
    return (math.degrees(math.atan2(-matrix[9], matrix[10])), math.degrees(math.asin(sine)),
            math.degrees(math.atan2(-matrix[4], matrix[0])))


def slerp(start, end, fraction):
    """From ``start`` to ``end`` the short way round; ``fraction`` may overshoot (a bouncing easing)."""
    start, end = normalised(start), normalised(end)
    dot = sum(a*b for a, b in zip(start, end))
    if dot < 0.:
        end, dot = tuple(-value for value in end), -dot
    if dot > .9995:        # nearly the same turn: a straight line is exact enough and never divides by ~0
        return normalised(tuple(a+(b-a)*fraction for a, b in zip(start, end)))
    angle = math.acos(min(1., dot))
    sine = math.sin(angle)
    from_, to = math.sin((1.-fraction)*angle)/sine, math.sin(fraction*angle)/sine
    return normalised(tuple(a*from_+b*to for a, b in zip(start, end)))


def from_quaternion(quaternion):
    x, y, z, w = normalised(quaternion)
    return (1.-2.*(y*y+z*z), 2.*(x*y+z*w), 2.*(x*z-y*w), 0.,
            2.*(x*y-z*w), 1.-2.*(x*x+z*z), 2.*(y*z+x*w), 0.,
            2.*(x*z+y*w), 2.*(y*z-x*w), 1.-2.*(x*x+y*y), 0.,
            0., 0., 0., 1.)


def turn_of(matrix):
    """(quaternion, (x, y, z) factors) of an affine matrix: its turn without scale, and its scale.

    Exact when the three axes are still square to each other (any turn, any scale along the
    axes). A sheared matrix has no such answer; the X axis keeps its direction and the others are
    squared up to it.
    """
    axes = [list(matrix[column*4:column*4+3]) for column in range(3)]
    factors = [math.sqrt(sum(value*value for value in axis)) or 1. for axis in axes]
    x = [value/factors[0] for value in axes[0]]
    along = sum(a*b for a, b in zip(axes[1], x))
    y = [value-along*base for value, base in zip(axes[1], x)]
    length = math.sqrt(sum(value*value for value in y)) or 1.
    y = [value/length for value in y]
    z = [x[1]*y[2]-x[2]*y[1], x[2]*y[0]-x[0]*y[2], x[0]*y[1]-x[1]*y[0]]
    if sum(a*b for a, b in zip(z, axes[2])) < 0.:
        factors[2] = -factors[2]        # a mirror: kept as a negative depth, which a flat picture never shows
    m00, m10, m20, m01, m11, m21, m02, m12, m22 = x[0], x[1], x[2], y[0], y[1], y[2], z[0], z[1], z[2]
    trace = m00+m11+m22
    if trace > 0.:
        s = math.sqrt(trace+1.)*2
        quaternion = ((m21-m12)/s, (m02-m20)/s, (m10-m01)/s, s/4)
    elif m00 > m11 and m00 > m22:
        s = math.sqrt(1.+m00-m11-m22)*2
        quaternion = (s/4, (m01+m10)/s, (m02+m20)/s, (m21-m12)/s)
    elif m11 > m22:
        s = math.sqrt(1.+m11-m00-m22)*2
        quaternion = ((m01+m10)/s, s/4, (m12+m21)/s, (m02-m20)/s)
    else:
        s = math.sqrt(1.+m22-m00-m11)*2
        quaternion = ((m02+m20)/s, (m12+m21)/s, s/4, (m10-m01)/s)
    return normalised(quaternion), tuple(factors)
