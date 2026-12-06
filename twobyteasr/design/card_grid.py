"""One card grid for the 动效 pages: 字幕动效, 画面效果 and 过渡 (2026-12-04).

User (2026-12-04, with a picture of the three pages): the 字幕动效 cards looked nothing like the
画面效果 and 过渡 cards (two big framed cards a row there, three plain ones here); all three should
be three a row and look the same. Both grids take their columns, the picture's rounding and the
room kept for the scroll bar from here, so they cannot drift apart again.

2026-12-04 (user's pick C of three drafts: 「用 C 版」): a card is the moving picture and its
name only, centred under it; the pointer's card gets a thin ring and a tinted name, the chosen
one an accent ring and a white name on an accent pill (``paint_card``, drawn the same by both
grids). What the card does is told by the bar above the grid (``design/card_info``).
"""
from __future__ import annotations

PICTURE_RADIUS = 8          # the moving picture's corners
CARD_RADIUS = 10            # kept for callers
CARD_INSET = 7              # from the cell's side to the picture (the ring sits in between)
PICTURE_TOP = 5             # from the cell's top to the picture (room for the ring)
RING_OFFSET = 3             # the ring's middle, out from the picture's edge (2 px gap, 2 px ring)
NAME_GAP = 5                # picture to name pill
NAME_HEIGHT = 22            # the name pill
NAME_PX = 13                # the name's size (bold)
NAME_ROOM = PICTURE_TOP + NAME_GAP + NAME_HEIGHT + 6     # a cell is its picture plus this


def columns_for(width: int) -> int:
    """Cards per row for a grid ``width`` px wide (the scroll bar's room already taken off)."""
    return 2 if width < 300 else 3 if width < 620 else 4 if width < 860 else 5


def scrollbar_room(scroll_bar) -> int:
    """Kept for the scroll bar whether it shows or not, so the columns do not jump when it comes."""
    try:
        return max(18, scroll_bar.sizeHint().width() + 6)
    except (AttributeError, RuntimeError):
        return 18


def picture_size(cell_width: int) -> tuple[int, int]:
    """The 16:9 picture inside a cell ``cell_width`` px wide."""
    width = max(40, cell_width - 2 * CARD_INSET)
    return width, round(width * 9 / 16)


def rounded(pixmap, radius: float = PICTURE_RADIUS):
    """``pixmap`` with rounded corners (transparent outside), at its own pixel ratio."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QPainter, QPainterPath, QPixmap
    if pixmap is None or pixmap.isNull():
        return pixmap
    ratio = pixmap.devicePixelRatio() or 1.0
    result = QPixmap(pixmap.size())
    result.setDevicePixelRatio(ratio)
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pixmap.width() / ratio, pixmap.height() / ratio), radius, radius)
    painter.setClipPath(path)
    painter.drawPixmap(0, 0, pixmap)
    painter.end()
    return result


def split_title(title: str) -> tuple[str, str]:
    """「Jlitch 扫描撕裂」 -> (「扫描撕裂」, 「Jlitch」): the card shows the Chinese name, the bar both.
    A short all-capital prefix stays part of the name (「RGB 色散」, 「VHS 磁带」)."""
    text = str(title or '').strip()
    for index, char in enumerate(text):
        if '\u3400' <= char <= '\u9fff':
            head, tail = text[:index].strip(), text[index:].strip()
            if not head or not any(c.isascii() and c.isalpha() for c in head):
                return text, ''
            if ' ' not in head and head.isupper() and len(head) <= 4:
                return text, ''
            return tail, head
    return text, ''


def name_font(base=None):
    from PySide6.QtGui import QFont
    font = QFont(base) if base is not None else QFont()
    font.setPixelSize(NAME_PX)
    font.setBold(True)
    return font


def paint_card(painter, picture, name, *, hovered=False, selected=False, theme=None, font=None,
               icon=None, room=None):
    """One card as both grids draw it: the picture's hairline (``icon`` drawn into ``picture``
    when given, else a child widget shows it), the ring, and the name pill under the picture.
    ``picture`` is a QRectF; ``room`` the widest the pill may be (default: the picture's width)."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen
    if theme is None:
        from .theme_manager import theme_key
        from .ui_theme import theme_definition
        theme = theme_definition(theme_key())
    from .ui_theme import blend_hex
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    picture = QRectF(picture)
    if icon is not None:
        path = QPainterPath()
        path.addRoundedRect(picture, PICTURE_RADIUS, PICTURE_RADIUS)
        painter.save()
        painter.setClipPath(path)
        icon.paint(painter, picture.toRect())
        painter.restore()
    hairline = QColor(theme.text)
    hairline.setAlphaF(.14)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(hairline, 1))
    edge = picture.adjusted(-.5, -.5, .5, .5)
    painter.drawRoundedRect(edge, PICTURE_RADIUS + .5, PICTURE_RADIUS + .5)
    if selected or hovered:
        ring = QColor(theme.accent if selected else theme.border_strong)
        painter.setPen(QPen(ring, 2))
        around = picture.adjusted(-RING_OFFSET, -RING_OFFSET, RING_OFFSET, RING_OFFSET)
        painter.drawRoundedRect(around, PICTURE_RADIUS + RING_OFFSET, PICTURE_RADIUS + RING_OFFSET)
    font = font or name_font()
    painter.setFont(font)
    metrics = QFontMetrics(font)
    widest = max(24, int((room or picture.width()) - 20))
    text = metrics.elidedText(str(name or ''), Qt.TextElideMode.ElideRight, widest)
    width = metrics.horizontalAdvance(text) + 20
    pill = QRectF(picture.center().x() - width / 2, picture.bottom() + NAME_GAP, width, NAME_HEIGHT)
    if selected or hovered:
        fill = QColor(theme.accent if selected else blend_hex(theme.panel, theme.text, .08))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(pill, NAME_HEIGHT / 2, NAME_HEIGHT / 2)
    painter.setPen(QColor(theme.text_on_accent if selected else theme.text))
    painter.drawText(pill, int(Qt.AlignmentFlag.AlignCenter), text)
    painter.restore()
    return pill
