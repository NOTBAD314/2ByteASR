"""The 「父级」 card of the 视频 page, its pick-whip, and the same list in the timeline's menus.

One card serves both sides of the page: the selected clips, or the captions the page edits. Every
choice is one undo step (``timeline/parenting.py``, ``caption_style/caption_parents.py``); what is on
screen stays where it is when a parent is set, changed or removed.

The card is draft B of 2026-12-10 (``tmp/studio-feedback-20261210/parent-drafts``): the parent is a
chip (picture, track, name, × to let go) beside three square buttons (whip, new control layer, follow
an object), with what follows in small tags underneath. While the whip is dragged the chip says
what letting go would bind to (from draft A). A followed object also shows how far tracking got;
``object_mask_ui.MaskController.tracking_changed`` tells the card while a run goes on. Pictures come
from the thumbnail caches only (as ``layer_cards`` does): the card never starts a decoder.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from math import cos, sin

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QWidget

from ..caption_style import caption_parents
from ..design.app_events import listen, unlisten
from ..design.rich_menu import RichMenuAction, _RichRow, add_header
from ..design.soft_widgets import show_card
from ..i18n import bind_text, tr
from ..playback import adjustment_transform, puppet_layer
from ..timeline import parenting
from ..timeline.studio_clip_edit import video_track_locked

MANY = 120          # entries in the list; the whip reaches every other layer
IMAGES = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.tif', '.tiff')


@dataclass(frozen=True)
class Found:
    """What lies under the pointer; ``reason`` says why it cannot be the parent."""
    clip_id: str = ''
    mask_id: str = ''
    label: str = ''
    reason: str = ''


@dataclass(frozen=True)
class Shown:
    """What the chip and the folded header show: one parent, none, or several."""
    state: str = 'none'         # none | mixed | clip | mask
    track: str = ''             # V3
    name: str = ''              # 片头封面.png · 蒙版 1
    full: str = ''              # V3 · 片头封面.png · 蒙版 1（V3 · 片头封面.png）
    picture: object = None      # QImage / QPixmap from a cache, or None
    control: bool = False       # a control layer: never drawn, so no picture
    tail: str = ''              # 62% while tracking, 8.4 秒 afterwards
    progress: float | None = None
    waiting: bool = False       # a picture may still come from the filmstrip


def layer_name(family, clip_id):
    track = family.tracks[clip_id]
    return f'{track.name or track.id} · {layer_title(family, clip_id)}'


def layer_title(family, clip_id):
    clip = family.clips[clip_id]
    return tr(adjustment_transform.layer_title(family.effects(clip_id), getattr(family.media.get(clip.asset_id), 'display_name', '')) or '片段')


def mask_number(family, clip_id, mask_id):
    rows = family.effects(clip_id).get('object_masks') or ()
    return next((index for index, row in enumerate(rows, 1) if row.get('id') == mask_id), 1)


def mask_name(family, clip_id, mask_id):
    return tr('蒙版 {number}（{layer}）', number=mask_number(family, clip_id, mask_id), layer=layer_name(family, clip_id))


def name_of(family, ref):
    if ref is None or ref['clip_id'] not in family.clips:
        return tr('无')
    return (mask_name(family, ref['clip_id'], ref['mask_id']) if ref['kind'] == 'mask_anchor'
            else layer_name(family, ref['clip_id']))


def masks_of(family, clip_id):
    """Ids of a layer's object masks that have an outline to follow."""
    return [row['id'] for row in family.effects(clip_id).get('object_masks') or () if parenting.anchor_curves(row)]


def picture_asset(page, clip):
    """The media a layer's picture can come from; None for control and adjustment layers and offline files."""
    project = page.project
    asset = next((item for item in project.media_pool if item.asset_id == clip.asset_id), None) if project else None
    if asset is None or getattr(asset, 'offline', False) or (asset.video_metadata or {}).get('generator'):
        return None
    return asset


def layer_picture(page, clip):
    """A small picture of a layer from what the app already holds (the timeline's filmstrip, the pool's
    cards), or None. Only caches are asked, never with a request: no decoder starts for the card."""
    asset = picture_asset(page, clip)
    if asset is None:
        return None
    from ..timeline.clip_time_mapper import project_to_source
    source = str(asset.canonical_source)
    here = min(max(int(page.timeline.playhead_ms), clip.timeline_in_ms), clip.timeline_out_ms - 1)
    asks = [(getattr(page.timeline, '_thumbnails', None), lambda: project_to_source(clip, here))]
    pool = getattr(getattr(page, 'media_pool_panel', None), 'assets', None)
    if pool is not None:
        asks.append((getattr(pool, 'thumbnails', None), lambda: pool.sample_time(asset)))
    for cache, when in asks:
        if cache is None:
            continue
        try:
            at = when()
            found = None if at is None else cache.get(source, at, request_missing=False)
        except Exception:                            # a cache that is closing: the plain tile will do
            continue
        if found is not None and not found.isNull():
            return found
    return None


def found_on_canvas(page, x, y):
    """(clip id, mask id) of the topmost object or picture at a point of the canvas (0–1)."""
    from ..playback.video_compositor import layer_geometry
    from ..timeline.clip_time_mapper import project_to_source
    family, stamp = page._layer_family(), int(page.timeline.playhead_ms)
    height = 1000.
    width = height*page._canvas_aspect()
    picture = behind = None
    for layer in reversed(page._multitrack_preview_layers(stamp)):
        clip_id = str(layer.get('clip_id') or '')
        if clip_id not in family.clips:
            continue
        local, matrix = layer_geometry(width, height, layer, layer.get('source_w') or 0., layer.get('source_h') or 0.)
        back, possible = matrix.inverted()
        if not possible or local.isEmpty():
            continue
        at = back.map(QPointF(x*width, y*height))
        u, v = (at.x()-local.left())/local.width(), (at.y()-local.top())/local.height()
        source_ms = project_to_source(family.clips[clip_id], stamp)
        for row in family.effects(clip_id).get('object_masks') or ():
            if source_ms is not None and _covers(row, source_ms, u, v):
                return clip_id, row['id']
        part = puppet_layer.handle_box(puppet_layer.UNIT, puppet_layer.UNIT, family.effects(clip_id))
        if part.left() <= u <= part.right() and part.top() <= v <= part.bottom():
            if adjustment_transform.is_adjustment(family.effects(clip_id)):
                behind = behind or (clip_id, '')        # it covers everything; a picture under it is meant first
            else:
                picture = picture or (clip_id, '')
    return picture or behind


def _covers(row, source_ms, u, v):
    from ..timeline.object_masks import ObjectMask
    if not (0 <= u < 1 and 0 <= v < 1):
        return False
    try:
        alpha = ObjectMask.from_dict(row).alpha(source_ms, (160, 90), styled=False)
    except (KeyError, TypeError, ValueError):
        return False
    return alpha is not None and alpha[int(v*90), int(u*160)] > alpha.max()*.3 > 0


# ---- drawing

def _colors():
    from ..design.soft_qss import soft_tokens
    from ..design.theme_manager import theme_key
    from ..design.ui_theme import theme_definition
    theme = theme_definition(theme_key())
    return theme, soft_tokens(theme)


def _font(widget, pixels, weight=QFont.Weight.Medium):
    from ..design.typography import weighted_font
    font = QFont(widget.font())
    font.setPixelSize(pixels)
    return weighted_font(font, weight)


def _mix(first, second, share):
    a, b = QColor(first), QColor(second)
    return QColor(round(a.red()+(b.red()-a.red())*share), round(a.green()+(b.green()-a.green())*share),
                  round(a.blue()+(b.blue()-a.blue())*share))


def _glyph(painter, name, role, rect, enabled=True):
    from ..design.themed_icons import themed_icon
    themed_icon(name, role).paint(painter, rect.toRect() if isinstance(rect, QRectF) else rect, Qt.AlignmentFlag.AlignCenter,
                                  QIcon.Mode.Normal if enabled else QIcon.Mode.Disabled)


def paint_picture(painter, rect, picture, *, control=False, mask=False, enabled=True, radius=5.):
    """A layer's picture cropped to ``rect``; a control layer is a striped tile; a followed object gets a target."""
    theme, tokens = _colors()
    path = QPainterPath()
    path.addRoundedRect(rect, radius, radius)
    painter.save()
    painter.setClipPath(path)
    if picture is not None:
        image = picture if isinstance(picture, QImage) else picture.toImage()
        scale = max(rect.width()/max(1, image.width()), rect.height()/max(1, image.height()))
        width, height = rect.width()/scale, rect.height()/scale
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawImage(rect, image, QRectF((image.width()-width)/2, (image.height()-height)/2, width, height))
        if not enabled:
            painter.fillRect(rect, QColor(0, 0, 0, 120))
    elif control:
        painter.fillRect(rect, _mix(tokens.card_fill, theme.text, .04))
        painter.setPen(QPen(_mix(tokens.card_fill, theme.text, .1), 3))
        for step in range(-int(rect.height()), int(rect.width()), 7):
            painter.drawLine(QPointF(rect.left()+step, rect.bottom()), QPointF(rect.left()+step+rect.height(), rect.top()))
    else:
        painter.fillRect(rect, _mix(theme.media, theme.accent, .22))
    painter.restore()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if control:
        painter.setPen(QPen(QColor(theme.border_strong), 1.2))
        painter.drawRoundedRect(rect.adjusted(.6, .6, -.6, -.6), radius, radius)
        side = min(rect.width(), rect.height())*.7
        _glyph(painter, 'mdi6.cursor-move', 'secondary' if enabled else 'disabled',
               QRectF(rect.center().x()-side/2, rect.center().y()-side/2, side, side), enabled)
    else:
        painter.setPen(QPen(QColor(0, 0, 0, 90), 1))
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), radius, radius)
    if mask:
        side = min(14., rect.height()*.6)
        badge = QRectF(rect.right()-side-2, rect.bottom()-side-2, side, side)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(16, 15, 13, 215))
        painter.drawRoundedRect(badge, 4, 4)
        ring = QColor('#49e9d0') if enabled else QColor(theme.disabled)
        painter.setPen(QPen(ring, 1.3))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        centre, reach = badge.center(), side*.28
        painter.drawEllipse(centre, reach, reach)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            painter.drawLine(centre+QPointF(dx*reach*.45, dy*reach*.45), centre+QPointF(dx*reach*1.5, dy*reach*1.5))
    painter.restore()


def paint_track_badge(painter, widget, x, middle, text, enabled=True):
    """The track's name (V3) in a small rounded tag; returns its width."""
    theme, _tokens = _colors()
    font = _font(widget, 11, QFont.Weight.Bold)
    width = QFontMetrics(font).horizontalAdvance(text)+10
    rect = QRectF(x, middle-8.5, width, 17)
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    tint = QColor(theme.accent_text if enabled else theme.disabled)
    tint.setAlpha(38)
    painter.setBrush(tint)
    painter.drawRoundedRect(rect, 5, 5)
    painter.setFont(font)
    painter.setPen(QColor(theme.accent_text if enabled else theme.disabled))
    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()
    return width


def paint_ring(painter, centre, fraction, enabled=True):
    theme, tokens = _colors()
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    box = QRectF(centre.x()-6.5, centre.y()-6.5, 13, 13)
    painter.setPen(QPen(QColor(tokens.fill_strong), 2.6))
    painter.drawEllipse(box)
    painter.setPen(QPen(QColor(theme.accent if enabled else theme.disabled), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    painter.drawArc(box, 90*16, -round(max(0., min(1., fraction))*360*16))
    painter.restore()


class ClearButton(QToolButton):
    """The chip's ×: lets go of the parent; red while the pointer is on it."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(24, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        bind_text(self, '解除父级（画面停在原处）', property='toolTip')
        bind_text(self, '解除父级', property='accessibleName')

    def paintEvent(self, _event):
        theme, _tokens = _colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        hot = self.underMouse() and self.isEnabled()
        if hot:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.danger_soft))
            painter.drawEllipse(QRectF(self.rect()))
        color = QColor(theme.danger if hot else theme.text_secondary if self.isEnabled() else theme.disabled)
        painter.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        centre, reach = QRectF(self.rect()).center(), 3.6
        painter.drawLine(centre+QPointF(-reach, -reach), centre+QPointF(reach, reach))
        painter.drawLine(centre+QPointF(-reach, reach), centre+QPointF(reach, -reach))


class ParentChip(QWidget):
    """The parent as a chip: picture, track, name, and × (or ▾ when there is none). A click opens the list.

    While the whip is dragged it shows what letting go would bind to (``set_preview``)."""

    HEIGHT = 38
    GLYPH, NONE = 'fa5s.link', '无父级 · 点这里选'     # without a parent (matte_card's chip has its own)

    def __init__(self, card):
        super().__init__()
        self._card = card
        self.shown, self.preview, self._open = Shown(), None, False
        self.setObjectName('video_parent')
        self.setFixedHeight(self.HEIGHT)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(120)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        bind_text(self, '父级移动、缩放、旋转时，这个图层跟着走；绑定和解除时画面都不会跳', property='toolTip')
        bind_text(self, '父级', property='accessibleName')
        self.clear = ClearButton(self)
        self.clear.clicked.connect(lambda *_: card.release())
        self.clear.hide()

    def text(self):
        return str(self.shown.full)

    def set_shown(self, shown):
        self.shown = shown
        self.clear.setVisible(shown.state in ('clip', 'mask') and self.preview is None)
        self.setAccessibleDescription(str(shown.full))
        self.update()

    def set_preview(self, preview):
        """``(Shown or None, reason)`` while the whip is out; None puts the parent back."""
        self.preview = preview
        self.set_shown(self.shown)

    def set_open(self, value):
        self._open = bool(value)
        self.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.clear.move(self.width()-self.clear.width()-7, (self.height()-self.clear.height())//2)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            event.accept()
            self._card.open_menu()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space, Qt.Key.Key_Down) and self.isEnabled():
            event.accept()
            self._card.open_menu()
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        event.ignore()          # scrolling the page must never change a parent

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            QTimer.singleShot(0, self._card.refresh)

    def paintEvent(self, _event):
        theme, tokens = _colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled, shown, preview = self.isEnabled(), self.shown, self.preview
        bound = shown.state in ('clip', 'mask')
        frame = QRectF(self.rect()).adjusted(.75, .75, -.75, -.75)
        hover = self.underMouse() and enabled and preview is None
        if preview is not None:
            fill, edge, width = _mix(tokens.card, theme.accent, .1), QColor(theme.danger if preview[1] else theme.accent), 1.5
        elif not enabled:
            fill, edge, width = QColor(tokens.fill_disabled), QColor(tokens.fill_disabled), 1.
        elif bound:
            fill = QColor(tokens.chip_hover if hover else tokens.chip)
            edge, width = (QColor(theme.accent), 1.5) if self._open else (_mix(tokens.chip, theme.accent, .32), 1.)
        else:
            fill = QColor(tokens.card_fill_hover) if hover else Qt.GlobalColor.transparent
            edge, width = QColor(theme.accent if self._open else theme.border_strong), 1.5
        painter.setPen(QPen(edge, width))
        painter.setBrush(fill)
        painter.drawRoundedRect(frame, 10, 10)
        middle, x = self.height()/2, 7.
        right = self.width()-7.
        if preview is not None:
            self._paint_preview(painter, preview, x, right, middle)
            return
        thumb = QRectF(x, middle-12, 40, 24)
        if bound:
            paint_picture(painter, thumb, shown.picture, control=shown.control, mask=shown.state == 'mask', enabled=enabled)
        else:
            self._paint_hole(painter, thumb, self.GLYPH, enabled)
        x = thumb.right()+8
        if bound:
            x += paint_track_badge(painter, self, x, middle, shown.track, enabled)+6
            right = self.clear.x()-4
        else:
            right = self._paint_dropdown(painter, right, middle, enabled)-6
        if shown.tail:
            right = self._paint_tail(painter, shown, right, middle, enabled)-6
        font = _font(self, 13, QFont.Weight.DemiBold if bound else QFont.Weight.Medium)
        painter.setFont(font)
        painter.setPen(QColor(theme.text if bound and enabled else theme.text_muted if enabled else theme.disabled))
        words = shown.name if bound else (tr('多个父级 · 点这里统一') if shown.state == 'mixed' else tr(self.NONE))
        painter.drawText(QRectF(x, 0, max(0., right-x), self.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(font).elidedText(str(words), Qt.TextElideMode.ElideRight, int(max(0., right-x))))

    def _paint_hole(self, painter, rect, glyph, enabled):
        theme, _tokens = _colors()
        painter.save()
        pen = QPen(QColor(theme.border_strong if enabled else theme.disabled), 1.3, Qt.PenStyle.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(.6, .6, -.6, -.6), 5, 5)
        _glyph(painter, glyph, 'muted' if enabled else 'disabled', QRectF(rect.center().x()-6, rect.center().y()-6, 12, 12), enabled)
        painter.restore()

    def _paint_dropdown(self, painter, right, middle, enabled):
        theme, tokens = _colors()
        box = QRectF(right-22, middle-11, 22, 22)
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.chip if enabled else tokens.fill_disabled))
        painter.drawEllipse(box)
        painter.setPen(QPen(QColor(theme.accent_text if enabled else theme.disabled), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        centre = box.center()
        painter.drawPolyline([centre+QPointF(-3.5, -1.5), centre+QPointF(0, 2), centre+QPointF(3.5, -1.5)])
        painter.restore()
        return box.left()

    def _paint_tail(self, painter, shown, right, middle, enabled):
        theme, _tokens = _colors()
        live = shown.progress is not None
        font = _font(self, 11, QFont.Weight.Bold if live else QFont.Weight.Medium)
        width = QFontMetrics(font).horizontalAdvance(shown.tail)
        painter.setFont(font)
        painter.setPen(QColor(theme.accent_text if live and enabled else theme.text_muted if enabled else theme.disabled))
        painter.drawText(QRectF(right-width, 0, width, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, shown.tail)
        right -= width
        if live:
            paint_ring(painter, QPointF(right-10, middle), shown.progress, enabled)
            right -= 19
        return right

    def _paint_preview(self, painter, preview, x, right, middle):
        theme, _tokens = _colors()
        target, reason = preview
        small = _font(self, 11, QFont.Weight.DemiBold)
        if target is None or reason:
            painter.setFont(_font(self, 13, QFont.Weight.Medium))
            painter.setPen(QColor(theme.danger if reason else theme.text_muted))
            words = str(reason or tr('拖到时间轴图层或画面里的对象上'))
            painter.drawText(QRectF(x+4, 0, right-x-4, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             QFontMetrics(painter.font()).elidedText(words, Qt.TextElideMode.ElideRight, int(right-x-4)))
            return
        thumb = QRectF(x, middle-12, 40, 24)
        paint_picture(painter, thumb, target.picture, control=target.control, mask=target.state == 'mask')
        x = thumb.right()+8
        lead = str(tr('松开就绑定到'))
        painter.setFont(small)
        painter.setPen(QColor(theme.accent_text))
        lead_width = QFontMetrics(small).horizontalAdvance(lead)
        painter.drawText(QRectF(x, 0, lead_width, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, lead)
        x += lead_width+6
        x += paint_track_badge(painter, self, x, middle, target.track)+6
        font = _font(self, 13, QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.text))
        painter.drawText(QRectF(x, 0, max(0., right-x), self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetrics(font).elidedText(str(target.name), Qt.TextElideMode.ElideRight, int(max(0., right-x))))


class Summary(QWidget):
    """The folded header's line: the parent's picture and name, in the accent when there is one."""

    def __init__(self):
        super().__init__()
        self.shown, self.preview = Shown(), None
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(20)

    def words(self):
        if self.preview is not None:
            target, reason = self.preview
            return str(reason) if reason or target is None else f"{tr('松开就绑定到')} {target.full}"
        shown = self.shown
        if shown.state != 'mask':
            return str(shown.full)
        text = f'{shown.track} · {shown.name}'
        return f"{text} · {tr('追踪中')} {shown.tail}" if shown.progress is not None else text

    def _picture_width(self):
        target = self.preview[0] if self.preview is not None else self.shown
        return 30 if target is not None and target.state in ('clip', 'mask') and not (self.preview and self.preview[1]) else 0

    def sizeHint(self):
        return QSize(QFontMetrics(_font(self, 12, QFont.Weight.DemiBold)).horizontalAdvance(self.words())+self._picture_width()+2, 20)

    def minimumSizeHint(self):
        return QSize(40, 20)

    def set_shown(self, shown):
        self.shown = shown
        self.updateGeometry()
        self.update()

    def set_preview(self, preview):
        self.preview = preview
        self.updateGeometry()
        self.update()

    def paintEvent(self, _event):
        theme, _tokens = _colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = _font(self, 12, QFont.Weight.DemiBold)
        metrics = QFontMetrics(font)
        picture = self._picture_width()
        room = max(0, self.width()-picture)
        words = metrics.elidedText(self.words(), Qt.TextElideMode.ElideRight, room)
        width = metrics.horizontalAdvance(words)
        x = self.width()-width-picture
        target = self.preview[0] if self.preview is not None else self.shown
        if picture:
            paint_picture(painter, QRectF(x, 3, 24, 14), target.picture, control=target.control,
                          mask=target.state == 'mask', enabled=self.isEnabled(), radius=3)
        on = (self.shown.state in ('clip', 'mask') or self.preview is not None) and self.isEnabled()
        reason = self.preview is not None and self.preview[1]
        painter.setFont(font)
        painter.setPen(QColor(theme.danger if reason else theme.accent_text if on else theme.text_muted))
        painter.drawText(QRectF(x+picture, 0, width+1, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, words)


class Pill(QWidget):
    """How things stand, at the right of the open card's header: 未绑定, 跟随中, 追踪中, 多个父级, 已锁定."""

    def __init__(self):
        super().__init__()
        self._text, self.tone = '', 'off'
        self.setFixedHeight(22)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def text(self):
        return tr(self._text) if self._text else ''

    def set_state(self, text, tone):
        if (text, tone) != (self._text, self.tone):
            self._text, self.tone = text, tone
            self.updateGeometry()
            self.update()

    def sizeHint(self):
        return QSize(QFontMetrics(_font(self, 12, QFont.Weight.Bold)).horizontalAdvance(str(self.text()))+20, 22)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            self.updateGeometry()

    def paintEvent(self, _event):
        theme, tokens = _colors()
        fill, color = dict(accent=(tokens.chip, theme.accent_text), warn=(tokens.warn_tint, theme.warning)).get(
            self.tone, (tokens.fill, theme.text_muted))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(fill))
        painter.drawRoundedRect(QRectF(self.rect()), 11, 11)
        painter.setFont(_font(self, 12, QFont.Weight.Bold))
        painter.setPen(QColor(color))
        painter.drawText(QRectF(self.rect()), Qt.AlignmentFlag.AlignCenter, str(self.text()))


class Tag(QWidget):
    """One thing that follows the parent (位置, 缩放, 旋转, 对象中心), as a small pill."""

    def __init__(self, text, glyph):
        super().__init__()
        self._text, self._glyph = text, glyph
        self.setFixedHeight(22)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def sizeHint(self):
        return QSize(QFontMetrics(_font(self, 12, QFont.Weight.DemiBold)).horizontalAdvance(str(tr(self._text)))+34, 22)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.LanguageChange:
            self.updateGeometry()

    def paintEvent(self, _event):
        theme, tokens = _colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.chip if enabled else tokens.fill_disabled))
        painter.drawRoundedRect(QRectF(self.rect()), 11, 11)
        _glyph(painter, self._glyph, 'accent' if enabled else 'disabled', QRectF(8, 4, 14, 14), enabled)
        painter.setFont(_font(self, 12, QFont.Weight.DemiBold))
        painter.setPen(QColor(theme.accent_text if enabled else theme.disabled))
        painter.drawText(QRectF(25, 0, self.width()-29, self.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         str(tr(self._text)))


class SizeTag(QPushButton):
    """「大小」: the 跟着对象变大变小 switch, drawn as a tag that can be turned on and off."""

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setChecked(True)
        self.setStyleSheet('min-height:22px; max-height:22px; padding:0')
        self.setFixedHeight(22)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setObjectName('video_parent_size')
        bind_text(self, '跟着对象变大变小', property='accessibleName')
        bind_text(self, '跟着对象变大变小：开着时对象变大，跟随的图层也跟着变大', property='toolTip')

    def sizeHint(self):
        return QSize(QFontMetrics(_font(self, 12, QFont.Weight.DemiBold)).horizontalAdvance(str(tr('大小')))+38, 22)

    def paintEvent(self, _event):
        theme, tokens = _colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled, on = self.isEnabled(), self.isChecked()
        hot = self.underMouse() and enabled
        frame = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        if not enabled:
            fill, edge = QColor(tokens.fill_disabled), QColor(tokens.fill_disabled)
        elif on:
            fill, edge = QColor(tokens.chip_hover if hot else tokens.chip), _mix(tokens.chip, theme.accent, .45)
        else:
            fill, edge = QColor(tokens.card_fill_hover if hot else tokens.card_fill), QColor(theme.border_strong)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(frame, 11, 11)
        color = QColor(theme.accent_text if on and enabled else theme.text_muted if enabled else theme.disabled)
        x = 11.
        if on:
            painter.setPen(QPen(color, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            middle = self.height()/2
            painter.drawPolyline([QPointF(x, middle), QPointF(x+3, middle+3), QPointF(x+8, middle-3)])
        painter.setFont(_font(self, 12, QFont.Weight.DemiBold))
        painter.setPen(color)
        painter.drawText(QRectF(x+(12 if on else 3), 0, self.width()-x-12, self.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, str(tr('大小')))


class TrackLine(QWidget):
    """How far tracking of the followed object got: a line of words and a bar of the clip.

    The filled part has contours; stripes move while a run goes on; hatching is where the object
    was out of the picture."""

    def __init__(self):
        super().__init__()
        self.state = None
        self.setFixedHeight(30)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_state(self, state):
        self.state = state
        self.update()

    def paintEvent(self, _event):
        if not self.state:
            return
        theme, tokens = _colors()
        state, enabled = self.state, self.isEnabled()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bold, words = str(state.get('bold') or ''), str(state.get('words') or '')
        x = 0.
        if bold:
            font = _font(self, 12, QFont.Weight.Bold)
            painter.setFont(font)
            painter.setPen(QColor(theme.accent_text if enabled else theme.disabled))
            width = QFontMetrics(font).horizontalAdvance(bold)
            painter.drawText(QRectF(0, 0, width+1, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, bold)
            x = width
            words = ' · '+words
        font = _font(self, 12)
        painter.setFont(font)
        painter.setPen(QColor(theme.text_muted if enabled else theme.disabled))
        painter.drawText(QRectF(x, 0, self.width()-x, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         QFontMetrics(font).elidedText(words, Qt.TextElideMode.ElideRight, int(self.width()-x)))
        bar = QRectF(0, self.height()-8, self.width(), 8)
        groove = QPainterPath()
        groove.addRoundedRect(bar, 4, 4)
        painter.save()
        painter.setClipPath(groove)
        painter.fillRect(bar, QColor(tokens.fill_strong))
        low, high, first, last = state['span']
        total = max(1., float(high-low))

        def at(ms):
            return bar.left()+max(0., min(1., (ms-low)/total))*bar.width()
        filled = QRectF(at(first), bar.top(), max(3., at(last)-at(first)), bar.height())
        accent = QColor(theme.accent if enabled else theme.disabled)
        piece = QPainterPath()
        piece.addRoundedRect(filled, 4, 4)
        painter.fillPath(piece, accent)
        if state.get('live'):
            painter.setClipPath(piece, Qt.ClipOperation.IntersectClip)
            painter.setPen(QPen(_mix(accent.name(), '#ffffff', .28), 3))
            for step in range(int(filled.left())-12, int(filled.right())+12, 8):
                painter.drawLine(QPointF(step, bar.bottom()), QPointF(step+8, bar.top()))
            painter.setClipPath(groove)
        for start, end in state.get('absent') or ():
            left, right = at(max(low, start)), at(min(high, end))
            if right-left < 1:
                continue
            gap = QRectF(left, bar.top(), max(2., right-left), bar.height())
            painter.fillRect(gap, QColor(tokens.fill_strong))
            painter.setPen(QPen(QColor(theme.text_muted), 1.4))
            for step in range(int(gap.left())-8, int(gap.right())+8, 5):
                painter.drawLine(QPointF(max(gap.left(), step), bar.bottom()), QPointF(min(gap.right(), step+8), bar.top()))
        painter.restore()


# ---- the list

class ParentAction(RichMenuAction):
    """A row of the list: the layer's picture (or a tile), its name and what it is; the current one ticked."""

    def __init__(self, text, caption, *, picture=None, tile='', control=False, mask=False, current=False, parent=None):
        super().__init__(QIcon(), text, caption, parent)
        self.picture, self.tile, self.control, self.mask, self.current = picture, tile, control, mask, current
        self.setCheckable(True)
        self.setChecked(current)

    def createWidget(self, parent):
        return ParentRow(self, parent)


class ParentRow(_RichRow):
    PICTURE = QSize(44, 25)

    def sizeHint(self):
        title, caption = self._fonts()
        width = max(QFontMetrics(title).horizontalAdvance(self._action.text()), QFontMetrics(caption).horizontalAdvance(self._action.caption))
        return QSize(max(300, width+self.PICTURE.width()+58), 46)

    def paintEvent(self, _event):
        theme, tokens = _colors()
        action = self._action
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        row = QRectF(self.rect()).adjusted(4, 1, -4, -1)
        if action.current or (self._hover and enabled):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(tokens.chip if action.current else theme.selected))
            painter.drawRoundedRect(row, 8, 8)
        slot = QRectF(12, (self.height()-self.PICTURE.height())/2, self.PICTURE.width(), self.PICTURE.height())
        if action.tile:
            if action.tile == 'fa5s.unlink':
                painter.setPen(QPen(QColor(theme.border_strong), 1.3, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
            else:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(tokens.fill))
            painter.drawRoundedRect(slot.adjusted(.6, .6, -.6, -.6), 5, 5)
            _glyph(painter, action.tile, 'secondary' if enabled else 'disabled',
                   QRectF(slot.center().x()-8, slot.center().y()-8, 16, 16), enabled)
        else:
            paint_picture(painter, slot, action.picture, control=action.control, mask=action.mask, enabled=enabled)
        x = slot.right()+10
        right = self.width()-14-(20 if action.current else 0)
        title, caption = self._fonts()
        painter.setFont(title)
        painter.setPen(QColor(theme.accent_text if action.current and enabled else theme.text if enabled else theme.disabled))
        painter.drawText(QRectF(x, 5, right-x, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(title).elidedText(action.text(), Qt.TextElideMode.ElideRight, int(right-x)))
        painter.setFont(caption)
        painter.setPen(QColor(theme.text_muted if enabled else theme.disabled))
        painter.drawText(QRectF(x, 24, right-x, 17), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         QFontMetrics(caption).elidedText(action.caption, Qt.TextElideMode.ElideRight, int(right-x)))
        if action.current:
            painter.setPen(QPen(QColor(theme.accent_text), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            middle, left = self.height()/2, self.width()-28
            painter.drawPolyline([QPointF(left, middle), QPointF(left+4, middle+4), QPointF(left+11, middle-4)])


# ---- the whip

class WhipLine(QWidget):
    """The line from the whip to the pointer, above the native video window; it takes no input."""

    def __init__(self, owner, start):
        flags = (Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.NoDropShadowWindowHint
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.WindowTransparentForInput)
        super().__init__(owner, flags)
        for attribute in (Qt.WidgetAttribute.WA_TranslucentBackground, Qt.WidgetAttribute.WA_ShowWithoutActivating,
                          Qt.WidgetAttribute.WA_TransparentForMouseEvents):
            self.setAttribute(attribute)
        self.setGeometry(owner.frameGeometry())
        self.start, self.end, self.found = start, start, Found()

    def aim(self, end, found):
        self.end, self.found = end, found
        self.update()

    def paintEvent(self, _event):
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        theme = theme_definition(theme_key())
        usable = bool(self.found.clip_id) and not self.found.reason
        color = QColor(theme.accent if usable or not self.found.reason else '#e5484d')
        start, end = QPointF(self.mapFromGlobal(self.start)), QPointF(self.mapFromGlobal(self.end))
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath(start)
        bend = (end-start)*.5
        path.cubicTo(start+QPointF(bend.x(), 0), end-QPointF(bend.x(), 0), end)
        painter.setPen(QPen(QColor(0, 0, 0, 110), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.setPen(QPen(color, 2.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawPath(path)
        painter.setBrush(color)
        painter.drawEllipse(start, 4, 4)
        painter.setBrush(color if usable else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(end, 7, 7)
        text = self.found.reason or self.found.label
        if text:
            metrics = painter.fontMetrics()
            box = QRectF(end.x()+14, end.y()+12, metrics.horizontalAdvance(text)+18, metrics.height()+10)
            box.moveRight(min(box.right(), self.width()-8))
            box.moveBottom(min(box.bottom(), self.height()-8))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(20, 22, 28, 230))
            painter.drawRoundedRect(box, 7, 7)
            painter.setPen(QColor('#ffffff'))
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class PickWhip(QPushButton):
    """Drag from here to a layer on the timeline, or to a picture or object on the canvas.

    A plain click arms it: the next click picks. Esc or a right click stops. ``square`` is the
    38 px button beside the chip; otherwise it is the small one in the folded card's header."""

    def __init__(self, card, square=False):
        super().__init__()
        self._card, self.line, self.found, self._pressed = card, None, Found(), None
        self.setObjectName('studioButton')
        if square:
            self.setStyleSheet('min-height:38px; max-height:38px; padding:0')
            self.setFixedSize(38, 38)
        else:
            self.setProperty('softRole', 'ghost')
            self.setStyleSheet('min-height:24px; max-height:24px; padding:0')      # a card's header is 28 high
            self.setFixedWidth(30)
        self.setCursor(Qt.CursorShape.CrossCursor)
        bind_text(self, '拾取父级：按住拖到时间轴上的图层，或画面里的图像、已框选的对象', property='toolTip')
        bind_text(self, '拾取父级', property='accessibleName')

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.palette().buttonText().color()
        if self.line is not None:                       # out: the button takes the accent, as the line does
            theme, _tokens = _colors()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.accent))
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 8, 8)
            color = QColor(theme.text_on_accent)
        painter.setOpacity(1. if self.isEnabled() else .4)
        painter.setPen(QPen(color, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        centre, spiral = QPointF(self.rect().center())+QPointF(.5, .5), QPainterPath()
        for step in range(49):
            angle, radius = step*.275, .8+step*.155
            point = centre+QPointF(cos(angle), sin(angle))*radius
            spiral.lineTo(point) if step else spiral.moveTo(point)
        painter.drawPath(spiral)

    # ---- the gesture
    def begin(self, place):
        self.found = Found()
        self.line = WhipLine(self.window(), self.mapToGlobal(self.rect().center()))
        self.line.show()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        # The page takes Esc for its own selection; the newest listener is asked before it.
        listen(self, (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress), self._key)
        self.update()
        self.aim(place)

    def aim(self, place):
        self.found = self._card.found_at(place)
        self.line.aim(place, self.found)
        self._card.preview(self.found)

    def stop(self):
        if self.line is not None:
            unlisten(self)
            self.line.close()
            self.line.deleteLater()
            self.line = None
            self._card.preview(None)
            self.update()
        self._pressed = None
        self.setMouseTracking(False)
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()

    def finish(self):
        found = self.found
        self.stop()
        if found.reason:
            bind_text(self._card.page.save_state, found.reason)
        elif found.clip_id:
            self._card.bind(found.clip_id, found.mask_id)

    def mousePressEvent(self, event):
        if self.line is not None:                        # armed by a click: this press picks
            if event.button() == Qt.MouseButton.LeftButton:
                self.aim(event.globalPosition().toPoint())
                self.finish()
            else:
                self.stop()
        elif event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            self._pressed = event.globalPosition().toPoint()
            self.begin(self._pressed)
        event.accept()

    def mouseMoveEvent(self, event):
        if self.line is not None:
            self.aim(event.globalPosition().toPoint())
        event.accept()

    def mouseReleaseEvent(self, event):
        if self.line is None or self._pressed is None or event.button() != Qt.MouseButton.LeftButton:
            return
        place = event.globalPosition().toPoint()
        if (place-self._pressed).manhattanLength() < QApplication.startDragDistance():
            self._pressed = None
            self.setMouseTracking(True)
            self.grabMouse(Qt.CursorShape.CrossCursor)
            return
        self.aim(place)
        self.finish()

    def _key(self, _watched, event):
        if self.line is None or event.key() != Qt.Key.Key_Escape:
            return False
        if event.type() == QEvent.Type.KeyPress:
            self.stop()
        event.accept()
        return True

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)


# ---- the card

class ParentCard(QObject):
    def __init__(self, page, layout, at):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard
        self.page, self._updating = page, False
        self.shown, self._ref_now, self._preview_key = Shown(), None, None
        self._controller = self._watched_thumbnails = None
        # The folded header: picture + name + the small whip; open: a pill that says how things stand.
        self.summary = Summary()
        self.pill = Pill()
        self.header_whip = PickWhip(self)
        tail = QWidget()
        row = QHBoxLayout(tail)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addWidget(self.summary, 1)
        row.addWidget(self.pill)
        row.addWidget(self.header_whip)
        self.card = FoldCard('父级', expanded=False, trailing=tail)
        self.card.setObjectName('videoParentCard')
        body = self.card.body_layout
        # The chip and the three square buttons.
        self.chip = ParentChip(self)
        self.whip = PickWhip(self, square=True)
        self.control = self._square('mdi6.layers-plus', '新建控制层并绑定',
                                    '新建控制层并绑定：在最上面新建一个不显示的控制层，移动它就带动绑定到它的图层', self.new_control)
        self.object = self._square('mdi6.target', '跟随画面里的对象…',
                                   '跟随画面里的对象：跟着已框选并追踪的对象走；还没有蒙版时先去框选', self._object_menu)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(6)
        actions.addWidget(self.chip, 1)
        for button in (self.whip, self.control, self.object):
            actions.addWidget(button)
        body.addLayout(actions)
        self.tracked = QPushButton(tr('跟随追踪对象…'))
        self.tracked.clicked.connect(self._object_menu)
        body.addWidget(self.tracked)
        # What follows: tags, the 大小 switch, and what does not follow.
        self.follows = QWidget()
        tags = QHBoxLayout(self.follows)
        tags.setContentsMargins(0, 0, 0, 0)
        tags.setSpacing(5)
        lead = QLabel()
        lead.setObjectName('softMeta')
        bind_text(lead, '跟随')
        tags.addWidget(lead)
        self.tags = {name: Tag(text, glyph) for name, text, glyph in (
            ('position', '位置', 'mdi6.cursor-move'), ('scale', '缩放', 'mdi6.resize'), ('rotation', '旋转', 'mdi6.rotate-right'),
            ('centre', '对象中心', 'mdi6.target'))}
        for tag in self.tags.values():
            tags.addWidget(tag)
        self.sized = SizeTag()
        self.sized.toggled.connect(self._size_toggled)
        tags.addWidget(self.sized)
        tags.addStretch(1)
        self.still = QLabel()
        self.still.setObjectName('softMeta')
        bind_text(self.still, '不透明度不跟')
        tags.addWidget(self.still)
        body.addWidget(self.follows)
        self.track_line = TrackLine()
        body.addWidget(self.track_line)
        self.hint = QLabel()
        self.hint.setObjectName('softMeta')
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        self.card.toggled.connect(self._folded)
        self._folded(self.card.is_expanded())
        self._picture_timer = QTimer(self, singleShot=True, interval=250)
        self._picture_timer.timeout.connect(self._pictures_arrived)
        layout.insertWidget(at, self.card)
        self.card.hide()
        getattr(page.undo_stack, 'inspectorIndexChanged', page.undo_stack.indexChanged).connect(self.refresh)

    @staticmethod
    def _square(glyph, name, tip, action):
        from ..design.themed_icons import install_themed_icon
        button = QPushButton()
        button.setObjectName('studioButton')
        button.setStyleSheet('min-height:38px; max-height:38px; padding:0')
        button.setFixedSize(38, 38)
        button.setIconSize(QSize(19, 19))
        install_themed_icon(button, glyph, 'secondary')
        bind_text(button, name, property='accessibleName')
        bind_text(button, tip, property='toolTip')
        button.clicked.connect(lambda *_: action())
        return button

    def _folded(self, expanded):
        self.summary.setVisible(not expanded)
        self.header_whip.setVisible(not expanded)
        self.pill.setVisible(expanded)

    # ---- what is selected
    def target(self):
        """('clip' | 'caption', ids): the selected clips, or the captions the page edits."""
        page = self.page
        if page.project is None:
            return 'clip', []
        _track, clip = page._selected_video_clip()
        if clip is not None:
            several = set(page.timeline.selected_segment_ids)
            chosen = several if clip.id in several else {clip.id}
            if len(chosen) == 1:
                return 'clip', [clip.id]  # _selected_video_clip already found it in the current track
            return 'clip', [item.id for track in page.project.video_tracks for item in track.clips if item.id in chosen]
        panel = getattr(page, 'caption_transform_panel', None)
        if panel is None or not page.selected_cue_id:
            return 'caption', []
        # The scope already contains existing, unlocked IDs for this language.
        # Reading panel.targets() would thaw an entire bilingual project just
        # to throw every field except the ID away, even with the tab hidden.
        from .presentation_scope import capture_scope
        return 'caption', sorted(capture_scope(page).cue_ids)

    def _ref(self, family, kind, ids):
        if kind == 'clip':
            refs = (family.parent_of(key) for key in ids)
        else:
            refs = (family.find(raw) if raw else None
                    for raw in caption_parents.summary_refs(self.page.project, ids))
        first = shared = None
        for index, ref in enumerate(refs):
            if ref and not family.rig(ref):
                ref = None
            identity = (ref['clip_id'], ref.get('mask_id')) if ref else None
            if not index:
                first, shared = ref, identity
            elif identity != shared:
                return first, True
        return first, False

    def _locked(self, kind, ids):
        project = self.page.project
        if kind == 'clip':
            wanted = set(ids)
            return any(video_track_locked(project, track) and any(item.id in wanted for item in track.clips)
                       for track in project.video_tracks)
        from ..timeline.studio_caption_timeline import locked_caption_speakers
        locked = locked_caption_speakers(project, self.page)
        if not locked:
            return False
        from ..projects.document_read import read_records_only
        wanted = set(ids)
        return any(cue.speaker_id in locked and cue.id in wanted for cue in read_records_only(project))

    def _shown(self, family, clip_id, mask_id='', state=None):
        """What the chip shows for a layer, or for one of its objects."""
        clip, track = family.clips[clip_id], family.tracks[clip_id]
        picture = layer_picture(self.page, clip)
        waiting = picture is None and picture_asset(self.page, clip) is not None
        if mask_id:
            return Shown('mask', track.name or track.id, tr('蒙版 {number}', number=mask_number(family, clip_id, mask_id)),
                         mask_name(family, clip_id, mask_id), picture, waiting=waiting)
        return Shown('clip', track.name or track.id, layer_title(family, clip_id), layer_name(family, clip_id), picture,
                     control=adjustment_transform.is_control(family.effects(clip_id)), waiting=waiting)

    def _summary(self, kind, ids):
        # A single unbound clip cannot have a rig. Building both maps of all
        # layers here would undo the benefit of a local splice on every cut.
        # Check live values too, exactly as Family.effects does during a drag.
        if kind == 'clip' and len(ids) == 1:
            _, clip = self.page._selected_video_clip()
            overrides = getattr(self.page, '_video_effects_preview_overrides', None) or {}
            live = overrides.get(ids[0], {})
            if (clip is not None and clip.id == ids[0]
                    and not live.get(parenting.KEY, (clip.effects or {}).get(parenting.KEY))):
                return None, None, False, sum(len(track.clips) for track in self.page.project.video_tracks)
        if kind == 'caption' and ids and getattr(getattr(self.page, 'timeline', None), 'native_active', False):
            # An empty receipt stream proves the whole scope is unbound.
            # A single unbound row is different: later rows may have parents.
            # Do not build a complete A/V playback plan just to display “none”.
            absent = object()
            if next(caption_parents.summary_refs(self.page.project, ids), absent) is absent:
                return None, None, False, sum(len(track.clips) for track in self.page.project.video_tracks)
        family = self.page._layer_family()
        ref, mixed = self._ref(family, kind, ids)
        return family, ref, mixed, len(family.clips)

    def refresh(self, *_args):
        kind, ids = self.target()
        if ids:
            # Keep one card and its connections when alternating clips and captions.
            anchor = getattr(self.page, 'video_motion_card' if kind == 'clip' else 'caption_transform_panel', None)
            if anchor is not None and anchor.parentWidget() is not self.card.parentWidget():
                layout = anchor.parentWidget().layout()
                if layout is not None and layout.indexOf(anchor) >= 0:
                    layout.insertWidget(layout.indexOf(anchor) + 1, self.card)
        show_card(self.card, bool(ids))
        if not ids:
            return
        self._watch()
        family, ref, mixed, layer_count = self._summary(kind, ids)
        usable = not self._locked(kind, ids)
        self._ref_now = None if mixed else ref
        if mixed:
            shown = Shown('mixed', full=tr('多个父级'))
        elif ref is None:
            shown = Shown('none', full=tr('无'))
        else:
            shown = self._shown(family, ref['clip_id'], ref['mask_id'] if ref['kind'] == 'mask_anchor' else '')
        followed = shown.state == 'mask'
        tracking = self._track_state(family, ref) if followed else None
        if tracking is not None:
            shown = replace(shown, tail=tracking['tail'], progress=tracking.get('progress'))
        self.shown = shown
        self.chip.set_shown(shown)
        self.summary.set_shown(shown)
        self._set_pill(shown, usable, tracking)
        for control in (self.chip, self.whip, self.header_whip, self.control, self.object, self.sized, self.follows,
                        self.track_line, self.summary):
            control.setEnabled(usable)
        self.tracked.setEnabled(usable)
        self.tracked.setVisible(layer_count > (len(ids) if kind == 'clip' else 0))
        self.chip.clear.setEnabled(usable)
        bound = shown.state in ('clip', 'mask')
        self.follows.setVisible(bound)
        for name in ('position', 'scale', 'rotation'):
            self.tags[name].setVisible(shown.state == 'clip')
        self.tags['centre'].setVisible(followed)
        self.sized.setVisible(followed)
        if followed:
            self._updating = True
            self.sized.setChecked(ref.get('follow_size', True))
            self._updating = False
        self.track_line.setVisible(followed)
        self.track_line.set_state(tracking)
        hint = ('轨道已锁定，先解锁才能改父级' if not usable else
                '选中的几项跟着不同的父级；在这里选一个就统一' if shown.state == 'mixed' else
                '按住螺旋拖到时间轴图层或画面对象上 · 画面不会跳' if shown.state == 'none' else '')
        if hint:
            bind_text(self.hint, hint)
        self.hint.setVisible(bool(hint))

    def _set_pill(self, shown, usable, tracking):
        text, tone = (('已锁定', 'off') if not usable else ('多个父级', 'warn') if shown.state == 'mixed' else
                      ('未绑定', 'off') if shown.state == 'none' else
                      ('追踪中', 'accent') if tracking and tracking.get('live') else ('跟随中', 'accent'))
        self.pill.set_state(text, tone)

    # ---- tracking and pictures arriving later
    def _watch(self):
        controller = getattr(getattr(self.page, 'video', None), 'object_masks', None)
        if controller is not None and controller is not self._controller and hasattr(controller, 'tracking_changed'):
            self._controller = controller
            controller.tracking_changed.connect(self._tracking_moved)
        cache = getattr(getattr(self.page, 'timeline', None), '_thumbnails', None)
        if cache is not None and cache is not self._watched_thumbnails and hasattr(cache, 'updated'):
            self._watched_thumbnails = cache
            cache.updated.connect(self._picture_decoded)

    def _picture_decoded(self, *_args):
        # At most one look every 250 ms while the filmstrip fills (it says so for every cell).
        if self.shown.waiting and not self.card.isHidden() and not self._picture_timer.isActive():
            self._picture_timer.start()

    def _pictures_arrived(self):
        """The filmstrip decoded more pictures: the chip takes one if it still shows a plain tile."""
        if self.shown.waiting and not self.card.isHidden():
            self.refresh()

    def _tracking_moved(self):
        """The mask tool tracked further, started or stopped. A card following that object shows the
        run as it goes (about 8 times a second, without rebuilding the card); a run on another object
        changes nothing; when its own run ends the card reads the written keys again."""
        ref = self._ref_now
        if ref is None or ref['kind'] != 'mask_anchor' or self.card.isHidden():
            return
        info = self._live_tracking(ref)
        if info is None:
            if (self.track_line.state or {}).get('live'):
                self.refresh()
            return
        tracking = self._live_state(info)
        self.shown = replace(self.shown, tail=tracking['tail'], progress=tracking['progress'])
        self.chip.set_shown(self.shown)
        self.summary.set_shown(self.shown)
        self._set_pill(self.shown, self.chip.isEnabled(), tracking)
        self.track_line.set_state(tracking)

    def _live_tracking(self, ref):
        """The mask tool's report on a run tracking this very object, or None."""
        controller = self._controller
        token = getattr(controller, 'tracking', None)
        if token is None:
            return None
        identity, mask = token[1], token[2]
        if not identity or identity[2] != ref['clip_id'] or getattr(mask, 'id', None) != ref['mask_id']:
            return None
        return controller.track_info()

    @staticmethod
    def _live_state(info):
        low, high, first, last, _live, gaps = info['bar']
        left = info.get('left')
        words = (tr('对象暂时不在画面，继续往后找') if info.get('tone') == 'absent' else
                 tr('已到 {now}，正在起步', now=info['now']) if left is None else
                 tr('已到 {now}，还剩约 {seconds} 秒', now=info['now'], seconds=f'{left:.0f}'))
        return dict(live=True, bold=tr('追踪中'), words=words, span=(low, high, first, last), absent=gaps,
                    tail=f"{info['percent']}%", progress=info['percent']/100)

    def _track_state(self, family, ref):
        """What the chip's tail and the bar under the tags say about the followed object."""
        clip = family.clips[ref['clip_id']]
        info = self._live_tracking(ref)
        if info is not None:
            return self._live_state(info)
        from ..timeline.object_masks import ObjectMask
        from .object_mask_ui import absent_spans, clock, tracked_seconds
        row = next((row for row in family.effects(ref['clip_id']).get('object_masks') or () if row.get('id') == ref['mask_id']), None)
        try:
            mask = ObjectMask.from_dict(row)
        except (KeyError, TypeError, ValueError, AttributeError):
            return None
        low, high = clip.source_in_ms, max(clip.source_in_ms+1, clip.source_out_ms)
        first, last = mask.keys[0].ms, mask.keys[-1].ms
        seconds, absent = tracked_seconds(mask), absent_spans(mask)
        if not seconds:
            return dict(live=False, words=tr("还没追踪，只跟着框好的轮廓"), span=(low, high, first, last), absent=absent, tail='')
        words = (tr('已追踪 {start}–{end} · 斜线处对象离开画面', start=clock(first-low), end=clock(last-low)) if absent else
                 tr('已追踪 {start}–{end}', start=clock(first-low), end=clock(last-low)))
        return dict(live=False, words=words, span=(low, high, first, last), absent=absent,
                    tail=tr('{seconds} 秒', seconds=f'{seconds:g}'))

    # ---- the whip's preview (draft A)
    def preview(self, found):
        """While the whip is out the chip (or the folded header) says what letting go would bind to."""
        if found is None:
            self._preview_key = None
            self.chip.set_preview(None)
            self.summary.set_preview(None)
            return
        key = (found.clip_id, found.mask_id, found.reason)
        if key == self._preview_key:
            return
        self._preview_key = key
        target = None
        if found.clip_id:
            family = self.page._layer_family()
            if found.clip_id in family.clips:
                target = self._shown(family, found.clip_id, found.mask_id)
        preview = (target, found.reason)
        self.chip.set_preview(preview)
        self.summary.set_preview(preview)

    # ---- the list
    def _refusal(self, family, kind, ids, clip_id):
        """Why a layer cannot carry the selection, or nothing."""
        if clip_id in ids:
            return '不能把自己设为父级'
        if kind == 'clip' and not all(family.may_adopt(key, clip_id) for key in ids):
            return '不能绑定：会形成父子级循环'
        return ''

    def _possible(self, family, kind, ids):
        """Layers that can be the parent, top track first; those on screen together with the selection."""
        project = self.page.project
        if kind == 'clip':
            spans = [(family.clips[key].timeline_in_ms, family.clips[key].timeline_out_ms) for key in ids]
        else:
            spans = [(cue.start_ms, cue.end_ms) for cue in project.cues if cue.id in ids]
        first, last = min(start for start, _end in spans), max(end for _start, end in spans)
        for track in sorted(project.video_tracks, key=lambda item: item.z_index, reverse=True):
            for clip in track.clips:
                if clip.timeline_in_ms < last and clip.timeline_out_ms > first and not self._refusal(family, kind, ids, clip.id):
                    yield clip.id

    def _caption_of(self, family, clip_id):
        """The second line of a layer's row: what it is and when it is on the timeline."""
        clip = family.clips[clip_id]
        effects = family.effects(clip_id)
        if adjustment_transform.is_control(effects):
            return tr('不显示 · 移动它就带动子级')

        def clock(ms):
            seconds = max(0, int(ms))//1000
            return f'{seconds//60:02d}:{seconds % 60:02d}'
        span = f'{clock(clip.timeline_in_ms)}–{clock(clip.timeline_out_ms)}'
        if adjustment_transform.is_adjustment(effects):
            return tr('调整图层 · {span}', span=span)
        source = str(getattr(family.media.get(clip.asset_id), 'canonical_source', '') or '').casefold()
        return tr('图像 · {span}', span=span) if source.endswith(IMAGES) else tr('视频 · {span}', span=span)

    def fill(self, menu):
        kind, ids = self.target()
        if not ids:
            menu.addAction(tr('先选中图层或字幕')).setEnabled(False)
            return
        family = self.page._layer_family()
        ref, mixed = self._ref(family, kind, ids)
        current = None if mixed else (ref['clip_id'], ref.get('mask_id') or '') if ref else ('', '')
        usable = not self._locked(kind, ids)

        def entry(text, caption, key, action, **looks):
            item = ParentAction(text, caption, current=key == current, parent=menu, **looks)
            item.setEnabled(usable)
            item.triggered.connect(lambda *_: action())
            menu.addAction(item)
            return item

        entry(tr('无'), tr('解除父级，画面停在原处'), ('', ''), self.release, tile='fa5s.unlink')
        layers = list(self._possible(family, kind, ids))
        names = [layer_name(family, key) for key in layers]
        menu.addSeparator()
        if layers:
            add_header(menu, tr('图层 · 同一时间在画面上'))
        for key, name in list(zip(layers, names))[:MANY]:
            if names.count(name) > 1:
                seconds = family.clips[key].timeline_in_ms//1000
                name = f'{name} · {seconds//60:02d}:{seconds % 60:02d}'
            entry(name, self._caption_of(family, key), (key, ''), lambda key=key: self.bind(key),
                  picture=layer_picture(self.page, family.clips[key]),
                  control=adjustment_transform.is_control(family.effects(key)))
        if len(layers) > MANY:
            menu.addAction(tr('其余 {count} 个图层用拾取器选', count=len(layers)-MANY)).setEnabled(False)
        menu.addSeparator()
        self._fill_objects(menu, family, layers, entry, usable)
        menu.addSeparator()
        made = entry(tr('新建控制层并绑定'), tr('在最上面新建一个不显示的控制层'), None, self.new_control, tile='mdi6.layers-plus')
        made.setCheckable(False)

    def _fill_objects(self, menu, family, layers, entry, usable):
        masks = [(key, mask) for key in layers for mask in masks_of(family, key)]
        if masks:
            add_header(menu, tr('画面里的对象'))
        for key, mask in masks[:MANY]:
            entry(mask_name(family, key, mask), self._mask_caption(family, key, mask), (key, mask),
                  lambda key=key, mask=mask: self.bind(key, mask), picture=layer_picture(self.page, family.clips[key]), mask=True)
        item = entry(tr('框选新的对象…') if masks else tr('框选要跟随的对象…'), tr('先在画面里框出来并追踪'), None,
                     self._start_mask, tile='mdi6.selection-drag')
        item.setCheckable(False)

    def _mask_caption(self, family, clip_id, mask_id):
        state = self._track_state(family, dict(kind='mask_anchor', clip_id=clip_id, mask_id=mask_id))
        if not state:
            return ''
        return f"{tr('追踪中')} {state['tail']}" if state.get('live') else (
            tr('已追踪 {seconds}', seconds=state['tail']) if state['tail'] else str(state['words']))

    def open_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.chip)
        self.fill(menu)
        menu.setMinimumWidth(max(self.chip.width(), 300))
        self.chip.set_open(True)
        try:
            menu.exec(self.chip.mapToGlobal(QPoint(0, self.chip.height()+4)))
        finally:
            self.chip.set_open(False)

    def _object_menu(self):
        from ..design.studio_theme import create_studio_menu
        kind, ids = self.target()
        if not ids:
            return
        family = self.page._layer_family()
        layers = list(self._possible(family, kind, ids))
        if not any(masks_of(family, key) for key in layers):
            self._start_mask()
            return
        ref, mixed = self._ref(family, kind, ids)
        current = None if mixed else (ref['clip_id'], ref.get('mask_id') or '') if ref else ('', '')
        menu = create_studio_menu(self.object)

        def entry(text, caption, key, action, **looks):
            item = ParentAction(text, caption, current=key == current, parent=menu, **looks)
            item.triggered.connect(lambda *_: action())
            menu.addAction(item)
            return item

        self._fill_objects(menu, family, layers, entry, True)
        menu.setMinimumWidth(300)
        menu.exec(self.object.mapToGlobal(QPoint(0, self.object.height()+4)))

    def add_menu(self, menu):
        """「父级」 as a submenu of the timeline's right-click menus."""
        sub = menu.addMenu(tr('父级'))
        sub.aboutToShow.connect(lambda: sub.isEmpty() and self.fill(sub))
        return sub

    def _start_mask(self):
        self.page._set_timeline_tool('object_mask')
        bind_text(self.page.save_state, '在画面里框出对象并追踪，再回来选它当父级')

    # ---- changes
    def bind(self, clip_id, mask_id='', *, follow_size=True):
        return self._change('绑定父级', lambda working, key, stamp: parenting.bind(
            working, key, clip_id, stamp, mask_id=mask_id, follow_size=follow_size),
            lambda project, ids, stamp, text, changed: caption_parents.bind_command(
                project, ids, clip_id, stamp, mask_id=mask_id, follow_size=follow_size, changed=changed, text=text))

    def release(self):
        return self._change('解除父级', parenting.release,
                            lambda project, ids, stamp, text, changed: caption_parents.release_command(
                                project, ids, stamp, changed=changed, text=text))

    def _change(self, text, on_clip, on_captions, target=None):
        page = self.page
        kind, ids = target or self.target()
        if not ids:
            return False
        if self._locked(kind, ids):
            bind_text(page.save_state, '轨道已锁定，请先解锁')
            return False
        stamp = int(page.timeline.playhead_ms)
        try:
            if kind == 'clip':
                from ..timeline.clip_composition_edit import edited_clips

                def mutate(working):
                    for key in ids:
                        on_clip(working, key, stamp)

                command = edited_clips(page.project,ids,tr(text),mutate)
                if command is None:
                    return False
            else:
                command = on_captions(page.project, ids, stamp, tr(text), page._changed)
        except (KeyError, ValueError) as error:
            bind_text(page.save_state, str(error.args[0]) if isinstance(error, ValueError) else '这个图层已经不在了')
            return False
        page.undo_stack.push(command)
        page._refresh_video_transform_panel()
        page._sync_video_compositor(stamp)
        self.refresh()
        return True

    def _size_toggled(self, on):
        if self._updating:
            return
        kind, ids = self.target()
        ref, _mixed = self._ref(self.page._layer_family(), kind, ids)
        if ref is not None and ref['kind'] == 'mask_anchor':
            self.bind(ref['clip_id'], ref['mask_id'], follow_size=bool(on))

    def new_control(self):
        """A control layer above everything, as long as the selection, and the selection bound to it."""
        from ..timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
        from ..timeline.studio_media_commands import media_graph_command
        from ..timeline.studio_media_pool import set_clip_effect_keys
        page, (kind, ids) = self.page, self.target()
        project = page.project
        if not ids or self._locked(kind, ids):
            return False
        if kind == 'clip':
            spans = [(clip.timeline_in_ms, clip.timeline_out_ms) for track in project.video_tracks for clip in track.clips if clip.id in ids]
        else:
            spans = [(cue.start_ms, cue.end_ms) for cue in project.cues if cue.id in ids]
        first, last = min(start for start, _end in spans), max(end for _start, end in spans)
        known = {clip.id for track in project.video_tracks for clip in track.clips}
        from .rehearsal import one_step
        stamp = int(page.timeline.playhead_ms)
        with one_step(page.undo_stack, project, tr('新建控制层')) as step:
            step.push(CreateGeneratorCommand(step.project, GeneratorSpec(
                'adjustment', width=project.media.width or 1920, height=project.media.height or 1080, duration_ms=last-first), first, ''))
            track_id, clip_id = next((track.id, clip.id) for track in step.project.video_tracks for clip in track.clips
                                     if clip.id not in known)
            step.push(media_graph_command(step.project, tr('新建控制层'), lambda working: set_clip_effect_keys(
                working, track_id, clip_id, {adjustment_transform.BELOW: False})))
            if kind == 'clip':
                from ..timeline.clip_composition_edit import edited_clips
                command = edited_clips(step.project, ids, tr('绑定父级'), lambda working: [
                    parenting.bind(working, key, clip_id, stamp) for key in ids])
            else:
                command = caption_parents.bind_command(step.project, ids, clip_id, stamp, changed=page._changed,
                                                       text=tr('绑定父级'))
            if command is not None:
                step.push(command)
        page._refresh_video_transform_panel()
        page._sync_video_compositor(stamp)
        if hasattr(page, '_ensure_timeline_lane_space'):
            page._ensure_timeline_lane_space()
        self.refresh()
        return True

    # ---- the whip
    def found_at(self, place):
        page = self.page
        kind, ids = self.target()
        family = page._layer_family()
        hit, timeline, overlay = None, page.timeline, page.position_overlay
        point = timeline.mapFromGlobal(place)
        if timeline.isVisible() and timeline.rect().contains(point):
            clip = timeline._video_clip_at(timeline._video_track_at(point), timeline._x_to_time(point.x())) \
                if point.x() >= timeline.TRACK_HEADER_WIDTH else None
            hit = (clip.id, '') if clip is not None else None
        else:
            box, point = overlay._content_rect(), QPointF(page.video.mapFromGlobal(place))
            if page.video.isVisible() and box.contains(point):
                hit = found_on_canvas(page, (point.x()-box.left())/box.width(), (point.y()-box.top())/box.height())
        if hit is None or hit[0] not in family.clips:
            return Found()
        label = mask_name(family, *hit) if hit[1] else layer_name(family, hit[0])
        return Found(*hit, label, tr(self._refusal(family, kind, ids, hit[0])))
