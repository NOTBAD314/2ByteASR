"""The object-mask panel and the tools on the picture.

2026-12-08 (user chose draft C, 「跟着对象走」): the buttons live next to the object. Selecting an
object puts a bubble beside it with 追踪整段 and the uses; tracking turns the bubble into a ring that
follows the object. On the right each mask is a card, and the chosen one opens into three pages:
追踪 / 用途 / 边缘.

The tools on the picture cannot be ordinary widgets -- the player's surface covers Qt painting, and
a separate window flashes outside the main one -- so they are a hidden widget that is rendered into
the mask guide layer, and the mask canvas decides which of its buttons was hit.
"""
from __future__ import annotations

from time import monotonic

import numpy as np
from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
                           QRegion, QTransform)
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from ..timeline.clip_time_mapper import source_to_project
from ..timeline.object_masks import ObjectMask
from . import mask_draft_kit as kit
from .mask_draft_kit import (Banner, Btn, Chip, LineSlider, S, SliderRow, Stops, Switch, TabBtn, TabTrack, TimeBox,
                             ValueBox, pal, px)
from .studio_helpers import format_timeline_timecode
from .object_mask_ui import (DIRECTIONS, TINT_NAMES, TINTS, TINT_ALPHA, TOOLS, TRACK_STEPS, UNUSED, USES, TrackSpanBar,
                             tracked_seconds)

PREVIEW_WIDTH = 448                                         # the use pictures are drawn large, close on the object
# Every use the panel offers, in the order of the rows. 'cutout' is 抠出到新轨道.
USE_ORDER = ('mosaic', 'blur', 'grade', 'cover', 'replace', 'foreground', 'cutout')
USE_TITLES = dict(USES, cutout='抠出到新轨道')
USE_HINTS = dict(mosaic='脸、车牌、隐私', blur='柔和一点的遮挡', grade='只把它变灰', cover='整块涂黑', replace='换成一种颜色',
                 foreground='字幕走到它后面', cutout='单独一层，可移动、缩放', adjust='调整图层只作用在选区里')
USE_SHORT = dict(mosaic='打码', blur='模糊', grade='黑白', cover='遮住', replace='色块', foreground='压字', cutout='抠出',
                 adjust='限制调整')
USE_ROW_TITLES = dict(USE_SHORT, cutout='抠出到新轨道', adjust='限制调整图层')
STEP_WORDS = {1:'超精 · Base+ 逐帧', 'standard':'标准 · 轻模型', 5:'极速 · 轮廓插值'}
STEP_HINTS = ('最细，最慢', '又快又准', '最快，边缘略糙')
TOOL_WORDS = dict(TOOLS, positive='加选', negative='减选', box='AI 点选 / 框选')


# ---------------------------------------------------------------- pictures of the uses
def tracking_range_text(start, end):
    if end - start >= 1000:
        return '–'.join(format_timeline_timecode(ms).split('.')[0] for ms in (start, end))
    rounded = [(ms + 50) // 100 * 100 for ms in (start, end)]
    stamps, digits = (rounded, 1) if rounded[0] != rounded[1] else ((start, end), 3)
    offset = 0 if max(stamps) >= 3600000 else 3
    return '–'.join(format_timeline_timecode(ms)[offset:9+digits] for ms in stamps)


def _qimage(picture):
    rgba = picture.convert('RGBA')
    return QImage(rgba.tobytes(), rgba.width, rgba.height, rgba.width*4, QImage.Format_RGBA8888).copy()


def caption_spot(size, box):
    """Where the sample caption of 压字 goes in a picture of ``size``, for an object in ``box``:
    (left, middle, wide, tall).  Its end runs behind the object and the rest shows beside it, so it
    can be read and is plainly behind; on the other side when the object is at the left edge."""
    width, height = size
    left, top, right, bottom = box
    tall = min(max((bottom-top)*.3, height*.075), height*.3, width*.9/4.1)
    wide = tall*4.1
    centre, tuck = (left+right)/2, (right-left)*.14
    start = centre + tuck - wide
    if start < width*.01:
        start = min(centre - tuck, width*.99 - wide)
    return max(0., start), (top+bottom)/2 + (bottom-top)*.06, wide, tall


def use_picture(small, alpha, use, colour=ObjectMask.replacement_color, tint=None, strength=32):
    """The small frame with ``use`` applied inside ``alpha`` (both PIL, same size)."""
    width, height = small.size
    if use == 'blur':
        from ..timeline.object_masks import effect_size
        other = small.filter(ImageFilter.BoxBlur(effect_size(small.size, strength, use)))
    elif use == 'mosaic':
        block = max(2, round(max(5, width//26)*strength/32))
        other = small.resize((max(1, width//block), max(1, height//block)), Image.Resampling.BILINEAR).resize(
            small.size, Image.Resampling.NEAREST)
    elif use == 'grade':
        other = small.convert('L').convert('RGB')
    elif use == 'cover':
        other = Image.new('RGB', small.size, (0, 0, 0))
    elif use == 'replace':
        other = Image.new('RGB', small.size, colour)
        if QColor(colour).lightness() < 64:
            # Keep an explicitly dark fill accurate, with a coloured edge in the thumbnail.
            edge = ImageChops.subtract(alpha, alpha.filter(ImageFilter.MinFilter(5)))
            other.paste('#f06597', mask=edge)
    elif use == 'cutout':
        # The object alone on a checkerboard: what is not it is transparent.
        cell = max(4, width//20)
        rows, cols = np.indices((height, width))//cell
        board = np.where(((rows+cols) % 2)[..., None] == 0, 34, 46).astype(np.uint8).repeat(3, 2)
        return _qimage(Image.composite(small, Image.fromarray(board, 'RGB'), alpha))
    elif use == 'foreground':
        # A caption that passes behind the object.
        image = _qimage(small)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(painter.font())
        font.setPixelSize(64)
        font.setBold(True)
        path = QPainterPath()
        path.addText(0, 0, font, '字幕在后')
        bounds = path.boundingRect()
        start, middle, span, _ = caption_spot(small.size, alpha.getbbox() or (width*.4, height*.3, width*.6, height*.7))
        grow = span/bounds.width()
        path = QTransform().translate(start+span/2, middle).scale(grow, grow).translate(
            -bounds.center().x(), -bounds.center().y()).map(path)
        painter.strokePath(path, QPen(QColor(12, 12, 16), max(2., 64*grow/7), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.fillPath(path, QColor('#ffffff'))
        cut = small.convert('RGBA')
        cut.putalpha(alpha)
        painter.drawImage(0, 0, _qimage(cut))
        painter.end()
        return image
    else:                                                   # a selection only: the highlight colour
        shade = Image.new('RGB', small.size, tuple(tint or TINTS['red']))
        other = Image.blend(small, shade, (TINT_ALPHA+40)/255)
    return _qimage(Image.composite(other, small, alpha))


class UsePreviews:
    """Small pictures of the paused frame under each use, made once per frame and mask."""

    def __init__(self):
        self.frame = self.small = None
        self.cache = {}

    def set_frame(self, frame):
        """True when the pictures have to be made again."""
        if frame is self.frame:
            return False
        self.frame, self.cache = frame, {}
        if frame is None:
            self.small = None
        else:
            picture = Image.fromarray(np.ascontiguousarray(frame.rgb))
            picture.thumbnail((PREVIEW_WIDTH, PREVIEW_WIDTH), Image.Resampling.BILINEAR)
            self.small = picture.convert('RGB')
        return True

    def plain(self):
        return _qimage(self.small) if self.small is not None else None

    def focus(self, mask, use=None):
        """Where the object is in the small frame, with room around it: (left, top, width, height)
        as fractions of the picture, or None when it is not in this frame.  For 压字 the sample
        caption beside the object is in it too."""
        if self.small is None or mask is None:
            return None
        key = (mask.id, 'focus', use == 'foreground')
        hit = self.cache.get(key)
        if hit is not None and hit[0] is mask:
            return hit[1]
        area = None
        try:
            box = Image.fromarray(mask.alpha(self.frame.ms, self.small.size, styled=False, ignore_range=True)).getbbox()
            if box is not None:
                width, height = self.small.size
                left, top, right, bottom = box
                # Close on the object, so the use can be read off it; never closer than a fifth of
                # the frame, so a small object still shows what is around it.
                tall = max((bottom-top)*1.45, height/5)
                if use == 'foreground':
                    start, _, span, _ = caption_spot(self.small.size, box)
                    left, right = min(left, start), max(right, start+span)
                    wide = max((right-left)*1.16, width/5)
                else:
                    wide = max((right-left)*1.45, width/5)
                area = ((left+right-wide)/2/width, (top+bottom-tall)/2/height, wide/width, tall/height)
        except Exception:
            area = None
        self.cache[key] = (mask, area)
        return area

    def image(self, mask, use, tint=None):
        if self.small is None:
            return None
        key = (mask.id, use, tuple(tint) if tint else None)
        hit = self.cache.get(key)
        if hit is not None and hit[0] is mask:
            return hit[1]
        try:
            alpha_key = (mask.id, 'coverage', use != 'none')
            cached = self.cache.get(alpha_key)
            if cached is None or cached[0] is not mask:
                alpha = Image.fromarray(mask.alpha(self.frame.ms, self.small.size, styled=use != 'none', ignore_range=True))
                self.cache[alpha_key] = (mask, alpha)
            else:
                alpha = cached[1]
            picture = use_picture(self.small, alpha, use, mask.replacement_color, tint, mask.strength)
        except Exception:
            picture = None
        self.cache[key] = (mask, picture)
        return picture


def rounded_pixmap(image, size, radius, ratio=1., focus=None):
    """``image`` cropped to fill ``size`` with rounded corners; around ``focus`` when one is given."""
    target = QPixmap(size*ratio)
    target.setDevicePixelRatio(ratio)
    target.fill(Qt.transparent)
    if image is None or image.isNull():
        return target
    painter = QPainter(target)
    painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, size.width(), size.height()), radius, radius)
    painter.setClipPath(clip)
    _draw_cover(painter, QRectF(0, 0, size.width(), size.height()), image, focus)
    painter.end()
    return target


def cover_source(rect, image, focus=None):
    """The part of ``image`` that fills ``rect``: its middle, or the part around ``focus``
    (left, top, width, height as fractions) widened to the shape of ``rect`` and kept inside."""
    full_w, full_h = image.width(), image.height()
    scale = max(rect.width()/full_w, rect.height()/full_h)
    width, height = rect.width()/scale, rect.height()/scale
    if focus is None:
        return QRectF((full_w-width)/2, (full_h-height)/2, width, height)
    left, top, wide, tall = focus[0]*full_w, focus[1]*full_h, focus[2]*full_w, focus[3]*full_h
    grow = max(wide/width, tall/height)
    width, height = min(full_w, width*grow), min(full_h, height*grow)
    if width/height > rect.width()/rect.height():
        width = height*rect.width()/rect.height()
    else:
        height = width*rect.height()/rect.width()
    x = min(max(0., left+wide/2-width/2), full_w-width)
    y = min(max(0., top+tall/2-height/2), full_h-height)
    return QRectF(x, y, width, height)


def _draw_cover(painter, rect, image, focus=None):
    painter.drawImage(rect, image, cover_source(rect, image, focus))


def _palette():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def _label(parent, text='', name='', wrap=False):
    widget = QLabel(text, parent)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def _row(parent, spacing=8, margins=(0, 0, 0, 0), direction=QHBoxLayout):
    """A bare widget with a layout: (widget, layout). Lengths are the draft's."""
    holder = QWidget(parent)
    box = direction(holder)
    box.setContentsMargins(*(px(value) if value else 0 for value in margins))
    box.setSpacing(px(spacing) if spacing else 0)
    return holder, box


def _wide(button):
    button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return button


# ---------------------------------------------------------------- painted pieces
class IdleCard(QWidget):
    """No mask yet: where to start, as the draft's dashed tile (the same look as 「＋ 新蒙版」)."""

    def __init__(self, parent, title, detail):
        super().__init__(parent)
        self.setObjectName('maskIdle')
        self._words = (title, detail)
        row = QHBoxLayout(self)
        row.setContentsMargins(px(14), px(13), px(14), px(13))
        row.setSpacing(px(12))
        self.mark = QLabel(self)
        self.mark.setFixedSize(px(40), px(40))
        row.addWidget(self.mark, 0, Qt.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(px(3))
        self.title = _label(self, title, 'maskRowTitle', wrap=True)
        self.detail = _label(self, detail, 'maskRowDetail', wrap=True)
        words.addWidget(self.title)
        words.addWidget(self.detail)
        row.addLayout(words, 1)

    def text(self):
        return ''.join(self._words)

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        pen = QPen(QColor(c.gs_edge), 1.5, Qt.DashLine)
        pen.setDashPattern([4, 3])
        painter.setPen(pen)
        painter.setBrush(QColor(c.gs_wash))
        painter.drawRoundedRect(box, px(12), px(12))
        spot = QRectF(self.mark.geometry())
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(c.gs))
        painter.drawEllipse(spot)
        size = px(22)
        kit.draw_icon(painter, 'target', spot.center().x()-size/2, spot.center().y()-size/2, size, c.gd)
        painter.end()


class UseTile(QAbstractButton):
    """One use as a picture (2026-12-08, 「圖更大更明顯」): the paused frame close on the object with
    this use applied, filling the tile; its name across the bottom, an edge and a tick when it is
    in force.  Two to a line, so nothing of the card's width is left empty."""

    TALL = px(114)

    def __init__(self, parent, title, hint):
        super().__init__(parent)
        self.title, self.hint = title, hint
        self.picture = self.focus = None
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self.TALL)
        self.setMinimumWidth(px(120))
        self.setAttribute(Qt.WA_Hover)

    def set_picture(self, image, focus=None):
        self.picture, self.focus = image, focus
        self.update()

    def picture_rect(self):
        return QRectF(self.rect()).adjusted(1, 1, -1, -1)

    def paintEvent(self, event):
        c = pal()
        on, hot = self.isChecked(), self.underMouse() and self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
        painter.setOpacity(1. if self.isEnabled() else .42)
        radius = px(12)
        frame = self.picture_rect()
        clip = QPainterPath()
        clip.addRoundedRect(frame, radius, radius)
        painter.save()
        painter.setClipPath(clip)
        if self.picture is not None and not self.picture.isNull():
            _draw_cover(painter, frame, self.picture, self.focus)
        else:
            painter.fillRect(frame, QColor(c.mute))
        # The name is read against the picture: darker towards the bottom.
        tall = px(58)
        shade = QLinearGradient(0, frame.bottom()-tall, 0, frame.bottom())
        for stop, alpha in ((0, 0), (.5, 120), (1, 214)):
            shade.setColorAt(stop, QColor(0, 0, 0, alpha))
        painter.fillRect(QRectF(frame.left(), frame.bottom()-tall, frame.width(), tall), shade)
        painter.restore()
        left, base = frame.left()+px(11), frame.bottom()-px(10)
        painter.setFont(kit.font_px(self.font(), 16*S, True))
        wide = painter.fontMetrics().horizontalAdvance(self.title)
        painter.setPen(QColor('#ffffff'))
        painter.drawText(QPointF(left, base), self.title)
        painter.setFont(kit.font_px(self.font(), 12*S))
        room = frame.right()-px(9)-(left+wide+px(8))
        if room > px(30):
            painter.setPen(QColor(255, 255, 255, 214))
            painter.drawText(QPointF(left+wide+px(8), base-.5),
                             painter.fontMetrics().elidedText(self.hint, Qt.ElideRight, int(room)))
        edge = 3 if on else 1.5 if hot else 1
        painter.setPen(QPen(QColor(c.g if on else c.bd2 if hot else c.bd), edge))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(edge/2, edge/2, -edge/2, -edge/2), radius, radius)
        if on:
            mark = QRectF(frame.right()-px(8)-px(26), frame.top()+px(8), px(26), px(26))
            painter.setPen(QPen(QColor('#ffffff'), 2))
            painter.setBrush(QColor(c.g))
            painter.drawEllipse(mark)
            size = px(15)
            kit.draw_icon(painter, 'check', mark.center().x()-size/2, mark.center().y()-size/2, size, c.on_g, 3)
        painter.end()


class UseRow(QAbstractButton):
    """A use on a line of its own, below the pictures: 抠出到新轨道 (an action, with an arrow) and
    限制调整图层.  A picture or an icon, its name, a few words, and a mark at the end."""

    def __init__(self, parent, title, hint, arrow=False, picture=QSize(76, 46), icon=None):
        super().__init__(parent)
        self.title, self.hint, self.arrow, self.icon = title, hint, arrow, icon
        self.PICTURE = QSize(px(picture.width()), px(picture.height()))
        self.picture = self.focus = None
        self.setCheckable(not arrow)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self.PICTURE.height() + 2*px(5) + 2)
        self.setMinimumWidth(150)
        self.setAttribute(Qt.WA_Hover)

    def set_picture(self, image, focus=None):
        self.picture, self.focus = image, focus
        self.update()

    def paintEvent(self, event):
        c = pal()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setOpacity(1. if self.isEnabled() else .42)
        edge = 2 if on else 1
        box = QRectF(self.rect()).adjusted(edge/2, edge/2, -edge/2, -edge/2)
        painter.setPen(QPen(QColor(c.g if on else c.bd2 if self.underMouse() and self.isEnabled() else c.bd), edge))
        painter.setBrush(QColor(c.gs_wash if on else c.white))
        painter.drawRoundedRect(box, px(11), px(11))
        frame = QRectF(px(5)+1, (self.height()-self.PICTURE.height())/2, self.PICTURE.width(), self.PICTURE.height())
        clip = QPainterPath()
        clip.addRoundedRect(frame, px(8), px(8))
        painter.save()
        painter.setClipPath(clip)
        if self.picture is not None and not self.picture.isNull():
            _draw_cover(painter, frame, self.picture, self.focus)
        else:
            painter.fillRect(frame, QColor(c.gs if self.icon else c.mute))
            if self.icon:
                size = min(frame.height()-px(14), px(26))
                kit.draw_icon(painter, self.icon, frame.center().x()-size/2, frame.center().y()-size/2, size, c.gd)
        painter.restore()
        mark = QRectF(self.width()-px(10)-px(22)-1, (self.height()-px(22))/2, px(22), px(22))
        left, right = frame.right()+px(11), mark.left()-px(8)
        middle = self.height()/2
        painter.setFont(kit.font_px(self.font(), 14.5*S, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(left, middle-px(19), right-left, px(19)), Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self.title, Qt.ElideRight, int(right-left)))
        painter.setFont(kit.font_px(self.font(), 12.5*S))
        painter.setPen(QColor(c.tx3))
        painter.drawText(QRectF(left, middle+1, right-left, px(17)), Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self.hint, Qt.ElideRight, int(right-left)))
        size = px(14)
        if self.arrow:
            painter.setPen(QPen(QColor(c.bd2), 1.6))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(mark.adjusted(1, 1, -1, -1))
            kit.draw_icon(painter, 'right', mark.center().x()-size/2+.5, mark.center().y()-size/2, size, c.tx3, 2.2)
        elif on:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.g))
            painter.drawEllipse(mark)
            kit.draw_icon(painter, 'check', mark.center().x()-size/2, mark.center().y()-size/2, size, c.on_g, 2.8)
        else:
            painter.setPen(QPen(QColor(c.bd2), 2))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(mark.adjusted(1, 1, -1, -1))
        painter.end()


class ColourRow(QAbstractButton):
    """The colour of 色块 on a line: the colour itself, its code, and an arrow to the picker."""

    def __init__(self, parent, text):
        super().__init__(parent)
        self.setText(text)
        self.colour = QColor(ObjectMask.replacement_color)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(px(46))
        self.setAttribute(Qt.WA_Hover)

    def set_colour(self, colour):
        colour = QColor(colour)
        if colour.isValid() and colour != self.colour:
            self.colour = colour
            self.update()

    def paintEvent(self, event):
        c = pal()
        hot = self.underMouse() and self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1. if self.isEnabled() else .42)
        painter.setPen(QPen(QColor(c.bd2 if hot else c.bd), 1))
        painter.setBrush(QColor(c.white))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(11), px(11))
        swatch = QRectF(px(7)+1, (self.height()-px(32))/2, px(54), px(32))
        painter.setPen(QPen(QColor(c.bd2), 1))
        painter.setBrush(self.colour)
        painter.drawRoundedRect(swatch, px(8), px(8))
        size = px(15)
        arrow = QRectF(self.width()-px(11)-size, (self.height()-size)/2, size, size)
        kit.draw_icon(painter, 'right', arrow.left(), arrow.top(), size, c.tx3, 2.2)
        left = swatch.right()+px(11)
        painter.setFont(kit.font_px(self.font(), 14.5*S, True))
        painter.setPen(QColor(c.tx))
        painter.drawText(QRectF(left, 0, arrow.left()-left, self.height()), Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.setFont(kit.font_px(self.font(), 12.5*S, mono=True))
        painter.setPen(QColor(c.tx3))
        painter.drawText(QRectF(left, 0, arrow.left()-px(8)-left, self.height()), Qt.AlignVCenter | Qt.AlignRight,
                         self.colour.name().upper())
        painter.end()


class Group(QWidget):
    """Controls of the 边缘 page that belong together: a quiet card with an icon and a name, so the
    page reads as three things (the edge, where it applies, how it is shown) and not ten rows."""

    def __init__(self, parent, icon, title, note=''):
        super().__init__(parent)
        self.icon, self.title, self.note = icon, title, note
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(px(12), px(38), px(12), px(11))
        self.box.setSpacing(px(8))

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(c.bd), 1))
        painter.setBrush(QColor(c.white))
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), px(12), px(12))
        size, line = px(18), QRectF(px(12), px(10), self.width()-2*px(12), px(22))
        kit.draw_icon(painter, self.icon, line.left(), line.center().y()-size/2, size, c.g, 2.1)
        painter.setFont(kit.font_px(self.font(), 14.5*S, True))
        painter.setPen(QColor(c.tx))
        left = line.left()+size+px(8)
        painter.drawText(QRectF(left, line.top(), line.right()-left, line.height()), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        if self.note:
            used = painter.fontMetrics().horizontalAdvance(self.title)
            painter.setFont(kit.font_px(self.font(), 12*S))
            painter.setPen(QColor(c.tx3))
            room = line.right()-(left+used+px(10))
            painter.drawText(QRectF(left+used+px(10), line.top(), room, line.height()), Qt.AlignVCenter | Qt.AlignRight,
                             painter.fontMetrics().elidedText(self.note, Qt.ElideRight, int(room)))
        painter.end()


class EdgeGlyph(QWidget):
    """What a slider of the 边缘 page does, drawn at its present value: the edge going soft, the
    selection shrinking or growing past its own outline, corners going round or sharp."""

    def __init__(self, parent, kind):
        super().__init__(parent)
        self.kind, self.value = kind, 0
        self.setFixedSize(px(46), px(46))

    def set_value(self, value):
        if value != self.value:
            self.value = value
            self.update()

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(QColor(c.bd), 1))
        painter.setBrush(QColor(c.mute))
        painter.drawRoundedRect(box, px(10), px(10))
        centre, base, ink = box.center(), px(11.5), QColor(c.g)
        amount = max(-1., min(1., self.value/64))
        painter.setPen(Qt.NoPen)
        if self.kind == 'feather':
            amount = amount**.55                             # a little feather already shows
            reach = base + px(8)*amount
            fade = QRadialGradient(centre, reach)
            clear = QColor(ink)
            clear.setAlpha(0)
            fade.setColorAt(0, ink)
            fade.setColorAt(max(0., min(.999, (base-px(10)*amount)/reach)), ink)
            fade.setColorAt(1, clear if amount > 0 else ink)
            painter.setBrush(fade)
            painter.drawEllipse(centre, reach, reach)
        elif self.kind == 'expand':
            reach = base + px(7.5)*amount
            painter.setBrush(ink)
            painter.drawEllipse(centre, reach, reach)
            # Its own outline stays where it was, so the change can be read against it.
            line = QPen(QColor(c.tx), 1.3, Qt.DashLine)
            line.setDashPattern([2.2, 2.2])
            painter.setPen(line)
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(centre, base, base)
        else:
            side = base*1.85
            corner = side/2*(1-amount)/2
            painter.setBrush(ink)
            painter.drawRoundedRect(QRectF(centre.x()-side/2, centre.y()-side/2, side, side), corner, corner)
        painter.end()


class EdgeRow(QWidget):
    """A slider of the 边缘 page: its picture, its name and exact value, then the slider between
    the words for its two ends."""

    def __init__(self, parent, kind, text, ends, slider, box):
        super().__init__(parent)
        c = pal()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(px(11))
        self.glyph = EdgeGlyph(self, kind)
        row.addWidget(self.glyph, 0, Qt.AlignVCenter)
        lines = QVBoxLayout()
        lines.setSpacing(px(1))
        top = QHBoxLayout()
        top.setSpacing(px(8))
        self.caption = QLabel(text, self)
        self.caption.setStyleSheet(f'color: {c.tx}; font-size: {px(14)}px; font-weight: 700; background: transparent;')
        top.addWidget(self.caption, 1)
        top.addWidget(box)
        lines.addLayout(top)
        under = QHBoxLayout()
        under.setSpacing(px(8))
        self.ends = []
        for index, word in enumerate(ends):
            label = QLabel(word, self)
            label.setStyleSheet(f'color: {c.tx3}; font-size: {px(12)}px; background: transparent;')
            self.ends.append(label)
            if index:
                under.addWidget(slider, 1)
            under.addWidget(label)
        lines.addLayout(under)
        row.addLayout(lines, 1)
        self.slider, self.box = slider, box
        slider.valueChanged.connect(self.glyph.set_value)
        box.valueChanged.connect(self.glyph.set_value)


class SideChoice(QAbstractButton):
    """Which side of the outline the use applies to, as two pictures to pick from: inside it (off)
    or everything but it (on).  It is the old 反转 switch: checked means 处理选区以外."""

    WORDS = ('处理选区里面', '处理选区外面')

    def __init__(self, parent):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(px(48))
        self.setAttribute(Qt.WA_Hover)
        self._picked = None
        self.setText('反转（处理选区以外）')                  # its name for screen readers; the halves carry the words

    def halves(self):
        gap, width = px(8), (self.width()-px(8))/2
        return [QRectF(index*(width+gap), 0, width, self.height()) for index in range(2)]

    def mousePressEvent(self, event):
        self._picked = next((index for index, half in enumerate(self.halves()) if half.contains(event.position())), None)
        super().mousePressEvent(event)

    def nextCheckState(self):
        picked, self._picked = self._picked, None
        self.setChecked(not self.isChecked() if picked is None else bool(picked))

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1. if self.isEnabled() else .45)
        for index, half in enumerate(self.halves()):
            on = bool(index) == self.isChecked()
            edge = 2 if on else 1
            painter.setPen(QPen(QColor(c.g if on else c.bd), edge))
            painter.setBrush(QColor(c.gs_wash if on else c.mute))
            painter.drawRoundedRect(half.adjusted(edge/2, edge/2, -edge/2, -edge/2), px(10), px(10))
            # A frame with the object in it: the part the use lands on is filled.
            frame = QRectF(half.left()+px(10), half.center().y()-px(13), px(38), px(26))
            ink, blank = QColor(c.g), QColor(c.white if on else c.card)
            painter.setPen(QPen(QColor(c.bd2), 1))
            painter.setBrush(ink if index else blank)
            painter.drawRoundedRect(frame, px(5), px(5))
            painter.setPen(Qt.NoPen if index else QPen(QColor(c.bd2), 1))
            painter.setBrush(blank if index else ink)
            painter.drawEllipse(frame.center(), px(7.5), px(7.5))
            painter.setFont(kit.font_px(self.font(), 13.5*S, on))
            painter.setPen(QColor(c.tx if on else c.tx2))
            left = frame.right()+px(9)
            painter.drawText(QRectF(left, half.top(), half.right()-px(6)-left, half.height()), Qt.AlignVCenter | Qt.AlignLeft,
                             painter.fontMetrics().elidedText(self.WORDS[index], Qt.ElideRight, int(half.right()-px(6)-left)))
        painter.end()


class Ring(QWidget):
    """Tracking as a ring: how far (a percentage), still looking (a lens), or done (a tick)."""

    def __init__(self, parent, size=68, stroke=7, text=16, scale=S):
        super().__init__(parent)
        self.stroke, self.text_px = px(stroke, scale), text*scale
        self.setFixedSize(px(size, scale), px(size, scale))
        self.tone, self.percent = 'run', 0

    def set_state(self, tone, percent=None):
        value = (tone, 0 if percent is None else int(max(0, min(100, percent))))
        if value != (self.tone, self.percent):
            self.tone, self.percent = value
            self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        kit.paint_ring(painter, QRectF(self.rect()), self.tone, self.percent, pal(),
                       font=kit.font_px(self.font(), self.text_px, True, mono=True), stroke=self.stroke, turn=monotonic())
        painter.end()


class TrackState(QWidget):
    """Tracking as it runs and its result (the draft's ``.st``): a ring and two lines, then what
    can be pressed while it runs."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('maskTrackState')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, px(2), 0, 0)
        outer.setSpacing(px(11))
        top = QHBoxLayout()
        top.setContentsMargins(px(2), 0, 0, 0)
        top.setSpacing(px(13))
        self.ring = Ring(self)
        top.addWidget(self.ring, 0, Qt.AlignVCenter)
        words = QVBoxLayout()
        words.setSpacing(px(2))
        self.title = _label(self, name='maskStateTitle', wrap=True)
        self.detail = _label(self, name='maskStateDetail', wrap=True)
        words.addStretch(1)
        words.addWidget(self.title)
        words.addWidget(self.detail)
        words.addStretch(1)
        top.addLayout(words, 1)
        outer.addLayout(top)
        self.button_row, self.buttons = _row(self, 8)
        outer.addWidget(self.button_row)
        self.tone = None

    def set_state(self, tone, percent, title, detail):
        self.ring.set_state(tone, percent)
        if tone == 'absent':
            self.ring.update()                               # the arc turns while it looks
        self.title.setText(title)
        self.detail.setText(detail)
        if tone != self.tone:
            self.tone = tone
            c = pal()
            self.title.setStyleSheet(f'color: {c.b_text if tone == "absent" else c.tx};')


class MaskCard(QFrame):
    """A mask's card (the draft's ``.mc``): the chosen one has the accent's edge, blue while its
    object is out of view."""

    def __init__(self, parent, chosen=False):
        super().__init__(parent)
        self.setObjectName('maskRow')
        self.setProperty('selected', chosen)
        self.chosen, self.tone = chosen, None
        self.setAttribute(Qt.WA_Hover)

    def set_tone(self, tone):
        if tone != self.tone:
            self.tone = tone
            self.update()

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        width = 2 if self.chosen else 1
        box = QRectF(self.rect()).adjusted(width/2, width/2, -width/2, -width/2)
        edge = (c.b if self.tone == 'absent' else c.g) if self.chosen else c.bd2 if self.underMouse() else c.bd
        painter.setPen(QPen(QColor(edge), width))
        painter.setBrush(QColor(c.card))
        painter.drawRoundedRect(box, px(14), px(14))
        painter.end()


# ---------------------------------------------------------------- the panel
TABS = (('track', '追踪', 'target'), ('use', '用途', 'mosaic'), ('edge', '边缘', 'sliders'))
MONO_FONT = '"Cascadia Mono", "Consolas", "Microsoft YaHei UI"'


class MaskPanel(QFrame):
    """One card per mask; the chosen one opens into 追踪 / 用途 / 边缘 (draft C, 2026-12-08).

    Every piece is painted from the draft's own sizes (``mask_draft_kit``). Control keys are
    unchanged from the earlier layouts, so shortcuts and tests find them.
    """

    def __init__(self, controller):
        host = getattr(controller.page, 'mask_page', None)
        super().__init__(host if host is not None else controller.page.video.parentWidget())
        self.parent_controller = controller
        self.setObjectName('objectMaskPanel')
        c = pal()
        me = 'QFrame#objectMaskPanel'
        self.setStyleSheet(f'''
            {me} {{ background: transparent; border: none; }}
            {me} QLabel {{ color: {c.tx2}; background: transparent; font-size: {px(13.5)}px; }}
            {me} QLabel#maskRowTitle {{ color: {c.tx}; font-weight: 700; font-size: {px(15)}px; }}
            {me} QLabel#maskRowTitle[big="true"] {{ font-size: {px(17)}px; }}
            {me} QLabel#maskRowDetail, {me} QLabel#maskNote, {me} QLabel#maskStatus {{ color: {c.tx3}; font-size: {px(12.5)}px; }}
            {me} QLabel#maskMono {{ color: {c.tx3}; font-size: {px(12)}px; font-family: {MONO_FONT}; }}
            {me} QLabel#maskStateTitle {{ color: {c.tx}; font-weight: 700; font-size: {px(16)}px; }}
            {me} QLabel#maskStateDetail {{ color: {c.tx2}; font-size: {px(13)}px; }}
            {me} QLabel#maskPendingText {{ color: {c.tx}; font-size: {px(13)}px; }}
            {me} QLabel#maskTarget {{ background: {c.ys}; color: {c.y_text}; border: 1px solid {c.y_edge};
                border-radius: {px(10)}px; padding: {px(9)}px {px(12)}px; }}
            {me} QFrame#maskEngineOffer {{ background: {c.gs}; border: 1px solid {c.gs_edge}; border-radius: {px(10)}px; }}
            {me} QLabel#maskEngineOfferText {{ color: {c.tx}; }}
            {me} QToolButton#maskEngineDownload {{ background: {c.g}; color: {c.on_g}; border: 1px solid {c.g_edge};
                border-radius: {px(8)}px; padding: 3px 12px; font-weight: 700; min-height: {px(26)}px; }}
            {me} QToolButton#maskEngineDownload:hover {{ background: {c.g_hover}; }}
            {me} QToolButton#maskEngineDownload:disabled {{ background: {c.mute}; color: {c.tx3}; border-color: {c.bd}; }}
        ''')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, px(2), 0, px(4))
        layout.setSpacing(px(12))
        self.controls = {}
        self.tools, self.uses = QButtonGroup(self), QButtonGroup(self)
        # No use is a state too (a selection only), so the use rows are not a radio group:
        # reflect() checks the one in force, and pressing it again takes the use away.
        self.uses.setExclusive(False)
        self._previews = None
        self.tab, self._tab_for = 'track', None
        self._reveal_until, self._reveal_bar = 0., None
        self.track_range = ''

        def reg(key, widget, action, tip=''):
            widget.setObjectName('objectMask_' + key)
            if widget.text():
                widget.setAccessibleName(widget.text())
            if tip:
                widget.setToolTip(tip)
            widget.clicked.connect(lambda checked=False: action())
            self.controls[key] = widget
            return widget

        # ---- what the tool is doing and the model in use: beside the card's title, as in the draft
        card = getattr(controller.page, 'video_mask_card', None)
        header = getattr(card, 'header', None)
        old = getattr(card, 'mask_chips', None)
        if old is not None:
            old.hide()
            old.deleteLater()
        self.head_chips, head = _row(header if header is not None else self, 8)
        self.head_chips.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.state_chip = Chip(self.head_chips, '', 'good', dot=True)
        self.state_chip.setObjectName('maskStateChip')
        head.addWidget(self.state_chip)
        self.engine_badge = Chip(self.head_chips, '', 'plain', icon='cpu')
        self.engine_badge.setObjectName('maskEngineChip')
        head.addWidget(self.engine_badge)
        if header is not None and header.layout() is not None:
            header.layout().addWidget(self.head_chips)
            card.mask_chips = self.head_chips
        else:
            line = QHBoxLayout()
            line.addStretch(1)
            line.addWidget(self.head_chips)
            layout.addLayout(line)
        # Shown only while there is nothing to edit under the playhead.
        self.target_label = _label(self, name='maskTarget', wrap=True)
        layout.addWidget(self.target_label)
        # The model is still loading, or a box was drawn before the frame was read: said in one line.
        self.banner = Banner(self)
        self.banner.hide()
        layout.addWidget(self.banner)
        from .sam2_setup import OfferRow
        self.engine_offer = OfferRow(controller.page, self)
        layout.addWidget(self.engine_offer)
        self.idle_hint = IdleCard(self, '在画面上拖框或点一下，选出第一个对象',
                                  '工具在时间轴工具里（对象蒙版工具，快捷键 P）。轻按 Alt 换形状。拖框重画，Shift 加选，Alt 减选。')
        layout.addWidget(self.idle_hint)

        # ---- one card per mask. The combo stays hidden as the selection model.
        self.selector = QComboBox(self)
        self.selector.setAccessibleName('当前对象蒙版')
        self.selector.currentIndexChanged.connect(lambda: controller.select(self.selector.currentData()))
        self.selector.hide()
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(px(12))
        layout.addLayout(self.list_box)
        self.mask_rows, self._rows_signature = {}, None
        self.pending = MaskCard(self)
        waiting = QHBoxLayout(self.pending)
        waiting.setContentsMargins(px(12), px(12), px(12), px(12))
        waiting.setSpacing(px(12))
        self.pending_mark = kit.Skeleton(self.pending)
        waiting.addWidget(self.pending_mark)
        words = QVBoxLayout()
        words.setSpacing(px(4))
        title = _label(self.pending, '新蒙版', 'maskRowTitle')
        title.setProperty('big', True)
        words.addWidget(title)
        self.pending_text = _label(self.pending, name='maskPendingText', wrap=True)
        words.addWidget(self.pending_text)
        words.addStretch(1)
        waiting.addLayout(words, 1)
        self.pending.hide()
        layout.addWidget(self.pending)

        # Kept as programmatic actions for the shortcuts and the picture's tools; never shown here.
        self.tool_holder = QWidget(self)
        self.tool_holder.hide()
        for key in ('box', 'rect', 'ellipse', 'pen', 'positive', 'negative'):
            widget = QToolButton(self.tool_holder)
            widget.setText(TOOL_WORDS[key])
            widget.setCheckable(True)
            self.tools.addButton(widget)
            reg(key, widget, lambda key=key: controller.set_tool(key))
        self.controls['box'].setChecked(True)
        for key, text, action in (('delete', '删除', controller.delete), ('reselect', '重选', self.reselect)):
            widget = QToolButton(self.tool_holder)
            widget.setText(text)
            reg(key, widget, action)
        self._reselect_spare = self.controls['reselect']

        # ---- the chosen card's three pages. One widget, moved into whichever card is chosen.
        self.actions = QWidget(self)
        editor = QVBoxLayout(self.actions)
        editor.setContentsMargins(0, 0, 0, 0)
        editor.setSpacing(px(11))
        bar = TabTrack(self.actions)
        self.tab_group, self.tabs, self.pages = QButtonGroup(self), {}, {}
        for name, text, icon in TABS:
            widget = reg('tab_' + name, TabBtn(bar, text, icon), lambda name=name: self.set_tab(name))
            self.tab_group.addButton(widget)
            bar.layout().addWidget(widget)
            self.tabs[name] = widget
            page = self.pages[name] = QWidget(self.actions)
            box = QVBoxLayout(page)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(px(11))
        editor.addWidget(bar)
        for page in self.pages.values():
            editor.addWidget(page)
        self.more = self.pages['edge']

        # ---- 追踪
        page, box = self.pages['track'], self.pages['track'].layout()
        self.state_card = TrackState(page)
        pause = reg('pause', _wide(Btn(self.state_card, '暂停追踪，手动修一下', 'warn', height=46, size=16, radius=11,
                                         icon='pause', icon_size=17, pad=8)), controller.pause,
                    '停在追到的这一帧；重画这一帧的轮廓后，可以从这里继续追。')
        self.state_card.buttons.addWidget(pause, 1)
        stop = reg('stop_here', _wide(Btn(self.state_card, '停在目标离开的地方', height=46, size=14.5, radius=11, pad=8)),
                   controller.stop_here, '不再往后找。已经追到的轮廓保留，播放头回到目标离开的那一帧。')
        self.state_card.buttons.addWidget(stop, 1)
        self.state_card.hide()
        box.addWidget(self.state_card)
        # 追踪整段, with ▾ for one side only: one button to the eye, two to the hand.
        self.split, line = _row(page, 0)
        both = reg('both', _wide(Btn(self.split, '动态追踪', 'plain', height=40, size=15, radius=12, icon='target',
                                      icon_size=23, corners='left', gap=8)), lambda: controller.track('both'),
                   '从当前这一帧往两边自动跟，写成轮廓关键帧（在「蒙版与效果关键帧」里看和删）。')
        line.addWidget(both, 1)
        line.addWidget(reg('track_menu', Btn(self.split, '', 'plain', height=40, radius=12, icon='down', icon_size=19,
                                             corners='right', divider=True, fixed_width=52, pad=0), self._track_menu,
                           '只往一边追'))
        box.addWidget(self.split)
        self.range_note = _label(page, '默认双向追踪。可在「边缘」设置起止时间。', 'maskStatus', wrap=True)
        box.addWidget(self.range_note)
        self.sides, line = _row(page, 8)
        for direction, words, before, after in (('backward', '只往开头追', 'tb', None), ('forward', '只往结尾追', None, 'tf')):
            widget = reg(direction, _wide(Btn(self.sides, words, height=40, icon=before, icon_after=after, icon_size=12, pad=8)),
                         lambda direction=direction: controller.track(direction),
                         DIRECTIONS[direction] + '：只从当前帧往' + ('片段开头' if direction == 'backward' else '片段结尾') + '追。')
            line.addWidget(widget, 1)
        box.addWidget(self.sides)
        # How fine: three stops. The combo stays hidden as the model (its items carry the values).
        self.step_box = QComboBox(self)
        self.step_box.setObjectName('objectMask_track_step')
        self.step_box.setAccessibleName('追踪步长')
        for value in TRACK_STEPS:
            self.step_box.addItem(STEP_WORDS[value], value)
        self.step_box.setCurrentIndex(TRACK_STEPS.index('standard'))
        self.step_box.hide()
        self.step_bar = Stops(page, ('超精', '标准 · 推荐', '极速'), STEP_HINTS)
        self.step_bar.set_index(self.step_box.currentIndex())
        self.step_bar.setAccessibleName('追踪步长')
        self.step_bar.setToolTip('标准使用 EfficientTAM-S，支持 NVDEC 时由显卡解码，随运动精校并双向补轮廓。'
                                 '不支持时使用兼容追踪，48 帧以上的素材隔一帧推理。缺少轻模型时用 Base+。'
                                 '超精固定使用 Base+，每一帧都推理，最慢。'
                                 '极速按运动量选帧，两键之间按轮廓距离插值；细小肢体请用超精。')
        self.step_bar.changed.connect(self.step_box.setCurrentIndex)
        self.step_box.currentIndexChanged.connect(self._step_chosen)
        box.addWidget(self.step_bar)
        from .sam2_setup import download
        self.light_download = Btn(page, '下载标准追踪模型（130 MiB）', 'ghost', height=28, size=12.5, radius=7, pad=9,
                                  icon='download', icon_size=14)
        self.light_download.setToolTip('可选 EfficientTAM-S 512。下载前标准档使用 SAM 2.1 Base+。')
        self.light_download.clicked.connect(lambda: download(controller.page, controller.reflect, light=True))
        box.addWidget(self.light_download, 0, Qt.AlignLeft)
        self.controls['track_step'] = self.step_box
        # The clip from end to end: where there is a contour, and where the object is not in view.
        self.bar_box, line = _row(page, 5, direction=QVBoxLayout)
        self.track_bar = TrackSpanBar(self.bar_box)
        line.addWidget(self.track_bar)
        self.ends, ends = _row(self.bar_box, 6)
        self.track_start = _label(self.ends, name='maskMono')
        ends.addWidget(self.track_start)
        self.track_legend = _label(self.ends, '绿 = 有轮廓 · 斜纹 = 目标不在画面', 'maskMono')
        self.track_legend.setAlignment(Qt.AlignCenter)
        ends.addWidget(self.track_legend, 1)
        self.track_end = _label(self.ends, name='maskMono')
        ends.addWidget(self.track_end)
        line.addWidget(self.ends)
        box.addWidget(self.bar_box)
        # After a run: look at it, or go on to what the mask is for.
        self.done_row, line = _row(page, 8)
        line.addWidget(reg('replay', _wide(Btn(self.done_row, '播放看一遍', height=46, size=14.5, radius=11, icon='play',
                                               icon_size=13, pad=8)), controller.replay), 1)
        line.addWidget(reg('to_use', _wide(Btn(self.done_row, '去选用途', 'pri', height=46, size=16, radius=11,
                                               icon_after='right', icon_size=17, pad=8)), lambda: self.set_tab('use')), 1)
        box.addWidget(self.done_row)
        self.follow_jump = reg('follow_jump', Btn(page, '贴图 / 文字跟随此追踪', height=38, radius=9),
                               self._show_motion)
        box.addWidget(self.follow_jump)
        again = reg('track_again', Btn(page, '重新追踪', 'ghost', height=28, size=12.5, radius=7, pad=9, icon='refresh',
                                       icon_size=14), self._track_again, '回到「追踪整段」和精细度的选择')
        box.addWidget(again, 0, Qt.AlignHCenter)

        # ---- 用途
        page, box = self.pages['use'], self.pages['use'].layout()
        box.setSpacing(px(8))
        self.use_note = _label(page, name='maskNote', wrap=True)
        box.addWidget(self.use_note)
        # A slider with the exact value beside it. A drag writes one undo step when released.
        self.sliders, self.slider_rows = {}, {}

        def slider_row(parent, into, field, text, minimum, kind=None, ends=()):
            slider = LineSlider(None, mid=minimum < 0)
            slider.setObjectName('objectMask_slider_' + field)
            slider.setAccessibleName(text)
            slider.setRange(minimum, 64)
            widget = ValueBox(None)
            widget.setAccessibleName(text)
            widget.setRange(minimum, 64)
            widget.setKeyboardTracking(False)
            widget.valueChanged.connect(lambda value, field=field: controller.style(field, value))
            slider.valueChanged.connect(lambda value, field=field: self._slid(field, value))
            slider.sliderReleased.connect(lambda field=field: self._release_slider(field))
            if kind:
                slider.installEventFilter(self)
            holder = EdgeRow(parent, kind, text, ends, slider, widget) if kind else SliderRow(parent, text, slider, widget)
            self.controls[field], self.sliders[field], self.slider_rows[field] = widget, slider, holder
            into.addWidget(holder)

        # Six pictures, two to a line: each is this frame, close on the object, with the use on it.
        self.tiles = {}
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(px(8))
        for index, use in enumerate(USE_ORDER[:-1]):
            tile = UseTile(page, USE_ROW_TITLES[use], USE_HINTS[use])
            tile.setAccessibleName(USE_TITLES[use])
            tile.setObjectName('objectMask_' + use)
            tile.clicked.connect(lambda checked=False, use=use: controller.choose_use(use))
            tile.setToolTip(f'{USE_TITLES[use]}：{USE_HINTS[use]}。\n点一下才对画面生效；再点一次取消，蒙版只保留选区。')
            self.uses.addButton(tile)
            self.controls[use] = self.tiles[use] = tile
            grid.addWidget(tile, index // 2, index % 2)
        box.addLayout(grid)
        # What the chosen use needs, right under the pictures.
        slider_row(page, box, 'strength', '打码强度', 1)
        box.addWidget(reg('choose_color', ColourRow(page, '色块颜色'), self.choose_color, '换一种颜色来盖住这个对象'))
        # 抠出到新轨道 makes a layer and 限制调整图层 belongs to adjustment clips: lines of their own.
        self.motion_box, motion = _row(page, 6, direction=QVBoxLayout)
        switches, options = _row(self.motion_box, 8)
        from PySide6.QtWidgets import QCheckBox
        self.motion_options = {}
        for name, text in (('position', '位置'), ('scale', '缩放'), ('rotation', '旋转')):
            check = QCheckBox(text, switches)
            check.setChecked(name != 'rotation')
            options.addWidget(check)
            self.motion_options[name] = check
        self.motion_options['rotation'].setToolTip('按轮廓主轴估算角度，接近圆形时保持上次方向')
        motion.addWidget(switches)
        motion.addWidget(reg('motion_control', Btn(self.motion_box, '新建追踪控制层', 'pri', height=38, radius=9),
                             lambda: self._motion_action(False), '把勾选的变换写入控制层，再把贴图或文字的父级设为它'))
        motion.addWidget(reg('motion_copy', Btn(self.motion_box, '复制追踪变换关键帧', height=34, radius=8),
                             lambda: self._motion_action(True), '选中另一图层，在变换卡的时间轴按 Ctrl+V'))
        box.addWidget(self.motion_box)
        row = UseRow(page, USE_ROW_TITLES['cutout'], USE_HINTS['cutout'], arrow=True, picture=QSize(118, 62))
        row.setAccessibleName(USE_TITLES['cutout'])
        row.setObjectName('objectMask_extract')
        row.clicked.connect(lambda checked=False: controller.extract())
        row.setToolTip('把这个对象单独抠成一个新图层，放到新的视频轨上，可以移动、缩放。')
        self.controls['extract'] = self.tiles['cutout'] = row
        box.addWidget(row)
        box.addWidget(reg('apply_fixed', Btn(page, '应用蒙版', height=36), controller.apply_fixed,
                          '在原片段固定轮廓，画面继续播放。可在「边缘」设置生效时间。'))
        row = UseRow(page, USE_ROW_TITLES['adjust'], USE_HINTS['adjust'], icon='sliders')
        row.setAccessibleName(USE_TITLES['adjust'])
        row.setObjectName('objectMask_adjust')
        row.clicked.connect(lambda checked=False: controller.choose_use('adjust'))
        row.setToolTip('点一下才对画面生效；再点一次取消，蒙版只保留选区。')
        self.uses.addButton(row)
        self.controls['adjust'] = row
        box.addWidget(row)
        self.use_extras, extras = _row(page, 14, (2, 2, 0, 0))
        extras.addWidget(reg('above_text', Switch(self.use_extras, '压在字幕上面'),
                             lambda: controller.style('above_text', self.controls['above_text'].isChecked()),
                             '打开后抠出层盖住字幕；关着时字幕在它上面。'))
        extras.addWidget(reg('solo_cutout', Switch(self.use_extras, '单独看抠出层'),
                             lambda: controller.set_solo(self.controls['solo_cutout'].isChecked()),
                             '只在预览里单独显示这个透明前景层，其余轨道暂时不画，黑色的地方就是透明。\n'
                             '不改工程，也不影响导出；再点一次恢复。'))
        extras.addStretch(1)
        box.addWidget(self.use_extras)

        # ---- 边缘: three cards -- the edge itself, where the use lands, and how the selection is shown.
        page, box = self.pages['edge'], self.pages['edge'].layout()
        box.setSpacing(px(9))
        group = Group(page, 'edge', '边缘')
        for field, text, minimum, ends in [('feather', '边缘羽化', 0, ('清晰', '柔和')),
                                           ('expand', '收缩 / 扩张', -64, ('收缩', '扩张')),
                                           ('edge', '平滑 / 锐利', -64, ('平滑', '锐利'))]:
            slider_row(group, group.box, field, text, minimum, field, ends)
        box.addWidget(group)

        group = Group(page, 'scope', '作用范围')
        group.box.addWidget(reg('invert', SideChoice(group),
                                lambda: controller.style('invert', self.controls['invert'].isChecked()),
                                '里面：只处理选中的对象。外面：对象保持原样，处理它以外的整个画面。'))
        holder, ranges = _row(group, 8)
        mark = QLabel(holder)
        mark.setPixmap(kit.icon_pixmap('clock', px(17), c.tx2, self.devicePixelRatioF()))
        ranges.addWidget(mark)
        ranges.addWidget(_label(holder, '生效时间'))
        ranges.addStretch(1)
        for field, text in [('start_ms', '到'), ('end_ms', '')]:
            widget = TimeBox(holder)
            widget.setRange(0, 2**31-1)
            widget.setKeyboardTracking(False)
            widget.setAccessibleName('素材 In' if field == 'start_ms' else '素材 Out')
            widget.setToolTip('素材时间：蒙版只在这段时间里起作用。')
            widget.valueChanged.connect(lambda value, field=field: controller.set_range(field, value))
            ranges.addWidget(widget)
            if text:
                ranges.addWidget(_label(holder, text))
            self.controls[field] = widget
        group.box.addWidget(holder)
        box.addWidget(group)

        group = Group(page, 'eye', '选区显示', '只在编辑时看得到，不会导出')
        holder, last = _row(group, 8)
        last.addWidget(_label(holder, '选区颜色'))
        self.tints = QButtonGroup(self)
        self.tints.setExclusive(False)
        for name, text in TINT_NAMES.items():
            swatch = Btn(holder, text, height=32, size=13.5, radius=9, pad=12, on_kind='soft', bold=False,
                         dot='#%02x%02x%02x' % tuple(TINTS[name]))
            swatch.setCheckable(True)
            self.tints.addButton(swatch)
            last.addWidget(reg('tint_' + name, swatch, lambda name=name: controller.set_tint(name),
                               f'编辑蒙版时用半透明{text}色铺出选区；再点一次只留轮廓线。\n播放、关闭蒙版页和导出时都不显示。'))
        last.addStretch(1)
        dashed = reg('feather_guide', Switch(holder, '羽化虚线'), controller.defer_paint, '在画面上用虚线显示羽化范围')
        dashed.setAccessibleName('显示羽化外框')
        dashed.setChecked(True)
        last.addWidget(dashed)
        group.box.addWidget(holder)
        holder, last = _row(group, 8)
        mark = QLabel(holder)
        mark.setPixmap(kit.icon_pixmap('key', px(17), c.tx2, self.devicePixelRatioF()))
        last.addWidget(mark)
        self.keys_summary = _label(holder)
        last.addWidget(self.keys_summary)
        last.addStretch(1)
        self.keys_button = reg('keyframes', Btn(holder, '去关键帧页', height=32, size=13.5, radius=9, pad=11,
                                                icon_after='right', icon_size=14, gap=3, bold=False), self.open_keyframes,
                               '在关键帧页查看、删除这个蒙版的轮廓')
        last.addWidget(self.keys_button)
        group.box.addWidget(holder)
        box.addWidget(group)
        from ..i18n import tr
        from ..media.sam2_preheat import POLICIES, POLICY_HINTS
        self.warm_box = QComboBox(page)
        for index, (policy, name) in enumerate(POLICIES.items()):
            self.warm_box.addItem('SAM 2.1 · ' + str(tr(name)), policy)
            self.warm_box.setItemData(index, str(tr(POLICY_HINTS[policy])), Qt.ToolTipRole)
        self.warm_box.setCurrentIndex(self.warm_box.findData(controller.warm_policy))
        self.warm_box.currentIndexChanged.connect(lambda: controller.set_warm_policy(self.warm_box.currentData(), save=True))
        self.warm_box.setToolTip('什么时候载入 SAM 2.1。会记住你的选择，设置的「高级设置」里也能改。不会下载模型。')
        box.addWidget(self.warm_box)
        unload = reg('unload', Btn(page, '释放显存', 'ghost', height=28, size=12.5, radius=7, pad=9, icon='cpu',
                                   icon_size=14), controller.release_engine,
                     'SAM 2.1 载入后占用约 1.5 GB 显存。影片开着就一直留着，识别或别的大模型要用显卡时会先让出，做完再载入。'
                     '离开工作台 30 分钟后自动退出。\n点这里立刻释放；下次用蒙版工具、AI 选取或追踪时再载入（约十几秒）。')
        unload.hide()
        load = reg('load', Btn(page, '载入', 'ghost', height=28, size=12.5, radius=7, pad=9, icon='cpu', icon_size=14),
                   controller.load_engine, '现在就把 SAM 2.1 载入显存，约占 1.5 GB。')
        self.engine_line = _label(page, '')
        holder, last = _row(page, 8)
        last.addWidget(self.engine_line, 1)
        last.addWidget(load)
        last.addWidget(unload)
        box.addWidget(holder)
        self.actions.hide()

        new = reg('new', _wide(Btn(self, '新蒙版：按这里，再到画面上拖框', 'dash', height=46, size=14, radius=12, icon='plus',
                                   icon_size=16, gap=8, bold=False)), controller.new_mask,
                  '放开当前蒙版，下一次在画面上拖框就是另一个对象')
        layout.addWidget(new)
        # What the last action came to, in a few quiet words.
        self.status = _label(self, '左键点选物体或拖框，左键加选，右键减选。', 'maskStatus', wrap=True)
        layout.addWidget(self.status)
        # The waiting marks turn, and the lens keeps looking, without anything else changing.
        self._turn = QTimer(self)
        self._turn.setInterval(50)
        self._turn.timeout.connect(self._turned)
        self.set_tab('track')

    # ---- small actions
    def _show_motion(self):
        self.set_tab('use')
        self._reveal_until = 0.
        QTimer.singleShot(0, self.motion_box, self._reveal_motion)

    def _reveal_motion(self):
        from PySide6.QtWidgets import QScrollArea
        parent = self.motion_box.parentWidget()
        while parent:
            if isinstance(parent, QScrollArea):
                parent.ensureWidgetVisible(self.motion_box, 0, 6)
                return
            parent = parent.parentWidget()

    def _motion_action(self, copy_only):
        from ..timeline.mask_motion import transform_keys
        from .tracking_control import create_control
        controller = self.parent_controller
        page, mask = controller.page, controller.current()
        if not controller.target or not mask:
            return
        clip = controller.target[1]
        try:
            first, keys = transform_keys(page.project, clip.id, mask, **{
                name: check.isChecked() for name, check in self.motion_options.items()})
            if copy_only:
                page._motion_key_clipboard = keys
                controller.message('已复制追踪变换。在目标图层的变换时间轴按 Ctrl+V。')
            else:
                create_control(page, first, clip.timeline_out_ms, keys)
        except (KeyError, ValueError) as error:
            controller.message(str(error))

    def _turned(self):
        moving = [widget for widget in (self.banner, self.pending_mark) if widget.isVisible()]
        if self.state_card.isVisible() and self.state_card.tone == 'absent':
            moving.append(self.state_card.ring)
        if not moving:
            self._turn.stop()
        for widget in moving:
            widget.update()

    def _step_chosen(self, index):
        self.step_bar.set_index(index)
        self.parent_controller.set_step(self.step_box.currentData())

    def _track_menu(self):
        """▾ beside 追踪整段: one side only."""
        from PySide6.QtWidgets import QMenu
        menu = QMenu(self)
        for direction, words in (('backward', '◂  只往开头追'), ('forward', '只往结尾追  ▸')):
            menu.addAction(words, lambda direction=direction: self.parent_controller.track(direction))
        menu.addAction('设置追踪区间…', lambda: self.set_tab('edge'))
        menu.addAction('追踪整个片段', self.parent_controller.track_whole)
        anchor = self.controls['track_menu']
        menu.exec(anchor.mapToGlobal(QPoint(anchor.width()-menu.sizeHint().width(), anchor.height()+2)))

    def _track_again(self):
        self.parent_controller.track_summary = None
        self.parent_controller.reflect()

    def _release_slider(self, field):
        controller = self.parent_controller
        canvas = controller.canvas
        if canvas and canvas.edge_source:
            name, mask, frame = canvas.edge_source[:3]
            if name != field or controller.current() is not mask or controller.frame is not frame:
                canvas.cancel_edge()
                return
            canvas.end_gesture()
            controller.defer_paint()
        controller.style(field, self.sliders[field].value())

    def _slid(self, field, value, *, cancel=False):
        box = self.controls[field]
        box.blockSignals(True)
        box.setValue(value)
        box.blockSignals(False)
        if cancel:
            return
        if not self.sliders[field].isSliderDown():
            self.parent_controller.style(field, value)
        elif field in ('expand', 'edge', 'feather') and self.parent_controller.canvas:
            self.parent_controller.canvas.preview_edge(field, value)

    def _page_grew(self, low=0, high=0):
        if monotonic() < self._reveal_until:
            self._reveal()

    def _reveal(self):
        """Bring the chosen mask's card into view.  The 视频 page is long and this card grows when
        a mask is chosen: without this the buttons one just reached for sit below the edge."""
        from PySide6.QtWidgets import QScrollArea
        row = self.mask_rows.get(self._tab_for)
        card = getattr(self.parent_controller.page, 'video_mask_card', None)
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if row is None or card is None or area is None or not self.isVisible():
            return
        inner = area.widget()
        if inner is None or not inner.isAncestorOf(row):
            return
        bar, view = area.verticalScrollBar(), area.viewport().height()
        if self._reveal_bar is not bar:
            self._reveal_bar = bar
            bar.rangeChanged.connect(self._page_grew)        # a slot of this panel: it goes with the panel
        top = row.mapTo(inner, QPoint(0, 0)).y()
        bottom = top + row.height()
        if top >= bar.value() and bottom <= bar.value() + view:
            return                                           # all of it shows already
        title = card.mapTo(inner, QPoint(0, 0)).y() - 6
        # With the section's title when both fit, otherwise the card from its top.
        bar.setValue(max(0, title if bottom - title <= view else top - 6))

    def set_tab(self, name):
        """Show one of 追踪 / 用途 / 边缘 in the chosen mask's card."""
        self.tab = name
        for key, page in self.pages.items():
            page.setVisible(key == name)
            self.tabs[key].setChecked(key == name)

    def open_keyframes(self):
        page = self.parent_controller.page
        if callable(getattr(page, 'show_tool_panel', None)):
            page.show_tool_panel('keyframes')

    def reselect(self):
        """Draw the selected mask again on this frame: the next box replaces it."""
        self.parent_controller.discard_input()
        self.parent_controller.canvas.fresh_pick = True
        self.parent_controller.set_tool('box')
        self.parent_controller.message('重选：在画面上重新拖框或点选，这一帧的轮廓会被换掉。')
        self.parent_controller.reflect()

    def choose_color(self):
        mask = self.parent_controller.current()
        current = mask.replacement_color if mask else self.parent_controller.defaults['replacement_color']
        from ..caption_style.studio_fill_editors import pick_colour
        color = pick_colour(self, current, '色块颜色', '对象蒙版 · 用这种颜色盖住对象')
        if color is not None:
            self.parent_controller.style('replacement_color', color.name())

    # ---- mask cards
    def _row(self, mask, number, chosen):
        controller = self.parent_controller
        c = pal()
        row = MaskCard(self, chosen)
        row.setCursor(Qt.PointingHandCursor)
        outer = QVBoxLayout(row)
        outer.setContentsMargins(px(12), px(12), px(12), px(12))
        outer.setSpacing(px(11))
        line = QHBoxLayout()
        line.setSpacing(px(12) if chosen else px(10))
        outer.addLayout(line)
        thumb = QLabel(row)
        thumb.setObjectName('maskThumb')
        thumb.setFixedSize(QSize(px(132), px(88)) if chosen else QSize(px(66), px(44)))
        line.addWidget(thumb, 0, Qt.AlignTop if chosen else Qt.AlignVCenter)
        middle = QVBoxLayout()
        middle.setSpacing(px(6) if chosen else px(1))
        title = _label(row, f'蒙版 {number}', 'maskRowTitle')
        title.setProperty('big', chosen)
        seconds = tracked_seconds(mask)
        bounds = controller.track_bounds(mask)
        total = f' / {(bounds[1]-bounds[0])/1000:.1f}' if bounds and seconds else ''
        words = f'已追 {seconds:.1f}{total} 秒' if seconds else '还没追踪'
        hidden = mask.id in controller.scene.hidden_masks
        eye = Btn(row, '', height=30, radius=8, icon='eyeoff' if hidden else 'eye', icon_size=17, pad=0, fixed_width=30,
                  on_kind='plain', icon_colour=c.tx2)
        eye.setObjectName('maskEye')
        eye.setCheckable(True)
        eye.setChecked(not hidden)
        eye.setToolTip('在预览里暂时隐藏这个蒙版（只影响预览，导出照常包含）')
        eye.setAccessibleName(f'显示蒙版 {number}')
        eye.clicked.connect(lambda checked, key=mask.id: controller.set_hidden(key, not checked))
        trash = Btn(row, '', height=30, radius=8, icon='trash', icon_size=17, pad=0, fixed_width=30, icon_colour=c.r)
        trash.setObjectName('maskTrash')
        trash.setToolTip('删除这个蒙版（可撤销）')
        trash.setAccessibleName(f'删除蒙版 {number}')
        trash.clicked.connect(lambda checked=False, key=mask.id: (controller.select(key), controller.delete()))
        again = None
        if chosen:
            head = QHBoxLayout()
            head.setSpacing(px(7))
            row.dot = kit.Dot(row, 10, '#%02x%02x%02x' % tuple(TINTS.get(controller.tint) or (240, 101, 151)))
            head.addWidget(row.dot, 0, Qt.AlignVCenter)
            head.addWidget(title, 1)
            middle.addLayout(head)
            chips = QHBoxLayout()
            chips.setSpacing(px(6))
            chip = Chip(row, USE_TITLES.get(mask.use, UNUSED), 'plain' if mask.use == 'none' else 'g', bold=mask.use != 'none')
            chip.setObjectName('maskChip')
            chips.addWidget(chip)
            detail = Chip(row, words, 'plain', mono=True)
            detail.setObjectName('maskChipTracked')
            chips.addWidget(detail)
            chips.addStretch(1)
            middle.addLayout(chips)
            middle.addStretch(1)
            acts = QHBoxLayout()
            acts.setSpacing(px(6))
            again = Btn(row, '重选', height=28, size=12.5, radius=7, pad=9, icon='refresh', icon_size=14, bold=False)
            again.setObjectName('objectMask_reselect')
            again.setAccessibleName('重选')
            again.setToolTip('在这一帧重新框选或重画这个蒙版；左键加选、右键减选不用按这里')
            again.clicked.connect(lambda checked=False: self.reselect())
            acts.addWidget(again)
            acts.addWidget(eye)
            acts.addWidget(trash)
            acts.addStretch(1)
            middle.addLayout(acts)
            line.addLayout(middle, 1)
        else:
            middle.addStretch(1)
            middle.addWidget(title)
            detail = _label(row, ('只是选区' if mask.use == 'none' else USE_TITLES.get(mask.use, mask.use)) + ' · ' + words,
                            'maskRowDetail')
            middle.addWidget(detail)
            middle.addStretch(1)
            line.addLayout(middle, 1)
            follow = Btn(row, '追踪', 'soft', icon='target', icon_size=16)
            follow.setObjectName('maskFollow')
            follow.setToolTip('选中这个蒙版并从当前帧往两边追踪')
            follow.clicked.connect(lambda checked=False, key=mask.id: (controller.select(key), controller.track('both')))
            follow.setVisible(not controller.on_still())
            line.addWidget(follow, 0, Qt.AlignVCenter)
            line.addWidget(eye, 0, Qt.AlignVCenter)
            trash.hide()                                     # the draft keeps deleting to the chosen card
            row.follow = follow
        slot = QVBoxLayout()
        slot.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(slot)
        row.mask, row.mask_id, row.eye, row.trash, row.thumb, row.slot = mask, mask.id, eye, trash, thumb, slot
        row.reselect = again
        row.installEventFilter(self)
        thumb.installEventFilter(self)
        thumb.mask_id = mask.id
        return row

    def eventFilter(self, watched, event):
        if isinstance(watched, LineSlider) and watched.isSliderDown():
            escape = event.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) and event.key() == Qt.Key_Escape
            if escape or event.type() in (QEvent.FocusOut, QEvent.WindowDeactivate, QEvent.Hide, QEvent.UngrabMouse):
                canvas = self.parent_controller.canvas
                if canvas and canvas.edge_source:
                    if event.type() != QEvent.ShortcutOverride:
                        canvas.cancel_edge()
                    if escape:
                        event.accept()
                        return True
        if event.type() == QEvent.MouseButtonPress and getattr(watched, 'mask_id', None):
            self.parent_controller.select(watched.mask_id)
            return True
        return super().eventFilter(watched, event)

    def _reflect_rows(self, masks, selected, busy):
        controller = self.parent_controller
        hidden = controller.scene.hidden_masks
        chosen = selected.id if selected else None
        signature = (chosen, controller.tint, controller.on_still(), tuple(
            (mask.id, mask.use, len(mask.keys), mask.keys[0].ms if mask.keys else 0,
             mask.keys[-1].ms if mask.keys else 0, mask.id in hidden) for mask in masks))
        if signature != self._rows_signature:
            self._rows_signature = signature
            # The editor outlives the cards it sits in.
            self.actions.setParent(self)
            self.actions.hide()
            self.controls['reselect'] = self._reselect_spare
            while self.list_box.count():
                widget = self.list_box.takeAt(0).widget()
                if widget is not None:
                    widget.hide()
                    widget.deleteLater()
            self.mask_rows = {}
            for number, mask in enumerate(masks, 1):
                row = self._row(mask, number, mask.id == chosen)
                self.list_box.addWidget(row)
                self.mask_rows[mask.id] = row
                if row.reselect is not None:
                    self.controls['reselect'] = row.reselect
                    def attach(card=row):
                        if self.mask_rows.get(card.mask_id) is card:
                            card.slot.addWidget(self.actions)
                            self.actions.show()
                    if getattr(controller, '_postpone_previews', False):
                        # Let the just-published selection reach the player
                        # before reparenting the entire tabbed inspector.
                        QTimer.singleShot(0, row, attach)
                    else:
                        attach()
            if not getattr(controller, '_postpone_previews', False):
                self._paint_rows()
        for row in self.mask_rows.values():
            row.trash.setEnabled(not busy)
            if getattr(row, 'follow', None) is not None:
                row.follow.setEnabled(not busy)

    def _paint_rows(self):
        previews, controller = self._previews, self.parent_controller
        ratio = self.devicePixelRatioF()
        for row in self.mask_rows.values():
            image = focus = None
            if previews is not None:
                image = previews.image(row.mask, row.mask.use, TINTS.get(controller.tint))
                focus = previews.focus(row.mask)             # the card shows the object, not the whole frame
            row.thumb.setPixmap(rounded_pixmap(image, row.thumb.size(), px(10) if row.chosen else px(8), ratio, focus))

    def set_previews(self, previews):
        """Pictures of the paused frame: the mask cards and the use rows."""
        self._previews = previews
        controller = self.parent_controller
        mask = controller.current()
        shown = previews is not None and mask is not None
        for use, tile in self.tiles.items():
            tile.set_picture(previews.image(mask, use) if shown else None, previews.focus(mask, use) if shown else None)
        # The masks themselves may be newer than the cards (a use just changed).
        current = {mask.id: mask for mask in controller.masks()}
        for row in self.mask_rows.values():
            row.mask = current.get(row.mask_id, row.mask)
        self._paint_rows()

    # ---- state
    def reflect_head(self, busy=None):
        """The state chip, the waiting line and the card of a box that is still waiting."""
        controller = self.parent_controller
        busy = controller.tracking is not None if busy is None else busy
        note = controller.wait_note()
        loading = controller._warming and not controller.engine_loaded()
        if busy:
            words, tone = '追踪中', 'g'
        elif note is not None:
            words, tone = '正在选取', 'y'
        elif controller.target is None:
            words, tone = '没有可编辑的片段', 'plain'
        elif loading:
            words, tone = '模型载入中', 'y'
        else:
            words, tone = '可以操作', 'good'
        if (self.state_chip.text(), self.state_chip.tone_name) != (words, tone):
            self.state_chip.setText(words)
            self.state_chip.set_tone(tone, dot=tone != 'plain')
        # One line says what is being waited for (the draft's yellow / blue line).
        line = None
        if note and controller.canvas.waiting_box:
            line = ('正在读取这一帧…', ' 可以先拖框，读好后自动处理', 'b')
        elif loading:
            waited = monotonic() - controller._wait_since if note and controller._wait_since else None
            line = ('正在载入模型' + (f'，已等 {waited:.0f} 秒' if waited is not None else '，约十几秒'), ' · 可以先拖框', 'y')
        elif note:
            line = (note, '', 'y')
        self.banner.setVisible(line is not None)
        if line is not None:
            self.banner.set_words(*line)
            self.banner.setToolTip(note or '')
        waiting = note is not None and controller.current() is None
        self.pending.setVisible(waiting)
        if waiting:
            self.pending_text.setText('<b>已收到你的框</b>，' + ('模型一载入就自动选取，不用重框。' if loading else '正在选取。'))
        if (line is not None or waiting) and not self._turn.isActive():
            self._turn.start()

    def _reflect_tracking(self, masks, selected):
        controller = self.parent_controller
        target = controller.target
        span = live = None
        absent = ()
        busy = controller.tracking is not None
        if selected and target is not None:
            low, high = controller.track_bounds(selected)
            if busy and controller.track_span:
                first, last, live = controller.track_span
            else:
                first, last = selected.keys[0].ms, selected.keys[-1].ms
            span = (low, high, max(low, first), min(high, max(first, last)))
            from .object_mask_ui import absent_spans, clock
            absent = absent_spans(selected)
            self.track_start.setText(clock(0))
            self.track_end.setText(clock(high-low))
        self.track_bar.set_span(span, live, absent)
        text = ''
        if span and span[3] > span[2] and target is not None:
            ends = [source_to_project(target[1], stamp) for stamp in span[2:]]
            if None not in ends:
                text = tracking_range_text(*ends)
        self.track_range = text
        self.track_bar.setToolTip('已有轮廓：' + text if text else '还没有追踪出来的轮廓')
        self.keys_summary.setText(f'轮廓 {len(selected.keys)} 个' if selected else '')
        self.target_label.setVisible(target is None)
        self.target_label.setText('' if target is not None else '把播放头停在要处理的视频片段上，再选对象。')
        # The ring: running, looking for an object that left, or what the last run came to.
        info = controller.track_info() if busy else None
        summary = controller.track_summary if not busy and selected is not None else None
        if summary is not None and summary.get('mask') != selected.id:
            summary = None
        shown = info or summary
        self.state_card.setVisible(shown is not None)
        if shown is not None:
            self.state_card.set_state(shown['tone'], shown.get('percent'), shown['title'], shown['detail'])
        looking = info is not None and info['tone'] == 'absent'
        self.controls['pause'].setVisible(info is not None)
        self.controls['pause'].setText('暂停' if looking else '暂停追踪，手动修一下')
        self.controls['stop_here'].setVisible(looking)
        self.state_card.button_row.setVisible(info is not None)
        self.done_row.setVisible(summary is not None)
        tracked = bool(selected and len(selected.keys) > 1)
        self.follow_jump.setVisible(tracked and info is None)
        self.motion_box.setVisible(tracked)
        self.controls['track_again'].setVisible(summary is not None)
        # While it runs, and right after, the page is only this (the draft's ⑧ ⑨ ⑩).
        for widget in (self.split, self.sides, self.step_bar, self.ends):
            widget.setVisible(shown is None)
        row = self.mask_rows.get(selected.id) if selected else None
        if row is not None:
            row.set_tone('absent' if looking else None)
        if looking and not self._turn.isActive():
            self._turn.start()
        return shown is None

    def _reflect_editor(self, selected, defaults, busy):
        """The chosen mask's three pages; which one shows is kept until another mask is chosen."""
        use = selected.use if selected else 'none'
        chosen, cutout = selected is not None, use == 'cutout'
        key = selected.id if selected else None
        still = self.parent_controller.on_still()
        if key != self._tab_for:
            self._tab_for = key
            # A cut-out layer opens on 用途: that is where 「只看抠出层」 and 「字幕在它后面」 are.
            self.set_tab('use' if cutout or still else 'track')
            if key is not None:
                # The card gets its place, and the page its length, over the next few turns of the
                # event loop: follow it for a moment, then leave the scrolling to the user.
                self._reveal_until = monotonic() + .8
                QTimer.singleShot(0, self._reveal)
        # A freeze frame is one picture: its contour holds for the whole clip, so 追踪 has nothing to do.
        self.tabs['track'].setVisible(not still)
        if still and self.tab == 'track':
            self.set_tab('use')
        self.idle_hint.setVisible(not chosen and not self.pending.isVisible())
        self.tabs['use'].setText('用途' if use == 'none' else '用途 · ' + USE_SHORT.get(use, use))
        # The draft's 用途 page has no sentence above the rows; one appears only for what is unusual.
        self.use_note.setText(('静止帧：这个轮廓在整个片段里都有效，不用追踪。' if still else '') + (
                              '只显示蒙版内的画面。关闭独显即可查看合成。' if cutout else
                              '现在只是选区，画面还没变。点一个才生效，再点一次取消。' if use == 'none' else
                              '点另一个可以换；再点一次当前的就取消，回到只是选区。'))
        self.use_note.setVisible(still or cutout)
        self.slider_rows['strength'].setVisible(use in ('mosaic', 'blur'))
        self.slider_rows['strength'].caption.setText('模糊强度' if use == 'blur' else '打码强度')

    def reflect_engine(self):
        controller = self.parent_controller
        from ..i18n import tr
        label = controller.engine_label()
        self.engine_badge.setText(label)
        self.engine_badge.set_short(controller.engine_label(short=True))
        self.engine_badge.setToolTip(controller.engine_words())
        if hasattr(self, 'engine_line'):
            from ..media.sam2_preheat import STATES
            state, known = controller.engine_state(), controller.model_selects()
            self.engine_line.setText('SAM 2.1 · ' + str(tr(STATES[state])) if known or state == 'ready' else label)
            self.engine_line.setToolTip(controller.engine_words())
            self.controls['load'].setVisible(known and state != 'ready')
            self.controls['load'].setEnabled(state != 'loading')
            self.controls['unload'].setVisible(state == 'ready')

    def reflect(self, masks, selected, defaults, busy):
        controller = self.parent_controller
        self.reflect_engine()
        self.reflect_head(busy)
        self.engine_offer.offer(controller._engine_status())
        options = [(mask.id, f'蒙版 {index+1}') for index, mask in enumerate(masks)]
        if [self.selector.itemData(index) for index in range(self.selector.count())] != [None, *(key for key, _ in options)]:
            self.selector.blockSignals(True)
            self.selector.clear()
            self.selector.addItem('新蒙版', None)
            for key, text in options:
                self.selector.addItem(text, key)
            self.selector.blockSignals(False)
        self.selector.blockSignals(True)
        self.selector.setCurrentIndex(max(0, self.selector.findData(selected.id) if selected else 0))
        self.selector.blockSignals(False)
        for field in ('strength', 'feather', 'expand', 'edge', 'invert'):
            value = getattr(selected, field) if selected else defaults.get(field, 32)
            widgets = [self.controls[field]]
            if field in self.sliders and not self.sliders[field].isSliderDown():
                widgets.append(self.sliders[field])
            for widget in widgets:
                widget.blockSignals(True)
                widget.setChecked(value) if field == 'invert' else widget.setValue(int(value))
                widget.blockSignals(False)
                widget.update()
            glyph = getattr(self.slider_rows.get(field), 'glyph', None)
            if glyph is not None and not self.sliders[field].isSliderDown():
                glyph.set_value(int(value))                  # the values above were set without signals
        self._reflect_rows(masks, selected, busy)
        idle = self._reflect_tracking(masks, selected)
        self._reflect_editor(selected, defaults, busy)
        for field in ('start_ms', 'end_ms'):
            widget = self.controls[field]
            widget.blockSignals(True)
            widget.setValue(getattr(selected, field) if selected else 0)
            widget.blockSignals(False)
            widget.setEnabled(bool(selected) and not busy)
        use = selected.use if selected else defaults['use']
        cutout = selected is not None and selected.use == 'cutout'
        adjustment = controller.on_adjustment()
        self.controls['adjust'].setVisible(adjustment)
        self.controls['new'].setVisible(selected is not None)
        self.controls['new'].setEnabled(not busy)
        self.controls['choose_color'].setVisible(use == 'replace')
        self.controls['choose_color'].setEnabled(not busy)
        self.controls['above_text'].setVisible(cutout)
        self.controls['above_text'].setEnabled(not busy)
        self.controls['above_text'].setChecked(cutout and selected.above_text)
        self.controls['solo_cutout'].setVisible(cutout)
        self.controls['solo_cutout'].setChecked(bool(cutout and controller.target is not None
                                                     and controller.scene.solo_clip == controller.target[1].id))
        self.controls['choose_color'].set_colour(selected.replacement_color if selected else defaults['replacement_color'])
        self.use_extras.setVisible(cutout)
        for name in USES:
            self.controls[name].setChecked(name == use)
            self.controls[name].setEnabled(not cutout and not busy and (not adjustment or name in ('adjust', 'blur', 'mosaic')))
        for name in TINTS:
            self.controls['tint_'+name].setChecked(controller.tint == name)
        if not self.controls[controller.tool].isChecked():
            self.controls[controller.tool].setChecked(True)
        from ..media import sam2_engine
        self.light_download.setVisible(idle and controller._engine_status() == 'ready' and not sam2_engine.light_file_present())
        self.light_download.setEnabled(not busy and not getattr(controller.page, '_sam2_setup_active', False))
        self.step_bar.setEnabled(not busy)
        self.step_box.setEnabled(not busy)
        self.controls['unload'].setVisible(controller.engine_loaded())
        self.controls['unload'].setEnabled(not busy and controller.seg_job is None)
        self.motion_box.setEnabled(not busy)
        self.controls['apply_fixed'].setVisible(not adjustment and bool(selected))
        self.controls['apply_fixed'].setEnabled(not busy)
        self.controls['apply_fixed'].setText('取消抠图效果' if cutout else '应用蒙版')
        self.controls['extract'].setEnabled(bool(selected) and not cutout and not busy and not adjustment)
        for key in (*DIRECTIONS, 'track_menu', 'delete', 'positive', 'negative', 'reselect'):
            self.controls[key].setEnabled(bool(selected) and not busy)
        if self._previews is not None and not getattr(controller, '_postpone_previews', False):
            self.set_previews(self._previews)


# ---------------------------------------------------------------- the tools on the picture
DRAFT_PICTURE = 880                                          # how wide the draft drew the picture


def dock_scale(width):
    """How large the tools on a picture ``width`` wide are drawn.  The draft drew them on a picture
    880 wide; they keep that proportion (in steps, so a small resize does not rebuild them) between
    a floor that stays readable and a ceiling that leaves the picture visible."""
    return min(1.25, max(.85, round(width / DRAFT_PICTURE * 20) / 20))


def _stale(layout):
    """Forget the sizes a layout remembers, the nested ones too.  Qt does that itself when a
    window is laid out, but the dock is never shown, so a label whose words changed would keep
    the room of its old words."""
    for index in range(layout.count()):
        item = layout.itemAt(index)
        if item.layout() is not None:
            _stale(item.layout())
        else:
            item.invalidate()
    layout.invalidate()


class Island(QWidget):
    """One piece of the dock: a dark bar, a card (the bubble, the progress pill), or nothing at
    all (the corner, whose buttons are each their own dark pill)."""

    def __init__(self, parent, look='dark', radius=12, scale=1.):
        super().__init__(parent)
        self.look, self.radius, self.scale = look, radius, scale

    def paintEvent(self, event):
        if self.look == 'none':
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if self.look == 'card':
            ground = QColor(pal().card)
            ground.setAlpha(250)
            painter.setPen(QPen(QColor(pal().bd), 1))
            painter.setBrush(ground)
        else:
            painter.setPen(Qt.NoPen)
            painter.setBrush(kit.DarkPal.bar)
        radius = min(px(self.radius, self.scale), box.height()/2)
        painter.drawRoundedRect(box, radius, radius)
        painter.end()


class UseTool(Btn):
    """One use of the mask on the picture's panel: an icon with its word under it. Chosen, the tile fills with
    the theme's soft accent, gets an edge and a small tick, so it is told apart without reading."""

    def __init__(self, parent, text, icon, scale):
        super().__init__(parent, text, 'bare', height=46, size=11.5, radius=9, pad=2, icon=icon, icon_size=19, scale=scale)
        self.setCheckable(True)

    def sizeHint(self):
        words = QFontMetricsF(kit.font_px(self.font(), self.text_px*self.scale, True)).horizontalAdvance(self.text())
        return QSize(round(max(words, self.p(self.icon_size))) + 2*self.p(self.pad), self.p(self.h))

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        box = QRectF(self.rect()).adjusted(.75, .75, -.75, -.75)
        radius, chosen = self.p(self.radius), self.isChecked()
        if chosen:
            painter.setPen(QPen(QColor(c.g), 1.3))
            painter.setBrush(QColor(c.gs))
            painter.drawRoundedRect(box, radius, radius)
        elif self.hot or self.underMouse() or self.isDown():
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.tone).darker(106) if self.isDown() and c.light else QColor(c.tone))
            painter.drawRoundedRect(box, radius, radius)
        ink = QColor(c.gd if chosen else c.tx if self.hot or self.underMouse() else c.tx2)
        size = self.p(self.icon_size)
        font = kit.font_px(self.font(), self.text_px*self.scale, chosen)
        painter.setFont(font)
        line = QFontMetricsF(font).height()
        top = box.top() + (box.height() - size - self.p(2) - line)/2
        kit.draw_icon(painter, self.icon_name, box.center().x()-size/2, top, size, ink)
        painter.setPen(ink)
        painter.drawText(QRectF(self.rect().left(), top+size+self.p(2), self.width(), line), Qt.AlignCenter, self.text())
        if chosen:
            mark = self.p(12)
            spot = QRectF(box.right()-mark*.72, box.top()-mark*.02, mark*.78, mark*.78)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(c.g))
            painter.drawEllipse(spot)
            kit.draw_icon(painter, 'check', spot.x()+spot.width()*.14, spot.y()+spot.height()*.14, spot.width()*.72, c.on_g, 3.4)
        painter.end()


class CanvasDock(QWidget):
    """The tools on the picture (draft C), rendered into the native guide layer.

    The shapes and the way out along the top; next to the chosen object a bubble with 追踪整段 and
    the uses; while tracking a ring that follows the object and a bar along the bottom. None of it
    can be an ordinary widget -- the player's surface covers Qt painting, and a separate window
    flashes outside the main one -- so this widget is never shown: the mask canvas renders it into
    the guide layer and asks it which button a point is on.
    """

    BUBBLE_USES = ('mosaic', 'blur', 'grade', 'cover', 'replace', 'foreground', 'cutout')
    USE_ICONS = dict(mosaic='mosaic', blur='blur', grade='grade', cover='cover', replace='palette', foreground='behind',
                     cutout='cutout')
    RESULT_SECONDS = 5.

    def __init__(self, canvas, controller):
        super().__init__(canvas)
        self.hide()
        self.controller = controller
        self.setObjectName('maskDock')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.scale = 1.
        self.hot = None
        self.fits = False
        self.hint_text = ''
        self.sides_open = False
        # 2026-12-23: folded, the panel keeps its head and the main actions. None: it folds by itself where
        # the whole of it would lie on the object or not fit; the chevron decides otherwise.
        self.folded, self.folded_now = None, False
        self._result = None             # (status text before a click here, until when its outcome is shown)
        self.compact = False
        self.arrow = None
        self._state = None
        # The bubble can be dragged away from the object; it goes back when another mask is chosen.
        self.offset, self._offset_for = QPoint(), None
        self.avoid = None
        self.bubble_home = QPoint()
        self.buttons, self.islands = {}, {}
        self._build()

    def _build(self):
        """Make the pieces at ``self.scale`` (again when the picture's width asks for another)."""
        controller = self.controller
        for frame in self.islands.values():
            frame.hide()
            frame.setParent(None)
            frame.deleteLater()
        DS = self.scale
        c = self._colours = pal()
        self.setStyleSheet(f'''
            QWidget#maskDock QLabel {{ background: transparent; border: none; color: {c.tx}; }}
            QWidget#maskDock QLabel#dockTitle {{ font-weight: 700; font-size: {px(14.5, DS)}px; }}
            QWidget#maskDock QLabel#dockTone {{ color: {c.b_text}; font-weight: 700; font-size: {px(14.5, DS)}px; }}
            QWidget#maskDock QLabel#dockDetail {{ color: {c.tx2}; font-size: {px(12, DS)}px; }}
            QWidget#maskDock QLabel#dockCaption {{ color: {c.tx3}; font-size: {px(11.5, DS)}px; }}
            QWidget#maskDock QLabel#dockClock {{ color: #e9e6df; font-size: {px(12, DS)}px; font-family: {MONO_FONT}; }}
        ''')
        self.buttons, self.islands = {}, {}
        self.hot = None
        from .object_mask_tool import SHAPE_NAMES, SHAPES

        def d(value):
            return px(value, DS)

        def island(name, look='dark', radius=12, direction=QHBoxLayout, margins=(4, 4, 4, 4), spacing=2):
            frame = Island(self, look, radius, DS)
            frame.setObjectName('maskDock_' + name)
            box = direction(frame)
            box.setContentsMargins(*(d(value) if value else 0 for value in margins))
            box.setSpacing(d(spacing) if spacing else 0)
            self.islands[name] = frame
            return frame, box

        def add(place, key, button, action, tip='', stretch=0):
            button.setObjectName('maskDock_' + key)
            button.setToolTip(tip)
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda checked=False, action=action: action())
            if place is not None:
                place.addWidget(button, stretch)
            self.buttons[key] = button
            return button

        def label(parent, text='', name=''):
            widget = QLabel(text, parent)
            if name:
                widget.setObjectName(name)
            return widget

        # ---- the shapes, along the top
        frame, box = island('shapes')
        icons = dict(box='ai', rect='rect', ellipse='ellipse', pen='pen')
        for shape in SHAPES:
            button = Btn(frame, 'AI 框选' if shape == 'box' else SHAPE_NAMES[shape], 'ondark', height=34, size=13, radius=9,
                         pad=11, icon=icons.get(shape), icon_size=16, on_kind='white', scale=DS)
            button.setCheckable(True)
            add(box, 'shape_' + shape, button, lambda shape=shape: controller.set_tool(shape), 'Alt 切换下一种形状')
        # ---- undo, a freeze frame, another mask, and the way out: each its own pill
        frame, box = island('corner', 'none', margins=(0, 0, 0, 0), spacing=6)
        add(box, 'undo', Btn(frame, '', 'dark', height=42, radius=11, pad=12, icon='undo', icon_size=18, scale=DS),
            controller.page.undo_stack.undo, '撤销（Ctrl+Z）')
        add(box, 'freeze', Btn(frame, '静止帧', 'dark', height=42, radius=11, pad=13, icon='snow', icon_size=16, bold=False,
                               scale=DS), controller.freeze,
            '有选区时抠出透明静态图片，否则定住整帧。拖片段边缘可延长（Ctrl+Shift+K）')
        add(box, 'new', Btn(frame, '新蒙版', 'dark', height=42, radius=11, pad=13, icon='plus', icon_size=16, bold=False,
                            scale=DS), controller.new_mask, '放开当前蒙版，下一次拖框画新的（Esc 也可以）')
        add(box, 'done', Btn(frame, '完成', 'white', height=42, size=15.5, radius=11, pad=17, icon='check', icon_size=19,
                             icon_width=2.4, scale=DS), lambda: controller.page.object_mask_button.setChecked(False),
            '退出对象蒙版工具（Esc）')

        # ---- the panel next to the chosen object (2026-12-23): its name and state; what is mostly wanted, in
        # one row with one coloured button; the uses as icon tools; the rest in quiet words.
        frame, box = island('bubble', 'card', 15, QVBoxLayout, (11, 10, 11, 10), 8)
        frame.setFixedWidth(d(286))
        head = QHBoxLayout()
        head.setSpacing(d(5))
        self.dot = kit.Dot(frame, 10, scale=DS)
        head.addWidget(self.dot)
        head.addSpacing(d(2))
        self.name = label(frame, name='dockTitle')
        head.addWidget(self.name)
        head.addSpacing(d(2))
        self.chip = Chip(frame, '', 'plain', scale=DS)
        head.addWidget(self.chip)
        head.addStretch(1)
        for key, icon, action, tip, tint in (
                ('reselect', 'refresh', lambda: controller.panel.reselect(), '重新选取：在这一帧重新框选这个蒙版', None),
                ('eye', 'eye', self._eye, '在预览里暂时隐藏 / 显示这个蒙版', None),
                ('fold', 'up', self._toggle_fold, '收起用途，只留常用的几个 / 展开', None),
                ('trash', 'trash', controller.delete, '删除这个蒙版（可撤销）', c.r)):
            if key == 'trash':                      # set apart from what is pressed often
                head.addSpacing(d(9))
            add(head, key, Btn(frame, '', 'bare', height=26, radius=8, pad=0, icon=icon, icon_size=16, fixed_width=26,
                               icon_colour=tint, scale=DS), action, tip)
        box.addLayout(head)
        actions = QHBoxLayout()
        actions.setSpacing(d(6))
        add(actions, 'static', _wide(Btn(frame, '抠为图片', 'pri', height=36, size=13, pad=4, scale=DS)),
            controller.freeze_selection, '把选中的对象抠成透明的静态图片，放到新轨道；拖动片段边缘可延长', 10)
        add(actions, 'bake', _wide(Btn(frame, '固化为透明图片', 'pri', height=36, size=13, pad=4, scale=DS)),
            lambda: controller.freeze_selection(bake=True), '写入透明度并加入素材库，撤销可恢复蒙版', 10)
        add(actions, 'fixed', _wide(Btn(frame, '应用蒙版', 'tone', height=36, size=13, pad=4, scale=DS)),
            controller.apply_fixed, '在原片段固定当前轮廓，视频照常播放。可在「边缘」设置生效时间', 9)
        track = QHBoxLayout()
        track.setSpacing(0)
        add(track, 'track', _wide(Btn(frame, '动态追踪', 'tone', height=36, size=13, pad=4, corners='left', scale=DS)),
            lambda: controller.track('both'), '从这一帧往前后两边追踪，写成轮廓关键帧', 1)
        add(track, 'track_more', Btn(frame, '', 'tone', height=36, icon='down', icon_size=14, corners='right',
                                     divider=True, fixed_width=24, pad=0, scale=DS), self._toggle_sides, '只往一边追')
        actions.addLayout(track, 12)
        box.addLayout(actions)
        row = QHBoxLayout()
        row.setSpacing(d(6))
        for direction, words, before, after in (('backward', '只往开头追', 'tb', None), ('forward', '只往结尾追', None, 'tf')):
            add(row, 'track_' + direction, _wide(Btn(frame, words, 'tone', height=32, size=12.5, icon=before, icon_after=after,
                                                      icon_size=11, pad=4, bold=False, scale=DS)),
                lambda direction=direction: controller.track(direction), DIRECTIONS[direction], 1)
        box.addLayout(row)
        self.use_caption = label(frame, name='dockCaption')
        box.addWidget(self.use_caption)
        tools = QHBoxLayout()
        tools.setSpacing(d(2))
        for use in self.BUBBLE_USES:
            if use == 'cutout':
                continue
            button = _wide(UseTool(frame, USE_SHORT[use], self.USE_ICONS[use], DS))
            add(tools, 'use_' + use, button, lambda use=use: self._use(use), f'{USE_TITLES.get(use, use)}：{USE_HINTS[use]}。再点一次取消', 1)
        box.addLayout(tools)
        rest = QHBoxLayout()
        rest.setSpacing(d(4))
        add(rest, 'png', Btn(frame, '导出 PNG', 'ghost', height=28, size=12.5, radius=8, pad=7, icon='download', icon_size=15,
                             gap=4, scale=DS), controller.export_object, '导出透明 PNG，可选原画布尺寸或裁剪到对象边界')
        add(rest, 'range', Btn(frame, '范围与边缘', 'ghost', height=28, size=12.5, radius=8, pad=7, icon='sliders', icon_size=15,
                               gap=4, scale=DS), self._open_range, '在右边设置追踪和生效的时间、羽化、扩张')
        rest.addStretch(1)
        box.addLayout(rest)
        # A line of its own, there once the object is tracked: beside the two above, all three lost words
        # (「抠出到新…」), in every language and at every size.
        button = _wide(Btn(frame, '抠出到新轨道', 'tone', height=30, size=12.5, radius=8, pad=4, icon='cutout', icon_size=15, gap=4,
                           scale=DS))
        add(box, 'use_cutout', button, lambda: self._use('cutout'), USE_TITLES['cutout'] + '：' + USE_HINTS['cutout'])

        # ---- tracking: a ring that stays with the object
        frame, box = island('progress', 'card', 28, margins=(7, 6, 8, 6), spacing=10)
        self.ring = Ring(frame, 44, 5, 12, DS)
        box.addWidget(self.ring)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.run_title = label(frame, name='dockTitle')
        self.run_title.setTextFormat(Qt.RichText)
        self.run_detail = label(frame, name='dockDetail')
        words.addWidget(self.run_title)
        words.addWidget(self.run_detail)
        box.addLayout(words)
        add(box, 'pause', Btn(frame, '', 'warn', height=42, radius=21, pad=0, icon='pause', icon_size=20, fixed_width=42,
                              scale=DS), controller.pause, '停下追踪，保留已经追到的帧')
        # ---- the object is out of view: said at the top, where it does not sit on anything
        frame, box = island('absent', 'card', 28, margins=(7, 6, 8, 6), spacing=10)
        self.lens = Ring(frame, 44, 5, 12, DS)
        self.lens.set_state('absent')
        box.addWidget(self.lens)
        words = QVBoxLayout()
        words.setSpacing(0)
        self.absent_title = label(frame, '目标不在画面，继续往后找…', 'dockTone')
        self.absent_detail = label(frame, name='dockDetail')
        words.addWidget(self.absent_title)
        words.addWidget(self.absent_detail)
        box.addLayout(words)
        add(box, 'stop', Btn(frame, '停在这里', height=40, radius=20, pad=14, scale=DS), controller.stop_here,
            '不再往后找，保留已经追到的轮廓')
        # ---- how far tracking has got, along the bottom
        frame, box = island('strip', 'dark', 10, margins=(12, 0, 12, 0), spacing=10)
        frame.setFixedHeight(d(36))
        self.strip_now = label(frame, name='dockClock')
        box.addWidget(self.strip_now)
        self.strip_bar = TrackSpanBar(frame, dark=True)
        box.addWidget(self.strip_bar, 1)
        self.strip_end = label(frame, name='dockClock')
        box.addWidget(self.strip_end)
        # ---- one line of help
        self.hint = kit.HintPill(self, DS)
        self.hint.setObjectName('maskDock_hint')
        self.islands['hint'] = self.hint
        for frame in self.islands.values():
            frame.hide()

    # ---- actions that need the dock
    def _use(self, use):
        if use == 'cutout':
            self.controller.extract()
        else:
            self.controller.choose_use(use)

    def _eye(self):
        controller = self.controller
        mask = controller.current()
        if mask is not None:
            controller.set_hidden(mask.id, mask.id not in controller.scene.hidden_masks)

    def _toggle_sides(self):
        self.sides_open = not self.sides_open
        self.controller.defer_paint()

    def _toggle_fold(self):
        self.folded = not self.folded_now
        self.controller.defer_paint()

    def _open_range(self):
        controller = self.controller
        show = getattr(controller.page, 'show_tool_panel', None)
        if callable(show):
            show('mask')
        controller.panel.set_tab('edge')
        QTimer.singleShot(0, controller.panel, controller.panel._reveal)

    def pressed(self, key):
        """A button of the panel was clicked: what comes of it is said on the picture too, not only on the right."""
        if self.controller.panel is not None and key not in ('eye', 'fold', 'track_more', 'trash'):
            self._result = (self.controller.panel.status.text(), monotonic() + self.RESULT_SECONDS)
            QTimer.singleShot(int(self.RESULT_SECONDS*1000)+60, self, self.controller.defer_paint)

    def result_words(self):
        if self._result is None:
            return ''
        before, until = self._result
        if monotonic() > until:
            self._result = None
            return ''
        now = self.controller.panel.status.text()
        return now if now != before else ''

    def tip_at(self, pos):
        """The tooltip of the button under ``pos``; the canvas shows it, since nothing here is a real widget."""
        button = self.button_at(pos)
        return (button.toolTip(), self.rect_of(next(key for key, item in self.buttons.items() if item is button))) if button else ('', QRect())

    def signature(self):
        """What the picture of the dock depends on besides the masks themselves."""
        return (self.parentWidget().bubble_hidden(), self.avoid, self.offset.x(), self.offset.y(),
                self.sides_open, self.folded, self.result_words(), self.run_title.text(), self.run_detail.text(),
                self.absent_detail.text(), self.strip_now.text(), self.compact)

    # ---- state
    def reflect(self, mask, tool, busy):
        self._state = (mask, tool, busy)
        c = self.controller
        shape = tool if tool in ('box', 'rect', 'ellipse', 'pen') else 'box'
        info = c.track_info() if busy else None
        looking = info is not None and info['tone'] == 'absent'
        chosen = mask is not None
        active = chosen and c.frame is not None and mask.active_at(c.frame.ms)
        if not chosen:
            words = {'box': '拖框或点选对象', 'rect': '拖出矩形', 'ellipse': '拖出椭圆',
                     'pen': '点击落锚，双击闭合'}[shape] + ' · Alt 换形状 · Esc 退出'
        elif busy:
            words = ''
        elif not active:
            words = c.mode_label()[0]
        else:
            words = ('点击落锚 · 双击闭合 · 轻按 Alt 换形状 · Esc 退出' if shape == 'pen' else
                     '拖框重画 · Shift 加选 · Alt 减选 · 轻按 Alt 换形状 · Esc 退出')
        if not busy:
            words = self.result_words() or words
        self.hint_text = words
        for name in ('box', 'rect', 'ellipse', 'pen'):
            button = self.buttons['shape_' + name]
            button.setChecked(name == shape)
            button.setEnabled(not busy)
        self.buttons['undo'].setEnabled(not busy and c.page.undo_stack.canUndo())
        self.buttons['new'].setVisible(chosen and not busy)
        still = c.on_still()
        self.buttons['freeze'].setVisible(c.target is not None and not still and not busy)
        if (mask.id if chosen else None) != self._offset_for:
            self._offset_for, self.offset, self.sides_open = (mask.id if chosen else None), QPoint(), False
            if self.folded is False:                # opened for that object only; folded stays folded
                self.folded = None
        # While it tracks the picture is left alone, as in the draft: only the ring and the bar.
        self.islands['shapes'].setVisible(not busy)
        self.islands['corner'].setVisible(not busy)
        self.islands['bubble'].setVisible(chosen and not busy and not self.parentWidget().bubble_hidden())
        self.islands['progress'].setVisible(info is not None and not looking)
        self.islands['absent'].setVisible(looking)
        self.islands['strip'].setVisible(busy)
        self.islands['hint'].setVisible(bool(words))
        if chosen and not busy:
            masks = c.masks()
            number = next((index for index, item in enumerate(masks, 1) if item.id == mask.id), 1)
            self.name.setText(f'蒙版 {number}')
            self.dot.set_colour(QColor(*(TINTS.get(c.tint) or (240, 101, 151))))
            seconds = tracked_seconds(mask)
            self.chip.setText('静止帧' if still else f'已追 {seconds:.1f} 秒' if seconds else '还没追踪')
            hidden = mask.id in c.scene.hidden_masks
            self.buttons['eye'].set_icon('eyeoff' if hidden else 'eye')
            adjustment = c.on_adjustment()
            cutout = mask.use == 'cutout'
            from ..timeline.freeze_frame import is_freeze
            can_bake = cutout and still and is_freeze(c.target[2]) and len(mask.keys) == 1
            self.buttons['static'].setVisible(not adjustment and not can_bake)
            self.buttons['bake'].setVisible(can_bake)
            self.buttons['fixed'].setVisible(not adjustment and not cutout)
            self._kinds = dict(adjustment=adjustment, cutout=cutout, tracked=len(mask.keys) > 1 and not still)
            for use in self.BUBBLE_USES:
                button = self.buttons['use_' + use]
                button.setChecked(use != 'cutout' and mask.use == use)
                button.setEnabled(not cutout)
            for direction in ('backward', 'forward'):
                self.buttons['track_' + direction].setVisible(self.sides_open and not still)
            self.buttons['track'].setVisible(not still)
            self.buttons['track_more'].setVisible(not still)
            self.buttons['track_more'].set_icon('up' if self.sides_open else 'down')
            self.use_caption.setText('此层只显示蒙版内的画面')
            self._show_folded(bool(self.folded))
        if info is not None:
            self.ring.set_state('run', info.get('percent'))
            lead, _, pace = info['short'].partition(' · ')
            self.run_title.setText(f'{lead} · <span style="color: {pal().gd};">{pace}</span>' if pace else lead)
            self.run_detail.setText(info['short_detail'])
            self.absent_detail.setText(info['short_detail'])
            low, high, first, last, live, absent = info['bar']
            self.strip_bar.set_span((low, high, first, last), live, absent)
            self.strip_now.setText(info['now'])
            self.strip_end.setText(info['end'])

    def _show_folded(self, folded):
        """The head and the main actions alone, or with the uses and the rest below them."""
        self.folded_now = folded
        adjustment, cutout, tracked = (self._kinds[key] for key in ('adjustment', 'cutout', 'tracked'))
        for use in self.BUBBLE_USES:
            allowed = not cutout and (not adjustment or use in ('mosaic', 'blur')) and (use != 'cutout' or tracked)
            self.buttons['use_' + use].setVisible(allowed and not folded)
        self.buttons['png'].setVisible(not adjustment and not folded)
        self.buttons['range'].setVisible(not folded)
        self.use_caption.setVisible(cutout and not folded)
        self.buttons['fold'].set_icon('down' if folded else 'up')

    def _size(self, name, width=None):
        frame = self.islands[name]
        layout = frame.layout()
        _stale(layout)
        wanted = layout.sizeHint()
        if width is not None:
            wanted = QSize(width, max(wanted.height(), layout.heightForWidth(width) if layout.hasHeightForWidth() else 0))
        elif frame.minimumWidth() == frame.maximumWidth() and frame.minimumWidth() > 0:
            wanted = QSize(frame.minimumWidth(), wanted.height())
        if frame.minimumHeight() == frame.maximumHeight() and frame.minimumHeight() > 0:
            wanted = QSize(wanted.width(), frame.minimumHeight())
        return wanted

    def _put(self, name, left, top, size):
        frame = self.islands[name]
        frame.setGeometry(int(left), int(top), size.width(), size.height())
        if frame.layout() is not None:
            frame.layout().setGeometry(QRect(QPoint(0, 0), size))

    def _set_compact(self, compact):
        """On a narrow picture the top row keeps its icons and drops the words (the chosen shape
        and 完成 keep theirs)."""
        self.compact = compact
        for key in ('shape_box', 'shape_rect', 'shape_ellipse', 'shape_pen', 'freeze', 'new'):
            button = self.buttons[key]
            button.set_compact(compact and not (key.startswith('shape_') and button.isChecked()))

    def place(self, size, anchor=None):
        """Lay the pieces out on a picture of ``size``; ``anchor`` is the object's box on it.

        False when even the top row does not fit (a very small picture): nothing is drawn then.
        """
        wanted = dock_scale(size.width())
        if wanted != self.scale or self._colours is not pal():      # another size, or another theme
            self.scale = wanted
            self._build()
            if self._state is not None:
                self.reflect(*self._state)
        DS = self.scale
        self.ensurePolished()
        self.resize(size)
        shown = lambda name: not self.islands[name].isHidden()
        edge = px(12, DS)
        for compact in (False, True):
            self._set_compact(compact)
            shapes, corner = self._size('shapes'), self._size('corner')
            self.fits = shapes.width() + corner.width() + 3*edge <= size.width() and shapes.height() + 60 <= size.height()
            if self.fits:
                break
        self.arrow = None
        if not self.fits:
            return False
        right = size.width() - edge - corner.width()
        self._put('corner', right, edge, corner)
        self._put('shapes', max(edge, min((size.width()-shapes.width())//2, right-edge-shapes.width())),
                  edge + (corner.height()-shapes.height())//2, shapes)
        top_edge = edge + (max(shapes.height(), corner.height()) + 8 if shown('corner') else 0)
        bottom_edge = size.height() - 10
        if shown('strip'):
            strip = self._size('strip', size.width() - 28)
            self._put('strip', 14, size.height() - strip.height() - 14, strip)
            bottom_edge = size.height() - strip.height() - 22
        if shown('hint'):
            self.hint.set_text(self.hint_text)
            hint = self.hint.fit(size.width() - 24)
            self._put('hint', (size.width()-hint.width())//2, size.height() - hint.height() - 14, hint)
            bottom_edge = size.height() - hint.height() - 22
        if shown('absent'):
            absent = self._size('absent')
            self._put('absent', (size.width()-absent.width())//2, top_edge, absent)
        for name in ('bubble', 'progress'):
            if not shown(name):
                continue
            box = anchor.toRect() if anchor is not None else None
            room = QRect(8, top_edge, size.width()-16, max(1, bottom_edge-top_edge))
            avoid = self.avoid if name == 'bubble' else None
            wanted = self._size(name)
            if name == 'bubble':
                # 2026-12-23: never on the object while there is a place beside it. The uses give way first,
                # on a short picture and next to an object that leaves little room; the chevron brings them back.
                spot, side, covered = self._spot(wanted, room, box, avoid)
                if self.folded is None and (covered or wanted.height() > room.height()):
                    self._show_folded(True)
                    small = self._size(name)
                    tried = self._spot(small, room, box, avoid)
                    if tried[2] < covered or wanted.height() > room.height():
                        wanted, (spot, side, covered) = small, tried
                    else:
                        self._show_folded(False)
                elif wanted.height() > room.height():
                    self._show_folded(True)
                    wanted = self._size(name)
                    spot, side, covered = self._spot(wanted, room, box, avoid)
                if wanted.height() > room.height() or wanted.width() > room.width():
                    self.islands[name].hide()
                    continue
            else:
                spot, side, covered = self._spot(wanted, room, box, avoid)
            clamp = lambda point: QPoint(min(max(point.x(), room.left()), max(room.left(), room.right()+1-wanted.width())),
                                         min(max(point.y(), room.top()), max(room.top(), room.bottom()+1-wanted.height())))
            if name == 'bubble':
                self.bubble_home = spot
                spot = clamp(spot + self.offset)
                self.offset = spot - self.bubble_home         # a drag never carries it off the picture
                if side is not None and not self.offset.manhattanLength():
                    # The little arrow of the draft: it points at the object while the bubble sits beside it.
                    at = min(max(anchor.center().y(), spot.y()+22), spot.y()+wanted.height()-22)
                    self.arrow = (side, QPointF(spot.x() if side == 'left' else spot.x()+wanted.width(), at))
            self._put(name, spot.x(), spot.y(), wanted)
        return True

    @staticmethod
    def _spot(wanted, room, box, avoid=None):
        """(where a piece of ``wanted`` size goes, which side of the object its arrow is on, how many pixels of the
        object it covers). Beside the object, then under or above it, then the corners: the first that covers
        nothing, else the one that covers least."""
        def clamp(point):
            return QPoint(min(max(point.x(), room.left()), max(room.left(), room.right()+1-wanted.width())),
                          min(max(point.y(), room.top()), max(room.top(), room.bottom()+1-wanted.height())))
        if box is None:
            return clamp(QPoint(room.right()-wanted.width()-8, room.top()+8)), None, 0
        middle, centre = box.center().y() - wanted.height()//2, box.center().x() - wanted.width()//2
        choices = [(QPoint(box.right()+16, middle), 'left'), (QPoint(box.left()-16-wanted.width(), middle), 'right'),
                   (QPoint(centre, box.bottom()+12), None), (QPoint(centre, box.top()-12-wanted.height()), None),
                   (room.topRight() - QPoint(wanted.width()-1, 0), None), (room.topLeft(), None),
                   (room.bottomRight() - QPoint(wanted.width()-1, wanted.height()-1), None),
                   (room.bottomLeft() - QPoint(0, wanted.height()-1), None)]
        best = None
        for order, (point, side) in enumerate(choices):
            spot = clamp(point)
            rect = QRect(spot, wanted)
            overlap = rect.intersected(box)
            covered = overlap.width()*overlap.height() if not overlap.isEmpty() else 0
            under = avoid is not None and rect.adjusted(-8, -8, 8, 8).contains(avoid)
            score = (covered, under, order)
            if best is None or score < best[0]:
                best = score, spot, side if spot.x() == point.x() and not covered else None
        return best[1], best[2], best[0][0]

    def island_at(self, pos):
        """Name of the piece under ``pos`` (picture coordinates)."""
        if not self.fits:
            return None
        return next((name for name, frame in self.islands.items()
                     if not frame.isHidden() and frame.geometry().contains(pos)), None)

    def covers(self, pos):
        return self.island_at(pos) is not None

    def rect_of(self, key):
        """Where the button ``key`` is on the picture."""
        button = self.buttons[key]
        return QRect(button.mapTo(self, QPoint(0, 0)), button.size())

    def centre(self, key):
        return self.rect_of(key).center()

    def button_at(self, pos):
        """The button under ``pos`` (picture coordinates)."""
        name = self.island_at(pos)
        if name is None:
            return None
        frame = self.islands[name]
        for key, widget in self.buttons.items():
            if widget.parentWidget() is frame and not widget.isHidden() and self.rect_of(key).contains(pos):
                return widget
        return None

    def set_hot(self, widget):
        """Highlight ``widget``; True when the highlight moved."""
        if widget is self.hot:
            return False
        for item, value in ((self.hot, False), (widget, True)):
            if item is not None:
                item.hot = value
                item.update()
        self.hot = widget
        return True

    def draw(self, painter):
        """The pieces, with the soft shadow the cards have in the draft and the bubble's arrow."""
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        for name in ('bubble', 'progress', 'absent'):
            frame = self.islands[name]
            if frame.isHidden():
                continue
            box = QRectF(frame.geometry())
            radius = min(px(frame.radius, self.scale), box.height()/2)
            for grow in range(12, 0, -1):
                painter.setBrush(QColor(0, 0, 0, 5))
                painter.drawRoundedRect(box.adjusted(-grow, -grow+4, grow, grow+4), radius+grow, radius+grow)
        painter.restore()
        self.render(painter, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
        if self.arrow is not None and not self.islands['bubble'].isHidden():
            side, tip = self.arrow
            DS = self.scale
            reach = px(9, DS) * (-1 if side == 'left' else 1)
            ground = QColor(pal().card)
            ground.setAlpha(250)
            shape = QPainterPath()
            shape.moveTo(tip.x() + (.5 if side == 'left' else -.5), tip.y() - px(9, DS))
            shape.lineTo(tip.x() + reach, tip.y())
            shape.lineTo(tip.x() + (.5 if side == 'left' else -.5), tip.y() + px(9, DS))
            shape.closeSubpath()
            painter.save()
            painter.setRenderHint(QPainter.Antialiasing)
            painter.fillPath(shape, ground)
            painter.restore()
