"""绿幕抠像 as draft C draws it (2026-12-08): before and after side by side, the colour picked on the picture.

The card's values stay the page's own controls (``video_key_*``); this module adds what shows them
working: a small picture of the selected clip's frame with the key applied on one side of a handle,
and an eyedropper that takes the colour from a click on the preview picture (or on the small one).
"""
from __future__ import annotations

import threading
from fractions import Fraction

import numpy as np
from PySide6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QWidget

from . import mask_draft_kit as kit
from .mask_draft_kit import S, pal, px

COMPARE_WIDTH = 480


def sample_colour(image, x, y, radius=2):
    """The average colour of the few pixels around (x, y) of ``image``."""
    if image is None or image.isNull():
        return None
    x, y = int(x), int(y)
    if not (0 <= x < image.width() and 0 <= y < image.height()):
        return None
    patch = image.copy(max(0, x-radius), max(0, y-radius), 2*radius+1, 2*radius+1).convertToFormat(QImage.Format_RGB888)
    plane = np.frombuffer(patch.constBits(), np.uint8, patch.sizeInBytes()).reshape(patch.height(), patch.bytesPerLine())
    pixels = plane[:, :patch.width()*3].reshape(-1, 3)
    return QColor(*(int(round(value)) for value in pixels.mean(axis=0)))


class ChromaCompare(QWidget):
    """Left of the handle the clip's own frame, right of it the same frame with the key applied."""

    picked = Signal(QColor)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('chromaCompare')
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(120)
        self.setMouseTracking(True)
        self.frame = self.keyed = None
        self.split, self.picking, self._dragging = .5, False, False
        self.note = '选中一个视频片段，这里显示抠像前后。'

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return max(120, round(width*9/16))

    def resizeEvent(self, event):
        self.setFixedHeight(self.heightForWidth(self.width()))
        super().resizeEvent(event)

    def set_pictures(self, frame, keyed):
        self.frame, self.keyed = frame, keyed
        self.update()

    def set_picking(self, picking):
        self.picking = bool(picking)
        self.setCursor(Qt.CrossCursor if self.picking else Qt.ArrowCursor)
        self.update()

    def _picture_rect(self):
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.frame is None or self.frame.isNull():
            return area
        scale = min(area.width()/self.frame.width(), area.height()/self.frame.height())
        width, height = self.frame.width()*scale, self.frame.height()*scale
        return QRectF(area.center().x()-width/2, area.center().y()-height/2, width, height)

    def paintEvent(self, event):
        c = pal()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        radius = px(11)
        clip = QPainterPath()
        clip.addRoundedRect(area, radius, radius)
        painter.setClipPath(clip)
        painter.fillRect(area, QColor(c.mute))
        painter.setFont(kit.font_px(self.font(), 11.5*S))
        if self.frame is None or self.frame.isNull():
            painter.setPen(QColor(c.tx3))
            painter.drawText(area.adjusted(12, 0, -12, 0), Qt.AlignCenter | Qt.TextWordWrap, self.note)
            painter.setClipping(False)
            painter.setPen(QPen(QColor(c.bd), 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(area.adjusted(-.5, -.5, .5, .5), radius, radius)
            painter.end()
            return
        picture = self._picture_rect()
        handle = picture.left() + picture.width()*self.split
        right = QRectF(handle, picture.top(), picture.right()-handle, picture.height())
        # What is keyed out shows as a checkerboard.
        cell = 9
        painter.save()
        painter.setClipRect(right, Qt.IntersectClip)
        for row in range(int(picture.height()//cell)+1):
            for column in range(int(picture.width()//cell)+1):
                painter.fillRect(QRectF(picture.left()+column*cell, picture.top()+row*cell, cell, cell),
                                 QColor('#d9d9de' if (row+column) % 2 else '#f4f4f7'))
        if self.keyed is not None and not self.keyed.isNull():
            painter.drawImage(picture, self.keyed)
        painter.restore()
        painter.save()
        painter.setClipRect(QRectF(picture.left(), picture.top(), handle-picture.left(), picture.height()), Qt.IntersectClip)
        painter.drawImage(picture, self.frame)
        painter.restore()
        # The draft's handle: a white line with a thin dark edge, and a pill with ‹ › on it.
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(0, 0, 0, 64))
        painter.drawRect(QRectF(handle-2, picture.top(), 4, picture.height()))
        painter.setBrush(QColor('#ffffff'))
        painter.drawRect(QRectF(handle-1, picture.top(), 2, picture.height()))
        knob = QRectF(handle-px(16), picture.center().y()-px(15), px(32), px(30))
        painter.setBrush(QColor(0, 0, 0, 70))
        painter.drawRoundedRect(knob.translated(0, 1.5), knob.height()/2, knob.height()/2)
        painter.setBrush(QColor('#ffffff'))
        painter.drawRoundedRect(knob, knob.height()/2, knob.height()/2)
        size = px(13)
        for name, at in (('left', knob.center().x()-size+1), ('right', knob.center().x()-1)):
            kit.draw_icon(painter, name, at, knob.center().y()-size/2, size, '#626760', 2.2)
        for text, flags, shown in (('抠像前', Qt.AlignLeft, self.split > .2), ('抠像后', Qt.AlignRight, self.split < .8)):
            if not shown:
                continue
            width = painter.fontMetrics().horizontalAdvance(text) + 2*px(7)
            left = picture.left()+px(8) if flags == Qt.AlignLeft else picture.right()-px(8)-width
            tag = QRectF(left, picture.top()+px(8), width, px(20))
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(0, 0, 0, 153))
            painter.drawRoundedRect(tag, px(6), px(6))
            painter.setPen(QColor('#ffffff'))
            painter.drawText(tag, Qt.AlignCenter, text)
        painter.setClipping(False)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(c.g), 2) if self.picking else QPen(QColor(c.bd), 1))
        painter.drawRoundedRect(area.adjusted(-.5, -.5, .5, .5) if not self.picking else area, radius, radius)
        painter.end()

    def _colour_at(self, pos):
        picture = self._picture_rect()
        if self.frame is None or not picture.contains(pos):
            return None
        return sample_colour(self.frame, (pos.x()-picture.left())/picture.width()*self.frame.width(),
                             (pos.y()-picture.top())/picture.height()*self.frame.height(), 1)

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton or self.frame is None:
            return
        if self.picking:
            colour = self._colour_at(event.position())
            if colour is not None:
                self.picked.emit(colour)
            return
        self._dragging = True
        self.mouseMoveEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and self.frame is not None:
            picture = self._picture_rect()
            self.split = min(1., max(0., (event.position().x()-picture.left())/max(1., picture.width())))
            self.update()

    def mouseReleaseEvent(self, event):
        self._dragging = False


class PickButton(QAbstractButton):
    """The draft's one wide button: the colour in force (pressed on its own it opens the palette),
    a pipette, 「在画面上吸取要抠掉的颜色」, and the colour's value at the right."""

    WORDS = ('在画面上吸取要抠掉的颜色', '到画面上点一下要抠掉的颜色…')

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('chromaPick')
        self.setText(self.WORDS[0])
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(px(46))
        row = QHBoxLayout(self)
        row.setContentsMargins(px(10), 0, px(14), 0)
        row.setSpacing(px(8))
        self.swatch = QPushButton(self)
        self.swatch.setFixedSize(px(26), px(26))
        self.swatch.setCursor(Qt.PointingHandCursor)
        row.addWidget(self.swatch)
        row.addStretch(1)
        self.value = QLabel('#00FF00', self)
        self.value.setAttribute(Qt.WA_TransparentForMouseEvents)
        row.addWidget(self.value)
        self.set_colour(QColor('#00ff00'))

    def set_colour(self, colour):
        """The colour in force: the square at the left and the value at the right."""
        colour = QColor(colour)
        side = px(26)                                # the app's own button rules would stretch it otherwise
        self.swatch.setStyleSheet(f'QPushButton {{ background: {colour.name()}; border: 2px solid #ffffff; '
                                  f'border-radius: {px(7)}px; padding: 0; margin: 0; min-width: {side-4}px; '
                                  f'max-width: {side-4}px; min-height: {side-4}px; max-height: {side-4}px; }}')
        self.value.setText(colour.name().upper())
        self.update()

    def paintEvent(self, event):
        c = pal()
        on = self.isChecked()
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        if not self.isEnabled():
            painter.setOpacity(.45)
        box = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        ground = QColor(c.g if on else c.gs)
        if self.underMouse() and self.isEnabled() and not on:
            ground = ground.darker(104) if c.light else ground.lighter(112)
        painter.setPen(QPen(QColor(c.g_edge if on else c.gs_edge), 1))
        painter.setBrush(ground)
        painter.drawRoundedRect(box, px(11), px(11))
        ink = QColor(c.on_g if on else c.gd)
        swatch = QRectF(self.swatch.geometry())
        painter.setPen(QPen(QColor(0, 0, 0, 46), 1))                # the thin ring outside the white one
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(swatch.adjusted(-.5, -.5, .5, .5), px(7)+.5, px(7)+.5)
        size = px(19)
        x = swatch.right() + px(9)
        kit.draw_icon(painter, 'pipette', x, box.center().y()-size/2, size, ink)
        x += size + px(8)
        font = kit.font_px(self.font(), 16*S, True)
        painter.setFont(font)
        painter.setPen(ink)
        room = self.value.geometry().left() - px(6) - x
        words = self.WORDS[1 if on else 0]
        painter.drawText(QRectF(x, 0, room, self.height()), Qt.AlignVCenter | Qt.AlignLeft,
                         QFontMetricsF(font).elidedText(words, Qt.ElideRight, int(room)))
        self.value.setStyleSheet(f'color: {ink.name() if on else c.tx2}; background: transparent; font-size: {px(12)}px; '
                                 'font-family: "Cascadia Mono", "Consolas", "Microsoft YaHei UI";')
        painter.end()


class PickOverlay(QWidget):
    """Over the preview while the eyedropper is on: a click takes the colour under it."""

    clicked = Signal(QPointF)
    cancelled = Signal()

    def __init__(self, video):
        super().__init__(video)
        self.setObjectName('chromaPickOverlay')
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setCursor(Qt.CrossCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(event.position())
        else:
            self.cancelled.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.cancelled.emit()
        else:
            super().keyPressEvent(event)


class ChromaKeyPreview:
    """Keeps the comparison picture and the eyedropper of one Studio page going."""

    def __init__(self, page, compare, pick_button):
        self.page, self.compare, self.pick_button = page, compare, pick_button
        self.overlay = None
        self.full = None                       # the clip's frame at full size, for the eyedropper
        self._shown = self._wanted = self._values = None
        self._busy = False
        self._results = []
        self.timer = QTimer(compare, interval=350)
        self.timer.timeout.connect(self.refresh)
        compare.installEventFilter(_Visibility(self, compare))
        compare.picked.connect(self.take)
        pick_button.setCheckable(True)
        pick_button.toggled.connect(self.set_picking)

    # ---- which frame
    def _target(self):
        page = self.page
        if getattr(page, 'project', None) is None or not hasattr(page, 'timeline'):
            return None
        track, clip = page._selected_video_clip()
        if clip is None:
            return None
        asset = next((item for item in page.project.media_pool if item.asset_id == clip.asset_id), None)
        if asset is None or asset.offline:
            return None
        from ..timeline.clip_time_mapper import project_to_source
        here = int(page.timeline.playhead_ms)
        source = project_to_source(clip, min(max(here, clip.timeline_in_ms), clip.timeline_out_ms-1))
        if source is None:
            return None
        return clip.id, str(asset.canonical_source), int(source)

    def refresh(self):
        """Decode the selected clip's frame when it changed (off the GUI thread) and key it again
        when a control moved. Called a few times a second while the card is on screen."""
        while self._results:
            wanted, frame = self._results.pop(0)
            self._busy = False
            if wanted == self._wanted:
                self._shown, self.full, self._values = wanted, frame, None
        page = self.page
        target = self._target()
        self.pick_button.setEnabled(target is not None)
        if target is None:
            self._shown = self._wanted = self.full = None
            self.compare.note = '选中一个视频片段，这里显示抠像前后。'
            self.compare.set_pictures(None, None)
            if self.pick_button.isChecked():
                self.pick_button.setChecked(False)
            return
        if getattr(page.video, 'playback_intended', False) and self._shown is not None:
            return                                           # the picture waits while it plays
        if target != self._wanted and not self._busy:
            self._wanted, self._busy = target, True
            threading.Thread(target=self._decode, args=(target,), daemon=True).start()
        if self._shown is None or self.full is None:
            if self.compare.frame is None:
                self.compare.note = '正在读取这一帧…'
                self.compare.update()
            return
        values = dict(page._video_effects_values_from_controls().get('chromaKey') or {})
        if values != self._values:
            self._values = values
            small = self.full.scaledToWidth(min(COMPARE_WIDTH, self.full.width()), Qt.SmoothTransformation)
            from ..playback.video_compositor import apply_chroma_key
            keyed = apply_chroma_key(small.convertToFormat(QImage.Format_ARGB32), dict(values, enabled=True))
            self.compare.set_pictures(small, keyed)

    def _decode(self, target):
        frame = None
        try:
            from ..exports.frame_export import decode_frame
            frame, _ = decode_frame(target[1], Fraction(target[2], 1000))
        except Exception:
            frame = None
        self._results.append((target, frame))

    # ---- the eyedropper
    def set_picking(self, picking):
        page = self.page
        self.compare.set_picking(picking)
        if picking:
            if self.overlay is None:
                self.overlay = PickOverlay(page.video)
                self.overlay.clicked.connect(self._picked_on_preview)
                self.overlay.cancelled.connect(lambda: self.pick_button.setChecked(False))
            self.overlay.setGeometry(page.video_compositor.geometry())
            self.overlay.show()
            self.overlay.raise_()
            self.overlay.setFocus()
            page.video.set_paused(True)
            page.save_state.setText('吸取颜色：在画面上点一下要抠掉的颜色（Esc 或右键取消）。')
        elif self.overlay is not None:
            self.overlay.hide()

    def _picked_on_preview(self, pos):
        page, target = self.page, self._target()
        if target is None or self.full is None or self._shown != target:
            page.save_state.setText('这一帧还在读取，稍等一下再点。')
            return
        from ..playback.video_compositor import layer_geometry
        layer = next((item for item in page._multitrack_preview_layers(int(page.timeline.playhead_ms))
                      if item['clip_id'] == target[0]), None)
        if layer is None:
            page.save_state.setText('播放头不在选中的片段上，先把播放头移到它上面。')
            return
        local, matrix = layer_geometry(self.overlay.width(), self.overlay.height(), layer,
                                       layer.get('source_w') or 0, layer.get('source_h') or 0)
        inverse, ok = matrix.inverted()
        spot = inverse.map(pos) if ok else None
        if spot is None or not local.contains(spot):
            page.save_state.setText('点在选中片段的画面里才能吸取颜色。')
            return
        colour = sample_colour(self.full, (spot.x()-local.x())/local.width()*self.full.width(),
                               (spot.y()-local.y())/local.height()*self.full.height())
        if colour is not None:
            self.take(colour)

    def take(self, colour):
        """Use ``colour`` as the key colour and turn the key on: one undo step."""
        page = self.page
        page._set_video_key_color(colour)
        if not page.video_key_enabled.isChecked():
            page.video_key_enabled.blockSignals(True)
            page.video_key_enabled.setChecked(True)
            page.video_key_enabled.blockSignals(False)
        page._video_effects_control_committed()
        self.pick_button.setChecked(False)
        page.save_state.setText(f'已吸取 {colour.name().upper()} 作为要抠掉的颜色，抠像已启用。')
        self._values = None
        self.refresh()


class _Visibility(QObject):
    """Runs the preview's timer only while the comparison picture is on screen."""

    def __init__(self, owner, watched):
        super().__init__(watched)
        self.owner = owner

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Show:
            self.owner.refresh()
            self.owner.timer.start()
        elif event.type() == QEvent.Hide:
            self.owner.timer.stop()
            if self.owner.pick_button.isChecked():
                self.owner.pick_button.setChecked(False)
        return False
