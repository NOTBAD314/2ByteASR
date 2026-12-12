"""Things 兔白 holds while she is busy with the software's own parts (2026-11-26).

User (2026-11-26): with her dialog box folded away she should really pick up a wrench and mend the
AI settings gear, and really read the term library's book (``app/bunny_errands.py``). These are
drawn in code on the rig's canvas (900 x 888), in her body's frame, so they turn, squash and mirror
with her: ``BunnyMascot.hold(name)`` / ``drop_prop()``.

* ``PROPS``: name -> ``Prop(paw, back, front)``. ``paw`` is the paw whose shift and turn the prop
  follows (``'right'``, ``'left'`` or ``''`` for her body); ``back(painter, t, s)`` is painted just
  before her paws (so the paws hold it), ``front`` after every layer (sparks over everything).
  ``t`` is seconds since she took it.
* ``paw_point`` maps a canvas point through a paw's (dx, dy, turn, grow), like ``_draw_paws``;
  ``wrench_jaw`` is where the wrench's head is when it comes down in the 'strike' move
  (``bunny_moves.STRIKE_PAW``), for placing her so it lands on a gear.
* A prop pops in when she takes it and shrinks away when she puts it back (``grow_about``).
* ``still`` (2026-12-08) is a second part painted in her body's frame, under the part that follows her
  paw: the notepad stays in her left paw while the pencil in her right one writes.

Round 2 (user: the gear fix looked odd and never landed): the wrench is swung down onto the gear
instead of turned about her paw; its sparks are drawn where it lands (``app/bunny_overlay``).

Pure painting; no widgets.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

PAW_PIVOT = {'left': (425.0, 612.0), 'right': (492.0, 612.0)}
WRENCH_GRIP = (500.0, 618.0)         # in the right paw
WRENCH_JAW = (652.0, 566.0)          # the open end, before the paw's own turn
READ_PERIOD = 2.6                    # bunny_moves 'read' loop
CLOTH_AT = (538.0, 604.0)            # the polishing cloth in the right paw
STEEL, STEEL_DARK, STEEL_EDGE, GRIP = '#d6dee8', '#93a2b5', '#4d5768', '#ff8fb1'
COVER, COVER_EDGE, PAGE, PAGE_EDGE, INK, RIBBON = '#c75b7a', '#8e3a55', '#fffaf0', '#d9cbb4', '#b3a58f', '#ffc531'


def _color(name, alpha=1.0):
    from PySide6.QtGui import QColor
    color = QColor(name)
    color.setAlphaF(max(0.0, min(1.0, alpha)))
    return color


def paw_point(point, side: str, paw) -> tuple[float, float]:
    """``point`` (canvas) carried by the ``side`` paw shifted, turned and grown about its pivot (dx, dy, turn, grow)."""
    dx, dy, turn, *rest = paw
    return _through(point, PAW_PIVOT[side], dx, dy, turn, rest[0] if rest else 1.0)


def _through(point, pivot, dx, dy, turn, grow):
    a = math.radians(turn)
    x, y = (point[0] - pivot[0]) * grow, (point[1] - pivot[1]) * grow
    return (pivot[0] + x * math.cos(a) - y * math.sin(a) + dx, pivot[1] + x * math.sin(a) + y * math.cos(a) + dy)


def wrench_jaw(paw=None) -> tuple[float, float]:
    """Where the wrench's open end is when the right paw is at ``paw`` (canvas units); by default
    the moment it comes down in the 'strike' move."""
    if paw is None:
        from .bunny_moves import STRIKE_PAW
        paw = STRIKE_PAW
    dx, dy, turn, *rest = paw
    return _through(WRENCH_JAW, PAW_PIVOT['right'], dx, dy, turn, rest[0] if rest else 1.0)


# ------------------------------------------------------------------ the wrench
def _wrench(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QLinearGradient, QPainterPath, QPen
    gx, gy = WRENCH_GRIP
    jx, jy = WRENCH_JAW
    length = math.hypot(jx - gx, jy - gy)
    painter.save()
    painter.translate(gx * s, gy * s)
    painter.rotate(math.degrees(math.atan2(jy - gy, jx - gx)))
    painter.scale(s, s)
    edge = QPen(_color(STEEL_EDGE), 5)
    # The handle, steel with a light stripe, and a pink rubber grip where her paw holds it.
    steel = QLinearGradient(QPointF(0, -14), QPointF(0, 14))
    steel.setColorAt(0.0, _color(STEEL))
    steel.setColorAt(1.0, _color(STEEL_DARK))
    painter.setPen(edge)
    painter.setBrush(steel)
    painter.drawRoundedRect(QRectF(-26, -12, length + 6, 24), 12, 12)
    painter.setBrush(_color(GRIP))
    painter.drawRoundedRect(QRectF(-30, -15, 70, 30), 15, 15)
    painter.setPen(QPen(_color('#ffffff', .8), 4))
    for x in (-10, 6, 22):
        painter.drawLine(QPointF(x, -9), QPointF(x + 6, 9))
    # The open end: a round head with a mouth facing forward.
    head = QPainterPath()
    head.addEllipse(QPointF(length, 0), 34, 34)
    mouth = QPainterPath()
    mouth.addRoundedRect(QRectF(length + 2, -14, 50, 28), 6, 6)
    head = head.subtracted(mouth)
    painter.setPen(edge)
    painter.setBrush(steel)
    painter.drawPath(head)
    painter.setPen(QPen(_color('#ffffff', .85), 5))
    painter.drawArc(QRectF(length - 24, -24, 48, 48), 100 * 16, 70 * 16)
    painter.drawLine(QPointF(4, -5), QPointF(length - 40, -5))
    painter.restore()


# ------------------------------------------------------------------ the book
BOOK_TOP, BOOK_BOTTOM, BOOK_HALF, SPINE = 588.0, 676.0, 128.0, 458.0


def _page(left: bool, lift: float = 0.0):
    """One open page as a path (canvas units): the outer edge a little higher, sagging to the spine."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath
    side = -1 if left else 1
    outer = SPINE + side * BOOK_HALF
    path = QPainterPath(QPointF(SPINE, BOOK_TOP + 10 - lift))
    path.cubicTo(QPointF(SPINE + side * 40, BOOK_TOP - 4 - lift), QPointF(outer - side * 30, BOOK_TOP - 8 - lift),
                 QPointF(outer, BOOK_TOP - 2 - lift))
    path.lineTo(QPointF(outer, BOOK_BOTTOM - 10))
    path.cubicTo(QPointF(outer - side * 30, BOOK_BOTTOM - 16), QPointF(SPINE + side * 40, BOOK_BOTTOM - 10),
                 QPointF(SPINE, BOOK_BOTTOM))
    path.closeSubpath()
    return path


def _book(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainterPath, QPen
    painter.save()
    painter.scale(s, s)
    # The cover peeking out around the pages, and the ribbon hanging from the spine.
    cover = QPainterPath()
    cover.addRoundedRect(QRectF(SPINE - BOOK_HALF - 10, BOOK_TOP - 14, 2 * BOOK_HALF + 20, BOOK_BOTTOM - BOOK_TOP + 26), 16, 16)
    painter.setPen(QPen(_color(COVER_EDGE), 5))
    painter.setBrush(_color(COVER))
    painter.drawPath(cover)
    painter.setPen(QPen(_color('#ffffff', .9), 3))
    painter.setBrush(_color(RIBBON))
    ribbon = QPainterPath(QPointF(SPINE + 8, BOOK_BOTTOM - 4))
    ribbon.lineTo(QPointF(SPINE + 22, BOOK_BOTTOM + 40))
    ribbon.lineTo(QPointF(SPINE + 14, BOOK_BOTTOM + 34))
    ribbon.lineTo(QPointF(SPINE + 6, BOOK_BOTTOM + 44))
    ribbon.closeSubpath()
    painter.drawPath(ribbon)
    for left in (True, False):
        painter.setPen(QPen(_color(PAGE_EDGE), 3))
        painter.setBrush(_color(PAGE))
        painter.drawPath(_page(left))
        # A few lines of words on each page; the first a little bolder, like a term and its note.
        side = -1 if left else 1
        for row in range(5):
            y = BOOK_TOP + 18 + row * 13
            near, far = SPINE + side * 18, SPINE + side * (BOOK_HALF - 16 - (24 if row % 3 == 2 else 0))
            painter.setPen(QPen(_color('#c75b7a' if row == 0 else INK, .85), 5 if row == 0 else 3.4))
            painter.drawLine(QPointF(min(near, far), y), QPointF(max(near, far), y))
    painter.setPen(QPen(_color(PAGE_EDGE), 4))
    painter.drawLine(QPointF(SPINE, BOOK_TOP + 8), QPointF(SPINE, BOOK_BOTTOM))
    painter.restore()


def _book_flip(painter, t, s):
    """Now and then a page lifts off the right side and turns over to the left."""
    from PySide6.QtGui import QPen, QTransform
    k = (t % READ_PERIOD) / READ_PERIOD
    if not .62 < k < .92:
        return
    f = (k - .62) / .30                          # 0..1 across the turn
    squeeze = math.cos(f * math.pi)              # 1 -> -1: the page's width seen from the front
    lift = math.sin(f * math.pi) * 26
    painter.save()
    painter.scale(s, s)
    page = _page(False, lift)
    flip = QTransform().translate(SPINE, 0).scale(squeeze if abs(squeeze) > .04 else .04, 1).translate(-SPINE, 0)
    painter.setPen(QPen(_color(PAGE_EDGE), 3))
    painter.setBrush(_color('#fffdf7' if squeeze > 0 else '#f3ead9'))
    painter.drawPath(flip.map(page))
    painter.restore()


# ------------------------------------------------------------------ the cloth
def _cloth(painter, t, s):
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QPainterPath, QPen
    cx, cy = CLOTH_AT
    flap = 6 * math.sin(t * 2 * math.pi * 1.6)
    painter.save()
    painter.scale(s, s)
    path = QPainterPath(QPointF(cx - 34, cy - 30))
    path.cubicTo(QPointF(cx - 6, cy - 44), QPointF(cx + 26, cy - 34), QPointF(cx + 40, cy - 22 + flap))
    path.cubicTo(QPointF(cx + 46, cy + 4), QPointF(cx + 30, cy + 30), QPointF(cx + 6, cy + 34))
    path.cubicTo(QPointF(cx - 22, cy + 38), QPointF(cx - 44, cy + 14), QPointF(cx - 40, cy - 6))
    path.closeSubpath()
    painter.setPen(QPen(_color('#c75b7a'), 5))
    painter.setBrush(_color('#ffb3cf'))
    painter.drawPath(path)
    pen = QPen(_color('#ffffff', .9), 3.4)
    pen.setDashPattern([2.2, 2.4])
    painter.setPen(pen)
    painter.drawLine(QPointF(cx - 26, cy - 18), QPointF(cx + 26, cy + 18))
    painter.drawLine(QPointF(cx - 18, cy + 14), QPointF(cx + 22, cy - 16))
    painter.restore()


# ------------------------------------------------------------------ 2026-12-08: more to hold
# User (2026-12-08): 「可以給她新增更多道具讓她不止讀書和扳手修理」. Six more, drawn the same way.
# Where things are on her canvas: her hair spans x 200..760 and starts at y 180, her eyes are at y 500,
# her mouth at (458, 562), her paws at (425, 612) and (492, 612).
PHONE_L, PHONE_R, PHONE_Y, PHONE_TOP = 190.0, 730.0, 452.0, 86.0     # headphones: the cups, the band's pull
GLASS_GRIP, GLASS_AT, GLASS_R = (496.0, 624.0), (606.0, 520.0), 60.0  # magnifier: her paw, the lens
CUP_AT, CUP_HALF, CUP_TOP, CUP_BOTTOM = (458.0, 632.0), 64.0, 598.0, 668.0
CARROT_TOP, CARROT_LENGTH, CARROT_TURN = (560.0, 604.0), 214.0, 171.0  # leafy end; the tip points left and a little down
CARROT_BITE_S, CARROT_BITES, CARROT_BITE = 0.9, 4, 0.17              # a bite a 'nibble' loop, shorter each time
FLAG_GRIP, FLAG_TOP, FLAG_LONG, FLAG_DEEP = (496.0, 624.0), (590.0, 430.0), 126.0, 96.0
PAD_AT, PAD_W, PAD_H, PAD_TURN = (392.0, 638.0), 144.0, 108.0, -8.0  # notepad in her left paw
PENCIL_TIP, PENCIL_END = (446.0, 646.0), (540.0, 560.0)              # pencil in her right paw
TEA, CARROT, LEAF, LEAF_EDGE, WOOD = '#d9a066', '#ff9a3c', '#6fcf7f', '#3c9a55', '#b08a5a'


def _headphones(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    painter.save()
    painter.scale(s, s)
    band = QPainterPath(QPointF(PHONE_L + 4, PHONE_Y - 50))
    band.cubicTo(QPointF(PHONE_L + 20, PHONE_TOP), QPointF(PHONE_R - 20, PHONE_TOP), QPointF(PHONE_R - 4, PHONE_Y - 50))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for color, width in ((STEEL_EDGE, 34), (GRIP, 22)):
        pen = QPen(_color(color), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPath(band)
    painter.setPen(QPen(_color('#ffffff', .8), 5))
    painter.drawArc(QRectF(330, 172, 256, 120), 60 * 16, 60 * 16)      # a light stripe along the top
    for x in (PHONE_L, PHONE_R):
        painter.setPen(QPen(_color(STEEL_EDGE), 7))
        painter.setBrush(_color(GRIP))
        painter.drawRoundedRect(QRectF(x - 48, PHONE_Y - 82, 96, 164), 44, 44)
        painter.setPen(QPen(_color(COVER_EDGE), 5))
        painter.setBrush(_color('#fff1f6'))
        painter.drawEllipse(QPointF(x, PHONE_Y), 22, 46)
    painter.restore()


def _magnifier(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPen
    gx, gy = GLASS_GRIP
    cx, cy = GLASS_AT
    length = math.hypot(cx - gx, cy - gy)
    ux, uy = (cx - gx) / length, (cy - gy) / length
    rim = QPointF(cx - ux * GLASS_R, cy - uy * GLASS_R)
    end = QPointF(gx - ux * 26, gy - uy * 26)
    painter.save()
    painter.scale(s, s)
    for color, width in ((STEEL_EDGE, 30), (GRIP, 19)):
        pen = QPen(_color(color), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(end, rim)
    painter.setPen(QPen(_color(STEEL_EDGE), 16))
    painter.setBrush(_color('#cfeeff', .42))
    painter.drawEllipse(QPointF(cx, cy), GLASS_R, GLASS_R)
    painter.setPen(QPen(_color(STEEL), 7))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(cx, cy), GLASS_R, GLASS_R)
    glint = QPen(_color('#ffffff', .95), 8)
    glint.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(glint)
    painter.drawArc(QRectF(cx - GLASS_R + 16, cy - GLASS_R + 16, 2 * GLASS_R - 32, 2 * GLASS_R - 32), 100 * 16, 60 * 16)
    painter.restore()


def _teacup(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    cx, _cy = CUP_AT
    painter.save()
    painter.scale(s, s)
    painter.setPen(QPen(_color(COVER), 11))                     # the handle, behind the cup
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawEllipse(QPointF(cx + CUP_HALF + 4, (CUP_TOP + CUP_BOTTOM) / 2 - 4), 22, 20)
    cup = QPainterPath(QPointF(cx - CUP_HALF, CUP_TOP))
    cup.lineTo(QPointF(cx + CUP_HALF, CUP_TOP))
    cup.cubicTo(QPointF(cx + CUP_HALF, CUP_BOTTOM - 8), QPointF(cx + CUP_HALF - 22, CUP_BOTTOM),
                QPointF(cx, CUP_BOTTOM))
    cup.cubicTo(QPointF(cx - CUP_HALF + 22, CUP_BOTTOM), QPointF(cx - CUP_HALF, CUP_BOTTOM - 8),
                QPointF(cx - CUP_HALF, CUP_TOP))
    painter.setPen(QPen(_color(COVER_EDGE), 5))
    painter.setBrush(_color(PAGE))
    painter.drawPath(cup)
    painter.setBrush(_color(TEA))
    painter.drawEllipse(QPointF(cx, CUP_TOP), CUP_HALF, 10)
    stripe = QPen(_color(GRIP), 9)
    stripe.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(stripe)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(cx - CUP_HALF + 8, CUP_TOP - 6, 2 * CUP_HALF - 16, 56), 200 * 16, 140 * 16)
    painter.restore()


def _steam(painter, t, s):
    """Two wisps rising off the tea, fading as they go."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    cx, _cy = CUP_AT
    painter.save()
    painter.scale(s, s)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    for index, x in enumerate((cx - 22, cx + 20)):
        rise = ((t * .55 + index * .5) % 1.0)
        base = CUP_TOP - 14 - 46 * rise
        sway = 9 * math.sin(t * 2.6 + index * 2.1)
        path = QPainterPath(QPointF(x, base))
        path.cubicTo(QPointF(x + 14 + sway, base - 16), QPointF(x - 14 + sway, base - 30), QPointF(x + sway * .5, base - 46))
        pen = QPen(_color('#ffffff', .75 * math.sin(math.pi * rise)), 8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawPath(path)
    painter.restore()


def carrot_length(t: float) -> float:
    """The carrot's length ``t`` seconds after she took it: a bite shorter every CARROT_BITE_S."""
    bites = max(0, min(CARROT_BITES, int(t / CARROT_BITE_S)))
    return CARROT_LENGTH * (1 - CARROT_BITE * bites)


def _carrot(painter, t, s):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainterPath, QPen
    length = carrot_length(t)
    painter.save()
    painter.scale(s, s)
    painter.translate(*CARROT_TOP)
    painter.rotate(CARROT_TURN)                 # x now runs from the leafy end to the tip
    painter.setPen(QPen(_color(LEAF_EDGE), 5))
    painter.setBrush(_color(LEAF))
    for angle in (-28, 0, 28):
        painter.save()
        painter.rotate(angle)
        painter.drawEllipse(QRectF(-62, -13, 66, 26))
        painter.restore()
    body = QPainterPath(QPointF(0, -30))
    body.cubicTo(QPointF(CARROT_LENGTH * .5, -30), QPointF(CARROT_LENGTH * .85, -12), QPointF(CARROT_LENGTH, 0))
    body.cubicTo(QPointF(CARROT_LENGTH * .85, 12), QPointF(CARROT_LENGTH * .5, 30), QPointF(0, 30))
    body.cubicTo(QPointF(-14, 16), QPointF(-14, -16), QPointF(0, -30))
    if length < CARROT_LENGTH - 1:
        left = QPainterPath()
        left.addRect(QRectF(-40, -50, length + 40, 100))
        bite = QPainterPath()
        bite.addEllipse(QPointF(length + 6, -10), 20, 18)
        bite.addEllipse(QPointF(length + 6, 14), 18, 16)
        body = body.intersected(left).subtracted(bite)
    painter.setPen(QPen(_color('#c9641a'), 5))
    painter.setBrush(_color(CARROT))
    painter.drawPath(body)
    painter.setPen(QPen(_color('#c9641a', .8), 4))
    for x in (34, 78, 118):
        if x < length - 26:
            painter.drawLine(QPointF(x, -22 + x * .05), QPointF(x + 10, -8 + x * .05))
    painter.restore()


def _flag(painter, t, s):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    gx, gy = FLAG_GRIP
    tx, ty = FLAG_TOP
    length = math.hypot(tx - gx, ty - gy)
    ux, uy = (tx - gx) / length, (ty - gy) / length
    painter.save()
    painter.scale(s, s)
    for color, width in ((STEEL_EDGE, 20), (WOOD, 12)):
        pen = QPen(_color(color), width)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(gx - ux * 20, gy - uy * 20), QPointF(tx, ty))
    # The pennant: from the top of the stick out to the right, its tip fluttering.
    flutter = math.sin(t * 2 * math.pi * 2.4)
    low = QPointF(tx - ux * FLAG_DEEP, ty - uy * FLAG_DEEP)
    tip = QPointF(tx + FLAG_LONG, ty + FLAG_DEEP * .45 + 12 * flutter)
    cloth = QPainterPath(QPointF(tx, ty))
    cloth.quadTo(QPointF(tx + FLAG_LONG * .5, ty - 14 * flutter), tip)
    cloth.quadTo(QPointF(tx + FLAG_LONG * .45, ty + FLAG_DEEP * .9 + 10 * flutter), low)
    cloth.closeSubpath()
    painter.setPen(QPen(_color(COVER_EDGE), 5))
    painter.setBrush(_color('#ff6f9e'))
    painter.drawPath(cloth)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(_color('#ffffff', .95))
    painter.drawEllipse(QPointF(tx + FLAG_LONG * .3, ty + FLAG_DEEP * .42 + 4 * flutter), 15, 15)
    painter.restore()


def _notepad(painter, t, s):
    """The pad, still in her left paw (``Prop.still``): a few lines already written, one more growing."""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QPen
    painter.save()
    painter.scale(s, s)
    painter.translate(*PAD_AT)
    painter.rotate(PAD_TURN)
    page = QRectF(-PAD_W / 2, -PAD_H / 2, PAD_W, PAD_H)
    painter.setPen(QPen(_color(PAGE_EDGE), 5))
    painter.setBrush(_color(PAGE))
    painter.drawRoundedRect(page, 10, 10)
    painter.setPen(QPen(_color(COVER_EDGE), 4))
    painter.setBrush(_color(GRIP))
    painter.drawRoundedRect(QRectF(-PAD_W / 2, -PAD_H / 2 - 6, PAD_W, 22), 8, 8)
    ink = QPen(_color(INK, .9), 5)
    ink.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(ink)
    grown = (t % 2.8) / 2.8
    for row, share in enumerate((1.0, .8, min(1.0, grown / .7))):
        y = -PAD_H / 2 + 34 + row * 22
        painter.drawLine(QPointF(-PAD_W / 2 + 16, y), QPointF(-PAD_W / 2 + 16 + (PAD_W - 34) * share, y))
    painter.restore()


def _pencil(painter, t, s):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPainterPath, QPen
    (tx, ty), (ex, ey) = PENCIL_TIP, PENCIL_END
    length = math.hypot(ex - tx, ey - ty)
    ux, uy = (ex - tx) / length, (ey - ty) / length
    nx, ny = -uy, ux
    painter.save()
    painter.scale(s, s)
    neck = QPointF(tx + ux * 26, ty + uy * 26)
    for color, width in (('#4a3a33', 24), ('#ffc531', 15)):
        pen = QPen(_color(color), width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLine(neck, QPointF(ex, ey))
    rubber = QPen(_color(GRIP), 15)
    rubber.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(rubber)
    painter.drawLine(QPointF(ex - ux * 4, ey - uy * 4), QPointF(ex + ux * 8, ey + uy * 8))
    point = QPainterPath(QPointF(tx, ty))
    point.lineTo(QPointF(neck.x() + nx * 12, neck.y() + ny * 12))
    point.lineTo(QPointF(neck.x() - nx * 12, neck.y() - ny * 12))
    point.closeSubpath()
    painter.setPen(QPen(_color('#4a3a33'), 4))
    painter.setBrush(_color('#f3d9b1'))
    painter.drawPath(point)
    painter.setBrush(_color('#4a3a33'))
    painter.drawEllipse(QPointF(tx + ux * 4, ty + uy * 4), 5, 5)
    painter.restore()


@dataclass(frozen=True)
class Prop:
    paw: str
    back: Callable
    front: Callable | None = None
    title: str = ''
    grow_about: tuple = (458.0, 612.0)        # it pops in and shrinks away about this canvas point
    still: Callable | None = None             # a part in her body's frame, under ``back`` (the notepad)


PROPS = {
    'wrench': Prop('right', _wrench, None, '小扳手', WRENCH_GRIP),
    'book': Prop('', _book, _book_flip, '术语库的书', (SPINE, (BOOK_TOP + BOOK_BOTTOM) / 2)),
    'cloth': Prop('right', _cloth, None, '擦东西的布', CLOTH_AT),
    # 2026-12-08
    'headphones': Prop('', _headphones, None, '听声音的耳机', (460.0, 300.0)),
    'magnifier': Prop('right', _magnifier, None, '放大镜', GLASS_GRIP),
    'teacup': Prop('right', _teacup, _steam, '一杯热茶', CUP_AT),
    'carrot': Prop('right', _carrot, None, '胡萝卜', (470.0, 620.0)),
    'flag': Prop('right', _flag, None, '加油小旗', FLAG_GRIP),
    'notes': Prop('right', _pencil, None, '小本本和铅笔', (440.0, 630.0), _notepad),
}


__all__ = ['PROPS', 'Prop', 'carrot_length', 'paw_point', 'wrench_jaw']
