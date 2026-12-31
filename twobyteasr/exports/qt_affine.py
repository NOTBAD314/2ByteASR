"""QTransform's arithmetic in plain numbers, bit for bit.

PySide hands the interpreter lock back around every call into Qt. An export thread that asks Qt twenty times per picture stands in line
for the lock twenty times beside the threads that encode and decode: a pose that takes 25 microseconds alone took up to 300 there.

A matrix is (m11, m12, m21, m22, dx, dy). Qt leaves out terms that are nearly zero, by the matrix's ``kind``, and it remembers that kind
rather than reading it from the numbers each time. So ``how``, the kind, is handed along with the numbers here.
tests/test_qt_affine.py compares every function with Qt.
"""
import math

IDENTITY = 1., 0., 0., 1., 0., 0.
NONE, TRANSLATE, SCALE, ROTATE, SHEAR = 0, 1, 2, 4, 8       # QTransform.TransformationType


def of(transform):
    """The numbers of a QTransform without perspective."""
    return transform.m11(), transform.m12(), transform.m21(), transform.m22(), transform.dx(), transform.dy()


def _nearly_zero(value):
    return abs(value) <= 0.000000000001


def kind(matrix, step=SHEAR, before=NONE):
    """``QTransform.type()`` after a change that can make at most a ``step`` of a matrix that was of kind ``before``."""
    if step < before:
        return before
    a, b, c, d, x, y = matrix
    if step >= ROTATE and not (_nearly_zero(b) and _nearly_zero(c)):
        return ROTATE if _nearly_zero(a * c + b * d) else SHEAR
    if step >= SCALE and not (_nearly_zero(a - 1) and _nearly_zero(d - 1)):
        return SCALE
    return NONE if _nearly_zero(x) and _nearly_zero(y) else TRANSLATE


def translated(matrix, x, y, how):
    if x == 0 and y == 0:
        return matrix
    a, b, c, d, dx, dy = matrix
    if how == NONE:
        return a, b, c, d, x, y
    if how == TRANSLATE:
        return a, b, c, d, dx + x, dy + y
    if how == SCALE:
        return a, b, c, d, dx + x * a, dy + y * d
    return a, b, c, d, dx + (x * a + y * c), dy + (y * d + x * b)


def rotated(matrix, degrees):
    """Of a matrix that only moves."""
    if degrees == 0:
        return matrix
    if degrees in (90., -270.):
        sine, cosine = 1., 0.
    elif degrees in (270., -90.):
        sine, cosine = -1., 0.
    elif degrees == 180.:
        sine, cosine = 0., -1.
    else:
        angle = degrees * (math.pi / 180)
        sine, cosine = math.sin(angle), math.cos(angle)
    return cosine, sine, -sine, cosine, matrix[4], matrix[5]


def scaled(matrix, x, y, how):
    if x == 1 and y == 1:
        return matrix
    a, b, c, d, dx, dy = matrix
    if how <= TRANSLATE:
        return x, b, c, y, dx, dy
    if how == SCALE:
        return a * x, b, c, d * y, dx, dy
    return a * x, b * x, c * y, d * y, dx, dy


def after_a_nudge(matrix, by, how):
    """``QTransform.fromTranslate(by, by) * matrix``."""
    a, b, c, d, dx, dy = matrix
    if how == NONE:
        return 1., 0., 0., 1., by, by
    if how == TRANSLATE:
        return 1., 0., 0., 1., by + dx, by + dy
    if how == SCALE:
        return a, 0., 0., d, by * a + dx, by * d + dy
    return a + 0. * c, b + 0. * d, 0. * a + c, 0. * b + d, by * a + by * c + dx, by * b + by * d + dy


def inverted(matrix, how):
    """None when Qt says it cannot be inverted."""
    a, b, c, d, x, y = matrix
    if how == NONE:
        return IDENTITY
    if how == TRANSLATE:
        return 1., 0., 0., 1., -x, -y
    if how == SCALE:
        if a == 0 or d == 0:
            return None
        across, down = 1. / a, 1. / d
        return across, 0., 0., down, -x * across, -y * down
    determinant = a * d - c * b
    if _nearly_zero(determinant):
        return None
    part = 1. / determinant
    return (d - 0. * y) * part, (0. * y - b) * part, (0. * x - c) * part, (a - 0. * x) * part, (c * y - d * x) * part, (b * x - a * y) * part


def mapped(matrix, x, y, how):
    """``matrix.map(QPointF(x, y))``."""
    a, b, c, d, dx, dy = matrix
    if how == NONE:
        return x, y
    if how == TRANSLATE:
        return x + dx, y + dy
    if how == SCALE:
        return a * x + dx, d * y + dy
    return a * x + c * y + dx, b * x + d * y + dy
