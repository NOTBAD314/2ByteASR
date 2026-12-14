"""How the 「画笔」 card is put together: its widgets on their three pages (``paint_card`` says what they do).

2026-12-11, motion workbench M3. After the draft ``tmp/motion-m3-drafts/paint-draft.png``, from the parts of the
形状 and 文字 cards. A new brush kind needs no change here (the tiles follow ``PenSettings.brushes()``); a new
number is a row of ``NUMBERS`` and one ``self.number(...)`` on its page.
"""
from __future__ import annotations

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QButtonGroup, QGridLayout, QHBoxLayout, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from ..i18n import bind_text, tr
from ..playback import paint_store as ps
from ..timeline import content_paint as cp
from .paint_brushes import SECONDS

# value -> (label, lowest, highest, decimals, unit, shown per stored, step of a drag)
NUMBERS = {
    'size': ('粗细', *cp.SIZE_RANGE, 1, 'px', 1., 1.), 'opacity': ('透明', 0, 100, 0, '%', 100., 1.),
    'taper_in': ('起', 0, 5000, 0, 'px', 1., 1.), 'taper_out': ('收', 0, 5000, 0, 'px', 1., 1.),
    'start': ('从', 0, 1e6, 2, '秒', 1e-3, .1), 'speed': ('速度', 1, 10000, 0, '%', 100., 5.),
    'seconds': ('停', *SECONDS, 1, '秒', 1., .1),
    'hardness': ('边缘', 0, 100, 0, '%', 100., 5.), 'shift': ('错开', -3600, 3600, 2, '秒', 1., .04),
    'trim.start': ('从', 0, 100, 0, '%', 100., 1.), 'trim.end': ('到', 0, 100, 0, '%', 100., 1.),
    'total': ('一共', .2, 600, 1, '秒', 1., .1), 'fps': ('每秒', *cp.FPS_RANGE, 1, '格', 1., 1.),
    'before': ('前', 0, 5, 0, '张', 1., 1.), 'after': ('后', 0, 5, 0, '张', 1., 1.), 'hold': ('停留', 1, 1000, 0, '格', 1., 1.),
}
SMOOTH_WORDS = {'none': '不要', 'little': '少', 'normal': '正常', 'much': '多'}
BLEND_WORDS = {'normal': '正常', 'erase': '擦除', 'lock_alpha': '只画在颜色上'}
CLONE_TIMES = {'follow': '跟着播放', 'locked': '锁定这一格'}
MORE = '平滑 · 压感 · 笔锋 · 混合'        # what is under 更多, said while it is folded
AFTER_WORDS = {'hold': '停住', 'blank': '空白', 'loop': '循环'}


class PaintCardFace(QObject):
    """The building half of ``PaintCard``."""

    def build(self, layout):
        """The widgets, in parts: a ``yield`` after each lets the window breathe while the page is built."""
        from ..design.soft_widgets import FoldCard, soft_label
        from . import paint_card_widgets as pw
        from .mask_draft_kit import px
        from .paint_sheet import SheetBox
        from .shape_card_parts import FlatButton
        from .shape_card_widgets import Choice, FoldBar, KeyDiamond, PageTab, PageTrack, SwatchButton, Text, ThinSlider, Toggle
        from .text_card_widgets import PlainSlider, words
        page = self.page
        self.card = FoldCard('画笔', expanded=True)
        self.card.setObjectName('videoPaintCard')
        body = self.card.body_layout
        body.setSpacing(px(8))
        self._KeyDiamond = KeyDiamond

        def row(*widgets, spacing=7, height=None):
            """Widgets on one line, up to its right edge: number boxes, buttons and segments share what is left."""
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(px(spacing))
            for widget in widgets:
                wide = widget.sizePolicy().horizontalPolicy() in (QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
                line.addWidget(widget, 1 if wide else 0)
            if height:
                holder.setFixedHeight(max(px(height), *(widget.minimumHeight() for widget in widgets)))
            return holder

        def label(text, width, made=None):
            """A row's name: ``width`` wide, so the rows line up, or wider when the language needs it."""
            made = made or Text(text, 'lab')
            made.setMinimumWidth(px(width))
            made.setMaximumWidth(16777215)
            return made

        def page_stack(spacing=7):
            widget = QWidget()
            widget.setObjectName('videoPaintPage')
            stack = QVBoxLayout(widget)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(px(spacing))
            return widget, stack

        def choice(name, table, tips, width, chosen):
            made = Choice(None, tuple(zip(table, tips)), words(table), style='seg', width=width, height=26, expanding=True)
            made.setObjectName(f'video_paint_{name}')
            made.chosen.connect(chosen)
            return made

        self.trouble = soft_label('')
        self.trouble.setWordWrap(True)
        self.trouble.hide()
        body.addWidget(self.trouble)
        self.sheet_box = SheetBox(self)
        self.sheet_box.hide()
        body.addWidget(self.sheet_box)
        track = PageTrack(None)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tabs = []
        for index, (text, icon) in enumerate((('笔', 'brush'), ('出现', 'play'), ('逐帧', 'film'))):
            tab = PageTab(track, text, icon)
            tab.setObjectName(f'video_paint_tab_{index}')
            self.tab_group.addButton(tab, index)
            track.row.addWidget(tab)
            self.tabs.append(tab)
        self.tab_group.idClicked.connect(self._page_chosen)
        body.addWidget(track)
        self.scope = pw.PaintScope(lambda: self.choose_strokes(()), self.delete_strokes)
        self.scope.hide()
        body.addWidget(self.scope)
        self.pages = QStackedWidget()           # the window's sheet gives a stack and its pages a ground of their own
        self.pages.setObjectName('videoPaintPages')
        self.pages.setStyleSheet('QStackedWidget#videoPaintPages, QWidget#videoPaintPage { background: transparent; }')
        body.addWidget(self.pages)
        yield

        # ---- 笔
        pen_page, stack = page_stack()
        self.brush_box = QWidget()
        self.brush_grid = QGridLayout(self.brush_box)
        self.brush_grid.setContentsMargins(0, 0, 0, 0)
        self.brush_grid.setHorizontalSpacing(px(6))
        self.brush_grid.setVerticalSpacing(px(6))
        stack.addWidget(self.brush_box)
        self.clone_box, source = page_stack(5)          # in their place while the clone stamp is in the hand
        self.clone_box.setObjectName('video_paint_clone')
        self.clone_box.hide()
        self.clone_source = FlatButton(None, '', 'down')
        self.clone_source.setObjectName('video_paint_clone_source')
        self.clone_source.clicked.connect(lambda: self._source_menu())
        self.clone_time = choice('clone_time', CLONE_TIMES, ('播放到哪一刻，就取那一刻的画面', '一直用选取处那一格，源素材不在了也还在'), 88,
                                 lambda value: self.editor.clone.set_locked(value == 'locked'))
        self.clone_aligned = FlatButton(None, '几笔接着取', checkable=True)
        self.clone_aligned.setObjectName('video_paint_clone_aligned')
        bind_text(self.clone_aligned, '对齐。开着：像在搬同一块画面，一笔接一笔。关着：每一笔都从十字那里重新取', property='toolTip')
        self.clone_aligned.clicked.connect(lambda on: self.editor.clone.set_aligned(on))
        self.clone_note = soft_label('')
        self.clone_note.setWordWrap(True)
        source.addWidget(row(label('取自', 44), self.clone_source, height=32))
        source.addWidget(row(label('时间', 44), self.clone_time, height=32))
        shift = self.number('shift')
        bind_text(shift, '取源素材早一点或晚一点的画面，正数是晚', property='toolTip')
        source.addWidget(row(self.clone_aligned, shift, height=34))
        source.addWidget(self.clone_note)
        stack.addWidget(self.clone_box)
        self.expand_canvas = FlatButton(None, '铺满当前画面')
        self.expand_canvas.setObjectName('video_paint_expand')
        self.expand_canvas.clicked.connect(self.expand_to_frame)
        self.expand_canvas.hide()
        stack.addWidget(self.expand_canvas)
        self._lay_brushes()
        yield
        self.swatch = SwatchButton(None, '颜色：点开换一个')
        self.swatch.setObjectName('video_paint_colour')
        self.swatch.clicked.connect(self.open_colour)
        self.code = Text('', 'mono')
        stack.addWidget(row(self.swatch, self.code, self.number('size'), self.number('hardness'), self.number('opacity'), height=34))
        self.more_bar = FoldBar(None, '更多', MORE)
        self.more_bar.setObjectName('video_paint_more_bar')
        self.more_bar.setChecked(False)
        stack.addWidget(self.more_bar)
        self.more, more = page_stack(5)
        self.more.setObjectName('video_paint_more')
        self.more.hide()
        self.more_bar.toggled.connect(self._more_toggled)
        stack.addWidget(self.more)
        yield
        self.smooth = choice('smoothing', SMOOTH_WORDS, ('手怎么动就怎么画', '只去掉一点抖动', '去掉抖动，跟手', '很稳，笔会慢半拍跟上来'), 44,
                             lambda value: self._pen(smoothing=value))
        self.smooth_row = row(label('平滑', 44), self.smooth, height=32)
        more.addWidget(self.smooth_row)
        self.pressure = PlainSlider(None, '压感', 0, 100, 100, unit='%')
        self.pressure.setObjectName('video_paint_pressure')
        bind_text(self.pressure, '用力轻重对粗细浓淡的影响；0 是用力多少都一样', property='toolTip')
        label('', 44, self.pressure.caption)
        self.pressure.moved.connect(lambda value, preview: None if preview else self._pen(pressure=value / 100))
        more.addWidget(self.pressure)
        self.taper_row = row(label('笔锋', 44), self.number('taper_in'), self.number('taper_out'), height=32)
        bind_text(self.taper_row, '两头慢慢变尖：起是下笔那头，收是收笔那头，0 是不变尖', property='toolTip')
        more.addWidget(self.taper_row)
        self.blend = choice('blend', BLEND_WORDS, ('照常盖上去', '画到哪里擦到哪里', '只在已经有颜色的地方上色，空的地方不动'), 62, self._blend_chosen)
        self.blend.buttons['lock_alpha'].setMinimumWidth(px(104))
        self.blend_row = row(label('混合', 44), self.blend, height=32)
        more.addWidget(self.blend_row)
        self.buildup = FlatButton(None, '来回涂会变深', checkable=True)
        self.buildup.setObjectName('video_paint_buildup')
        bind_text(self.buildup, '一笔里面来回涂，叠到的地方越来越浓；关着是一笔一样浓', property='toolTip')
        self.buildup.clicked.connect(lambda on: self._look_changed(dict(buildup=bool(on)), '来回涂会变深'))
        self.import_button = FlatButton(None, '导入笔刷 .myb')
        self.import_button.setObjectName('video_paint_import')
        bind_text(self.import_button, '导入 MyPaint 的笔刷文件', property='toolTip')
        self.import_button.clicked.connect(self.import_brush)
        self.ways_row = row(self.buildup, self.import_button, height=34)
        more.addWidget(self.ways_row)
        self.pages.addWidget(pen_page)
        yield

        # ---- 出现
        show_page, stack = page_stack()
        self.appear_tiles, tiles = {}, []
        for kind, text, tip in pw.APPEAR:
            tile = pw.AppearTile(None, kind, text, tip)
            tile.setObjectName(f'video_paint_appear_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: self.set_appear(kind))
            self.appear_tiles[kind] = tile
            tiles.append(tile)
        self.appear_grid = row(*tiles, spacing=6)
        stack.addWidget(self.appear_grid)
        self.appear_fields = {name: self.number(name) for name in ('start', 'speed', 'seconds')}
        self.lone = ThinSlider()                # beside the one number a new stroke has here
        self.lone.setObjectName('video_paint_appear_slider')
        self.lone.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.lone.valueChanged.connect(self._lone_slid)
        self.lone.sliderReleased.connect(lambda: self.changed(self._lone_name(), None, False))
        self.appear_row = row(*self.appear_fields.values(), self.lone, height=34)
        stack.addWidget(self.appear_row)
        self.trim_row = row(Text('写出', 'lab'), self.number('trim.start', key=True), self.number('trim.end', key=True), height=34)
        bind_text(self.trim_row, '这一笔露出来的部分；打上关键帧，就能写出来再擦掉', property='toolTip')
        stack.addWidget(self.trim_row)
        self.write_button = FlatButton(None, '整层按顺序写出来', 'first')
        self.write_button.setObjectName('video_paint_write_all')
        bind_text(self.write_button, '从播放头开始，按画的顺序一笔接一笔写出来', property='toolTip')
        self.write_button.clicked.connect(self.write_all)
        self.write_row = row(self.number('total'), self.write_button, height=34)
        stack.addWidget(self.write_row)
        stack.addStretch(1)
        self.pages.addWidget(show_page)
        yield

        # ---- 逐帧
        frame_page, stack = page_stack()
        self.sheet_on = Toggle()
        self.sheet_on.setObjectName('video_paint_sheet_on')
        bind_text(self.sheet_on, '一张一张画，像翻页动画；关掉只显示第一张，其余的留着', property='toolTip')
        self.sheet_on.clicked.connect(self.set_frame_by_frame)
        stack.addWidget(row(label('一张一张画', 72), self.number('fps'), self.sheet_on, height=34))
        self.after = choice('after', AFTER_WORDS, ('最后一张一直停着', '画完就没有了', '从头再来'), 48,
                            lambda value: self.edited(lambda layer: cp.with_sheet(layer, layer['doc']['sheet']['cells'],
                                                                                  layer['doc']['sheet']['start_ms'], value), '放完以后'))
        self.after_row = row(label('放完以后', 72), self.after, height=34)
        stack.addWidget(self.after_row)
        self.onion_on = Toggle()
        self.onion_on.setObjectName('video_paint_onion_on')
        bind_text(self.onion_on, '淡淡地垫着前后几张，方便对着画；只在编辑时看得到，导出没有', property='toolTip')
        self.onion_on.clicked.connect(lambda on: self._onion(on=bool(on)))
        self.onion_parts = (pw.Dot(pw.BEFORE), self.number('before'), pw.Dot(pw.AFTER), self.number('after'))
        self.onion_row = row(label('洋葱皮', 72), *self.onion_parts, self.onion_on, height=34)
        self.onion_strength = PlainSlider(None, '浓淡', 5, 100, 45, unit='%')
        self.onion_strength.setObjectName('video_paint_onion_strength')
        label('', 72, self.onion_strength.caption)
        self.onion_strength.moved.connect(lambda value, _preview: self._onion(opacity=value / 100))
        for widget in (self.onion_row, self.onion_strength):
            stack.addWidget(widget)
        stack.addStretch(1)
        self.pages.addWidget(frame_page)
        yield
        layout.addWidget(self.card)
        self.card.hide()
        self.tabs[0].setChecked(True)
        from .paint_canvas import PaintCanvasEditor
        self.editor = PaintCanvasEditor(self)
        self.editor.clone.changed.connect(self._source_changed)
        self._page_chosen(0)
        self.follow.start()
        page.destroyed.connect(self.follow.stop)

    def spin(self, name):
        from .shape_card_widgets import CleanSpin
        _label, low, high, decimals, _unit, _scale, step = NUMBERS[name]
        spin = CleanSpin()
        spin.setObjectName(f'video_paint_{name.replace(".", "_")}')
        spin.setRange(float(low), float(high))
        spin.setDecimals(decimals)
        spin.setSingleStep(step)
        spin.setProperty('fieldWidth', 'own')       # the window's sweep over number boxes leaves its width alone
        spin.valueChanged.connect(lambda value: self.changed(name, value, True))
        spin.editingFinished.connect(lambda: self.changed(name, None, False))
        spin.scrubFinished.connect(lambda: self.changed(name, None, False))
        self.spins[name] = spin
        return spin

    def number(self, name, *, key=False):
        from .shape_card_parts import KeyField
        label, unit = NUMBERS[name][0], NUMBERS[name][4]
        field = self.number_fields[name] = KeyField(None, label, self.spin(name), unit, key=self.key(name) if key else None)
        return field

    def key(self, name):
        key = self.diamonds[name] = self._KeyDiamond(None)
        key.setObjectName(f'video_paint_key_{name.replace(".", "_")}')
        key.clicked.connect(lambda _on=False: self._key_toggled(name))
        return key

    @staticmethod
    def set_quietly(spin, value):
        blocked = spin.blockSignals(True)
        spin.setValue(value)
        spin.blockSignals(blocked)

    def _page_chosen(self, index):
        """Show page ``index``; the others take no room, so the card is as tall as the page shown."""
        for number in range(self.pages.count()):
            shown = QSizePolicy.Policy.Preferred if number == index else QSizePolicy.Policy.Ignored
            self.pages.widget(number).setSizePolicy(QSizePolicy.Policy.Preferred, shown)
        self.pages.setCurrentIndex(index)
        self.pages.updateGeometry()
        self.refresh()

    def _more_toggled(self, on):
        self.more.setVisible(on)
        self.more_bar.setNoteText('' if on else tr(MORE))
        self.refresh()

    # ---------------------------------------------------------------- the brushes' pictures
    def _lay_brushes(self):
        from .paint_card_widgets import BrushTile
        entries = self.pen.brushes() if ps.available() else []
        wanted = [entry['id'] for entry in entries]
        for name in [name for name in self.tiles if name not in wanted]:
            tile = self.tiles.pop(name)
            self.brush_grid.removeWidget(tile)
            tile.deleteLater()
        for index, entry in enumerate(entries):
            tile = self.tiles.get(entry['id'])
            if tile is None:
                tile = self.tiles[entry['id']] = BrushTile(None, entry, tr('{name}：画出来是这个样子').format(name=tr(entry['name'])))
                tile.setObjectName(f'video_paint_brush_{entry["id"][:20]}')
                tile.clicked.connect(lambda _on=False, name=entry['id']: self.choose_brush(name))
            self.brush_grid.addWidget(tile, index // 5, index % 5)

    def _draw_tile(self):
        """One brush picture per turn of the event loop."""
        if not self.card.isVisible() or self.pages.currentIndex() != 0:
            return
        tile = next((tile for tile in self.tiles.values() if tile.image is None and tile not in self._tiles), None)
        if tile is None:
            return
        if not tile.redraw():
            self._tiles.append(tile)                # not again and again
        self.tile_timer.start()
