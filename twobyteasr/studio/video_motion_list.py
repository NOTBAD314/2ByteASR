"""The 视频 page's 变换 card: values and their keyframes in one place (2026-12-05, A3 2026-12-09).

User (on the drafts, version 4): no small preview picture, no separate keyframe row and no
value shown twice. 2026-12-09 (user, draft A3 of three): the names, numbers and ‹ ◆ › took too
much of the width and the key lanes showed too little time. Now a 152 px left column holds them
and the lanes take the rest: 位置 / 缩放 / 不透明度 use two lines (icon, name and ‹ ◆ › above,
the large numbers that drag left / right below — Shift fast, Alt fine), 旋转 and the new 锚点 row
under 缩放 one line. Two-line rows have a taller lane that draws the value through the keys with
the app's own interpolation. 锚点 replaces the 3×3 grid: two numbers, percent of the picture,
that move the anchor and keep the picture still; it has no keys, so its lane is hatched. Under
the list a Motion-style easing editor opens when a diamond is clicked: one large curve where
dragging the left half sets 出 and the right half 入, 平滑 / 线性 / 定格 and six presets.

2026-12-10 (user: the left side was unbalanced, some numbers far from their names, some text too
small, too busy): every row is one line — a small outline icon, the name, the numbers in one
column that starts right after the longest name, then ‹ ◇ › and × (clear this value's keys) in
one column. Names and numbers are one size; numbers are the row's colour, without the dotted
line. The usage hint is a tooltip; 清除全部关键帧 sits where it was, shown while anything is keyed.

Nothing here owns data. Values stay in the page's existing boxes (the rest of Studio reads
them); keys are written by ``video_property_keys``; curves go through the keyframe section's
``set_curves`` / live preview; the anchor through ``anchor_compensation.apply_anchor``. Every
edit is one undo step as before. The caption list (``caption_style/caption_motion_list``) keeps
the older columns (``NAME_W`` …, ``SplitColumns``, ``ValueGrid``) from this module.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, QSettings, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy, QToolButton,
                               QVBoxLayout, QWidget)

from ..timeline import easing
from ..timeline.clip_time_mapper import project_to_source, source_to_project
from ..timeline.video_keyframes import MOTION, sampled_transform
from . import video_property_keys as keys
from .studio_widgets import ScrubDoubleSpinBox

# Row colours of the approved draft (light) and lighter ones for dark themes.
COLORS = {'position': ('#9A5A0C', '#E0A75A'), 'scale': ('#3F7D4E', '#7CC48E'),
          'rotation': ('#2F6FB5', '#79AEEA'), 'opacity': ('#7A55B8', '#B596EA'),
          'anchor': ('#A8456A', '#E38FA3'), 'orientation': ('#1F7F78', '#6FD0C4')}
# The caption list's columns (the clip's list uses the A3 sizes below).
NAME_W, VALUE_W, KEYS_W = 84, 150, 56
# The left column (icon, name, numbers, ‹ ◆ › ×), the gap before the lanes and the row heights:
# since 2026-12-10 every row is one line (a lane that draws its value is as tall as the others).
LEFT_W, LANE_GAP, INDENT = 232, 6, 26
TALL_H, LINE_H, NUMBER_H = 30, 30, 24
ICON_PX, TEXT_PX, NAME_GAP = 14, 13, 5      # the outline icon; names and numbers share one size
DROP_W, LINK_PX = 12, 18
KEYS_COLUMN = 9 + 18 + 9 + DROP_W              # ‹ ◆ › × (``MotionRow``)
SLOT_MAX, SLOT_GAP, INLINE_GAP = 60, 6, 4
FIT_LEAST = 10        # px: a long number (-180.0°, 37.42) gets smaller before it is cut
# 2026-12-09 (user): a handle between the numbers and the key tracks shares the width.
DIVIDER_W, TRACK_MIN, VALUE_MAX = 9, 60, 360
# (name, 出 %, 入 %) of the draft's six presets.
PRESETS = (('线性', 0, 0), ('缓入', 55, 0), ('缓出', 0, 55), ('缓入缓出', 50, 50),
           ('急起缓停', 8, 85), ('缓起急停', 85, 8))
SMOOTH = (33, 33)


def _theme():
    from ..design.studio_theme import _active_theme
    return _active_theme(None)


def _dark():
    return QColor(_theme().surface).lightnessF() < .5


def colour(name):
    light, dark = COLORS[name]
    return QColor(dark if _dark() else light)


class _Icon(QWidget):
    def __init__(self, name, parent=None, size=24, block=True):
        super().__init__(parent)
        self.name, self.block = name, block
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 24, self.height() / 24)      # drawn on a 24 px grid
        tint = colour(self.name)
        if self.block:
            back = QColor(tint)
            back.setAlpha(40)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(back)
            painter.drawRoundedRect(QRectF(0, 0, 24, 24), 7, 7)
        painter.setPen(QPen(tint, 1.5 if self.block else 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                            Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        line = lambda x1, y1, x2, y2: painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        if self.name == 'position':
            line(12, 5, 12, 19); line(5, 12, 19, 12)
            for a, b, c, d, e, f in ((10, 7, 12, 5, 14, 7), (10, 17, 12, 19, 14, 17),
                                     (7, 10, 5, 12, 7, 14), (17, 10, 19, 12, 17, 14)):
                line(a, b, c, d); line(c, d, e, f)
        elif self.name == 'scale':
            line(6, 18, 18, 6); line(13, 6, 18, 6); line(18, 6, 18, 11); line(6, 13, 6, 18); line(6, 18, 11, 18)
        elif self.name == 'rotation':
            painter.drawArc(QRectF(6, 6, 12, 12), 30 * 16, 290 * 16)
            line(17.5, 4.5, 17.5, 8.5); line(17.5, 8.5, 13.5, 8.5)
        elif self.name == 'orientation':                   # three axes from one corner
            line(12, 13, 12, 5); line(12, 13, 5.5, 17.5); line(12, 13, 18.5, 17.5)
            line(10, 7, 12, 5); line(12, 5, 14, 7)
        elif self.name == 'anchor':
            painter.drawEllipse(QRectF(7.5, 7.5, 9, 9))
            line(12, 4, 12, 8.5); line(12, 15.5, 12, 20); line(4, 12, 8.5, 12); line(15.5, 12, 20, 12)
        else:
            painter.drawEllipse(QRectF(6, 6, 12, 12))
            line(12, 6, 12, 18); line(14.5, 7, 14.5, 17); line(16.5, 9, 16.5, 15)


# ------------------------------------------------------------ time strip


def name_width(labels):
    """The name column: the icon and the widest name in its selected (bold) weight, so 不透明度 is never cut."""
    widest = 0
    for label in labels:
        label.ensurePolished()
        font = QFont(label.font())
        font.setWeight(QFont.Weight.DemiBold)
        widest = max(widest, QFontMetrics(font).horizontalAdvance(label.text()))
    return max(NAME_W, 2 + 24 + 6 + widest + 8)


class _Divider(QWidget):
    """The handle between the numbers and the key tracks: lights on hover, drags, double-click resets."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner, self.hot, self.grab = owner, False, None
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setToolTip('左右拖动，分配数字和关键帧的宽度 · 双击复位')

    def enterEvent(self, event):
        self.hot = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hot = self.grab is not None
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = _theme()
        lit = self.hot or self.grab is not None
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.accent if lit else theme.border))
        width = 2. if lit else 1.
        painter.drawRoundedRect(QRectF((self.width() - width) / 2, 3, width, self.height() - 6), 1, 1)
        if lit:                                   # a grip in the middle says "drag me"
            painter.drawRoundedRect(QRectF((self.width() - 5) / 2, self.height() / 2 - 13, 5, 26), 2.5, 2.5)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.grab = event.position().x()
            self.update()
            event.accept()

    def mouseMoveEvent(self, event):
        if self.grab is not None:
            self.owner.drag_split(self.mapToParent(event.position()).x() - self.grab)
            event.accept()

    def mouseReleaseEvent(self, event):
        if self.grab is not None and event.button() == Qt.MouseButton.LeftButton:
            self.grab = None
            self.owner.save_split()
            self.hot = self.rect().contains(event.position().toPoint())
            self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.grab = None
            self.owner.reset_split()
            event.accept()


class SplitColumns:
    """Mixed into a transform list (the clip's and the caption's): the name, numbers and ◆ columns
    on the left and the key tracks on the right share the width through ``_Divider``. The left share
    is kept in the user's settings as a fraction of the list's width; double-click forgets it.
    Rows carry ``head`` (name column), ``box`` (numbers) and ``label``; the list has ``hint``."""
    MARGIN = 4

    def _init_split(self, settings_key, value_default):
        # The numbers never go narrower than the width they were laid out for (at 110 px 缩放's two
        # numbers ran together in the real window); dragging gives them more, or gives it back.
        self.split_key, self.value_default = settings_key, value_default
        self.value_least = value_default
        self.name_w, self.value_w = NAME_W, value_default
        try:
            ratio = float(QSettings('2ByteASR', '2ByteASR').value(settings_key, 0) or 0)
        except (TypeError, ValueError):
            ratio = 0.
        self.split_ratio = ratio if 0 < ratio < 1 else None
        self.divider = _Divider(self)

    def content_width(self):
        return max(1, self.width() - 2 * self.MARGIN - DIVIDER_W)

    def value_bounds(self):
        low, high = self.value_least, VALUE_MAX
        if self.width() >= 300:                   # not laid out yet: no room to keep for the tracks
            high = max(low, min(high, self.content_width() - self.name_w - KEYS_W - TRACK_MIN))
        return low, high

    def apply_split(self):
        rows = list(self.rows.values())
        if rows:
            self.name_w = name_width([row.label for row in rows])
        want = (self.value_default if self.split_ratio is None
                else round(self.split_ratio * self.content_width()) - self.name_w - KEYS_W)
        low, high = self.value_bounds()
        self.set_value_width(min(high, max(low, want)))

    def set_value_width(self, width):
        self.value_w = int(width)
        for row in self.rows.values():
            row.head.setFixedWidth(self.name_w)
            row.box.setFixedWidth(self.value_w)
        self.hint.setFixedWidth(self.name_w + self.value_w + KEYS_W)
        self.place_divider()

    def place_divider(self):
        self.divider.setGeometry(self.MARGIN + self.name_w + self.value_w + KEYS_W, 0, DIVIDER_W, self.height())
        self.divider.raise_()

    def drag_split(self, left):
        """``left``: where the divider's left edge is wanted, in the list's coordinates."""
        low, high = self.value_bounds()
        self.set_value_width(min(high, max(low, round(left) - self.MARGIN - self.name_w - KEYS_W)))

    def save_split(self):
        self.split_ratio = (self.name_w + self.value_w + KEYS_W) / self.content_width()
        QSettings('2ByteASR', '2ByteASR').setValue(self.split_key, round(self.split_ratio, 4))

    def reset_split(self):
        self.split_ratio = None
        QSettings('2ByteASR', '2ByteASR').remove(self.split_key)
        self.apply_split()


class _Strip(QWidget):
    """Shared clip-time mapping for the ruler and the key tracks."""
    INSET = 6

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.setMinimumWidth(48)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._dragging = False

    def span(self):
        clip = self.owner.clip
        return (clip.source_in_ms, clip.source_out_ms) if clip is not None else (0, 1)

    def x_of(self, source_ms):
        low, high = self.span()
        width = max(1., self.width() - 2 * self.INSET)
        return self.INSET + width * (source_ms - low) / max(1, high - low)

    def ms_at(self, x):
        low, high = self.span()
        width = max(1., self.width() - 2 * self.INSET)
        return int(round(low + (min(max(x - self.INSET, 0.), width) / width) * (high - low)))

    def seek_source(self, source_ms):
        clip, page = self.owner.clip, self.owner.page
        if clip is None:
            return
        project_ms = source_to_project(clip, int(source_ms))
        if project_ms is None:
            return
        project_ms = max(clip.timeline_in_ms, min(clip.timeline_out_ms - 1, project_ms))
        page._seek(project_ms / 1000., cut_jump=True)
        page.timeline.set_playhead(project_ms)
        self.owner.refresh(force=True)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.owner.clip is None:
            return
        self._dragging = True
        self.pressed(event.position())
        event.accept()

    def pressed(self, point):
        self.seek_source(self.ms_at(point.x()))

    def mouseMoveEvent(self, event):
        if self._dragging:
            self.seek_source(self.ms_at(event.position().x()))

    def mouseReleaseEvent(self, event):
        self._dragging = False

    def playhead_line(self, painter, top, bottom):
        stamp = self.owner.stamp
        if stamp is None:
            return
        low, high = self.span()
        if not low <= stamp <= high:
            return
        painter.setPen(QPen(QColor(_theme().accent), 2.))
        x = self.x_of(stamp)
        painter.drawLine(QPointF(x, top), QPointF(x, bottom))


def short_time(ms):
    """m:ss.s — two of them fit over a narrow strip."""
    ms = max(0, int(ms))
    minutes, rest = divmod(ms, 60_000)
    return f'{minutes}:{rest / 1000:04.1f}'


LANE_RADIUS = 8


def row_wash(tint, faint=False):
    """The chosen row's highlight (``faint``: a row's own background, e.g. a group of rows added
    later) as a see-through colour, or None."""
    if tint is None:
        return None
    wash = QColor(tint)
    wash.setAlpha((19 if faint else 38) if _dark() else (16 if faint else 30))
    return wash


def paint_lane(painter, rect, *, top=False, bottom=False, wash=None, hatch=False):
    """The darker band behind the ruler and the key lanes (one band from the ruler to the last
    lane: only its outer corners are round). ``wash``: the row's highlight laid over it;
    ``hatch``: a lane that cannot have keys."""
    theme = _theme()
    shape = QPainterPath()
    if top or bottom:
        shape.addRoundedRect(rect, LANE_RADIUS, LANE_RADIUS)
        if top != bottom:
            square = QPainterPath()
            square.addRect(rect.adjusted(0, LANE_RADIUS, 0, 0) if top else rect.adjusted(0, 0, 0, -LANE_RADIUS))
            shape = shape.united(square)
    else:
        shape.addRect(rect)
    back = QColor(theme.input_surface)
    back.setAlpha(120 if _dark() else 190)
    painter.save()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(back)
    painter.drawPath(shape)
    if wash is not None:
        painter.setBrush(wash)
        painter.drawPath(shape)
    if hatch:
        painter.setClipPath(shape)
        stripe = QColor(theme.border)
        stripe.setAlpha(120 if _dark() else 150)
        painter.setPen(QPen(stripe, 2.))
        height = rect.height()
        x = rect.left() - height
        while x < rect.right():
            painter.drawLine(QPointF(x, rect.bottom()), QPointF(x + height, rect.top()))
            x += 7.
    painter.restore()


# Ruler label steps: the first that leaves room for a label between two ticks is used.
RULER_STEPS = (100, 200, 500, 1000, 2000, 5000, 10_000, 15_000, 30_000, 60_000, 120_000, 300_000, 600_000, 1_800_000)


def ruler_text(ms, step):
    """m:ss on whole seconds of a step of a second or more, m:ss.s otherwise."""
    ms = max(0, int(round(ms)))
    minutes, rest = divmod(ms, 60_000)
    if step >= 1000 and rest % 1000 == 0:
        return f'{minutes}:{rest // 1000:02d}'
    return f'{minutes}:{rest / 1000:04.1f}'


class TimeRuler(_Strip):
    def __init__(self, owner, parent=None):
        super().__init__(owner, parent)
        self.setFixedHeight(24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('点或拖动移动播放头')

    def label_font(self):
        font = QFont(self.font())
        font.setPixelSize(10)
        return font

    def marks(self):
        """(x, label, left / centre / right, major) of the ruler's ticks: the clip's two ends and
        round project times between them, labelled where a label fits."""
        clip = self.owner.clip
        if clip is None or clip.timeline_out_ms <= clip.timeline_in_ms:
            return []
        start, end = int(clip.timeline_in_ms), int(clip.timeline_out_ms)
        metrics = QFontMetrics(self.label_font())
        usable = max(1., self.width() - 2 * self.INSET)
        step = next((value for value in RULER_STEPS if usable * value / (end - start)
                     >= metrics.horizontalAdvance('0:00' if value >= 1000 else '0:00.0') + 12), RULER_STEPS[-1])
        low, high = self.span()
        ends = [(self.x_of(low), ruler_text(start, step), 'left'), (self.x_of(high), ruler_text(end, step), 'right')]
        taken = [(0., metrics.horizontalAdvance(ends[0][1]) + self.INSET),
                 (self.width() - self.INSET - metrics.horizontalAdvance(ends[1][1]), float(self.width()))]
        result = [(x, text, side, True) for x, text, side in ends]
        half = step // 2
        first = (start // half + 1) * half if half else end
        for ms in range(first, end, half or end):
            source = project_to_source(clip, ms)
            if source is None:
                continue
            x = self.x_of(source)
            text = ''
            if ms % step == 0:
                text = ruler_text(ms, step)
                wide = metrics.horizontalAdvance(text)
                left, right = x - wide / 2 - 4, x + wide / 2 + 4
                if any(left < b and a < right for a, b in taken):
                    text = ''
                else:
                    taken.append((left, right))
            result.append((x, text, 'centre', ms % step == 0))
        return result

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_lane(painter, QRectF(self.rect()), top=True)
        base = self.height() - .5
        painter.setPen(QPen(QColor(theme.border_strong), 1.))
        painter.drawLine(QPointF(0, base), QPointF(self.width(), base))
        if self.owner.clip is None:
            return
        font = self.label_font()
        painter.setFont(font)
        metrics = QFontMetrics(font)
        for x, text, side, major in self.marks():
            painter.setPen(QPen(QColor(theme.text_muted if major else theme.border_strong), 1.))
            painter.drawLine(QPointF(x, base - (6 if major else 3)), QPointF(x, base))
            if not text:
                continue
            wide = metrics.horizontalAdvance(text)
            left = {'left': x - 3, 'right': x - wide + 3}.get(side, x - wide / 2)
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(QRectF(left, 2, wide + 2, 12), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        stamp = self.owner.stamp
        low, high = self.span()
        if stamp is not None and low <= stamp <= high:
            x = self.x_of(stamp)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
            marker = QPainterPath()
            marker.addRoundedRect(QRectF(x - 5, base - 9, 10, 10), 3, 3)
            painter.drawPath(marker)


class TransformKeys:
    """What a row's ‹ ◆ › lane shows for the four transform properties: their keys in
    ``effects['video_keyframes']`` and the value playback draws there (``sampled_transform``, easing
    included, without 回弹 / 摆动 — like the numbers). A row whose keys live elsewhere passes an
    object with the same three methods to ``MotionList.add_row(data=...)``."""

    def __init__(self, names):
        self.names = tuple(names)

    def times(self, clip):
        """Source ms of the keys drawn as diamonds (those inside the clip)."""
        return keys.key_times(clip, self.names)

    def field(self, clip):
        """The value the line follows: the row's first value with keys (位置 X, 缩放 X …)."""
        curves = ((clip.effects or {}).get(MOTION) or {}) if clip is not None else {}
        return next((name for name in self.names if curves.get(name)), self.names[0])

    def points(self, clip):
        """[[source ms, value, easing], ...] of that value; the line needs two or more."""
        if clip is None:
            return []
        return ((clip.effects or {}).get(MOTION) or {}).get(self.field(clip)) or ()

    def value_at(self, clip, ms):
        key = self.field(clip)
        base = vars(clip.transform)
        return float(sampled_transform(base, clip.effects or {}, ms, modifiers=False).get(key, base.get(key, 0.)))


class KeyTrack(_Strip):
    """One property's keys. A one-line row: a flat line, a light tinted band from the first key to
    the last and the diamonds in its colour. A two-line row (``tall``): the value through its keys
    (``data.value_at``, the playback interpolation), the diamonds on that line."""
    PAD = 5             # room above and below the value line of a lane that draws its value

    def __init__(self, owner, name, parent=None, tall=False, data=None, kind=None):
        super().__init__(owner, parent)
        self.name, self.tall, self.last = name, bool(tall), False
        self.kind = kind or name
        self.data = data if data is not None else TransformKeys(keys.GROUPS[name])
        self.wash = None
        self._line = None
        self.setFixedHeight(TALL_H if self.tall else LINE_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('点菱形跳到那个关键帧并调缓动；点空白处移动播放头')

    def _data_revision(self):
        clip=self.owner.clip
        project=getattr(getattr(self.owner,'page',None),'project',None)
        state=vars(project).get('_studio_state_runtime') if project is not None else None
        if state is None or clip is None:
            return None
        self._held_input=clip,clip.effects
        return id(clip),id(clip.effects),state.revision,clip.source_in_ms,clip.source_out_ms

    def times(self):
        clip=self.owner.clip
        if clip is None:return []
        revision=self._data_revision()
        if revision is not None and revision==getattr(self,'_times_revision',None):
            return self._times
        self._times_revision=revision
        self._times=self.data.times(clip)
        return self._times

    def value_at(self, ms):
        return float(self.data.value_at(self.owner.clip, ms))

    def value_line(self):
        """([(source ms, value)] across the lane, lowest key value, highest key value), or None
        for a one-line row and for fewer than two keys. One sample every two pixels, and one on
        each side of every key so a 定格 step lands on its key."""
        clip = self.owner.clip
        if clip is None or not self.tall:
            return None
        points = self.data.points(clip)
        if len(points) < 2:
            return None
        low_ms, high_ms = self.span()
        revision=self._data_revision()
        stamp = (revision if revision is not None else repr(points), low_ms, high_ms, self.width())
        if self._line is not None and self._line[0] == stamp:
            return self._line[1:]
        values = [float(point[1]) for point in points]
        count = max(2, int(max(1., self.width() - 2 * self.INSET) // 2))
        times = {low_ms + (high_ms - low_ms) * index / count for index in range(count + 1)}
        for point in points:
            if low_ms <= point[0] <= high_ms:
                times.update((point[0], max(low_ms, point[0] - 1)))
        line = [(ms, self.value_at(ms)) for ms in sorted(times)]
        self._line = (stamp, line, min(values), max(values))
        return self._line[1:]

    def y_of(self, value, low, high):
        """Height of ``value`` in a tall lane: the lowest key at the bottom, the highest at the top."""
        if high - low <= 1e-9 * max(1., abs(high), abs(low)):
            return self.height() / 2
        top, bottom = self.PAD, self.height() - self.PAD
        fraction = max(-.2, min(1.2, (value - low) / (high - low)))
        return bottom - (bottom - top) * fraction

    def pressed(self, point):
        self.owner.select(self.name)
        near = [ms for ms in self.times() if abs(self.x_of(ms) - point.x()) <= 6]
        if near:
            self._dragging = False
            chosen = min(near, key=lambda ms: abs(self.x_of(ms) - point.x()))
            self.seek_source(chosen)
            if self.name in keys.GROUPS:          # the easing editor writes video_keyframes only
                self.owner.key_picked.emit(self.name, int(chosen))
        else:
            self.owner.key_cleared.emit()
            super().pressed(point)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        tint = colour(self.kind)
        paint_lane(painter, QRectF(self.rect()), bottom=self.last,
                   wash=row_wash(tint) if self.owner.active() == self.name else row_wash(self.wash, faint=True))
        middle = self.height() / 2
        times = self.times()
        line = self.value_line()
        heights = {}
        if line is not None:
            samples, low, high = line
            geometry=(id(samples),self.width(),self.height(),self.span())
            if geometry!=getattr(self,'_path_geometry',None) or self._path_points is not samples:
                path = QPainterPath(QPointF(self.x_of(samples[0][0]), self.y_of(samples[0][1], low, high)))
                for ms,value in samples[1:]:
                    path.lineTo(QPointF(self.x_of(ms),self.y_of(value,low,high)))
                self._curve_path,self._path_geometry,self._path_points=path,geometry,samples
                self._key_heights={ms:self.y_of(value,low,high) for ms,value in samples}
                for ms in times:
                    if ms not in self._key_heights:
                        self._key_heights[ms]=self.y_of(self.value_at(ms),low,high)
            path=self._curve_path
            ink = QColor(tint)
            ink.setAlphaF(.85)
            painter.setPen(QPen(ink, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
            heights = self._key_heights
        else:
            painter.setPen(QPen(QColor(theme.border_strong if self.tall else theme.border), 1.,
                                Qt.PenStyle.DashLine if self.tall else Qt.PenStyle.SolidLine))
            painter.drawLine(QPointF(self.INSET, middle), QPointF(self.width() - self.INSET, middle))
            if len(times) > 1:
                band = QColor(tint)
                band.setAlpha(0x55 if not _dark() else 0x66)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(band)
                left, right = self.x_of(times[0]), self.x_of(times[-1])
                painter.drawRoundedRect(QRectF(left, middle - 4, max(1., right - left), 8), 4, 4)
        stamp = self.owner.stamp
        columns = {}
        for ms in times:
            x = self.x_of(ms)
            if -7 <= x <= self.width()+7 and (round(x) not in columns or ms == stamp):
                columns[round(x)] = ms
        for ms in columns.values():
            x, y = self.x_of(ms), heights.get(ms, middle)
            here = ms == stamp
            size = 6.5 if here else 5.
            diamond = QPolygonF([QPointF(x, y - size), QPointF(x + size, y),
                                 QPointF(x, y + size), QPointF(x - size, y)])
            painter.setPen(QPen(tint, 1.5) if here else Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.surface) if here else tint)
            painter.drawPolygon(diamond)
        self.playhead_line(painter, 0, self.height())


class AnchorLane(_Strip):
    """The 锚点 row's lane: the anchor has no keys, so it is hatched; a click still moves the playhead."""

    def __init__(self, owner, parent=None):
        super().__init__(owner, parent)
        self.name, self.tall, self.last = 'anchor', False, False
        self.kind, self.wash = 'anchor', None
        self.setFixedHeight(LINE_H)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip('锚点不能打关键帧；点这里移动播放头')

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_lane(painter, QRectF(self.rect()), bottom=self.last, hatch=True)
        painter.setOpacity(.45)
        self.playhead_line(painter, 0, self.height())


# ------------------------------------------------------------ rows


def style_number(spin, name):
    """A large coloured number without a frame or arrows; drags left / right."""
    from PySide6.QtWidgets import QAbstractSpinBox
    spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
    spin.setFrame(False)
    spin.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    spin.scrub_shift_fast = True
    spin.setProperty('motionNumber', name)
    spin.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
    spin.setMinimumWidth(30)
    spin.setFixedHeight(26)
    if getattr(spin, '_motion_underline', None) is None:
        spin._motion_underline = _Underline(spin)


# 2026-12-09 (user): the numbers of every row start at the same x, and the second number of
# 位置 / 缩放 too; a wide column no longer spreads (or centres) them.
NUMBER_IDEAL, NUMBER_LEAST, NUMBER_GAP, EXTRA_ROOM = 72, 40, 8, 34


def value_slots(width):
    """(number width, x of the second number) for a numbers column ``width`` wide.

    The same for every row of a list, so the columns line up; room for the 缩放 row's link
    button (``EXTRA_ROOM``) is kept on every row."""
    slot = max(NUMBER_LEAST, min(NUMBER_IDEAL, (int(width) - EXTRA_ROOM - 2 * NUMBER_GAP) // 2))
    return slot, slot + NUMBER_GAP


class _Underline(QWidget):
    """The dotted line under a number, as long as the number's text (it was the field's border)."""

    def __init__(self, spin):
        super().__init__(spin)
        self.spin, self.shown = spin, None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        line = spin.lineEdit()
        line.textChanged.connect(self.place)
        line.installEventFilter(self)
        spin.installEventFilter(self)
        self.place()

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.FontChange, QEvent.Type.StyleChange,
                    QEvent.Type.Show, QEvent.Type.EnabledChange, QEvent.Type.Polish):
            QTimer.singleShot(0, self.place)
        elif kind == QEvent.Type.Paint and watched is not self.spin and self.spin.lineEdit().text() != self.shown:
            # A spin box sets its text with the signals blocked: a new value only shows up here,
            # before the number is drawn (the line is drawn after it, in the same pass).
            self.place()
        return False

    def text_rect(self):
        """Where the number's text is drawn, in the spin box (left aligned, see ``style_number``)."""
        line = self.spin.lineEdit()
        inner = line.contentsRect()
        left = line.x() + inner.left() + line.textMargins().left() + 2      # QLineEdit's own side margin
        width = QFontMetrics(line.font()).horizontalAdvance(line.text())
        return QRectF(left, line.y(), max(8, min(width, self.spin.width() - left - 1)), line.height())

    def place(self):
        try:
            rect = self.text_rect()
        except RuntimeError:            # the spin box is gone
            return
        self.shown = self.spin.lineEdit().text()
        self.setGeometry(round(rect.left()), self.spin.height() - 2, round(rect.width()), 2)
        self.raise_()
        self.update()

    def paintEvent(self, _event):
        name = self.spin.property('motionNumber')
        tint = colour(name) if name in COLORS else QColor(_theme().text)
        if not self.spin.isEnabled():
            tint = QColor(_theme().border)
        painter = QPainter(self)
        painter.setPen(QPen(tint, 1, Qt.PenStyle.DotLine))
        painter.drawLine(0, 0, self.width(), 0)


class ValueGrid(QWidget):
    """One row's numbers in fixed columns; other controls (link, blend chip) after them."""

    def __init__(self, widgets, parent=None):
        super().__init__(parent)
        self.numbers = [widget for widget in widgets if hasattr(widget, 'value')]
        self.extras = [widget for widget in widgets if not hasattr(widget, 'value')]
        for widget in widgets:
            widget.setParent(self)

    @staticmethod
    def _size(widget):
        hint = widget.sizeHint()
        return (max(widget.minimumWidth(), min(widget.maximumWidth(), hint.width())),
                max(widget.minimumHeight(), min(widget.maximumHeight(), hint.height())))

    def place(self):
        width, height = self.width(), self.height()
        slot, second = value_slots(width)
        for index, spin in enumerate(self.numbers[:2]):
            if spin.minimumWidth() > slot:          # the page asks 80 px of its boxes elsewhere
                spin.setMinimumWidth(NUMBER_LEAST)
            tall = self._size(spin)[1]
            spin.setGeometry(index * second, (height - tall) // 2, slot, tall)
        # Extras start in a third column (the link under nothing, the blend chip under it) and
        # move left when the column is too narrow, never over a number.
        x, low = 2 * second, second * min(2, len(self.numbers))
        for widget in self.extras:
            if widget.isHidden():
                continue
            wide, tall = self._size(widget)
            left = max(low, min(x, width - wide))
            widget.setGeometry(left, (height - tall) // 2, wide, tall)
            x = low = left + wide + 4

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:     # a chip's text (and width) changed
            self.place()
        return super().event(event)

    def sizeHint(self):
        return QSize(VALUE_W, 42)


class TrimmedSpin(ScrubDoubleSpinBox):
    """A number that reads 50 / 33.3 / 12.25: no trailing zeros, the stored decimals kept (锚点)."""

    def textFromValue(self, value):
        locale = self.locale()
        text = locale.toString(float(value), 'f', self.decimals()).replace(locale.groupSeparator(), '')
        point = locale.decimalPoint()
        if point in text:
            text = text.rstrip('0').rstrip(point)
        return text


def text_offset(spin):
    """Where a styled number's text starts inside its box (``_Underline`` knows)."""
    underline = getattr(spin, '_motion_underline', None)
    try:
        return max(0, round(underline.text_rect().left())) if underline is not None else 0
    except RuntimeError:
        return 0


class NumberLine(QWidget):
    """A row's numbers placed by hand (A3). Under a two-line row's name they start at ``indent``
    in equal slots, so 位置 and 缩放 share their columns and 不透明度 starts with them; the blend
    chip takes the next slot and moves left when the column is narrow, never over the number. A
    one-line row (``indent`` 0) gives a single number the whole room, two numbers a slot each."""

    def __init__(self, widgets, indent=0, parent=None):
        super().__init__(parent)
        self.indent = indent
        self.font_px = TEXT_PX                           # the row's number size (``restyle`` sets it)
        self.numbers = [widget for widget in widgets if hasattr(widget, 'value')]
        self.extras = [widget for widget in widgets if not hasattr(widget, 'value')]
        for widget in widgets:
            widget.setParent(self)
        for spin in self.numbers:
            spin.setFixedHeight(NUMBER_H)
            spin.lineEdit().textChanged.connect(lambda _text, spin=spin: self.fit(spin))
            spin.lineEdit().installEventFilter(self)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(NUMBER_H)

    def gap(self):
        return SLOT_GAP if self.indent else INLINE_GAP

    def slot(self):
        room = self.width() - self.indent
        columns = max(len(self.numbers), 2 if self.extras else 1)
        if columns == 1 and not self.indent:
            # 2026-12-10: a single number takes the first column of the two every row shares
            # (its text may run on into the second: nothing stands there).
            return max(NUMBER_LEAST, (room - self.gap()) // 2)
        if columns == 1:
            return max(NUMBER_LEAST, room)
        # Three short numbers (0° 0° 0°) under a name, or two beside one (锚点 50 50), may be narrower.
        least = NUMBER_LEAST if columns < 3 and self.indent else 30
        return max(least, min(SLOT_MAX, (room - self.gap() * (columns - 1)) // columns))

    def place(self):
        height, slot, gap = self.height(), self.slot(), self.gap()
        end = self.indent
        for index, spin in enumerate(self.numbers):
            spin.setFixedHeight(NUMBER_H)                   # the page's field height is taller
            if spin.minimumWidth() > min(slot, NUMBER_LEAST):   # the page asks 80 px of its boxes elsewhere
                spin.setMinimumWidth(min(slot, NUMBER_LEAST))
            left = self.indent + index * (slot + gap)
            shift = min(text_offset(spin), left) if self.indent else 0   # the text starts under the name
            wide = slot + shift
            if len(self.numbers) == 1 and not self.extras:
                wide = max(wide, self.width() - left)       # a long single number (-180.0°) is not cut
            spin.setGeometry(left - shift, (height - spin.height()) // 2, wide, spin.height())
            self.fit(spin)
            underline = getattr(spin, '_motion_underline', None)
            end = max(end, left - shift + (underline.text_rect().right() if underline is not None else slot))
        x, low = self.indent + max(1, len(self.numbers)) * (slot + gap), end + 4
        for widget in self.extras:
            if widget.isHidden():
                continue
            wide, tall = ValueGrid._size(widget)
            left = max(low, min(x, self.width() - wide))
            wide = max(16, min(wide, self.width() - round(left)))     # a long blend name stops at ‹ ◇ ›
            widget.setGeometry(round(left), (height - tall) // 2, wide, tall)
            x = low = left + wide + 4

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.place()

    def event(self, event):
        if event.type() == QEvent.Type.LayoutRequest:     # a chip's text (and width) changed
            self.place()
        return super().event(event)

    def _fits(self, spin):
        font = QFont(spin.lineEdit().font())
        room = spin.width() - text_offset(spin) - 3
        size = self.font_px
        while size > FIT_LEAST:
            font.setPixelSize(size)
            if QFontMetrics(font).horizontalAdvance(spin.text()) <= room:
                break
            size -= 1
        return size

    def fit(self, spin):
        """The row's number size, or the largest smaller one (down to ``FIT_LEAST``) at which the
        whole text fits its box: -180.0° in a one-line row's room, 1000.0 under a name. 2026-12-10:
        one size for all the numbers of a row (方向 -22° -40° 22° do not come in two sizes)."""
        boxes = list(self.numbers) if spin in self.numbers else [spin]
        size = min(self._fits(box) for box in boxes)
        for box in boxes:
            box._fit_text = box.lineEdit().text()
            if getattr(box, '_fit_px', None) != size:
                box._fit_px = size          # always its own size: a removed sheet leaves the small font behind
                box.setStyleSheet(f'QAbstractSpinBox {{ font-size: {size}px; }}')

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Paint:
            # A value loaded with the spin box's signals blocked shows up first here (see _Underline).
            spin = next((s for s in self.numbers if s.lineEdit() is watched), None)
            if spin is not None and watched.text() != getattr(spin, '_fit_text', None):
                spin._fit_text = watched.text()
                QTimer.singleShot(0, lambda: self._fit_later(spin))
        return False

    def _fit_later(self, spin):
        try:
            self.fit(spin)
        except RuntimeError:                # the row was closed in between
            pass

    def sizeHint(self):
        return QSize(LEFT_W - 6, NUMBER_H)


def _bold_width(label):
    """The name's width in its chosen (heaviest) weight, so choosing a row moves nothing."""
    font = QFont(label.font())
    font.setPixelSize(13)
    font.setWeight(QFont.Weight.ExtraBold)
    return QFontMetrics(font).horizontalAdvance(label.text()) + 1


def _head(name, title):
    """The left column (``LEFT_W``): the row's icon and a name cell as wide as the list's longest
    name (``MotionList.restyle``), so every row's numbers start at one x; the caller adds the rest."""
    head = QWidget()
    head.setFixedWidth(LEFT_W)
    line = QHBoxLayout(head)
    line.setContentsMargins(4, 0, 2, 0)
    line.setSpacing(0)                     # gaps are explicit: the numbers need every pixel
    icon = _Icon(name, size=ICON_PX, block=False)
    label = QLabel(title)
    label.setObjectName('motionRowName')
    cell = QWidget()
    cell.setObjectName('motionNameCell')
    inside = QHBoxLayout(cell)
    inside.setContentsMargins(0, 0, 0, 0)
    inside.setSpacing(3)
    inside.addWidget(label)
    inside.addStretch(1)
    line.addWidget(icon)
    line.addSpacing(6)
    line.addWidget(cell)
    line.addSpacing(NAME_GAP)
    return head, icon, label, line, cell


def _assemble(row, head, track):
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 2, 0)
    layout.setSpacing(0)
    layout.addWidget(head)
    layout.addSpacing(LANE_GAP)
    layout.addWidget(track, 1)


class MotionRow(QFrame):
    """One property. Two lines when it has two or three numbers or a blend chip (icon, name, the
    等比 link and ‹ ◆ › above, the numbers below), otherwise one; its lane is as tall as the row.
    ``kind`` picks the icon and colour (default: ``name``), ``data`` what the lane draws (default:
    ``TransformKeys``), ``wash`` an optional faint background colour for the row."""

    def __init__(self, owner, name, title, values, property_keys, *, kind=None, data=None, wash=None):
        super().__init__()
        self.owner, self.name, self.values, self.keys = owner, name, list(values), property_keys
        self.kind, self.wash = kind or name, wash
        self.setObjectName('motionRow')
        numbers = [widget for widget in self.values if hasattr(widget, 'value')]
        below = [widget for widget in self.values if widget.objectName() == 'motionBlendChip']
        beside = [widget for widget in self.values if widget not in numbers and widget not in below]
        self.tall = False                       # one line since 2026-12-10
        self.curve = len(numbers) > 1 or bool(below)    # its lane draws the value through the keys
        self.setFixedHeight(LINE_H)
        self.head, self.icon, self.label, line, self.cell = _head(self.kind, title)
        self.beside, self.below = beside, below
        for widget in beside:                   # the 等比 link: in the name cell, after 缩放
            self.cell.layout().insertWidget(1, widget)
        for spin in numbers:                    # the ↔ pointer says it drags; no dotted line
            underline = getattr(spin, '_motion_underline', None)
            if underline is not None:
                underline.hide()
        property_keys.layout().setSpacing(0)
        property_keys.prev.setFixedSize(9, 22)             # ‹ ◆ › in 36 px, as in the draft
        property_keys.next.setFixedSize(9, 22)
        property_keys.diamond.setFixedSize(18, 18)
        drop = property_keys.add_drop() if callable(getattr(property_keys, 'add_drop', None)) else None
        if drop is not None:
            drop.setFixedSize(DROP_W, 22)
        self.box = NumberLine(numbers + below)
        line.addWidget(self.box, 1)
        line.addSpacing(2)
        line.addWidget(property_keys)
        self.track = KeyTrack(owner, name, tall=self.curve, data=data, kind=self.kind)
        self.track.wash = wash
        _assemble(self, self.head, self.track)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        self.owner.select(self.name)
        super().mousePressEvent(event)

    def contextMenuEvent(self, event):
        """Right click: clear this value's keys (as its ×), or every key of the card."""
        self.owner.select(self.name)
        menu = QMenu(self)
        drop = getattr(self.keys, 'drop', None)
        from ..i18n import tr
        own = menu.addAction(tr('清除「{name}」的关键帧', name=self.label.text()))
        own.setEnabled(drop is not None and not drop.isHidden())
        own.triggered.connect(lambda: self.keys.drop_keys())
        every = menu.addAction(tr('清除全部关键帧'))
        every.setEnabled(keys.keyed_anything(self.owner.clip))
        every.triggered.connect(self.owner.clear_all)
        menu.exec(event.globalPos())
        event.accept()


ANCHOR_TIP = ('锚点：缩放和旋转围着它进行。数字是画面宽、高的百分比（0 在左上，100 在右下）；'
              '按住左右拖或双击输入，锚点移动、画面位置保持不动。锚点不能打关键帧。')


class AnchorRow(QFrame):
    """锚点 under 缩放 (2026-12-09, A3; it replaced the 3×3 grid). X and Y are percent of the
    picture — the values the grid wrote, ``transform.anchor_x / anchor_y`` × 100 — and a change
    moves the anchor with the picture held still (the page commits it through ``apply_anchor``,
    one undo step). The anchor has no keys: no ‹ ◆ ›, a hatched lane."""
    name, kind, tall, wash = 'anchor', 'anchor', False, None

    def __init__(self, owner, values):
        super().__init__()
        self.owner, self.values = owner, list(values)
        self.setObjectName('motionRow')
        self.setFixedHeight(LINE_H)
        self.head, self.icon, self.label, line, self.cell = _head('anchor', '锚点')
        self.box = NumberLine(self.values)
        for spin in self.values:
            underline = getattr(spin, '_motion_underline', None)
            if underline is not None:
                underline.hide()
        line.addWidget(self.box, 1)
        line.addSpacing(2 + KEYS_COLUMN)          # no keys: the numbers keep the other rows' columns
        for widget in (self.head, self.icon, self.label):
            widget.setToolTip(ANCHOR_TIP)
        self.track = AnchorLane(owner)
        _assemble(self, self.head, self.track)


class _Picker(QObject):
    """Choosing a row by touching any of its numbers or buttons."""

    def __init__(self, owner, name):
        super().__init__(owner)
        self.owner, self.name = owner, name

    def eventFilter(self, _watched, event):
        if event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.FocusIn):
            self.owner.select(self.name)
        return False


class MotionList(QWidget):
    """Header (hint + ruler), the property rows and 锚点, in the order they were added."""
    selected = Signal(str)
    # 2026-12-06 (user): the easing editor opens when a diamond is clicked, and closes on a click
    # on an empty part of a key track.
    key_picked = Signal(str, int)
    key_cleared = Signal()
    HINT = '按住数字左右拖动改值：Shift 快 · Alt 细；双击数字直接输入。点关键帧轨道上的菱形调缓动。'

    def __init__(self, page, parent=None):
        super().__init__(parent)
        self.page = page
        self.setObjectName('motionList')
        self.rows: dict[str, MotionRow] = {}          # the rows with keys, by property
        self.order = []                               # every row, top to bottom (锚点 too)
        self.anchor_row = None
        self.clip, self.stamp, self._state = None, None, None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)                          # the lanes touch: one band, one playhead line
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 2, 0)
        header.setSpacing(0)
        # 2026-12-10 (user): the hint line is gone (a tooltip here and on each name); its place
        # holds 清除全部关键帧 while the clip has any keys.
        self.hint = QWidget()
        self.hint.setObjectName('motionListCorner')
        self.hint.setFixedWidth(LEFT_W)
        self.hint.setToolTip(self.HINT)
        corner = QHBoxLayout(self.hint)
        corner.setContentsMargins(2, 0, 0, 2)
        corner.setSpacing(0)
        self.clear_button = QToolButton(self.hint)
        self.clear_button.setObjectName('motionClearAll')
        self.clear_button.setText('清除全部关键帧')
        self.clear_button.setToolTip('清除这个片段全部变换和 3D 值的关键帧，各自保留播放头处的值（一步撤销）')
        self.clear_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clear_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.clear_button.clicked.connect(self.clear_all)
        held = self.clear_button.sizePolicy()
        held.setRetainSizeWhenHidden(True)          # the ruler's row keeps its height
        self.clear_button.setSizePolicy(held)
        self.clear_button.hide()
        corner.addWidget(self.clear_button, 0, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom)
        corner.addStretch(1)
        header.addWidget(self.hint)
        header.addSpacing(LANE_GAP)
        self.ruler = TimeRuler(self)
        header.addWidget(self.ruler, 1)
        layout.addLayout(header)
        self.body = layout
        self.timer = QTimer(self, interval=90)
        self.timer.timeout.connect(self.follow_clock)
        if hasattr(page, 'undo_stack'):
            getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(lambda *_: self.isVisible() and self.refresh(force=True))
        self.ease = None

    def follow_clock(self):
        self.refresh()

    def clear_all(self):
        done = keys.clear_all_keys(self.page)
        self.refresh(force=True)
        return done
        for row in self.rows.values():
            if row.keys.isVisible():
                row.keys.refresh()

    def _append(self, row, after=None):
        above = next((each for each in self.order if each.name == after), None)
        if above is None:
            self.order.append(row)
            self.body.addWidget(row)
        else:
            self.order.insert(self.order.index(above)+1, row)
            self.body.insertWidget(self.body.indexOf(above)+1, row)
        self._close_band()
        self.restyle()

    def _close_band(self):
        shown = [each for each in self.order if not each.isHidden()]
        for each in self.order:
            each.track.last = bool(shown) and each is shown[-1]     # the band's round corners end at the last lane
            each.track.update()

    def set_row_visible(self, name, shown):
        """Show or hide a row (the 3D rows of a flat layer are hidden); the band closes at the last one shown."""
        row = self.rows.get(name)
        if row is not None and row.isHidden() == bool(shown):
            row.setVisible(bool(shown))
            self._close_band()

    def add_row(self, name, title, values, property_keys, *, kind=None, data=None, wash=None, after=None):
        """Append a property row under the rows added before it (the order on screen), or right
        under the row named ``after``.

        ``values``: the row's number boxes (styled with ``style_number(box, kind)``) and at most one
        other control beside the name (the 等比 link) or a ``motionBlendChip`` under the numbers.
        One number makes a one-line row, two or three numbers (or the chip) a two-line row with a
        taller lane that draws the value. ``property_keys``: the ‹ ◆ › widget — ``prev``,
        ``diamond``, ``next`` buttons and ``refresh()`` (``video_property_keys.PropertyKeys`` or
        one that writes keys somewhere else). ``data``: what the lane shows, an object with
        ``times(clip)``, ``points(clip)`` and ``value_at(clip, ms)`` (default ``TransformKeys`` over
        ``video_property_keys.GROUPS[name]``). ``kind``: icon and colour (a key of ``COLORS``).
        ``wash``: a faint background colour for the row (a group of rows). Rows whose name is not a
        ``GROUPS`` entry cannot be chosen for Alt+K and do not open the easing editor."""
        property_keys.clock_owner = self
        timer = getattr(property_keys, 'timer', None)
        if timer is not None:
            timer.stop()
        row = MotionRow(self, name, title, values, property_keys, kind=kind, data=data, wash=wash)
        self.rows[name] = row
        for widget in list(values) + [property_keys.prev, property_keys.diamond, property_keys.next]:
            widget.installEventFilter(_Picker(self, name))
            line = getattr(widget, 'lineEdit', None)
            if callable(line):
                line().installEventFilter(_Picker(self, name))
        self._append(row, after)
        return row

    def add_anchor_row(self, values):
        self.anchor_row = row = AnchorRow(self, values)
        self._append(row)
        return row

    def strips(self):
        return [self.ruler, *(row.track for row in self.order)]

    def active(self):
        return keys.active_group(self.page)

    def select(self, name):
        if name not in keys.GROUPS:
            return
        changed = self.active() != name
        self.page._active_key_group = name
        if changed:
            self.restyle()
            self.selected.emit(name)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh(force=True)
        self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self, force=False):
        page = self.page
        clip = None
        if getattr(page, 'project', None) is not None and hasattr(page, '_selected_video_clip'):
            clip = page._selected_video_clip()[1]
        stamp = keys.playhead_source_ms(page, clip) if clip is not None else None
        motion = ((clip.effects or {}).get(keys.MOTION) if clip is not None else None)
        state = (id(clip), id(motion), stamp, clip.source_in_ms if clip else None,
                 clip.source_out_ms if clip else None, self.active())
        if state == self._state and not force:
            return
        new_clip = clip is not self.clip
        if new_clip and clip is not None and not keys.key_times(clip, keys.GROUPS[self.active()]):
            # A newly selected clip opens on its first animated row.
            first = next((name for name in keys.GROUPS if keys.key_times(clip, keys.GROUPS[name])), None)
            if first is not None:
                self.page._active_key_group = first
                self.restyle()
                state = state[:-1] + (first,)
        previous = self._state
        self._state = state
        self.clip, self.stamp = clip, stamp
        self.clear_button.setVisible(keys.keyed_anything(clip) and not self._locked(clip))
        if previous and previous[:2] == state[:2] and previous[3:] == state[3:] and getattr(page.video, 'playback_intended', False):
            prior_stamp = previous[2]
            for strip in self.strips():
                if stamp is None or prior_stamp is None or round(strip.x_of(stamp)) != round(strip.x_of(prior_stamp)):
                    strip.update()
            return
        for strip in self.strips():
            strip.update()
        if self.ease is not None:
            if new_clip:
                self.ease.set_open(False)          # another clip: its keys have not been clicked yet
                self.ease.follow_row()
            else:
                self.ease.refresh()

    def _locked(self, clip):
        if clip is None or not hasattr(self.page, '_selected_video_clip'):
            return False
        from ..timeline.studio_clip_edit import video_track_locked
        track = self.page._selected_video_clip()[0]
        return bool(track is not None and video_track_locked(self.page.project, track))

    def restyle(self):
        theme = _theme()
        active = self.active()
        self.clear_button.setStyleSheet(
            f"QToolButton#motionClearAll {{ background: transparent; border: 0; border-radius: 6px; padding: 1px 4px;"
            f" color: {theme.text_secondary}; font-size: 12px; font-weight: 600; }}"
            f" QToolButton#motionClearAll:hover {{ background: {theme.surface_elevated}; color: {theme.warning}; }}")
        # One name column for every row: the longest name (in its chosen weight) and, for 缩放, the link.
        cell = max((_bold_width(row.label) + sum(3 + LINK_PX for _ in getattr(row, 'beside', ())) for row in self.order),
                   default=0)
        for row in self.order:
            on = row.name == active
            tint = colour(row.kind)
            back = row_wash(tint) if on else row_wash(row.wash, faint=True)
            row.setStyleSheet(
                f"QFrame#motionRow {{ background: {back.name(QColor.NameFormat.HexArgb) if back else 'transparent'};"
                f" border-radius: 8px; }}"
                f" QLabel#motionRowName {{ color: {theme.text if on else theme.text_secondary}; font-size: {TEXT_PX}px;"
                f" font-weight: {700 if on else 500}; }}"
                f" QAbstractSpinBox {{ background: transparent; border: 0; color: {tint.name()};"
                f" font-size: {TEXT_PX}px; font-weight: 700; padding: 0 1px; border-radius: 4px;"
                f" min-height: {NUMBER_H}px; max-height: {NUMBER_H}px; }}"
                f" QAbstractSpinBox:hover {{ background: {theme.surface_elevated}; }}"
                f" QAbstractSpinBox:disabled {{ color: {theme.disabled}; }}")
            for chip in getattr(row, 'below', ()):
                style_blend_chip(chip)
            for widget in getattr(row, 'beside', ()):      # the 等比 link: icon-sized, in the name cell
                widget.setFixedSize(LINK_PX, LINK_PX)
                widget.setIconSize(QSize(LINK_PX - 6, LINK_PX - 6))
                widget.setStyleSheet(
                    f"QToolButton {{ background: transparent; border: 0; border-radius: 5px; min-width: {LINK_PX}px;"
                    f" max-width: {LINK_PX}px; min-height: {LINK_PX}px; max-height: {LINK_PX}px; padding: 0; }}"
                    f" QToolButton:checked {{ background: {row_wash(tint).name(QColor.NameFormat.HexArgb)}; }}"
                    f" QToolButton:hover {{ background: {theme.surface_elevated}; }}")
            row.label.setFixedWidth(_bold_width(row.label))
            row.label.setToolTip(self.HINT)
            row.cell.setFixedWidth(cell)
            row.box.font_px = TEXT_PX
            row.icon.update()
            row.track.update()
            row.box.place()

    refresh_theme_palette = restyle


# ------------------------------------------------------------ blend chip


def style_blend_chip(chip):
    """The chip's colours from the theme in use (again on a theme change: ``MotionList.restyle``)."""
    theme = _theme()
    chip.setStyleSheet(f"QToolButton#motionBlendChip {{ font-size: 11px; color: {theme.text_secondary};"
                       f" border: 1px solid {theme.border}; background: {theme.input_surface}; border-radius: 6px;"
                       f" padding: 0 4px; min-width: 0px; }}"
                       f" QToolButton#motionBlendChip::menu-indicator {{ image: none; width: 0; }}")


def blend_chip(page):
    """「正常 ▾」: the blend mode as a small chip; the hidden combo stays the source of truth.

    2026-12-10 (user: too few modes): the menu has Photoshop's groups (``blend_modes.GROUPS``) with a
    line between them, and the mode in use checked."""
    from PySide6.QtGui import QActionGroup
    from ..playback.blend_modes import GROUPS
    chip = QToolButton()
    chip.setObjectName('motionBlendChip')
    chip.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    chip.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
    chip.setToolTip('混合模式')
    chip.setAccessibleName('混合模式')
    menu = QMenu(chip)
    menu.setObjectName('blendModeMenu')
    combo = page.video_blend_mode
    exclusive = QActionGroup(menu)
    exclusive.setExclusive(True)
    actions = {}

    def pick(value):
        index = combo.findData(value)
        if index >= 0 and combo.currentIndex() != index:
            combo.setCurrentIndex(index)
            page._video_effects_control_committed()
        elif index >= 0:
            sync()

    for number, group in enumerate(GROUPS):
        if number:
            menu.addSeparator()
        for value in group:
            index = combo.findData(value)
            if index < 0:
                continue
            action = menu.addAction(combo.itemText(index))
            action.setCheckable(True)
            action.setData(value)
            exclusive.addAction(action)
            action.triggered.connect(lambda _checked=False, v=value: pick(v))
            actions[value] = action
    chip.setMenu(menu)

    def sync(*_):
        chip.setText((combo.currentText() or '正常') + ' ▾')
        chip.setEnabled(combo.isEnabled())
        current = actions.get(str(combo.currentData() or 'normal'))
        if current is not None:
            current.setChecked(True)
    combo.currentIndexChanged.connect(sync)
    sync()
    style_blend_chip(chip)
    chip.setFixedHeight(20)
    chip.sync = sync
    return chip


# ------------------------------------------------------------ easing editor


class EaseCurve(QWidget):
    """Horizontal influence rails, with the graph halves as fallback drag areas."""
    moved = Signal(str, float)      # side, percent (while dragging)
    finished = Signal()

    PAD = 18
    HANDLE_HIT_RADIUS = 14

    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(160)
        self.setMouseTracking(True)
        self.setToolTip('拖圆点或左右半边调整「出」「入」，双击圆点归零')
        self._drag = None
        self._hover = None

    def box(self):
        return QRectF(self.PAD, self.PAD, self.width() - 2 * self.PAD, self.height() - 2 * self.PAD)

    def handle_points(self, curve):
        out, inn = easing.out_influence(curve), easing.in_influence(curve)
        if out is None or inn is None:
            return {}
        box = self.box()
        return {
            'out': QPointF(box.left() + box.width() * out / 100, box.bottom()),
            'in': QPointF(box.right() - box.width() * inn / 100, box.top()),
        }

    def _hit_handle(self, pos):
        for side, point in self.handle_points(self.editor.shown_curve()).items():
            offset = pos - point
            if offset.x() ** 2 + offset.y() ** 2 <= self.HANDLE_HIT_RADIUS ** 2:
                return side
        return None

    def _set_hover(self, side):
        if side != self._hover:
            self._hover = side
            self.update()

    def leaveEvent(self, event):
        self._set_hover(None)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or not self.editor.editable():
            return
        pos = event.position()
        side = self._hit_handle(pos) or ('out' if pos.x() < self.width() / 2 else 'in')
        value = self.editor.influence(side)
        if value is None:
            return
        self._drag = (side, pos.x(), value, value)
        self.update()
        event.accept()

    def mouseMoveEvent(self, event):
        if self._drag is None:
            hit = self._hit_handle(event.position()) if self.testAttribute(Qt.WidgetAttribute.WA_SetCursor) else None
            self._set_hover(hit)
            return
        side, start, value, last = self._drag
        delta = (event.position().x() - start) / max(1., self.box().width()) * 100
        percent = max(0., min(100., round(value + (delta if side == 'out' else -delta), 1)))
        if percent != last:
            self._drag = (side, start, value, percent)
            self.moved.emit(side, percent)
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag is not None and event.button() == Qt.MouseButton.LeftButton:
            self._drag = None
            self.finished.emit()
            self._set_hover(self._hit_handle(event.position()))
            self.update()
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.editor.editable():
            side = self._hit_handle(event.position())
            if side is not None:
                self._drag = None
                self.moved.emit(side, 0.)
                self.finished.emit()
                self._set_hover(self._hit_handle(event.position()))
                self.update()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def paintEvent(self, _event):
        theme = _theme()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(.5, .5, self.width() - 1, self.height() - 1)
        painter.setPen(QPen(QColor(theme.border), 1.))
        painter.setBrush(QColor(theme.input_surface))
        painter.drawRoundedRect(frame, 10, 10)
        box = self.box()
        grid = QPen(QColor(theme.border), 1., Qt.PenStyle.DashLine)
        painter.setPen(grid)
        for step in (1, 2, 3):
            x = box.left() + box.width() * step / 4
            y = box.top() + box.height() * step / 4
            painter.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
            painter.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
        tint = self.editor.tint()
        curve = self.editor.shown_curve()
        if curve is None:
            painter.setPen(QColor(theme.text_muted))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.editor.empty_text())
            return
        at = lambda fx, fy: QPointF(box.left() + box.width() * fx, box.bottom() - box.height() * fy)
        if curve == easing.HOLD:
            path = QPainterPath(at(0, 0))
            path.lineTo(at(1, 0))
            path.lineTo(at(1, 1))
        else:
            samples = easing.sample_points(curve, 49)
            # Average each visible time bin. The instantaneous slope right at a
            # key can change as soon as a collapsed handle starts moving.
            speeds = [max(0., (y1 - y0) / (x1 - x0))
                      for (x0, y0), (x1, y1) in zip(samples, samples[1:])]
            top = min(6., max(1., max(speeds)))
            heights = [.85 * min(speed, 6.) / top for speed in speeds]
            fill = QPainterPath(at(0, 0))
            fill.lineTo(at(0, heights[0]))
            for index, height in enumerate(heights):
                fill.lineTo(at((index + .5) / len(heights), height))
            fill.lineTo(at(1, heights[-1]))
            fill.lineTo(at(1, 0))
            fill.closeSubpath()
            band = QColor(tint)
            band.setAlpha(46)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(band)
            painter.drawPath(fill)
            path = QPainterPath(at(*samples[0]))
            for f, y in samples[1:]:
                path.lineTo(at(f, max(-.12, min(1.12, y))))
        points = self.handle_points(curve)
        active_side = self._drag[0] if self._drag is not None else self._hover
        for side, point in points.items():
            colour = QColor(tint)
            colour.setAlpha(145 if side == active_side else 85)
            painter.setPen(QPen(colour, 1.5))
            painter.drawLine(QPointF(box.left(), point.y()), QPointF(box.right(), point.y()))
            painter.setPen(QPen(tint, 2.))
            painter.drawLine(at(0, 0) if side == 'out' else at(1, 1), point)
        painter.setPen(QPen(tint, 3., Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        for corner in (at(0, 0), at(1, 1)):
            painter.drawPolygon(QPolygonF([corner + QPointF(0, -5), corner + QPointF(5, 0),
                                           corner + QPointF(0, 5), corner + QPointF(-5, 0)]))
        for side, point in points.items():
            radius = 9. if side == active_side else 7.
            painter.setPen(QPen(tint, 2.5))
            painter.setBrush(tint if side == active_side else QColor(theme.surface))
            painter.drawEllipse(point, radius, radius)
        # 出 / 入 read-outs in the corners.
        font = QFont(self.font())
        font.setPixelSize(12)
        for side, rect, align in (('out', QRectF(box.left() - 6, 4, 90, 16), Qt.AlignmentFlag.AlignLeft),
                                  ('in', QRectF(box.right() - 84, self.height() - 20, 90, 16),
                                   Qt.AlignmentFlag.AlignRight)):
            value = easing.out_influence(curve) if side == 'out' else easing.in_influence(curve)
            text = ('出 ' if side == 'out' else '入 ') + (f'{value:g}%' if value is not None else '—')
            font.setBold(side == active_side)
            painter.setFont(font)
            painter.setPen(tint if side == active_side else QColor(theme.text))
            painter.drawText(rect, align | Qt.AlignmentFlag.AlignVCenter, text)


class _PresetButton(QPushButton):
    def __init__(self, name, out, inn, parent=None):
        super().__init__(name, parent)
        self.out, self.inn = out, inn
        self.curve = easing.from_influence(out, inn)
        self.setObjectName('easePreset')
        self.setCheckable(True)
        self.setFixedHeight(46)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(f'{name}：出 {out}% · 入 {inn}%')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        colour_ = self.palette().buttonText().color()
        painter.setPen(QPen(colour_, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        w = self.width()
        left, right, top, bottom = w / 2 - 15, w / 2 + 15, 6., 22.
        path = QPainterPath(QPointF(left, bottom))
        path.cubicTo(QPointF(left + 30 * self.out / 100, bottom), QPointF(right - 30 * self.inn / 100, top),
                     QPointF(right, top))
        painter.drawPath(path)


class EaseEditor(QFrame):
    """出 / 入 of the segment at the playhead of the chosen row, plus presets; shown only while a
    clicked keyframe is being eased (A3: the 锚点 row replaced the anchor grid that sat here)."""

    def __init__(self, page, motion_list, parent=None):
        super().__init__(parent)
        self.page, self.list = page, motion_list
        self.setObjectName('easeEditor')
        self._pending = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.swatch = QLabel()
        self.swatch.setFixedSize(10, 10)
        head.addWidget(self.swatch)
        self.title = QLabel('缓动')
        self.title.setObjectName('easeTitle')
        head.addWidget(self.title)
        self.segment_label = QLabel()
        self.segment_label.setObjectName('softMeta')
        head.addWidget(self.segment_label, 1)
        self.head = head
        self.modes = {}
        for key, label, tip in (('smooth', '平滑', '两端都缓（出 33% · 入 33%）'),
                                ('linear', '线性', '匀速'),
                                ('hold', '定格', '停在这一帧的值，到下一帧时直接跳变')):
            button = QPushButton(label)
            button.setObjectName('easeMode')
            button.setCheckable(True)
            button.setFixedHeight(24)
            button.setToolTip(tip)
            button.clicked.connect(lambda _checked=False, k=key: self.set_mode(k))
            head.addWidget(button)
            self.modes[key] = button
        self.close_button = QPushButton('×')
        self.close_button.setObjectName('easeMode')
        self.close_button.setFixedSize(24, 24)
        self.close_button.setToolTip('收起缓动')
        self.close_button.clicked.connect(lambda: self.set_open(False))
        head.addWidget(self.close_button)
        self.head_host = QWidget()
        self.head_host.setLayout(head)
        layout.addWidget(self.head_host)
        self.curve = EaseCurve(self)
        self.curve.moved.connect(self.influence_moved)
        self.curve.finished.connect(self.influence_finished)
        layout.addWidget(self.curve)
        lower = QHBoxLayout()
        lower.setSpacing(12)
        grid_host = QWidget()
        from PySide6.QtWidgets import QGridLayout
        grid = QGridLayout(grid_host)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        self.presets = []
        for index, (name, out, inn) in enumerate(PRESETS):
            button = _PresetButton(name, out, inn)
            button.clicked.connect(lambda _checked=False, o=out, i=inn: self.apply_influence(o, i, '缓动预设'))
            grid.addWidget(button, index // 3, index % 3)
            self.presets.append(button)
        lower.addWidget(grid_host, 1)
        self.presets_host = grid_host
        layout.addLayout(lower)
        motion_list.ease = self
        motion_list.selected.connect(lambda _name: self.follow_row())
        motion_list.key_picked.connect(lambda _name, _ms: self.set_open(True))
        motion_list.key_cleared.connect(lambda: self.set_open(False))
        self.opened = None
        self.set_open(False)
        self.restyle()

    def set_open(self, opened):
        """2026-12-06 (user): the curve, its modes and presets show only for a clicked keyframe.
        A3 (2026-12-09): closed, nothing is left here (the list's hint says 点菱形调缓动)."""
        opened = bool(opened)
        if opened == self.opened:
            return
        self.opened = opened
        for widget in (self.head_host, self.curve, self.presets_host):
            widget.setVisible(opened)
        self.setVisible(opened)
        if opened:
            self.refresh()

    # ---- the keyframe section does the writing
    def panel(self):
        return getattr(self.page, 'keyframe_page', None)

    def follow_row(self):
        """Point the keyframe section at the chosen row's lane so curve edits land there."""
        panel = self.panel()
        if panel is None:
            return
        panel.refresh()
        first = keys.GROUPS[self.list.active()][0]
        index = next((i for i, lane in enumerate(getattr(panel, 'rows', ()))
                      if getattr(lane, 'group', '') == 'motion' and getattr(getattr(lane, 'field', None), 'key', '') == first),
                     None)
        if index is not None and panel.selector.currentIndex() != index:
            panel.selector.setCurrentIndex(index)
        self.refresh()

    def lane(self):
        panel = self.panel()
        if panel is None:
            return None
        # The section below may be folded (its own timer idle): bring its rows up to date first.
        if panel.effects_ref is not getattr(self.list.clip, 'effects', None) or panel.clip_id != getattr(self.list.clip, 'id', None):
            panel.refresh()
        lane = panel.lane
        if lane is None or getattr(lane, 'group', '') == 'mask':
            return None
        return lane

    def segment(self):
        """(points, index of the key that starts the segment around the playhead) or (points, None)."""
        lane = self.lane()
        points = list(lane.points) if lane is not None else []
        stamp = self.list.stamp
        if len(points) < 2 or stamp is None:
            return points, None
        index = max((i for i, point in enumerate(points) if point[0] <= stamp), default=0)
        return points, min(index, len(points) - 2)

    def editable(self):
        points, index = self.segment()
        return index is not None and points[index][2] != easing.HOLD and not self._locked()

    def _locked(self):
        panel = self.panel()
        signature = getattr(panel, 'signature', None)
        return bool(signature and signature[-1])

    def shown_curve(self):
        points, index = self.segment()
        if index is None:
            return None
        if self._pending is not None:
            return self._pending
        return points[index][2]

    def influence(self, side):
        curve = self.shown_curve()
        if curve is None or curve == easing.HOLD:
            return None
        return easing.out_influence(curve) if side == 'out' else easing.in_influence(curve)

    def tint(self):
        lane = self.lane()
        group = self.list.active()
        if lane is not None and getattr(lane, 'group', '') != 'motion':
            return QColor(_theme().accent)
        return colour(group)

    def empty_text(self):
        if self.list.clip is None:
            return '先在时间线上选中一个视频片段'
        return '这一行要有两个以上关键帧才有缓动'

    def _write(self, curve, label):
        points, index = self.segment()
        panel = self.panel()
        if index is None or panel is None:
            return False
        done = panel.set_curves({points[index][0]: curve}, label)
        self.refresh()
        return done

    def set_mode(self, mode):
        if mode == 'hold':
            self._write(easing.HOLD, '定格')
        elif mode == 'linear':
            self._write('linear', '线性缓动')
        else:
            self.apply_influence(*SMOOTH, '平滑缓动')

    def apply_influence(self, out, inn, label):
        self._write(easing.from_influence(out, inn), label)

    def influence_moved(self, side, percent):
        points, index = self.segment()
        panel = self.panel()
        if index is None or panel is None or self._locked():
            return
        base = points[index][2]
        if base == easing.HOLD:
            return
        curve = easing.with_out(base, percent) if side == 'out' else easing.with_in(base, percent)
        if curve == (self._pending or base):
            return
        self._pending = curve
        curves = {points[index][0]: curve}
        if hasattr(panel, 'live'):
            panel.live.queue(lambda: panel.curve_property(curves))
        self._sync_buttons(curve, usable=True)
        self.curve.update()

    def influence_finished(self):
        pending, self._pending = self._pending, None
        panel = self.panel()
        if pending is None or panel is None:
            return
        points, index = self.segment()
        if index is None:
            return
        curves = {points[index][0]: pending}
        if hasattr(panel, 'write_previewed'):
            panel.write_previewed(lambda: panel.set_curves(curves, '调整缓动'))
        else:
            panel.set_curves(curves, '调整缓动')
        self.refresh()

    # ---- view
    def _sync_buttons(self, curve, *, usable):
        shape = easing.handles(curve)
        smooth = shape == easing.handles(easing.from_influence(*SMOOTH))
        modes = {'smooth': smooth, 'linear': curve == 'linear', 'hold': curve == easing.HOLD}
        for key, button in self.modes.items():
            button.setEnabled(usable)
            button.setChecked(usable and modes[key])
        for button in self.presets:
            button.setEnabled(usable)
            button.setChecked(usable and shape == easing.handles(button.curve))

    def refresh(self):
        lane = self.lane()
        points, index = self.segment()
        curve = self.shown_curve()
        group = self.list.active()
        title = keys.GROUP_TITLES[group] if lane is None or getattr(lane, 'group', '') == 'motion' \
            else getattr(lane, 'title', '关键帧')
        self.title.setText(f'{title} · 缓动')
        self.segment_label.setText(f'第 {index + 1} → {index + 2} 帧' if index is not None else '')
        usable = index is not None and not self._locked()
        self._sync_buttons(curve, usable=usable)
        if usable and easing.out_influence(curve) is not None:
            self.curve.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.curve.unsetCursor()
            self.curve._set_hover(None)
        tint = self.tint().name()
        if tint != getattr(self, '_swatch_tint', None):
            self._swatch_tint = tint
            self.swatch.setStyleSheet(f'background: {tint}; border-radius: 3px;')
        self.curve.update()

    def restyle(self):
        theme = _theme()
        self.setStyleSheet(f'''
            QLabel#easeTitle {{ font-size: 14px; font-weight: 700; color: {theme.text}; }}
            QPushButton#easeMode {{ background: {theme.input_surface}; border: 1px solid {theme.border};
                border-radius: 7px; padding: 0 9px; color: {theme.text}; font-size: 12px; }}
            QPushButton#easeMode:checked {{ background: {theme.selected}; border-color: {theme.accent}; }}
            QPushButton#easeMode:disabled {{ color: {theme.disabled}; }}
            QPushButton#easePreset {{ background: {theme.input_surface}; border: 1px solid {theme.border};
                border-radius: 8px; padding: 26px 0 3px 0; color: {theme.text_secondary}; font-size: 11px; }}
            QPushButton#easePreset:hover {{ border-color: {theme.accent}; }}
            QPushButton#easePreset:checked {{ background: {theme.selected}; border-color: {theme.accent};
                color: {theme.text}; }}
            QPushButton#easePreset:disabled {{ color: {theme.disabled}; }}
        ''')
        self.refresh()

    refresh_theme_palette = restyle
