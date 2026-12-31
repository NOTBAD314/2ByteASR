"""The 「裁剪」 and 「调整图层」 cards of the 视频 page.

A dragged value goes to the canvas through ``page._video_effects_preview_overrides``; letting go
writes it as one undo step. Values equal to the default leave no key in ``clip.effects``.
The 裁剪 card's 去黑边 row and frame diagram are drawn in ``crop_frame`` (draft B1, 2026-12-09).

2026-12-10 (user: 羽化 only along a box): the crop takes a shape, 矩形 / 椭圆 / 钢笔, can keep what
lies outside it (反转) and is drawn on the picture itself (``crop_shape_editor``, 「在画面上调整」).
The ellipse sits in the box of the four edges; a pen path's four edges are its bounding box.
"""
from __future__ import annotations

from fractions import Fraction
import threading

import numpy as np
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton

from ..i18n import bind_text, tr
from ..playback import adjustment_transform, crop_shape, layer_crop
from ..timeline.studio_clip_edit import video_track_locked

EDGE_LABELS = (('黑边', 'black'), ('镜像', 'mirror'), ('平铺', 'tile'), ('拉伸', 'clamp'))
CROP_ROWS = (('left', '左'), ('right', '右'), ('top', '上'), ('bottom', '下'), ('feather', '边缘羽化'))
SHAPE_LABELS = (('矩形', 'rect'), ('椭圆', 'ellipse'), ('钢笔', 'pen'))
SHAPE_HINTS = {
    'rect': '拖画框的边，或直接改边上的数字',
    'ellipse': '椭圆在四条边围成的框里：拖画框的边或改数字；也可以在画面上拖出椭圆，按住 Shift 画正圆',
    'pen': '在画面上逐个点击加点，按住拖动拉出曲线，点第一个点闭合。拖点移动，双击点切换平滑 / 尖角，右键点删除',
}


def frame_pixels(image, width=480):
    """RGB pixels of a frame, small enough to measure on."""
    if image.width() > width:
        image = image.scaledToWidth(width)
    image = image.convertToFormat(QImage.Format_RGB888)
    data = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())
    return data[:, :image.width()*3].reshape(image.height(), image.width(), 3).copy()


def bars_of(path, moments):
    """Bars that every readable frame has: a dark shot alone must not look like a bar."""
    from ..exports.frame_export import decode_frame
    least = None
    for moment in moments:
        try:
            pixels = frame_pixels(decode_frame(path, Fraction(int(moment), 1000))[0])
        except Exception:
            continue
        if pixels.max(axis=-1).mean() < 6:
            continue                                     # a black frame says nothing
        found = layer_crop.detect_bars(pixels)
        least = found if least is None else {name: min(least[name], found[name]) for name in layer_crop.EDGES}
    return None if least is None else {name: least[name] for name in layer_crop.EDGES}


class LayerCards(QObject):
    bars_found = Signal(object)

    def __init__(self, page, layout):
        super().__init__(page)
        from ..design.soft_widgets import FoldCard, SegmentedControl, soft_label
        from .crop_frame import EDGES, CropFrame, FeatherRow, FillRow
        from .mask_draft_kit import SpinSliderRow, Switch
        self.page = page
        self._updating = False
        self._request = 0
        self._searching = None          # (request, id of its project) whose black bars are still being looked for
        self._watched_thumbnails = None
        self.rows = {}
        self.path = []                  # the 钢笔 path the card holds (knots), the card's own value like the spin boxes
        self._pending_pen = None        # clip id: 钢笔 picked, its path not drawn yet

        def button(text, tip, action, checkable=False):
            item = QPushButton()
            item.setObjectName('studioButton')
            item.setProperty('softRole', 'ghost')
            item.setProperty('softSize', 'sm')
            item.setProperty('flexibleWidth', True)
            item.setCheckable(checkable)
            bind_text(item, text)
            bind_text(item, tip, property='toolTip')
            (item.toggled if checkable else item.clicked).connect(action)
            return item

        self.crop_reset = button('重置', '取消裁剪', lambda: self.write_crop(None))
        self.crop_card = FoldCard('裁剪', expanded=False, trailing=self.crop_reset)
        self.crop_card.setObjectName('videoCropCard')
        self.crop_card.setProperty('summaryWhenOpen', True)       # B1: 「已裁剪 · 铺满画布」 stays in the header
        body = self.crop_card.body_layout
        self.fill = FillRow()
        self.fill.setObjectName('video_crop_fill')
        bind_text(self.fill, '去黑边并铺满画布')
        bind_text(self.fill, '自动裁掉画面自带的黑边，再放大到铺满', property='detail')
        bind_text(self.fill, '自动找出画面自带的黑边裁掉，再把剩下的画面放大到铺满画布', property='toolTip')
        self.fill.toggled.connect(self._fill_toggled)
        body.addWidget(self.fill)
        self.shape_box = QComboBox()
        self.shape_box.setObjectName('video_crop_shape')
        for label, value in SHAPE_LABELS:
            self.shape_box.addItem(tr(label), value)
        self.shape_segments = SegmentedControl(self.shape_box)
        bind_text(self.shape_segments, '裁剪和羽化沿哪种形状：矩形沿四条边；椭圆在四条边围成的框里；钢笔是在画面上点出来的路径',
                  property='toolTip')
        self.shape_box.activated.connect(self._shape_chosen)
        body.addWidget(self.shape_segments)
        self.crop_spins = {}
        for name, label in CROP_ROWS:
            spin = self._spin(f'video_crop_{name}', 100., ' %', 1, self._crop_preview, self._crop_commit)
            bind_text(spin, label, property='accessibleName')
            self.crop_spins[name] = spin
        # The four edges are numbers on a picture of the frame (each edge drags); 羽化 keeps its slider.
        self.crop_frame = CropFrame({name: self.crop_spins[name] for name in EDGES}, self.crop_spins['feather'],
                                    self._crop_commit)
        self.crop_frame.setObjectName('video_crop_frame')
        self.crop_frame.shape_of = self._frame_shape
        body.addWidget(self.crop_frame)
        self.rows['feather'] = FeatherRow(self.crop_spins['feather'], self._crop_commit)
        body.addWidget(self.rows['feather'])
        tools = QHBoxLayout()
        tools.setContentsMargins(0, 0, 0, 0)
        tools.setSpacing(8)
        self.invert = Switch(None, tr('反转形状'))
        self.invert.setObjectName('video_crop_invert')
        bind_text(self.invert, '打开：保留形状外面、裁掉里面，羽化从形状边缘向外', property='toolTip')
        self.invert.toggled.connect(self._crop_commit)
        tools.addWidget(self.invert)
        tools.addStretch(1)
        self.canvas_edit = button('在画面上调整', '在预览画面里直接画、拖形状；编辑时整张画面都显示，裁掉的部分变暗', self._canvas_toggled,
                                  checkable=True)
        self.canvas_edit.setObjectName('video_crop_canvas_edit')
        tools.addWidget(self.canvas_edit)
        body.addLayout(tools)
        pen_tools = QHBoxLayout()
        pen_tools.setContentsMargins(0, 0, 0, 0)
        pen_tools.setSpacing(8)
        self.smooth_button = button('全部平滑', '把钢笔路径的每个点都变成平滑曲线（一步撤销）', self._smooth_all)
        self.redraw_button = button('重画', '清掉钢笔路径，在画面上重新点', self._redraw)
        pen_tools.addWidget(self.smooth_button)
        pen_tools.addWidget(self.redraw_button)
        pen_tools.addStretch(1)
        body.addLayout(pen_tools)
        self.crop_hint = soft_label('拖画框的边，或直接改边上的数字')
        body.addWidget(self.crop_hint)
        layout.addWidget(self.crop_card)
        from .crop_shape_editor import CropShapeEditor
        self.editor = CropShapeEditor(self)

        self.layer_card = FoldCard('调整图层', expanded=True)
        self.layer_card.setObjectName('videoAdjustmentCard')
        body = self.layer_card.body_layout
        self.below = Switch(None, '影响下方画面')
        self.below.setObjectName('video_affect_below')
        bind_text(self.below, '打开：变换、效果和调色作用到下面所有轨道的画面。关闭：只当控制层，自己不显示，用来带动绑定到它的图层。',
                  property='toolTip')
        self.below.toggled.connect(self._layer_commit)
        body.addWidget(self.below)
        self.edge = QComboBox()
        self.edge.setObjectName('video_adjustment_edge')
        for label, value in EDGE_LABELS:
            self.edge.addItem(tr(label), value)
        self.edge_segments = SegmentedControl(self.edge)
        bind_text(self.edge_segments, '画面移动、缩小或旋转后，画布边上空出来的地方显示什么；镜像适合震动和冲镜', property='toolTip')
        self.edge.activated.connect(self._layer_commit)
        body.addWidget(self.edge_segments)
        self.shutter = self._spin('video_adjustment_shutter', 360., ' °', 0, self._layer_preview, self._layer_commit)
        bind_text(self.shutter, '关键帧快速运动时的动态模糊：0° 没有，180° 接近电影摄影机，360° 最长', property='toolTip')
        self.rows['shutter'] = SpinSliderRow(None, tr('快门角度'), self.shutter, self._layer_commit)
        body.addWidget(self.rows['shutter'])
        layout.insertWidget(layout.indexOf(page.video_motion_card), self.layer_card)
        self.layer_card.hide()
        self.bars_found.connect(self._bars_arrived)

    @staticmethod
    def _spin(name, maximum, suffix, decimals, preview, commit):
        from .studio_widgets import ScrubDoubleSpinBox
        spin = ScrubDoubleSpinBox()
        spin.setObjectName(name)
        spin.setRange(0., maximum)
        spin.setDecimals(decimals)
        spin.setSingleStep(1.)
        spin.setSuffix(suffix)
        spin.valueChanged.connect(preview)
        spin.editingFinished.connect(commit)
        spin.scrubFinished.connect(commit)
        return spin

    # ---- what is selected
    def _target(self):
        if self.page.project is None:
            return None, None
        return self.page._selected_video_clip()

    def refresh(self):
        track, clip = self._target()
        effects = dict(getattr(clip, 'effects', None) or {})
        if clip is not None:
            effects.update(self.page._video_effects_preview_overrides.get(clip.id, {}))
        layer = adjustment_transform.is_adjustment(effects)
        self.crop_card.setVisible(not layer)
        from ..timeline import camera3d
        self.layer_card.setVisible(layer and not camera3d.enabled(effects))     # a camera has its own card (camera_card)
        for name in ('video_chroma_card',):              # an adjustment layer has no picture of its own
            getattr(self.page, name).setVisible(not layer)
        usable = clip is not None and not video_track_locked(self.page.project, track)
        self._updating = True
        try:
            crop = layer_crop.normalized(effects.get(layer_crop.KEY))
            for name, spin in self.crop_spins.items():
                spin.setEnabled(usable)
                if abs(spin.value()-crop[name]) > 1e-6:
                    spin.setValue(crop[name])
            self.fill.setChecked(crop['zoom_to_fill'])
            if crop.get('shape') or self._pending_pen != getattr(clip, 'id', None):
                self._pending_pen = None
            kind = crop.get('shape') or ('pen' if self._pending_pen else 'rect')
            self.shape_box.setCurrentIndex(self.shape_box.findData(kind))
            self.path = [tuple(item) for item in crop.get('path', ())]
            self.invert.setChecked(bool(crop.get('invert')))
            self.smooth_button.setVisible(kind == 'pen')
            self.redraw_button.setVisible(kind == 'pen')
            bind_text(self.crop_hint, SHAPE_HINTS[kind])
            value = adjustment_transform.settings(effects)
            self.below.setChecked(not adjustment_transform.is_control(effects))
            self.edge.setCurrentIndex(self.edge.findData(value['edge_mode']))
            self.shutter.setValue(value['shutter_angle'])
            changes_below = usable and self.below.isChecked()
            for control, state in ((self.fill, usable), (self.below, usable), (self.edge, changes_below),
                                   (self.shutter, changes_below), (self.crop_frame, usable),
                                   (self.crop_reset, usable and layer_crop.stored(crop) is not None),
                                   (self.shape_box, usable), (self.invert, usable),
                                   (self.canvas_edit, usable and self.canvas_usable(track, clip)),
                                   (self.smooth_button, usable and len(self.path) >= 3),
                                   (self.redraw_button, usable and bool(self.path))):
                control.setEnabled(state)
            for row in self.rows.values():
                row.sync()
        finally:
            self._updating = False
        self.editor.sync()
        self._show_editing(self.editor.active)
        if not layer:
            self._show_source(clip)
        self.crop_frame.sync_shape()
        self._summaries(crop, value)

    # ---- the shape (2026-12-10)
    def shape(self):
        return self.shape_box.currentData() or 'rect'

    def crop_value(self):
        """The crop the card shows now, made safe (the editor builds on it)."""
        return layer_crop.normalized(self._crop_values())

    def _frame_shape(self):
        """(shape, pen path, kept outside) for the frame diagram."""
        return self.shape(), tuple(tuple(item) for item in self.path), self.invert.isChecked()

    def canvas_usable(self, track, clip):
        """The shape can be drawn on the canvas: a flat picture on an unlocked track (a 3D layer's
        handle is its own; its crop is set in the card)."""
        if clip is None or self.page.project is None or video_track_locked(self.page.project, track):
            return False
        from ..timeline import layer3d
        effects = clip.effects or {}
        return not (adjustment_transform.is_adjustment(effects) or layer3d.enabled(effects))

    def preview_crop(self, value):
        """The canvas shows ``value`` while a drag is going on; nothing is written."""
        self._preview({layer_crop.KEY: layer_crop.normalized(value)})
        if value.get('shape') != 'pen':
            for name in layer_crop.EDGES:
                spin = self.crop_spins[name]
                spin.blockSignals(True)
                spin.setValue(float(value[name]))
                spin.blockSignals(False)
        self.crop_frame.update()

    def editing_started(self):
        self._show_editing(True)

    def editing_stopped(self):
        self._show_editing(False)

    def _show_editing(self, on):
        """The button says what a click does next: start drawing on the picture, or finish."""
        self.canvas_edit.blockSignals(True)
        self.canvas_edit.setChecked(on)
        self.canvas_edit.blockSignals(False)
        bind_text(self.canvas_edit, '完成调整' if on else '在画面上调整')

    def _canvas_toggled(self, on):
        if self._updating:
            return
        if on and not self.editor.start():
            self.editing_stopped()
        elif not on:
            self.editor.stop()

    def _shape_chosen(self, *_args):
        if self._updating:
            return
        track, clip = self._target()
        if clip is None:
            return
        kind = self.shape()
        value = layer_crop.normalized((clip.effects or {}).get(layer_crop.KEY))
        old = value.get('shape', 'rect')
        box = (value['left']/100, value['top']/100, 1-value['right']/100, 1-value['bottom']/100)
        cut = any(value[name] for name in layer_crop.EDGES)
        new = {name: item for name, item in value.items() if name not in ('shape', 'path')}
        self._pending_pen = None
        if kind == 'ellipse':
            new['shape'] = 'ellipse'
        elif kind == 'pen' and old != 'pen':
            # What was there becomes the first path: four smooth points round the ellipse, the
            # rectangle's corners. Nothing cut yet: the path is drawn on the canvas.
            path = crop_shape.ellipse_knots(box) if old == 'ellipse' else crop_shape.rect_knots(box) if cut else ()
            new.update(shape='pen', path=[list(item) for item in path])
            if not path:
                self._pending_pen = clip.id
        elif kind == 'pen':
            new.update(shape='pen', path=value.get('path', []))
        self.path = list(map(tuple, new.get('path', ())))
        if not self.write_crop(new):
            self.refresh()
        if kind != 'rect' and not self.editor.active and self.canvas_usable(track, clip):
            self.editor.start()
            self.refresh()

    def _smooth_all(self, *_args):
        if len(self.path) >= 3:
            self.path = list(crop_shape.all_smoothed(tuple(self.path)))
            self.write_crop(self._crop_values())

    def _redraw(self, *_args):
        """The path goes; what stays is the whole picture until the new one is closed."""
        track, clip = self._target()
        if clip is None:
            return
        value = {name: item for name, item in self.crop_value().items() if name not in ('shape', 'path')}
        value.update({name: 0. for name in layer_crop.EDGES})
        self._pending_pen, self.path = clip.id, []
        self.editor.draft = []
        if not self.write_crop(value):
            self.refresh()
        if not self.editor.active and self.canvas_usable(track, clip):
            self.editor.start()
            self.refresh()

    # ---- the picture in the frame diagram
    def _asset(self, clip):
        if clip is None or self.page.project is None:
            return None
        return next((item for item in self.page.project.media_pool if item.asset_id == clip.asset_id), None)

    def _show_source(self, clip):
        asset = self._asset(clip)
        metadata = (asset.video_metadata or {}) if asset is not None else {}
        size = (float(metadata.get('width') or 0), float(metadata.get('height') or 0))
        self.crop_frame.set_source(size, self._picture(clip, asset))
        self._watch_thumbnails()

    def _picture(self, clip, asset):
        """A small picture of the layer from what the app already holds (the timeline's filmstrip, the
        pool's cards); None leaves the frame its plain gradient. Only caches are asked: no decoder
        starts for the card."""
        if clip is None or asset is None or getattr(asset, 'offline', False) or (asset.video_metadata or {}).get('generator'):
            return None
        from ..timeline.clip_time_mapper import project_to_source
        source = str(asset.canonical_source)
        here = min(max(int(self.page.timeline.playhead_ms), clip.timeline_in_ms), clip.timeline_out_ms - 1)
        asks = [(getattr(self.page.timeline, '_thumbnails', None), lambda: project_to_source(clip, here))]
        pool = getattr(getattr(self.page, 'media_pool_panel', None), 'assets', None)
        if pool is not None:
            asks.append((getattr(pool, 'thumbnails', None), lambda: pool.sample_time(asset)))
        for cache, when in asks:
            if cache is None:
                continue
            try:
                at = when()
                found = None if at is None else cache.get(source, at)
            except Exception:                            # a cache that is closing: the gradient will do
                continue
            if found is not None and not found.isNull():
                return found
        return None

    def _watch_thumbnails(self):
        cache = getattr(getattr(self.page, 'timeline', None), '_thumbnails', None)
        if cache is None or cache is self._watched_thumbnails:
            return
        self._watched_thumbnails = cache
        cache.updated.connect(self._thumbnails_arrived)

    def _thumbnails_arrived(self, *_args):
        """The filmstrip decoded more pictures: the frame takes one if it is still showing the gradient."""
        frame = self.crop_frame
        if frame.picture is not None or not frame.isVisible():
            return
        _track, clip = self._target()
        picture = self._picture(clip, self._asset(clip))
        if picture is not None:
            frame.set_source(frame.source_size, picture)

    def _summaries(self, crop, value):
        cut = any(crop[name] for name in layer_crop.EDGES)
        shown = layer_crop.stored(crop) or {}
        if shown.get('shape') or shown.get('invert'):
            words = [dict(ellipse='椭圆', pen='钢笔').get(shown.get('shape'), '已裁剪')]
            words += ['反转'] * bool(shown.get('invert')) + ['铺满画布'] * bool(shown.get('zoom_to_fill'))
            self.crop_card.set_summary(' · '.join(tr(word) for word in words))
        else:
            self.crop_card.set_summary('已裁剪 · 铺满画布' if cut and crop['zoom_to_fill'] else
                                       '铺满画布' if crop['zoom_to_fill'] else '已裁剪' if cut else '未裁剪')
        edge = next(label for label, name in EDGE_LABELS if name == value['edge_mode'])
        self.layer_card.set_summary(edge if self.below.isChecked() else '控制层')

    # ---- writing
    def _write(self, values, text):
        """One undo step, or nothing when the clip already holds these values."""
        page = self.page
        track, clip = self._target()
        if clip is None:
            return False
        page._video_effects_preview_overrides.pop(clip.id, None)
        if video_track_locked(page.project, track):
            bind_text(page.save_state, '轨道已锁定，请先解锁')
            page._refresh_video_transform_panel()
            return False
        if all((clip.effects or {}).get(key) == value for key, value in values.items()):
            self.refresh()
            page._sync_video_compositor(int(page.timeline.playhead_ms))     # the preview (and its draft) goes
            return False
        from ..timeline.clip_composition_edit import edited_clips
        from ..timeline.studio_media_pool import set_clip_effect_keys
        command = edited_clips(page.project,[clip.id],text,
                               lambda working:set_clip_effect_keys(working,track.id,clip.id,values))
        if command is None:
            return False
        page.undo_stack.push(command)
        page._refresh_video_transform_panel()
        self.editor.sync()                              # the shape editor's preview marker went with the override
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        return True

    def _preview(self, values):
        track, clip = self._target()
        if self._updating or clip is None or video_track_locked(self.page.project, track):
            return
        # A crop shown before it is written is being dragged or typed: its shape may be worked out
        # smaller meanwhile (layer_crop.DRAFT); the write that follows draws it exactly.
        draft = {layer_crop.DRAFT: True} if layer_crop.KEY in values else {}
        self.page._video_effects_preview_overrides[clip.id] = dict(clip.effects or {}, **values, **draft,
                                                                   **self.editor.marker(clip.id))
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    def _crop_values(self):
        value = dict({name: spin.value() for name, spin in self.crop_spins.items()}, zoom_to_fill=self.fill.isChecked())
        kind = self.shape()
        if kind == 'ellipse':
            value['shape'] = 'ellipse'
        elif kind == 'pen':
            value.update(shape='pen', path=[list(item) for item in self.path])
        if self.invert.isChecked():
            value['invert'] = True
        return value

    def _crop_preview(self, *_args):
        self._preview({layer_crop.KEY: layer_crop.normalized(self._crop_values())})

    def _crop_commit(self, *_args):
        if not self._updating:
            self.write_crop(self._crop_values())

    def write_crop(self, value):
        self._request += 1                               # an older search for bars no longer applies
        return self._write({layer_crop.KEY: layer_crop.stored(value)}, tr('裁剪画面'))

    def _layer_values(self):
        return {adjustment_transform.KEY: dict(edge_mode=self.edge.currentData(), shutter_angle=self.shutter.value()),
                adjustment_transform.BELOW: self.below.isChecked()}

    def _layer_preview(self, *_args):
        self._preview(self._layer_values())

    def _layer_commit(self, *_args):
        if self._updating:
            return
        values = self._layer_values()
        self._write({adjustment_transform.KEY: adjustment_transform.stored(values[adjustment_transform.KEY]),
                     adjustment_transform.BELOW: None if values[adjustment_transform.BELOW] else False},
                    tr('调整图层设置'))

    # ---- 去黑边
    def _fill_toggled(self, on):
        if self._updating:
            return
        _track, clip = self._target()
        values = self._crop_values()
        if clip is None or not on or any(values[name] for name in layer_crop.EDGES) or self.shape() != 'rect':
            self._crop_commit()                          # a shape fills its own box: no bars to look for
            return
        asset = next((item for item in self.page.project.media_pool if item.asset_id == clip.asset_id), None)
        if asset is None or asset.offline:
            self._crop_commit()
            return
        from ..timeline.clip_time_mapper import project_to_source
        here = min(max(int(self.page.timeline.playhead_ms), clip.timeline_in_ms), clip.timeline_out_ms-1)
        span = clip.timeline_out_ms-clip.timeline_in_ms
        moments = [project_to_source(clip, int(when)) for when in
                   (here, clip.timeline_in_ms+span*.2, clip.timeline_in_ms+span*.5, clip.timeline_in_ms+span*.8)]
        self._request += 1
        self._searching = self._request, id(self.page.project)
        bind_text(self.page.save_state, '正在找画面里的黑边…')
        job = self._request, self.page.project, clip.id, values
        path = str(asset.canonical_source)

        def work():
            found = bars_of(path, [moment for moment in moments if moment is not None])
            try:
                self.bars_found.emit((job, found))
            except RuntimeError:
                pass                                     # the page closed meanwhile

        threading.Thread(target=work, daemon=True, name='crop-bars').start()

    def withdraw(self) -> bool:
        """Undo pressed while the black bars are still being looked for: the switch goes back, nothing is written."""
        if self._searching != (self._request, id(self.page.project)):
            return False
        self._request += 1
        self._searching = None
        self.refresh()
        return True

    def _bars_arrived(self, result):
        (request, project, clip_id, values), found = result
        if self._searching == (request, id(project)):
            self._searching = None
        _track, clip = self._target()
        if request != self._request or project is not self.page.project or clip is None or clip.id != clip_id:
            return
        bars = found or {}
        self.write_crop(dict(values, **bars))
        bind_text(self.page.save_state, '已裁掉黑边并铺满画布' if any(bars.values()) else '画面没有自带黑边，已放大到铺满画布')
