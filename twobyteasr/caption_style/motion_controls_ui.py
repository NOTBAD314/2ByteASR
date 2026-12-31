"""A draft, an explicit scope and one undoable motion application."""
from __future__ import annotations

from twobyteasr.projects.document_read import read_cues, read_records_only

import copy
from dataclasses import replace
from types import SimpleNamespace

from PySide6.QtCore import Qt, QElapsedTimer, QTimer, QRectF, QPointF, QSignalBlocker
from PySide6.QtGui import QIcon, QImage, QPixmap, QFont, QFontMetricsF, QPainter, QPainterPath, QColor, QPalette
from PySide6.QtWidgets import QLabel, QPushButton, QHBoxLayout, QSizePolicy, QToolButton

from ..design.studio_theme import StudioComboBox
from ..i18n import tr
from .effect_dsl import builtin_effects, validate_effect
from .motion_application import authored_motion_tracks, motion_command, overrides_style_motion
from .word_animation import WORD_MODES, word_part, build_word_animation


_SHARED_RASTER = None
#: 2026-12-04 (user's pick D): the 动效 page's preview is a stage; a short panel keeps the old slim one.
STAGE_HEIGHTS = (132, 84)


def _shared_rasterizer():
    """Cards share one bounded frame cache instead of 64 MiB each."""
    global _SHARED_RASTER
    if _SHARED_RASTER is None:
        from ..rendering.caption_scene import SceneRasterizer
        _SHARED_RASTER = SceneRasterizer()
    return _SHARED_RASTER


class MotionSample(QLabel):
    def __init__(self, parent, shared=False, *, corner_radius=7):
        super().__init__(parent)
        self.setMinimumHeight(64)
        self.setMaximumHeight(84)
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(0)
        self.setObjectName('motionPreview')
        self.set_corner_radius(corner_radius)
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self.draw_frame)
        self.snapshot = None
        self.rasterizer = None
        self.shared = shared
        self.auto_play = True
        self.poster_fraction = None
        self.poster_ms = None
        #: (entry_ms, exit_ms) draws a timing strip: entry · hold · exit.
        self.phases = None
        #: Called with (local_ms, duration_ms, phases) for each played frame;
        #: the 动效 timeline moves its playhead with it.
        self.frame_listener = None
        self.font_pixel_size = 22
        #: 「试播：弹入」 while a catalog tile is tried on this cue (2026-12-04).
        self.tag = ''
        #: (from_ms, to_ms): play only this part of the cue, in a loop.
        self.focus = None
        self.replay_button = None
        self.more_button = None

    def add_replay(self):
        """A round 「从头再播」 button in the stage's corner."""
        button = self.replay_button = QToolButton(self)
        button.setObjectName('motionStageReplay')
        button.setCursor(Qt.PointingHandCursor)
        button.setFixedSize(30, 30)
        button.setToolTip(tr('从头再播一次'))
        button.setAccessibleName(tr('从头再播一次'))
        button.clicked.connect(self.replay)
        self.refresh_theme_palette()
        return button

    def replay(self):
        self.clock.start()
        if self.snapshot and self.isVisible():
            self.timer.start()
        self.draw_frame()

    def set_corner_radius(self, radius):
        self._corner_radius = int(radius)
        self._backdrop_cache = None
        self.refresh_theme_palette()

    def refresh_theme_palette(self):
        # A video stage keeps white caption fills legible; its tone follows
        # the theme (2026-10-24: one navy clashed with the light themes).
        # apply_theme calls this for visible previews and on the next show.
        from ..design.soft_qss import preview_stage
        from ..design.theme_manager import theme_key
        from ..design.ui_theme import theme_definition
        top, bottom = preview_stage(theme_definition(theme_key()))
        theme = theme_definition(theme_key())
        sheet = (f'QLabel#motionPreview {{ border-radius: {self._corner_radius}px; background: qlineargradient('
                           f'x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bottom}); }}'
                           f' QToolButton#motionStageReplay {{ background: {theme.accent}; border: 0; border-radius: 15px; }}'
                           f' QPushButton#motionStageMore {{ background: rgba(0, 0, 0, 110); border: 0; border-radius: 15px;'
                           f' min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; }}'
                           f' QPushButton#motionStageMore:hover {{ background: {theme.accent}; }}')
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)
        if getattr(self, 'replay_button', None) is not None:
            import qtawesome as qta
            self.replay_button.setIcon(qta.icon('fa5s.redo-alt', color=theme.text_on_accent))
        if getattr(self, 'more_button', None) is not None:
            import qtawesome as qta
            self.more_button.setIcon(qta.icon('fa5s.th-large', color='#FFFFFF'))

    def set_snapshot(self, snapshot):
        self.snapshot = snapshot
        if self.shared:
            self.rasterizer = _shared_rasterizer()
        else:
            if self.rasterizer:
                self.rasterizer.close()
            from ..rendering.caption_scene import SceneRasterizer
            self.rasterizer = SceneRasterizer()
        self.clock.start()
        if self.isVisible() and self.auto_play:
            self.timer.start()
        self.draw_frame()

    def showEvent(self, event):
        super().showEvent(event)
        if self.snapshot and self.auto_play:
            self.clock.start()
            self.timer.start()
        self.draw_frame()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.replay_button is not None:
            self.replay_button.move(self.width() - 40, self.height() - 44)
        if self.more_button is not None:
            self.more_button.move(self.width() - 40, 10)
        self.draw_frame()

    def draw_frame(self):
        # A card's pictures come from its rendered loop (MotionEffectTile.frame_job).
        if not self.snapshot or not self.isVisible() or getattr(self, 'passive', False):
            return
        snap = self.snapshot
        duration = max(1, snap.end_ms-snap.start_ms)
        elapsed = self.clock.elapsed() % (min(duration, 6000)+650)
        local = min(duration-1, elapsed * max(1, duration/6000))
        if self.focus:
            start = max(0, min(duration-1, self.focus[0]))
            end = max(start+1, min(duration, self.focus[1]))
            local = min(end-1, start + self.clock.elapsed() % (end-start+450))
        if not self.auto_play and not self.timer.isActive():
            # A reading hold erased every preset's identity in the library.
            # Sample an actual action, never six identical completed lines.
            mode=(snap.word_animation or {}).get('mode')
            local = duration * ({'word_mist':.94,'word_sweep':.19,'word_pulse':.93,
                'word_echo':.28,'word_float':.875,'word_dust':.94}.get(mode,.88))
            if self.poster_fraction is not None: local = duration*self.poster_fraction
            if self.poster_ms is not None: local = min(duration-1, max(0, self.poster_ms))
        if self.frame_listener is not None and self.phases is not None:
            self.frame_listener(local, duration, self.phases)
        dpr = max(1., float(self.devicePixelRatioF()))
        image = self.render_image(local, self.width(), self.height(), dpr)
        pixmap = QPixmap.fromImage(image)
        pixmap.setDevicePixelRatio(dpr)
        self.setPixmap(pixmap)

    def render_image(self, local, logical_width, logical_height, dpr):
        """The caption at ``local`` ms, over ``backdrop`` (the source video) when there is one."""
        snap = self.snapshot
        duration = max(1, snap.end_ms-snap.start_ms)
        # Render at device pixels: high-DPI screens otherwise show soft cards.
        logical_width, logical_height = max(100, logical_width), max(1, logical_height)
        width, height = round(logical_width*dpr), round(logical_height*dpr)
        prepared = self._prepare_frame(snap, logical_width, width, height, dpr)
        image = self.rasterizer.native_frame(prepared, local, width, height)
        backdrop = self._fitted_backdrop(width, height)
        if backdrop is not None:
            composed = backdrop.copy()
            painter = QPainter(composed)
            painter.drawImage(0, 0, image)
            painter.end()
            image = composed
        elif self.phases or self.tag:
            image = image.copy()
        if self.phases:
            self._paint_phases(image, local, duration, dpr)
        if self.tag:
            self._paint_tag(image, dpr)
        return image

    def _prepare_frame(self, snap, logical_width, width, height, dpr):
        # Scale geometry once per snapshot and display size. Snapshot maps
        # can be edited in place, so compare their content, not just identity.
        key = (snap.stable_hash(), logical_width, width, height, dpr, self.font_pixel_size)
        cached = getattr(self, '_frame_geometry', None)
        if cached is not None and cached[0] == key:
            return cached[1]
        # This is a local composition using the selected cue and its measured
        # intervals. Placement is centered only inside this labelled preview.
        from .caption_font_faces import font_metadata_from_snapshot, qt_family
        metadata = font_metadata_from_snapshot(snap)
        face = QFont(qt_family(metadata) if metadata else snap.font_family)
        face.setPixelSize(self.font_pixel_size)
        face.setWeight(QFont.Weight(snap.font_weight))
        metrics = QFontMetricsF(face)
        font = self.font_pixel_size * min(1., (logical_width-20)/max(1., max(metrics.horizontalAdvance(line) for line in snap.text.split('\n'))))
        font *= dpr
        ratio = font/max(1., snap.font_size)
        recipe = copy.deepcopy(snap.style_recipe)
        for track in recipe.get('visualGraph', {}).get('motionGraph', {}).get('tracks', []):
            if track.get('property') in {'x', 'y'}:
                for key in track.get('keyframes', []):
                    key['value'] *= ratio
        sample = replace(snap, position_x=width/2, position_y=height/2,
                         playres_x=width, playres_y=height, font_size=font,
                         anchor_x=.5, anchor_y=.5, alignment=5, scale_x=1, scale_y=1,
                         rotation=0, resolved_caption=None, style_recipe=recipe,
                         letter_spacing=snap.letter_spacing*ratio,
                         strokes=tuple({**s, 'width':s['width']*ratio} for s in snap.strokes),
                         shadow={**snap.shadow, **{k:float(snap.shadow.get(k, 0))*ratio for k in ('offsetX','offsetY','blur','spread')}},
                         glow={**snap.glow, 'blur':float(snap.glow.get('blur', 0))*ratio})
        prepared = SimpleNamespace(snapshot=sample, snapshot_hash=sample.stable_hash())
        self._frame_geometry = key, prepared
        return prepared

    def set_backdrop(self, image, shade=.28):
        """2026-12-04 (user): play on the source video's current picture (None: the plain stage)."""
        # showEvent also reattaches the current still. Reuse its fitted
        # picture, even on the live stage, until the image or tint changes.
        key = (image.cacheKey() if image is not None else None, shade)
        if getattr(self, '_backdrop_key', None) == key:
            return
        self._backdrop_key = key
        self.backdrop, self.backdrop_shade = image, shade
        self._backdrop_cache = None
        if self.isVisible():
            self.draw_frame()

    def _fitted_backdrop(self, width, height):
        image = getattr(self, 'backdrop', None)
        if image is None or image.isNull():
            return None
        cache = getattr(self, '_backdrop_cache', None)
        if cache is None or cache[0] != (width, height):
            from .motion_backdrop import fitted
            radius = self._corner_radius * width / max(1, self.width())
            picture = fitted(image, width, height, shade=getattr(self, 'backdrop_shade', .28))
            rounded = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            rounded.fill(Qt.transparent)
            painter = QPainter(rounded)
            painter.setRenderHint(QPainter.Antialiasing)
            path = QPainterPath()
            path.addRoundedRect(QRectF(0, 0, width, height), radius, radius)
            painter.setClipPath(path)
            painter.drawImage(0, 0, picture)
            painter.end()
            cache = self._backdrop_cache = ((width, height), rounded)
        return cache[1]

    def _paint_tag(self, image, dpr):
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(self.font())
        font.setPixelSize(round(12*dpr))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        wide = min(image.width()-20*dpr, metrics.horizontalAdvance(self.tag)+31*dpr)
        tag = QRectF(10*dpr, 10*dpr, wide, 24*dpr)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(20, 17, 23, 200))
        painter.drawRoundedRect(tag, 7*dpr, 7*dpr)
        painter.setBrush(self.palette().color(QPalette.Highlight))
        painter.drawEllipse(QPointF(tag.left()+12*dpr, tag.center().y()), 3.5*dpr, 3.5*dpr)
        painter.setPen(QColor('#FFFFFF'))
        painter.drawText(tag.adjusted(22*dpr, 0, -8*dpr, 0), Qt.AlignVCenter | Qt.AlignLeft,
                         metrics.elidedText(self.tag, Qt.ElideRight, int(wide-30*dpr)))
        painter.end()

    def _paint_phases(self, image, local, duration, dpr):
        """A thin strip shows where entry, reading and exit fall in this cue."""
        entry, leave = self.phases
        painter = QPainter(image)
        painter.setRenderHint(QPainter.Antialiasing)
        inset, thick = 10*dpr, 3*dpr
        top = image.height()-7*dpr
        span = max(1., image.width()-2*inset)
        accent = self.palette().color(QPalette.Highlight)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 46))
        painter.drawRoundedRect(QRectF(inset, top, span, thick), thick/2, thick/2)
        painter.setBrush(accent)
        if entry > 0:
            painter.drawRoundedRect(QRectF(inset, top, span*min(1., entry/duration), thick), thick/2, thick/2)
        if leave > 0:
            width = span*min(1., leave/duration)
            painter.drawRoundedRect(QRectF(inset+span-width, top, width, thick), thick/2, thick/2)
        painter.setBrush(QColor('#FFFFFF'))
        painter.drawEllipse(QPointF(inset+span*min(1., local/duration), top+thick/2), 3.2*dpr, 3.2*dpr)
        painter.end()


class MotionWorkflow:
    def __init__(self, controller, layout):
        self.controller = controller
        self.page = page = controller.page
        self.dirty = False
        self.pending_motion = False
        self._applying = False
        self._gesture = None
        self._selection_key = None
        self.trying = None           # (stage, key) of the tile played on the stage, not applied
        page.motion_word_mode = StudioComboBox()
        for label, value in [('整句显示', 'none'), ('逐词出现', 'word_reveal'),
                             ('蓝白卡拉 OK', 'karaoke_wipe'), ('卡拉 OK · 依次点亮', 'karaoke_highlight'), ('只高亮当前词', 'word_current')]:
            page.motion_word_mode.addItem(tr(label), value)
        from .letter_motion import PRESETS
        for key, (label, _, _) in PRESETS.items():
            page.motion_word_mode.addItem(tr(label), key)
        page.motion_word_color = StudioComboBox()
        for label, value in [('卡拉 OK 蓝', '#4D9FFF'), ('暖黄', '#FFD166'), ('天蓝', '#7DD3FC'), ('薄荷', '#86EFAC'), ('粉红', '#FDA4AF')]:
            page.motion_word_color.addItem(tr(label), value)
        for key, (label, _, color) in PRESETS.items():
            if page.motion_word_color.findData(color) < 0:
                page.motion_word_color.addItem({'word_mist':'冰蓝','word_sweep':'香槟金','word_pulse':'青瓷','word_echo':'淡紫','word_float':'蔷薇粉','word_dust':'柔金'}[key], color)
        page.motion_word_mode.setParent(page.motion_legacy)
        page.motion_word_mode.hide()
        # 2026-10-23 (user's design A): a quiet title row with small tonal
        # buttons, a rounded preview, the parameters in a card and the scope
        # with 应用 in a raised footer.
        layout.setContentsMargins(14, 6, 14, 12)
        layout.setSpacing(8)
        # 2026-12-04 (user's pick D): the preview is a stage on top. A tile under the pointer
        # plays there on this cue's own words; 「这条字幕的动效」 with the 入场 / 停留 / 出场 strip
        # follows, then the catalog (「换入场动效」), where 「更多预设…」 now sits.
        page.motion_sample = MotionSample(page, corner_radius=12)
        page.motion_sample.font_pixel_size = 26
        page.motion_sample.stage_heights = STAGE_HEIGHTS
        page.motion_sample.setFixedHeight(STAGE_HEIGHTS[0])
        page.motion_sample.add_replay()
        page.motion_panel.responsive_preview = page.motion_sample
        layout.addWidget(page.motion_sample)
        # 2026-12-04 (user): no title rows. 「更多预设…」 is a small button in the stage's top corner;
        # 「在画面里播放」 stays wired but out of sight (the stage's own round button replays).
        library = page.motion_library_button
        library.setParent(page.motion_sample); library.setObjectName('motionStageMore')
        library.setText(''); library.setProperty('softSize', None); library.setProperty('softRole', None)
        library.setCursor(Qt.PointingHandCursor); library.setFixedSize(30, 30)
        library.setToolTip(tr('更多预设…')); library.setAccessibleName(tr('更多预设'))
        page.motion_sample.more_button = library
        page.motion_sample.refresh_theme_palette()
        page.motion_replay_button.setParent(page.motion_legacy)
        page.motion_replay_button.hide()
        layout.addWidget(page.graph_motion_summary)
        page.motion_scope = StudioComboBox()
        for label, value in [('当前字幕', 'current'), ('已选字幕', 'selected'),
                             ('当前说话人', 'speaker'), ('全部字幕', 'all')]:
            page.motion_scope.addItem(tr(label), value)
        page.motion_language = StudioComboBox()
        for label,value in [('双语联动','linked'),('仅原文','original'),('仅译文','translation')]:
            page.motion_language.addItem(tr(label),value)
        page.motion_scope.setCurrentIndex(page.motion_scope.findData('selected'))
        page.motion_status = QLabel()
        page.motion_status.setObjectName('softMeta')
        page.motion_status.setWordWrap(True)
        page.motion_status.hide()  # shown by update_status; empty it left a blank band
        page.motion_apply = QPushButton(tr('应用动效'))
        page.motion_apply.setObjectName('studioPrimaryButton')
        page.motion_apply.setProperty('softSize', 'lg')
        page.motion_apply.clicked.connect(self.apply)
        # Every pick and value change applies at once (draft_changed), so the
        # footer holds only the targets: 范围 and 语言层, captions inside.
        from ..design.soft_widgets import _flexible, soft_card, soft_popup
        footer, footer_layout = soft_card(margins=(10, 10, 10, 10), spacing=8)
        footer.setObjectName('motionFooter')
        page.motion_targets = footer         # the text view borrows it (MotionPage.set_view)
        page.motion_apply.setParent(footer)
        page.motion_apply.hide()
        # 2026-11-15 (pick A): the targets read as one line,
        # 「应用到 [已选字幕] 语言 [双语联动]」, instead of two captioned fields.
        scope_row = QHBoxLayout()
        scope_row.setSpacing(6)
        scope_row.setContentsMargins(0, 0, 0, 0)
        for text, combo in (('应用到', page.motion_scope), ('语言', page.motion_language)):
            caption = QLabel(tr(text)); caption.setObjectName('softMeta')
            combo.setAccessibleName(tr('范围') if combo is page.motion_scope else tr('语言层'))
            _flexible(combo); soft_popup(combo)  # plain combos are otherwise pinned to 180 px and overflow
            scope_row.addWidget(caption)
            scope_row.addWidget(combo, 1)
            if combo is page.motion_scope:
                scope_row.addSpacing(10)  # keep the combo's round arrow off the next caption
        from .motion_inspector_ui import MotionInspector
        page.motion_inspector = MotionInspector(self)
        page.motion_sample.frame_listener = page.motion_inspector.tabs.set_time
        layout.addWidget(page.motion_inspector, 1)
        # Status scrolls with parameters, leaving the target row accessible in short windows.
        page.motion_inspector.cards_scroll.widget().layout().insertWidget(0, page.motion_status)
        footer_layout.addLayout(scope_row)
        layout.addWidget(footer)
        page.motion_word_mode.currentIndexChanged.connect(self.draft_changed)
        page.motion_word_color.currentIndexChanged.connect(self.draft_changed)
        page.motion_scope.currentIndexChanged.connect(self.update_status)
        page.motion_language.currentIndexChanged.connect(self.language_changed)
        page.motion_inspector.slider.sliderPressed.connect(self.begin_gesture)
        page.motion_inspector.slider.sliderReleased.connect(self.end_gesture)
        for name in ('effect_duration', 'effect_out_duration', 'effect_delay', 'effect_scale',
                     'effect_offset_x', 'effect_offset_y', 'effect_blur', 'effect_overshoot', 'effect_accel', 'effect_loop_duration'):
            getattr(page, name).valueChanged.connect(self.motion_changed)

    def begin_gesture(self):
        self._gesture = object()

    def end_gesture(self):
        self._gesture = None

    def language_changed(self, *_):
        # A target change only loads its saved values. It is never an edit.
        self._gesture = None
        previous = self.page._updating_style_ui
        self.page._updating_style_ui = True
        try:
            self.load()
        finally:
            self.page._updating_style_ui = previous

    def targets(self, *, records_only=False):
        # Counts and application IDs need only scalar fields. Word timing
        # still uses the full cue, including its recognition evidence.
        rows = read_records_only if records_only else read_cues
        page = self.page
        project = page.project
        current = page.session._cue_lookup.get(page.selected_cue_id)
        if project is None or current is None:
            return []
        scope = page.motion_scope.currentData()
        if scope == 'all':
            return list(rows(project))
        if scope == 'speaker':
            return [c for c in rows(project) if c.speaker_id == current.speaker_id]
        if scope == 'selected':
            ordered = page.selected_cue_ids()
            from ..projects.document_read import root_of
            root = root_of(project)
            if root is not None:
                from ..timeline.caption_revision import editable
                return [row if records_only else editable(row)
                        for key in ordered if (row := root.tree.get_by_id(key)) is not None]
            ids = set(ordered)
            return [c for c in read_cues(project) if c.id in ids]
        return [current]

    def supported(self, cue):
        return not (self.page.project.style_recipes.get(cue.style_id) or {}).get('webTheme')

    def motion_effect(self):
        """The draft entry/exit/loop, with the panel's direction choices."""
        page = self.page
        effect = page._effect_from_controls(str(page.effect_preset.currentData() or 'none'))
        inspector = getattr(page, 'motion_inspector', None)
        if inspector is not None:
            for stage in ('entry', 'exit'):
                direction = inspector.direction(stage)
                if direction and effect[stage]['type'] != 'none':
                    effect[stage]['direction'] = direction
        return validate_effect(effect)

    def word_settings(self):
        return {'type': str(self.page.motion_word_mode.currentData() or 'none'),
                'color': str(self.page.motion_word_color.currentData() or '#FFD166')}

    def draft_changed(self, *_):
        if self.page._updating_style_ui or self._applying:
            return
        self.dirty = True
        self.page._motion_contract_dirty = False
        self.page._pending_motion_replay_cue_id = ''
        self.update_status()
        self.page.motion_inspector.sync()
        self.preview()
        self.apply()

    def motion_changed(self, *_):
        if self.page._updating_style_ui:
            return
        self.pending_motion = True
        self.draft_changed()

    def update_status(self, *_):
        mode = self.page.motion_word_mode.currentData()
        targets = self.targets(records_only=mode not in WORD_MODES)
        eligible = [c for c in targets if self.supported(c)]
        self.page.motion_word_color.setEnabled(mode in WORD_MODES - {'word_reveal'})
        message = ''
        if len(eligible) != len(targets):
            message += (tr('当前字幕是网页主题，保留主题自带动画；上方用示例文字预览。')
                        if len(targets) == 1 else
                        tr(' {count} 条网页主题保留主题自带动画。', count=len(targets)-len(eligible)))
        if mode in WORD_MODES:
            part = {'entry': self.word_settings()}
            missing = sum(not build_word_animation(self.page.project, c, effect=part).get('spans') for c in eligible)
            message += tr('按已有字词时间同步。')
            if missing:
                message += tr(' {count} 条缺少字词时间，保持整句。', count=missing)
            if self.page.motion_language.currentData() in {'linked','translation'}:
                message += tr(' 译文使用整句淡入，不复制原文的字词时间。')
        self.page.motion_status.setText(message)
        self.page.motion_status.setVisible(bool(message))
        self.page.motion_apply.setEnabled(bool(eligible))
        self.page.motion_apply.setText(tr('应用到 {count} 条字幕', count=len(eligible)))

    def load(self, *, binding_only=False):
        page=self.page
        previous=page._updating_style_ui
        page._updating_style_ui=True
        try:
            return self._bind_controls(binding_only)
        finally:
            page._updating_style_ui=previous

    def _bind_controls(self,binding_only):
        page = self.page
        cue = page.session._cue_lookup.get(page.selected_cue_id)
        if cue is None:
            return
        key=(id(page.project),cue.id)
        if key != self._selection_key:
            self._selection_key=key
            self._gesture=None
            if page.motion_scope.currentData() in {'all','speaker'}:
                with QSignalBlocker(page.motion_scope):page.motion_scope.setCurrentIndex(0)
        language=page.motion_language.currentData()
        effect_id=(cue.transform.get('language_motion',{}).get('translation_effect_id','none')
                   if language=='translation' else cue.effect_id)
        effect = validate_effect(page.project.effects.get(effect_id, {}))
        word = word_part(effect)
        page._set_combo_data(page.motion_word_mode, word.get('type', 'none'))
        page._set_combo_data(page.motion_word_color, word.get('color', '#FFD166'))
        if binding_only:return
        entry = effect['entry']['type']
        from .caption_layer_transform import layer_values
        recipe_id=layer_values(cue,'translation').get('style_id',cue.style_id) if language=='translation' else cue.style_id
        recipe = page.project.style_recipes.get(recipe_id, {})
        authored = authored_motion_tracks(recipe.get('visualGraph'))
        # Same rule as preview and export: a compat entrance is not a choice.
        if authored and not overrides_style_motion(effect, authored):
            page._set_combo_data(page.effect_preset, 'visual_graph')
        else:
            page._set_combo_data(page.effect_preset, 'none' if entry in WORD_MODES else entry)
            page.graph_motion_summary.hide()
        page._load_motion_controls(effect_id)
        self.dirty = self.pending_motion = False
        self.update_status()
        self.page.motion_inspector.load_effect(effect)
        self.preview(saved=True)

    def try_on(self, stage, key):
        """Play one catalog choice on this cue in the stage; nothing is applied."""
        from .motion_inspector_ui import CHOICES
        page = self.page
        if page.session._cue_lookup.get(page.selected_cue_id) is None or self._applying:
            return
        trial = self._trial(stage, key)
        if trial is None:
            return
        self.trying = (stage, key)
        page.motion_sample.tag = tr('试播：{name}', name=tr(dict(CHOICES[stage]).get(key, key)))
        self.preview(trial=trial)
        self._play_stage(page.motion_sample, stage, trial[0])

    def play_on(self, sample, stage, key, values):
        """Play a choice at ``values`` (strength, duration, direction, color) on ``sample``, the text view's stage.

        On the current caption's words, on sample words without one. Nothing is applied.
        """
        trial = self._trial(stage, key, values)
        if trial is not None:
            self.preview(trial=trial, sample=sample)
            self._play_stage(sample, stage, trial[0])

    def _trial(self, stage, key, values=None):
        """(motion, words) of the draft with this choice in its stage; None when it cannot be made."""
        from .motion_inspector_ui import stage_effect
        values = values or {}
        try:
            motion, words = dict(self.motion_effect()), self.word_settings()
            trial = stage_effect(stage, key, color=values.get('color'))
            if stage == 'words':
                words = {'type': key, 'color': trial['word_highlight'].get('color', words['color'])}
            elif stage == 'loop':
                motion['loop'] = trial.get('loop', {'type': 'none'})
            else:
                motion[stage] = trial[stage]
            if stage != 'words':
                motion[stage] = {**motion[stage], **{name: values[name] for name in ('strength', 'duration', 'direction')
                                                     if values.get(name) is not None}}
            return validate_effect(motion), words
        except (ValueError, KeyError):
            return None

    @staticmethod
    def _play_stage(sample, stage, motion):
        """Play only the part of the cue where ``stage`` happens, in a loop."""
        if sample.snapshot is None:
            return
        duration = max(1, sample.snapshot.end_ms - sample.snapshot.start_ms)
        def length(part):
            return part.get('duration', 0) + part.get('delay', 0) if part.get('type', 'none') != 'none' else 0
        entry, leave = length(motion['entry']), length(motion['exit'])
        sample.focus = {'entry': (0, entry + 700) if entry else None,
                        'exit': (duration - leave - 600, duration) if leave else None,
                        'loop': (entry, entry + 2*length(motion.get('loop', {})) + 300)
                        if length(motion.get('loop', {})) else None}.get(stage)
        sample.replay()

    def stop_trying(self):
        if self.trying is not None:
            self.trying = None
            self.preview(saved=True)

    def preview(self, *, saved=False, trial=None, sample=None):
        page = self.page
        if trial is None:
            self.trying = None
            page.motion_sample.tag, page.motion_sample.focus = '', None
        cue = page.session._cue_lookup.get(page.selected_cue_id)
        if cue is None and sample is None:
            page.motion_sample.snapshot = None
            page.motion_sample.clear()
            return
        if cue is None or not self.supported(cue):
            # A web theme keeps its own animation; still show what the draft
            # looks like, on neutral sample text rather than an empty box.
            from .motion_inspector_ui import demo_project
            project = demo_project({'entry': {'type': 'none'}, 'exit': {'type': 'none'}}, text='示例字幕')
            command = motion_command(project, ['card'], motion=trial[0] if trial else self.motion_effect(),
                                     words=trial[1] if trial else self.word_settings())
            if command:
                command.redo()
            self._show(project, 'card', sample)
            return
        project = page.project
        runtime=vars(project).get('_studio_state_runtime')
        # An edit revision includes style, evidence and translation changes.
        # A selection-only callback does not invalidate an already prepared
        # preview of exactly this text, timing, language and cue identity.
        key=(id(project),getattr(runtime,'qc_revision',None),cue.id,cue.text,
             cue.start_ms,cue.end_ms,cue.appearance_generation,page.motion_language.currentData())
        if saved and trial is None and runtime is not None and getattr(self,'_saved_sample',None)==key and page.motion_sample.snapshot is not None:
            return
        if sample is None:self._saved_sample=key if saved and trial is None else None
        if trial or not saved:
            # Hovering a card needs just this effect and row. Copying the
            # project loans its history and materializes all caption DTOs.
            from collections import ChainMap
            from ..projects.document_read import EvidenceReadView
            from ..timeline.studio_edit_sequence import source_cue_id_of
            from .motion_application import compose_cue_motion
            draft = copy.copy(cue)
            view = EvidenceReadView(project)
            view.effects = ChainMap({}, project.effects)
            draft.effect_id, draft.transform = compose_cue_motion(
                cue, view.effects, language=page.motion_language.currentData(),
                motion=trial[0] if trial else self.motion_effect() if self.pending_motion else None,
                words=trial[1] if trial else self.word_settings())
            # Legacy clip projections still resolve their source row for
            # acoustic word timing. A direct cue is already that row.
            if source_cue_id_of(draft.id) == draft.id:
                view.cues = (draft,)
            self._show(view, draft.id, sample, resolved_cue=draft)
            return
        self._show(project, cue.id, sample)

    def _show(self, project, cue_id, sample=None, *, resolved_cue=None):
        from .visual_snapshot import build_visual_cue_snapshot
        from ..projects.document_read import read_cue_by_id
        cue = resolved_cue if resolved_cue is not None else read_cue_by_id(project, cue_id)
        if cue is None:return
        if self.page.motion_language.currentData()=='translation':
            from .caption_layer_transform import displayed_layer
            companion=displayed_layer(project,cue,'translation')
            if companion is not None:
                cue=companion;cue_id=cue.id
        effect = validate_effect(project.effects.get(cue.effect_id, {}))
        def length(part):
            return part.get('duration', 0)+part.get('delay', 0) if part['type'] not in WORD_MODES | {'none'} else 0
        sample = sample or self.page.motion_sample
        sample.phases = (length(effect['entry']), length(effect['exit']))
        note = getattr(self.page, 'motion_section_note', None)
        if note is not None:
            note.setText(tr('{seconds} 秒，点一段来改', seconds=f'{max(0, cue.end_ms - cue.start_ms) / 1000:.1f}'))
        sample.set_snapshot(build_visual_cue_snapshot(project, cue_id,resolved_cue=cue))

    def apply(self):
        page = self.page
        if self._applying or page._updating_style_ui:
            return
        targets = [c.id for c in self.targets(records_only=True) if self.supported(c)]
        if not targets:
            self.update_status()
            return
        command = motion_command(page.project, targets,
            motion=self.motion_effect() if self.pending_motion else None,
            words=self.word_settings(), changed=page._changed,
            language=page.motion_language.currentData(),merge_token=self._gesture)
        self._applying=True
        try:
            if command:
                page.session.undo_stack.push(command)
            # Binding the inspector is deferred when hidden. A later word
            # edit must compose with the committed stages, never replay an
            # already applied draft from the style recipe controls.
            self.pending_motion = False
            page._load_style_inspector()
        finally:
            self._applying=False
        page.motion_status.setText(tr('已即时应用到 {count} 条字幕，可撤销。', count=len(targets)))
        page._show_studio_hint(tr('字幕动效已应用到 {count} 条', count=len(targets)))
