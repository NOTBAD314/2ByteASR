"""The object-mask tool panel and the dock on the picture.

2026-12-04 (user, three drafts merged: 「画面显示 C，右边显示 A+B」).

Right side: three steps (pick the object, decide what to do with it, make it follow), one card per
mask with a thumbnail, and real pictures of the paused frame for the uses. On the picture: a dock
with the same tools. The dock cannot be an ordinary widget -- the player's surface covers Qt
painting, and a separate window flashes outside the main one -- so it is a hidden widget that is
rendered into the mask guide layer, and the mask canvas decides which of its buttons was hit.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageFilter
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QColorDialog, QComboBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QSizePolicy, QSlider, QSpinBox, QToolButton, QVBoxLayout,
                               QWidget)

from ..timeline.clip_time_mapper import source_to_project
from ..timeline.object_masks import ObjectMask
from .studio_helpers import format_timeline_timecode
from .object_mask_ui import (DIRECTIONS, TINT_ALPHA, TINT_NAMES, TINTS, TOOL_ICONS, TOOLS, TRACK_STEPS, UNUSED,
                             USES, TrackSpanBar, tracked_seconds)

PREVIEW_WIDTH = 256
# Every use the panel offers, in the order of the picture tiles. 'cutout' is 抠出到新轨道.
USE_ORDER = ('mosaic', 'grade', 'cover', 'replace', 'foreground', 'cutout')
USE_TITLES = dict(USES, cutout='抠出到新轨道')
USE_HINTS = dict(mosaic='脸、车牌、隐私', grade='只把它变灰', cover='整块涂黑', replace='换成一种颜色',
                 foreground='字幕走到它后面', cutout='单独一层，可移动')
USE_SHORT = dict(mosaic='打码', blur='模糊', grade='黑白', cover='遮住', replace='色块', foreground='压字', cutout='抠出')
DOCK_USES = ('mosaic', 'blur', 'grade', 'cover', 'replace', 'foreground', 'cutout')
STEP_NAMES = ('选对象', '追踪整段', '选用途')
STEP_WORDS = {1:'超精 · Base+ 逐帧', 'standard':'标准 · 逐帧', 5:'极速 · 轮廓插值'}
DIRECTION_WORDS = dict(backward='◀  往开头追', forward='往结尾追  ▶', both='⌖  追踪整段')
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
        font.setPixelSize(max(11, height//4))
        font.setBold(True)
        path = QPainterPath()
        path.addText(0, 0, font, '字幕在后')
        bounds = path.boundingRect()
        path.translate((width-bounds.width())/2-bounds.left(), height*.66-bounds.top()-bounds.height()/2)
        painter.strokePath(path, QPen(QColor(12, 12, 16), max(2., height/40)))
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


def rounded_pixmap(image, size, radius, ratio=1.):
    """``image`` cropped to fill ``size`` with rounded corners."""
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
    _draw_cover(painter, QRectF(0, 0, size.width(), size.height()), image)
    painter.end()
    return target


def _draw_cover(painter, rect, image):
    scale = max(rect.width()/image.width(), rect.height()/image.height())
    width, height = rect.width()/scale, rect.height()/scale
    painter.drawImage(rect, image, QRectF((image.width()-width)/2, (image.height()-height)/2, width, height))


def _palette():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


# ---------------------------------------------------------------- painted pieces
class Stepper(QWidget):
    """① 选对象 —— ② 定用途 —— ③ 跟着动."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('maskStepper')
        self.setFixedHeight(30)
        self.current, self.done = 1, frozenset()

    def set_state(self, current, done):
        if (current, frozenset(done)) != (self.current, self.done):
            self.current, self.done = current, frozenset(done)
            self.update()

    def paintEvent(self, event):
        theme = _palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        bold = QFont(self.font())
        bold.setBold(True)
        metrics = painter.fontMetrics()
        widths = [22+7+metrics.horizontalAdvance(name)+8 for name in STEP_NAMES]
        gap = max(8., (self.width()-sum(widths))/2)
        left, middle = 0., self.height()/2
        for index, name in enumerate(STEP_NAMES, 1):
            done, current = index in self.done and index != self.current, index == self.current
            circle = QRectF(left, middle-11, 22, 22)
            painter.setPen(Qt.NoPen)
            if current:
                painter.setBrush(QColor(theme.accent))
            elif done:
                painter.setBrush(Qt.NoBrush)
                painter.setPen(QPen(QColor(theme.success), 1.5))
            else:
                painter.setBrush(QColor(theme.surface_elevated))
            painter.drawEllipse(circle.adjusted(1, 1, -1, -1))
            painter.setFont(bold)
            painter.setPen(QColor(theme.text_on_accent if current else theme.success if done else theme.text_muted))
            painter.drawText(circle, Qt.AlignCenter, '✓' if done else str(index))
            painter.setFont(bold if current else self.font())
            painter.setPen(QColor(theme.text if current else theme.success if done else theme.text_muted))
            painter.drawText(QRectF(left+29, 0, widths[index-1], self.height()), Qt.AlignVCenter | Qt.AlignLeft, name)
            left += widths[index-1]
            if index < len(STEP_NAMES):
                painter.setPen(QPen(QColor(theme.success if index in self.done else theme.border_strong), 1.5))
                painter.drawLine(int(left+2), int(middle), int(left+gap-8), int(middle))
                left += gap
        painter.end()


class HeroButton(QAbstractButton):
    """The large 「AI 框选」: a picture of the frame with a box on it, a title and one line of help."""

    def __init__(self, parent, title, help_text, badge=''):
        super().__init__(parent)
        self.title, self.help_text, self.badge = title, help_text, badge
        self.picture = None
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(84)
        self.setAttribute(Qt.WA_Hover)

    def set_picture(self, image):
        self.picture = image
        self.update()

    def paintEvent(self, event):
        theme = _palette()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setOpacity(1. if self.isEnabled() else .45)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor(theme.text if self.isChecked() else theme.accent), 2 if self.isChecked() else 1))
        painter.setBrush(QColor(theme.accent_hover if self.underMouse() or self.isDown() else theme.accent))
        painter.drawRoundedRect(box, 12, 12)
        frame = QRectF(10, 10, (self.height()-20)*16/9, self.height()-20)
        clip = QPainterPath()
        clip.addRoundedRect(frame, 8, 8)
        painter.save()
        painter.setClipPath(clip)
        if self.picture is not None and not self.picture.isNull():
            _draw_cover(painter, frame, self.picture)
        else:
            painter.fillRect(frame, QColor(0, 0, 0, 70))
        painter.restore()
        dashed = QPen(QColor('#56d8c8'), 1.6, Qt.DashLine)
        painter.setPen(dashed)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(frame.adjusted(frame.width()*.26, frame.height()*.16, -frame.width()*.2, -frame.height()*.1))
        left = frame.right()+12
        font = QFont(self.font())
        font.setBold(True)
        font.setPixelSize(17)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_on_accent))
        painter.drawText(QRectF(left, 12, self.width()-left-8, 26), Qt.AlignVCenter | Qt.AlignLeft, self.title)
        if self.badge:
            advance = painter.fontMetrics().horizontalAdvance(self.title)
            small = QFont(self.font())
            small.setPixelSize(11)
            painter.setFont(small)
            pill = QRectF(left+advance+8, 16, painter.fontMetrics().horizontalAdvance(self.badge)+14, 18)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(255, 255, 255, 60))
            painter.drawRoundedRect(pill, 9, 9)
            painter.setPen(QColor(theme.text_on_accent))
            painter.drawText(pill, Qt.AlignCenter, self.badge)
        small = QFont(self.font())
        small.setPixelSize(12)
        painter.setFont(small)
        painter.setPen(QColor(theme.text_on_accent))
        painter.setOpacity(painter.opacity()*.9)
        painter.drawText(QRectF(left, 38, self.width()-left-10, self.height()-44),
                         Qt.AlignTop | Qt.AlignLeft | Qt.TextWordWrap, self.help_text)
        painter.end()


class PictureTile(QAbstractButton):
    """One use: a real picture of the frame under it, its name and a few words."""

    PICTURE = 52

    def __init__(self, parent, title, hint):
        super().__init__(parent)
        self.title, self.hint = title, hint
        self.picture = None
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(self.PICTURE+44)
        self.setMinimumWidth(84)
        self.setAttribute(Qt.WA_Hover)

    def set_picture(self, image):
        self.picture = image
        self.update()

    def paintEvent(self, event):
        theme = _palette()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        painter.setOpacity(1. if self.isEnabled() else .4)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        shape = QPainterPath()
        shape.addRoundedRect(box, 10, 10)
        painter.fillPath(shape, QColor(theme.accent_soft if self.isChecked() else theme.surface_elevated))
        painter.save()
        painter.setClipPath(shape)
        frame = QRectF(box.left(), box.top(), box.width(), self.PICTURE)
        if self.picture is not None and not self.picture.isNull():
            _draw_cover(painter, frame, self.picture)
        else:
            painter.fillRect(frame, QColor(theme.selected))
        painter.restore()
        if self.isChecked():
            badge = QRectF(box.right()-24, box.top()+6, 18, 18)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.accent))
            painter.drawEllipse(badge)
            painter.setPen(QPen(QColor(theme.text_on_accent), 1.8))
            painter.drawLine(badge.center()+QPointF(-4, 0), badge.center()+QPointF(-1, 3))
            painter.drawLine(badge.center()+QPointF(-1, 3), badge.center()+QPointF(4, -3))
        font = QFont(self.font())
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(box.left()+9, self.PICTURE+5, box.width()-14, 18), Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self.title, Qt.ElideRight, int(box.width()-14)))
        small = QFont(self.font())
        small.setPixelSize(11)
        painter.setFont(small)
        painter.setPen(QColor(theme.text_muted))
        painter.drawText(QRectF(box.left()+9, self.PICTURE+23, box.width()-14, 16), Qt.AlignVCenter | Qt.AlignLeft,
                         painter.fontMetrics().elidedText(self.hint, Qt.ElideRight, int(box.width()-14)))
        painter.setBrush(Qt.NoBrush)
        if self.isChecked():
            painter.setPen(QPen(QColor(theme.accent), 2))
            painter.drawPath(shape)
        elif self.underMouse() and self.isEnabled():
            painter.setPen(QPen(QColor(theme.accent), 1))
            painter.drawPath(shape)
        painter.end()


class StepCard(QFrame):
    """One of the three steps: a header that can be pressed, and its controls underneath."""

    pressed = Signal(int)

    def __init__(self, parent, number, title):
        super().__init__(parent)
        self.number, self.state = number, 'open'
        self.setObjectName('maskStep')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 6, 12, 7)
        outer.setSpacing(8)
        self.header = QWidget(self)
        self.header.setObjectName('maskStepHeader')
        self.header.setCursor(Qt.PointingHandCursor)
        self.header.installEventFilter(self)
        row = QHBoxLayout(self.header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.badge = QLabel(str(number), self.header)
        self.badge.setObjectName('maskStepBadge')
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedSize(22, 22)
        row.addWidget(self.badge)
        self.title = QLabel(title, self.header)
        self.title.setObjectName('maskStepTitle')
        row.addWidget(self.title)
        from ..design.elided_label import ElidedLabel
        self.hint = ElidedLabel('', self.header, mode=Qt.ElideRight, minimum=30)
        self.hint.setObjectName('maskStepHint')
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row.addWidget(self.hint, 1)
        self.arrow = QLabel('', self.header)
        self.arrow.setObjectName('maskStepArrow')
        self.arrow.setFixedWidth(12)
        row.addWidget(self.arrow)
        outer.addWidget(self.header)
        self.body = QWidget(self)
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(8)
        outer.addWidget(self.body)

    def eventFilter(self, watched, event):
        if watched is self.header and event.type() == QEvent.MouseButtonPress and self.state != 'locked':
            self.pressed.emit(self.number)
            return True
        return super().eventFilter(watched, event)

    def set_state(self, state, hint='', done=False):
        self.body.setVisible(state == 'open')
        self.hint.setText(hint)
        self.arrow.setText('' if state == 'locked' else '▾' if state == 'open' else '▸')
        self.badge.setText('✓' if done and state != 'open' else str(self.number))
        values = dict(stepState=state, stepDone=bool(done and state != 'open'))
        if any(self.property(name) != value for name, value in values.items()):
            for name, value in values.items():
                self.setProperty(name, value)
            for widget in (self, self.badge, self.title, self.hint):
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        self.state = state


# ---------------------------------------------------------------- the panel
class MaskPanel(QFrame):
    """Three steps, mask cards and use pictures (drafts A + B). Control keys are unchanged."""

    def __init__(self, controller):
        host = getattr(controller.page, 'mask_page', None)
        super().__init__(host if host is not None else controller.page.video.parentWidget())
        self.parent_controller = controller
        from ..design.soft_widgets import FoldCard, SegmentedControl
        from ..design.themed_icons import themed_icon
        from ..design.ui_theme import blend_hex
        self.setObjectName('objectMaskPanel')
        theme = _palette()
        line = blend_hex(theme.surface, theme.text, 0.10)
        self.setStyleSheet(f'''
            QFrame#objectMaskPanel {{ background: transparent; border: none; }}
            QFrame#objectMaskPanel QLabel {{ color: {theme.text_secondary}; background: transparent; }}
            QFrame#objectMaskPanel QToolButton {{ background: {theme.surface_elevated}; color: {theme.text};
                border: 1px solid transparent; border-radius: 8px; padding: 4px 8px; min-height: 26px; }}
            QFrame#objectMaskPanel QToolButton:hover {{ border-color: {theme.accent}; }}
            QFrame#objectMaskPanel QToolButton:checked {{ color: {theme.accent_text}; background: {theme.accent_soft};
                border-color: {theme.accent}; }}
            QFrame#objectMaskPanel QToolButton:disabled {{ color: {theme.disabled}; background: {theme.surface}; }}
            QFrame#objectMaskPanel QToolButton#softFoldArrow {{ background: transparent; border: none; padding: 0;
                min-height: 0; }}
            QFrame#objectMaskPanel QToolButton[maskTool="true"] {{ padding: 6px 2px 4px 2px; }}
            QFrame#objectMaskPanel QToolButton[maskPrimary="true"] {{ background: {theme.accent};
                color: {theme.text_on_accent}; font-weight: 700; font-size: 15px; border-radius: 10px; }}
            QFrame#objectMaskPanel QToolButton[maskPrimary="true"]:hover {{ background: {theme.accent_hover}; }}
            QFrame#objectMaskPanel QToolButton[maskPrimary="true"]:disabled {{ background: {theme.surface};
                color: {theme.disabled}; }}
            QFrame#objectMaskPanel QToolButton[maskSmall="true"] {{ min-height: 22px; padding: 2px 8px; }}
            QFrame#objectMaskPanel QToolButton[maskDashed="true"] {{ background: transparent;
                border: 1px dashed {theme.border_strong}; color: {theme.text_secondary}; min-height: 30px; }}
            QFrame#objectMaskPanel QToolButton[maskDashed="true"]:hover {{ border-color: {theme.accent}; color: {theme.text}; }}
            QFrame#objectMaskPanel QComboBox, QFrame#objectMaskPanel QSpinBox {{ min-height: 28px; }}
            QFrame#objectMaskPanel QToolButton[maskFlat="true"] {{ background: transparent; color: {theme.text};
                text-align: left; padding: 4px 6px; }}
            QFrame#objectMaskPanel QToolButton[maskTint="red"]:checked {{ color: {theme.text};
                background: rgba(255, 68, 96, 95); border-color: #ff4460; }}
            QFrame#objectMaskPanel QToolButton[maskTint="blue"]:checked {{ color: {theme.text};
                background: rgba(64, 156, 255, 95); border-color: #409cff; }}
            QFrame#objectMaskPanel QLabel#maskTarget {{ background: {theme.warning_soft}; color: {theme.text};
                border-radius: 8px; padding: 8px 10px; }}
            QFrame#objectMaskPanel QLabel#maskStatus {{ color: {theme.text_muted}; font-size: 12px; }}
            QFrame#objectMaskPanel QLabel#maskNote {{ color: {theme.text_muted}; font-size: 12px; }}
            QFrame#objectMaskPanel QFrame#maskRow {{ background: {theme.surface}; border: 1px solid {line};
                border-radius: 12px; }}
            QFrame#objectMaskPanel QFrame#maskRow:hover {{ border-color: {theme.border_strong}; }}
            QFrame#objectMaskPanel QFrame#maskRow[selected="true"] {{ background: {theme.accent_soft};
                border-color: {theme.accent}; }}
            QFrame#objectMaskPanel QLabel#maskRowTitle {{ color: {theme.text}; font-weight: 700; font-size: 14px; }}
            QFrame#objectMaskPanel QLabel#maskRowDetail {{ color: {theme.text_muted}; font-size: 12px; }}
            QFrame#objectMaskPanel QLabel#maskChip {{ color: {theme.accent_text}; background: {theme.accent_soft};
                border: 1px solid {theme.accent}; border-radius: 9px; padding: 1px 8px; font-size: 11px; }}
            QFrame#objectMaskPanel QLabel#maskChip[tone="plain"] {{ color: {theme.text_secondary};
                background: {theme.surface_elevated}; border-color: {theme.border_strong}; }}
            QFrame#objectMaskPanel QFrame#maskEngineOffer {{ background: {theme.accent_soft}; border-radius: 8px; }}
            QFrame#objectMaskPanel QLabel#maskEngineOfferText {{ color: {theme.text}; background: transparent; }}
            QFrame#objectMaskPanel QToolButton#maskEngineDownload, QFrame#objectMaskPanel QToolButton#maskEngineSkip {{
                min-width: 44px; padding: 4px 8px; }}
            QFrame#objectMaskPanel QToolButton#maskEye, QFrame#objectMaskPanel QToolButton#maskTrash {{
                background: transparent; border: none; padding: 2px; min-height: 20px; }}
            QFrame#objectMaskPanel QLabel#maskTracked {{ color: {theme.success}; font-size: 12px; }}
            QFrame#objectMaskPanel QFrame#maskStep {{ background: {theme.surface}; border: 1px solid {line};
                border-radius: 12px; }}
            QFrame#objectMaskPanel QFrame#maskStep[stepState="open"] {{ border-color: {theme.accent}; }}
            QFrame#objectMaskPanel QLabel#maskStepBadge {{ background: {theme.surface_elevated}; color: {theme.text_muted};
                border-radius: 11px; font-weight: 700; }}
            QFrame#objectMaskPanel QFrame#maskStep[stepState="open"] QLabel#maskStepBadge {{ background: {theme.accent};
                color: {theme.text_on_accent}; }}
            QFrame#objectMaskPanel QLabel#maskStepBadge[stepDone="true"] {{ background: transparent;
                color: {theme.success}; border: 1px solid {theme.success}; }}
            QFrame#objectMaskPanel QLabel#maskStepTitle {{ color: {theme.text}; font-weight: 700; font-size: 14px; }}
            QFrame#objectMaskPanel QFrame#maskStep[stepState="locked"] QLabel#maskStepTitle {{ color: {theme.text_muted}; }}
            QFrame#objectMaskPanel QLabel#maskStepHint, QFrame#objectMaskPanel QLabel#maskStepArrow {{
                color: {theme.text_muted}; font-size: 12px; }}
            QFrame#objectMaskPanel QSlider::groove:horizontal {{ height: 4px; border-radius: 2px; background: {line}; }}
            QFrame#objectMaskPanel QSlider::sub-page:horizontal {{ height: 4px; border-radius: 2px; background: {theme.accent}; }}
            QFrame#objectMaskPanel QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0;
                border-radius: 7px; background: {theme.accent}; border: 2px solid #ffffff; }}
        ''')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 10)
        layout.setSpacing(6)
        self.controls = {}
        self.tools, self.uses = QButtonGroup(self), QButtonGroup(self)
        # No use is a state too (a selection only), so the use tiles are not a radio group:
        # reflect() checks the one in force, and pressing it again takes the use away.
        self.uses.setExclusive(False)
        self._overrides, self._steps_for = {}, None
        self._previews = None

        def button(row, key, text, action, group=None, parent=None):
            widget = QToolButton(parent or self)
            widget.setObjectName('objectMask_' + key)
            widget.setText(text)
            widget.setAccessibleName(text)
            widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            if group is not None:
                widget.setCheckable(True)
                group.addButton(widget)
            widget.clicked.connect(lambda checked=False: action())
            if row is not None:
                row.addWidget(widget)
            self.controls[key] = widget
            return widget

        def note(text, parent_layout):
            label = QLabel(text, self)
            label.setObjectName('maskNote')
            label.setWordWrap(True)
            parent_layout.addWidget(label)
            return label

        # Shown only while there is nothing to edit under the playhead.
        self.target_label = QLabel(self)
        self.target_label.setObjectName('maskTarget')
        self.target_label.setWordWrap(True)
        layout.addWidget(self.target_label)
        self.stepper = Stepper(self)
        layout.addWidget(self.stepper)
        from .sam2_setup import OfferRow
        self.engine_badge = QLabel(self)
        self.engine_badge.setObjectName('maskChip')
        layout.addWidget(self.engine_badge)
        self.engine_offer = OfferRow(controller.page, self)
        layout.addWidget(self.engine_offer)
        self.status = QLabel('左键点选物体或拖框，左键加选，右键减选。', self)
        self.status.setObjectName('maskStatus')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        # 2026-12-06 (user): no steps. Selecting is the timeline's object mask tool on the picture;
        # this card lists the masks and shows the chosen one's use, edge and tracking.
        self.idle_hint = note('在画面上拖框选出对象（时间轴工具里的「对象蒙版工具」，快捷键 P）。'
                              'Alt 换矩形 / 椭圆 / 钢笔；再拖一次就是重画。', layout)

        # ---- one card per mask (draft B). The combo stays hidden as the selection model.
        self.selector = QComboBox(self)
        self.selector.setAccessibleName('当前对象蒙版')
        self.selector.currentIndexChanged.connect(lambda: controller.select(self.selector.currentData()))
        self.selector.hide()
        self.list_box = QVBoxLayout()
        self.list_box.setSpacing(6)
        layout.addLayout(self.list_box)
        self.mask_rows, self._rows_signature = {}, None
        # The selected card's own row: add to / take from the selection, or draw it again.
        self.actions = QWidget(self)
        acts = QHBoxLayout(self.actions)
        acts.setContentsMargins(0, 2, 0, 0)
        acts.setSpacing(6)
        for key, icon in (('positive', 'fa5s.plus-circle'), ('negative', 'fa5s.minus-circle')):
            widget = button(None, key, TOOL_WORDS[key], lambda key=key: controller.set_tool(key), self.tools, self.actions)
            widget.hide()  # Kept as programmatic actions for existing shortcuts.
            widget.setProperty('maskSmall', True)
            widget.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            widget.setIcon(themed_icon(icon, 'secondary'))
            widget.setIconSize(QSize(13, 13))
        self.controls['positive'].setToolTip('在画面上点一下漏掉的地方，把它加进选区')
        self.controls['negative'].setToolTip('在画面上点一下多选的地方，把它从选区里去掉')
        gesture_hint = QLabel('左键加选 · 右键减选', self.actions)
        gesture_hint.setToolTip('Alt+左键也可减选。再次点击已有锚点可删除该点。')
        acts.addWidget(gesture_hint, 1)
        again = button(acts, 'reselect', '重选', self.reselect, parent=self.actions)
        again.setProperty('maskSmall', True)
        again.setToolTip('在这一帧重新框选或重画这个蒙版')
        self.actions.hide()
        new = button(None, 'new', '＋  再加一个蒙版', controller.new_mask)
        new.setProperty('maskDashed', True)
        new.setToolTip('清空选择后在画面上选出另一个对象')
        delete = button(None, 'delete', '删除', controller.delete)
        delete.hide()

        # ---- ① pick the object
        self.steps = {}
        step = self.steps[1] = StepCard(self, 1, '先选中要处理的对象')
        step.pressed.connect(self._step_pressed)
        hero = HeroButton(step.body, 'AI 点选 / 框选', '点选主体或拖框，左键加选，右键减选', '推荐')
        hero.setObjectName('objectMask_box')
        hero.setAccessibleName('AI 点选 / 框选')
        hero.clicked.connect(lambda checked=False: controller.set_tool('box'))
        self.tools.addButton(hero)
        self.controls['box'] = self.hero = hero
        step.body_layout.addWidget(hero)
        manual = QLabel('或者自己画', step.body)
        manual.setObjectName('maskNote')
        manual.setAlignment(Qt.AlignCenter)
        step.body_layout.addWidget(manual)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        for key in ('rect', 'ellipse', 'pen'):
            widget = button(tools, key, TOOLS[key], lambda key=key: controller.set_tool(key), self.tools, step.body)
            widget.setProperty('maskTool', True)
            widget.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            widget.setIcon(themed_icon(TOOL_ICONS[key], 'secondary'))
            widget.setIconSize(QSize(18, 18))
            widget.setMinimumHeight(52)
        step.body_layout.addLayout(tools)
        self.controls['rect'].setChecked(True)
        self.controls['pen'].setToolTip('钢笔：点击落锚，按住拖动可拉出切线；双击或 Enter 闭合。')
        hero.setToolTip('点一下物体，或拖框后松开。有 SAM 2.1 时由它选取；'
                        '没有时用本地颜色分割，拖动中先显示大致轮廓。')
        layout.addWidget(step)

        # ---- ② make it follow
        step = self.steps[2] = StepCard(self, 2, '追踪')
        step.pressed.connect(self._step_pressed)
        note('从当前这一帧往两边自动跟，每隔几帧写一个轮廓关键帧（在下面「蒙版与效果关键帧」里看和删）。', step.body_layout)
        both = button(None, 'both', DIRECTION_WORDS['both'], lambda: controller.track('both'), parent=step.body)
        both.setProperty('maskPrimary', True)
        both.setMinimumHeight(48)
        step.body_layout.addWidget(both)
        pause = button(None, 'pause', '暂停，手动修一下', controller.pause, parent=step.body)
        pause.setMinimumHeight(48)
        pause.setToolTip('停在追到的这一帧；重画这一帧的轮廓后，可以从这里继续追。')
        pause.hide()
        step.body_layout.addWidget(pause)
        sides = QHBoxLayout()
        sides.setSpacing(6)
        for direction in ('backward', 'forward'):
            widget = button(sides, direction, DIRECTION_WORDS[direction],
                            lambda direction=direction: controller.track(direction), parent=step.body)
            widget.setMinimumHeight(34)
            widget.setToolTip(DIRECTIONS[direction] + '：只从当前帧往' + ('片段开头' if direction == 'backward' else '片段结尾') + '追。')
        step.body_layout.addLayout(sides)
        self.step_box = QComboBox(self)
        self.step_box.setObjectName('objectMask_track_step')
        self.step_box.setAccessibleName('追踪步长')
        for value in TRACK_STEPS:
            self.step_box.addItem(STEP_WORDS[value], value)
        self.step_box.setCurrentIndex(TRACK_STEPS.index('standard'))
        self.step_box.currentIndexChanged.connect(lambda: controller.set_step(self.step_box.currentData()))
        self.step_bar = SegmentedControl(self.step_box, step.body, emit_activated=False)
        self.step_bar.setToolTip('标准逐帧使用已下载的 EfficientTAM-S，缺少轻模型时使用 Base+。超精固定使用 Base+。'
                                 '极速按运动量选帧，两键之间按轮廓距离插值；细小肢体请用逐帧档。')
        step.body_layout.addWidget(self.step_bar)
        from .sam2_setup import download
        self.light_download = QToolButton(step.body)
        self.light_download.setText('下载标准追踪模型（130 MiB）')
        self.light_download.setToolTip('可选 EfficientTAM-S 512。下载前标准档使用 SAM 2.1 Base+。')
        self.light_download.clicked.connect(lambda: download(controller.page, controller.reflect, light=True))
        step.body_layout.addWidget(self.light_download)
        self.controls['track_step'] = self.step_box
        progress = QHBoxLayout()
        progress.setSpacing(8)
        self.track_bar = TrackSpanBar(self, theme)
        progress.addWidget(self.track_bar, 1)
        self.tracked_label = QLabel(self)
        self.tracked_label.setObjectName('maskTracked')
        progress.addWidget(self.tracked_label)
        step.body_layout.addLayout(progress)
        self.track_range = QLabel(self)
        self.track_range.setObjectName('maskNote')
        step.body_layout.addWidget(self.track_range)
        layout.addWidget(step)

        # ---- ③ decide what to do with it
        step = self.steps[3] = StepCard(self, 3, '用途与边缘')
        step.pressed.connect(self._step_pressed)
        self.use_note = note('', step.body_layout)
        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        self.tiles = {}
        for index, use in enumerate(USE_ORDER):
            tile = PictureTile(step.body, USE_TITLES[use], USE_HINTS[use])
            tile.setAccessibleName(USE_TITLES[use])
            if use == 'cutout':
                tile.setObjectName('objectMask_extract')
                tile.setCheckable(False)
                tile.clicked.connect(lambda checked=False: controller.extract())
                tile.setToolTip('把这个对象单独抠成一个新图层，放到新的视频轨上，可以移动、缩放。')
                self.controls['extract'] = tile
            else:
                tile.setObjectName('objectMask_' + use)
                tile.clicked.connect(lambda checked=False, use=use: controller.choose_use(use))
                tile.setToolTip('点一下才对画面生效；再点一次取消，蒙版只保留选区。')
                self.uses.addButton(tile)
                self.controls[use] = tile
            self.tiles[use] = tile
            grid.addWidget(tile, index // 3, index % 3)
        step.body_layout.addLayout(grid)
        extras = QHBoxLayout()
        extras.setSpacing(6)
        for action in ('blur', 'adjust'):
            control = button(extras, action, USES[action], lambda checked=False, action=action: controller.choose_use(action), parent=step.body)
            control.setCheckable(True)
        button(extras, 'choose_color', '替换颜色…', self.choose_color, parent=step.body)
        button(extras, 'above_text', '压在字幕上面', lambda: controller.style(
            'above_text', self.controls['above_text'].isChecked()), parent=step.body).setCheckable(True)
        self.controls['above_text'].setToolTip('打开后抠出层盖住字幕；关着时字幕在它上面。')
        solo = button(extras, 'solo_cutout', '单独看抠出层',
                      lambda: controller.set_solo(self.controls['solo_cutout'].isChecked()), parent=step.body)
        solo.setCheckable(True)
        solo.setToolTip('只在预览里单独显示这个透明前景层，其余轨道暂时不画，黑色的地方就是透明。\n'
                        '不改工程，也不影响导出；再点一次恢复。')
        solo.hide()
        step.body_layout.addLayout(extras)
        # Feather / expand: a slider with the exact value beside it. A drag
        # writes one undo step when released, not one per pixel.
        self.sliders = {}
        for field, text, minimum in [('strength', '强度', 1), ('feather', '边缘羽化', 0), ('expand', '收缩 / 扩张', -64), ('edge', '平滑 / 锐利', -64)]:
            row = QHBoxLayout()
            row.setSpacing(8)
            caption = QLabel(text, step.body)
            caption.setMinimumWidth(caption.sizeHint().width())
            row.addWidget(caption)
            slider = QSlider(Qt.Horizontal, step.body)
            slider.setObjectName('objectMask_slider_' + field)
            slider.setAccessibleName(text)
            slider.setRange(minimum, 64)
            row.addWidget(slider, 1)
            widget = QSpinBox(step.body)
            widget.setAccessibleName(text)
            widget.setRange(minimum, 64)
            widget.setSuffix('' if field in ('strength', 'edge') else ' px')
            widget.setKeyboardTracking(False)
            widget.setFixedWidth(76)
            widget.valueChanged.connect(lambda value, field=field: controller.style(field, value))
            row.addWidget(widget)
            slider.valueChanged.connect(lambda value, field=field: self._slid(field, value))
            slider.sliderReleased.connect(lambda field=field: controller.style(field, self.sliders[field].value()))
            self.controls[field], self.sliders[field] = widget, slider
            step.body_layout.addLayout(row)
        layout.addWidget(step)

        layout.addWidget(new)

        # ---- rarely needed
        self.more = FoldCard('更多设置', summary='反转 · 生效区间 · 选区色 · 释放显存', expanded=False, parent=self)
        box = self.more.body_layout
        edges = QHBoxLayout()
        edges.setSpacing(8)
        invert = button(edges, 'invert', '反转', lambda: controller.style('invert', self.controls['invert'].isChecked()))
        invert.setCheckable(True)
        invert.setToolTip('改成处理选区以外的部分')
        invert.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        dashed = button(edges, 'feather_guide', '羽化外框', controller.defer_paint)
        dashed.setCheckable(True)
        dashed.setChecked(True)
        dashed.setToolTip('在画面上用虚线显示羽化范围')
        dashed.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        edges.addStretch(1)
        edges.addWidget(QLabel('选区色', self))
        self.tints = QButtonGroup(self)
        self.tints.setExclusive(False)
        for name, text in TINT_NAMES.items():
            swatch = button(edges, 'tint_'+name, text, lambda name=name: controller.set_tint(name), self.tints)
            swatch.setProperty('maskTint', name)
            swatch.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            swatch.setToolTip(f'编辑蒙版时用半透明{text}色铺出选区；再点一次只留轮廓线。\n播放、关闭蒙版页和导出时都不显示。')
        box.addLayout(edges)
        note('生效区间（素材时间）：蒙版只在这段时间里起作用。', box)
        ranges = QHBoxLayout()
        ranges.setSpacing(6)
        for field, text in [('start_ms', '从'), ('end_ms', '到')]:
            widget = QSpinBox(self)
            widget.setRange(0, 2**31-1)
            widget.setPrefix(text+' ')
            widget.setSuffix(' ms')
            widget.setKeyboardTracking(False)
            widget.setAccessibleName('素材 In' if field == 'start_ms' else '素材 Out')
            widget.valueChanged.connect(lambda value, field=field: controller.set_range(field, value))
            ranges.addWidget(widget, 1)
            self.controls[field] = widget
        box.addLayout(ranges)
        keys = QHBoxLayout()
        self.keys_button = button(keys, 'keyframes', '›  关键帧', self.open_keyframes)
        self.keys_button.setProperty('maskFlat', True)
        self.keys_button.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.keys_summary = QLabel(self)
        self.keys_summary.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        keys.addWidget(self.keys_summary, 1)
        box.addLayout(keys)
        unload = button(None, 'unload', '释放显存', controller.release_engine)
        unload.setToolTip('SAM 2.1 载入后占用约 1 GB 显存，闲置 30 分钟才自动退出，这样来回切换页面不用重新载入。\n'
                          '点这里立刻释放；下次 AI 选取或追踪时再载入（约十几秒）。')
        unload.hide()
        box.addWidget(unload)
        layout.addWidget(self.more)

    # ---- small actions
    def _slid(self, field, value):
        box = self.controls[field]
        box.blockSignals(True)
        box.setValue(value)
        box.blockSignals(False)
        if not self.sliders[field].isSliderDown():
            self.parent_controller.style(field, value)

    def open_keyframes(self):
        page = self.parent_controller.page
        if callable(getattr(page, 'show_tool_panel', None)):
            page.show_tool_panel('keyframes')

    def reselect(self):
        """Draw the selected mask again on this frame: the tools come back with AI 框选 chosen."""
        self.parent_controller.discard_input()
        self.parent_controller.canvas.fresh_pick = True
        self._overrides[1] = True
        self.parent_controller.set_tool('box')
        self.parent_controller.reflect()

    def _step_pressed(self, number):
        """The sections are always open now (2026-12-06); a press on a header does nothing."""

    def choose_color(self):
        mask = self.parent_controller.current()
        current = mask.replacement_color if mask else self.parent_controller.defaults['replacement_color']
        color = QColorDialog.getColor(QColor(current), self, '替换颜色')
        if color.isValid():
            self.parent_controller.style('replacement_color', color.name())

    # ---- mask cards
    def _row(self, mask, number):
        from ..design.themed_icons import themed_icon
        controller = self.parent_controller
        row = QFrame(self)
        row.setObjectName('maskRow')
        row.setProperty('selected', False)
        row.setCursor(Qt.PointingHandCursor)
        line = QHBoxLayout(row)
        line.setContentsMargins(8, 8, 6, 8)
        line.setSpacing(10)
        thumb = QLabel(row)
        thumb.setObjectName('maskThumb')
        thumb.setFixedSize(88, 50)
        line.addWidget(thumb, 0, Qt.AlignTop)
        middle = QVBoxLayout()
        middle.setSpacing(3)
        head = QHBoxLayout()
        head.setSpacing(6)
        title = QLabel(f'蒙版 {number}', row)
        title.setObjectName('maskRowTitle')
        head.addWidget(title)
        chip = QLabel(USE_TITLES.get(mask.use, UNUSED), row)
        chip.setObjectName('maskChip')
        chip.setProperty('tone', 'plain' if mask.use == 'none' else 'use')
        head.addWidget(chip)
        head.addStretch(1)
        middle.addLayout(head)
        seconds = tracked_seconds(mask)
        words = f'已追踪 {seconds:g} 秒' if seconds else '还没追踪'
        if mask.use == 'none':
            words = '画面还没变 · ' + words
        detail = QLabel(words, row)
        detail.setObjectName('maskRowDetail')
        middle.addWidget(detail)
        slot = QVBoxLayout()
        slot.setContentsMargins(0, 0, 0, 0)
        middle.addLayout(slot)
        middle.addStretch(1)
        line.addLayout(middle, 1)
        side = QVBoxLayout()
        side.setSpacing(2)
        hidden = mask.id in controller.scene.hidden_masks
        eye = QToolButton(row)
        eye.setObjectName('maskEye')
        eye.setCheckable(True)
        eye.setChecked(not hidden)
        eye.setIcon(themed_icon('fa5s.eye' if not hidden else 'fa5s.eye-slash', 'secondary'))
        eye.setIconSize(QSize(14, 14))
        eye.setToolTip('在预览里暂时隐藏这个蒙版（只影响预览，导出照常包含）')
        eye.setAccessibleName(f'显示蒙版 {number}')
        eye.clicked.connect(lambda checked, key=mask.id: controller.set_hidden(key, not checked))
        side.addWidget(eye)
        trash = QToolButton(row)
        trash.setObjectName('maskTrash')
        trash.setIcon(themed_icon('fa5s.trash-alt', 'secondary'))
        trash.setIconSize(QSize(13, 13))
        trash.setToolTip('删除这个蒙版（可撤销）')
        trash.setAccessibleName(f'删除蒙版 {number}')
        trash.clicked.connect(lambda checked=False, key=mask.id: (controller.select(key), controller.delete()))
        side.addWidget(trash)
        side.addStretch(1)
        line.addLayout(side)
        row.mask, row.mask_id, row.eye, row.trash, row.thumb, row.slot = mask, mask.id, eye, trash, thumb, slot
        row.installEventFilter(self)
        return row

    def eventFilter(self, watched, event):
        if event.type() == QEvent.MouseButtonPress and getattr(watched, 'mask_id', None):
            self.parent_controller.select(watched.mask_id)
            return True
        return super().eventFilter(watched, event)

    def _reflect_rows(self, masks, selected, busy):
        hidden = self.parent_controller.scene.hidden_masks
        signature = tuple((mask.id, mask.use, len(mask.keys), mask.keys[0].ms if mask.keys else 0,
                           mask.keys[-1].ms if mask.keys else 0, mask.id in hidden) for mask in masks)
        if signature != self._rows_signature:
            self._rows_signature = signature
            # The shared action row outlives the cards it sits in.
            self.actions.setParent(self)
            self.actions.hide()
            while self.list_box.count():
                widget = self.list_box.takeAt(0).widget()
                if widget is not None:
                    widget.hide()
                    widget.deleteLater()
            self.mask_rows = {}
            for number, mask in enumerate(masks, 1):
                row = self._row(mask, number)
                self.list_box.addWidget(row)
                self.mask_rows[mask.id] = row
            self._paint_rows()
        home = None
        for key, row in self.mask_rows.items():
            chosen = bool(selected) and key == selected.id
            if chosen:
                home = row
            if row.property('selected') != chosen:
                row.setProperty('selected', chosen)
                row.style().unpolish(row)
                row.style().polish(row)
            row.trash.setEnabled(not busy)
        if home is None or home.slot.indexOf(self.actions) < 0:
            for row in self.mask_rows.values():
                row.slot.removeWidget(self.actions)
            if home is None:
                self.actions.setParent(self)
                self.actions.hide()
            else:
                home.slot.addWidget(self.actions)
                self.actions.show()

    def _paint_rows(self):
        previews, controller = self._previews, self.parent_controller
        ratio = self.devicePixelRatioF()
        for row in self.mask_rows.values():
            image = None
            if previews is not None:
                image = previews.image(row.mask, row.mask.use, TINTS.get(controller.tint))
            row.thumb.setPixmap(rounded_pixmap(image, row.thumb.size(), 8, ratio))

    def set_previews(self, previews):
        """Pictures of the paused frame: the hero, the mask cards and the six use tiles."""
        self._previews = previews
        controller = self.parent_controller
        mask = controller.current()
        self.hero.set_picture(previews.plain() if previews is not None else None)
        for use, tile in self.tiles.items():
            tile.set_picture(previews.image(mask, use) if previews is not None and mask is not None else None)
        # The masks themselves may be newer than the cards (a use just changed).
        current = {mask.id: mask for mask in controller.masks()}
        for row in self.mask_rows.values():
            row.mask = current.get(row.mask_id, row.mask)
        self._paint_rows()

    # ---- state
    def _reflect_tracking(self, masks, selected):
        controller = self.parent_controller
        target = controller.target
        span = live = None
        if selected and target is not None:
            clip = target[1]
            low, high = clip.source_in_ms, clip.source_out_ms
            if selected.range_locked:
                low = max(low, selected.start_ms)
                high = max(low + 1, min(high, selected.end_ms))
            if controller.tracking is not None and controller.track_span:
                first, last, live = controller.track_span
            else:
                first, last = selected.keys[0].ms, selected.keys[-1].ms
            span = (low, high, max(low, first), min(high, max(first, last)))
        self.track_bar.set_span(span, live)
        seconds = tracked_seconds(selected) if selected else 0
        self.tracked_label.setText(f'已追踪 {seconds:g} 秒' if seconds else '')
        text = ''
        if span and span[3] > span[2] and target is not None:
            ends = [source_to_project(target[1], stamp) for stamp in span[2:]]
            if None not in ends:
                text = tracking_range_text(*ends)
        self.track_range.setText(text)
        self.track_range.setVisible(bool(text))
        self.keys_summary.setText(f'轮廓 {len(selected.keys)} 个 · 在关键帧页查看' if selected else '')
        self.target_label.setVisible(target is None)
        self.target_label.setText('' if target is not None else '把播放头停在要处理的视频片段上，再选对象。')

    def _reflect_steps(self, selected, defaults, busy):
        """2026-12-06 (user): no steps to walk through. With a mask chosen its 用途 and 追踪 show,
        open; the selecting tools live on the timeline and on the picture."""
        use = selected.use if selected else 'none'
        chosen, cutout = selected is not None, use == 'cutout'
        self._steps_for, self._overrides = None, {}
        for number, card in self.steps.items():
            card.set_state('open', '', False)
            card.badge.hide()
            card.arrow.hide()
            card.header.setCursor(Qt.ArrowCursor)
            card.setVisible(number != 1 and chosen)
        self.stepper.hide()
        self.idle_hint.setVisible(not chosen)
        self.use_note.setVisible(use != 'none')
        self.use_note.setText('这是抠出来的新图层，已经在自己的轨道上。' if cutout else
                              '现在只是选区，画面还没变。点一个才生效，再点一次取消。' if use == 'none' else
                              '点另一个可以换；再点一次当前的就取消，回到只是选区。')

    def reflect(self, masks, selected, defaults, busy):
        self.engine_badge.setText(self.parent_controller.engine_label())
        self.engine_offer.offer()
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
        self._reflect_rows(masks, selected, busy)
        self._reflect_tracking(masks, selected)
        self._reflect_steps(selected, defaults, busy)
        for field in ('start_ms', 'end_ms'):
            widget = self.controls[field]
            widget.blockSignals(True)
            widget.setValue(getattr(selected, field) if selected else 0)
            widget.blockSignals(False)
            widget.setEnabled(bool(selected) and not busy)
        controller = self.parent_controller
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
        for name in USES:
            self.controls[name].setChecked(name == use)
            self.controls[name].setEnabled(not cutout and not busy and (not adjustment or name in ('adjust', 'blur', 'mosaic')))
        for name in TINTS:
            self.controls['tint_'+name].setChecked(controller.tint == name)
        if not self.controls[controller.tool].isChecked():
            self.controls[controller.tool].setChecked(True)
        from ..media import sam2_engine
        self.light_download.setVisible(sam2_engine.status() == 'ready' and not sam2_engine.light_file_present())
        self.light_download.setEnabled(not busy and not getattr(controller.page, '_sam2_setup_active', False))
        self.step_box.setEnabled(not busy)
        self.controls['unload'].setVisible(controller.engine_loaded())
        self.controls['unload'].setEnabled(not busy and controller.seg_job is None)
        self.controls['extract'].setEnabled(bool(selected) and not cutout and not busy and not adjustment)
        for key in (*DIRECTIONS, 'delete', 'positive', 'negative', 'reselect'):
            self.controls[key].setEnabled(bool(selected) and not busy)
        # While tracking runs the large button is the way to stop it.
        self.controls['both'].setVisible(not busy)
        self.controls['pause'].setVisible(busy)
        self.controls['pause'].setEnabled(bool(selected))
        if self._previews is not None:
            self.set_previews(self._previews)


# ---------------------------------------------------------------- the dock on the picture
class CanvasDock(QFrame):
    """Compact prompt and editing actions, rendered into the native guide layer."""

    TEXT, MUTED, LINE = '#f4eee9', '#a69ba6', 'rgba(255, 255, 255, 38)'

    def __init__(self, canvas, controller):
        super().__init__(canvas)
        self.hide()
        self.controller = controller
        self.setObjectName('maskDock')
        theme = _palette()
        self.setStyleSheet(f'''
            QFrame#maskDock {{ background: rgba(22, 18, 26, 238); border: 1px solid {self.LINE}; border-radius: 12px; }}
            QFrame#maskDock QToolButton {{ background: transparent; color: {self.TEXT}; border: 1px solid transparent;
                border-radius: 8px; padding: 4px 6px 3px 6px; font-size: 11px; min-width: 40px; }}
            QFrame#maskDock QToolButton[hot="true"] {{ background: rgba(255, 255, 255, 30); }}
            QFrame#maskDock QToolButton:checked {{ background: rgba(255, 255, 255, 22); border-color: {theme.accent};
                color: #ffffff; }}
            QFrame#maskDock QToolButton:disabled {{ color: #6f6672; }}
            QFrame#maskDock QToolButton[dockPrimary="true"] {{ background: {theme.accent}; color: #ffffff;
                font-weight: 700; font-size: 13px; padding: 4px 12px; }}
            QFrame#maskDock QToolButton[dockPrimary="true"][hot="true"] {{ background: {theme.accent_hover}; }}
            QFrame#maskDock QToolButton[dockPrimary="true"]:checked {{ border-color: #ffffff; }}
            QFrame#maskDock QToolButton[dockPrimary="true"]:disabled {{ background: #4a4250; color: #9a8fa0; }}
            QFrame#maskDock QFrame#maskDockLine {{ background: transparent; border: none;
                border-left: 1px solid {self.LINE}; margin-left: 4px; }}
        ''')
        # Two rows so it fits a small picture: the shapes and the way out above, the chosen mask's
        # uses and 追踪 below (that row only while a mask is chosen).
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)
        row, lower = QHBoxLayout(), QHBoxLayout()
        row.setSpacing(2)
        lower.setSpacing(2)
        outer.addLayout(row)
        outer.addLayout(lower)
        self.top_row, self.lower_row = row, lower
        self.buttons = {}
        self.lines = {}
        self.hot = None
        self.origin = QPoint()
        self.fits = False
        self.hint_text = ''
        self.hint = QLabel(self)
        self.hint.setStyleSheet('color: white; font-size: 12px; padding: 0 6px')
        row.addWidget(self.hint)
        # 2026-12-06 (user, draft C on the picture): the shapes always; with a mask chosen its uses,
        # 追踪, 新蒙版. Alt switches the shape; a new drag draws the chosen mask again on this frame.
        from .object_mask_tool import SHAPE_NAMES, SHAPES

        def add(key, title, action, tip='', checkable=False, place=row):
            button = QToolButton(self)
            button.setObjectName('maskDock_' + key)
            button.setText(title)
            button.setToolTip(tip)
            button.setCheckable(checkable)
            button.clicked.connect(lambda checked=False, action=action: action())
            place.addWidget(button)
            self.buttons[key] = button
            return button

        def line(key, place=row):
            widget = QFrame(self)
            widget.setObjectName('maskDockLine')
            widget.setFixedWidth(6)
            place.addWidget(widget)
            self.lines[key] = widget

        for shape in SHAPES:
            add('shape_' + shape, SHAPE_NAMES[shape], lambda shape=shape: controller.set_tool(shape),
                'Alt 切换下一种形状', checkable=True)
        line('end')
        for use in DOCK_USES:
            add('use_' + use, USE_SHORT.get(use, use), lambda use=use: self._use(use),
                USE_TITLES.get(use, use) + '；再点一次取消', checkable=True, place=lower)
        line('track', lower)
        track = add('track', '⌖ 追踪', lambda: controller.track('both'), '从这一帧往前后两边追踪，写成轮廓关键帧',
                    place=lower)
        track.setProperty('dockPrimary', True)
        pause = add('pause', '暂停', controller.pause, '停下追踪，保留已经追到的帧', place=lower)
        pause.setProperty('dockPrimary', True)
        lower.addStretch(1)
        add('new', '＋ 新蒙版', controller.new_mask, '放开当前蒙版，下一次拖框画新的（Esc 也可以）')
        add('undo', '撤销', controller.page.undo_stack.undo, 'Ctrl+Z')
        add('done', '完成', lambda: controller.page.object_mask_button.setChecked(False), '退出对象蒙版工具（Esc）')

    def _use(self, use):
        if use == 'cutout':
            self.controller.extract()
        else:
            self.controller.choose_use(use)

    def reflect(self, mask, tool, busy):
        c = self.controller
        shape = tool if tool in ('box', 'rect', 'ellipse', 'pen') else 'box'
        if mask is None:
            words = {'box': '拖框或点选对象', 'rect': '拖出矩形', 'ellipse': '拖出椭圆',
                     'pen': '点击落锚，双击闭合'}[shape] + ' · Alt 换形状 · Esc 退出'
        elif busy:
            words = '追踪中'
        elif c.frame is not None and not mask.active_at(c.frame.ms):
            words = c.mode_label()[0]
        else:
            words = '再拖 = 重画这一帧 · 左键加 右键减'
        self.hint_text = words
        for key, button in self.buttons.items():
            if key.startswith('shape_'):
                button.setChecked(key == 'shape_' + shape)
                button.setEnabled(not busy)
        chosen = mask is not None
        adjustment = c.on_adjustment() if chosen else False
        for use in DOCK_USES:
            button = self.buttons['use_' + use]
            allowed = not adjustment or use in ('mosaic', 'blur')
            button.setVisible(chosen and allowed)
            button.setChecked(chosen and (mask.use == use))
            button.setEnabled(chosen and not busy and (use != 'cutout' or mask.use != 'cutout'))
        self.buttons['track'].setVisible(chosen and not busy)
        self.buttons['pause'].setVisible(busy)
        self.buttons['new'].setVisible(chosen and not busy)
        self.lines['track'].setVisible(chosen)
        self.buttons['undo'].setEnabled(not busy and c.page.undo_stack.canUndo())

    def place(self, size, top):
        """Lay the dock out for a picture of ``size``; False when it does not fit."""
        self.ensurePolished()
        row = self.top_row
        shown = [row.itemAt(i).widget() for i in range(row.count())]
        shown = [w for w in shown if w is not None and w is not self.hint and not w.isHidden()]
        available = size.width() - 46 - sum(w.sizeHint().width() for w in shown) - 2 * len(shown)
        self.hint.setVisible(available > 60)
        self.hint.setText(self.hint.fontMetrics().elidedText(self.hint_text, Qt.ElideRight, max(0, available)))
        # The dock is never shown, so a row whose buttons appeared keeps its old size hint until a
        # LayoutRequest is processed; both rows are measured afresh (seen as squeezed rows, 2026-12-06).
        for layout in (self.top_row, self.lower_row, self.layout()):
            layout.invalidate()
        wanted = self.layout().sizeHint()
        self.fits = wanted.width() <= size.width()-16 and wanted.height() <= size.height()-56
        if self.fits:
            self.resize(wanted)
            self.layout().setGeometry(QRect(QPoint(0, 0), wanted))
            self.origin = QPoint((size.width()-wanted.width())//2, 12 if top else size.height()-wanted.height()-14)
        return self.fits

    def area(self):
        return QRect(self.origin, self.size())

    def button_at(self, pos):
        """The enabled button under ``pos`` (picture coordinates)."""
        if not self.fits:
            return None
        local = pos - self.origin
        for widget in self.buttons.values():
            if not widget.isHidden() and widget.geometry().contains(local):
                return widget
        return None

    def set_hot(self, widget):
        """Highlight ``widget``; True when the highlight moved."""
        if widget is self.hot:
            return False
        for item, value in ((self.hot, False), (widget, True)):
            if item is not None:
                item.setProperty('hot', value)
                item.style().unpolish(item)
                item.style().polish(item)
        self.hot = widget
        return True

    def draw(self, painter):
        self.render(painter, self.origin, QRegion(), QWidget.RenderFlag.DrawChildren)
