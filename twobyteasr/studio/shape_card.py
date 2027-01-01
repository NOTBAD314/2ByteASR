"""The 「形状」 card of the 视频 page (2026-12-10, motion workbench M1; redesigned the same day, step 1).

Shows for a clip with a shape layer (``clip.effects['contentLayer']``, ``timeline/content_shapes``).
The user chose its present form on 2026-12-11 from three drafts (``tmp/motion-m1-drafts/v2/draft-2.png``,
「数字标在图上」), after the card before it had a box inside a box, an empty right half and notes nobody needs:

* the layer's shapes as tags that fill the row (later ones are drawn on top; a right click reorders or
  deletes, Ctrl picks several for 「合成一个」), a ``+`` at the end;
* 形状: the five kinds on a strip, a drawing of the shape with its numbers on it (``shape_diagram``: drag a
  number, type one, or drag a handle), the path's buttons, the path effects as pictures with a row for each one
  that is on (``shape_operator_widgets.EffectsPart``);
* 样式: eight looks, the fill and the stroke as two large colour cards (the band opens the window with the
  rest, ``shape_style_popover``), the soft edge as a bar;
* 动画: six one-click animations (``timeline/shape_presets``; one row per applied one), every keyed value as a
  small track with its keys (``shape_key_tracks``), the trim mode and the ease of the key at the playhead.

Every value with keyframes has a diamond in three states (``KeyDiamond``): none, keyed but not here, a key here.
The pieces are painted from the draft's sizes (``shape_card_parts``, ``shape_card_widgets``); no row has a second
surface in it, and every row is as wide as the card. The picture side (tools column, handles, pen) is
``shape_pen_editor`` / ``shape_canvas_tools``; while something is dragged there, the drawing and its numbers here
follow (``_show_live``). Keys changed by hand end a one-click animation (``shape_presets.prune`` on every write).

As in ``LayerCards``: a dragged value goes to the canvas through ``page._video_effects_preview_overrides``;
letting go writes the whole layer value as one undo step (``edited_clips`` + ``set_clip_effect_keys``). A
value with keyframes is written as a key at the playhead's source time. A pen path with keys takes every
edit at the playhead as a path key (``content_shapes.edit_path``), with as many vertices in every key.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QButtonGroup, QGridLayout, QHBoxLayout, QMenu, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget)

from ..i18n import bind_text, current_language, tr
from ..timeline import content_shapes as cs
from ..timeline import shape_groups as sg
from ..timeline import shape_operators as so
from ..timeline import shape_presets as sp
from ..timeline.studio_clip_edit import video_track_locked
from .mask_draft_kit import font_px
from .shape_feather_tool import available as feather_available

ADD = (('矩形', 'rect'), ('椭圆', 'ellipse'), ('多角星', 'star'), ('钢笔路径', 'path'))
KINDS = (('rect', '矩形'), ('ellipse', '椭圆'), ('polygon', '多边形'), ('star', '星形'), ('path', '钢笔'))
# geometry boxes: (field, label, lowest, highest, decimals, suffix); 宽 / 高 are an ellipse's diameters
GEOMETRY = (
    ('w', '宽', 0, 20000, 1, ' px'), ('h', '高', 0, 20000, 1, ' px'), ('r', '圆角', 0, 10000, 1, ' px'),
    ('points', '角数', 3, 100, 0, ''), ('rotation', '旋转', -3600, 3600, 1, ' °'),
    ('outer', '外半径', 0, 20000, 1, ' px'), ('inner', '内半径', 0, 20000, 1, ' px'),
    ('outer_round', '外圆度', 0, 100, 0, ' %'), ('inner_round', '内圆度', 0, 100, 0, ' %'),
    ('cx', '中心 X', -20000, 20000, 1, ' px'), ('cy', '中心 Y', -20000, 20000, 1, ' px'),
)
PERCENT_GEOMETRY = {'outer_round', 'inner_round'}
# keyed numbers: (name, label, lowest, highest, decimals, suffix, scale from the stored value)
SCALAR_ROWS = (
    ('fill.opacity', '透明', 0, 100, 0, ' %', 100.),
    ('stroke.width', '粗细', 0, 2000, 1, ' px', 1.),
    ('stroke.opacity', '透明', 0, 100, 0, ' %', 100.),
    ('stroke.dash_offset', '虚线偏移', -10000, 10000, 1, ' px', 1.),
    ('trim.start', '开始', 0, 100, 1, ' %', 100.),
    ('trim.end', '结束', 0, 100, 1, ' %', 100.),
    ('trim.offset', '偏移', -36000, 36000, 1, ' °', 360.),
    (cs.FEATHER, '羽化', 0, cs.MAX_FEATHER, 1, ' px', 1.),
)
SCALE = {row[0]: row[6] for row in SCALAR_ROWS}
LABEL = {row[0]: row[1] for row in SCALAR_ROWS}
SUFFIX = {row[0]: row[5] for row in SCALAR_ROWS}
# the rows of the 动画 page that every shape has
TRACKS = (('trim.start', '修剪开始'), ('trim.end', '修剪结束'), ('trim.offset', '修剪偏移'), ('stroke.width', '描边粗细'),
          ('stroke.opacity', '描边透明'), ('stroke.dash_offset', '虚线偏移'), ('fill.opacity', '填充透明'))
ROW_VALUES = {'fill': ('fill.opacity',), 'stroke': ('stroke.width', 'stroke.opacity'), 'feather': (cs.FEATHER,)}
TRIM_MODES = (('simultaneous', '同时修剪：一个形状的每条路径各自走'), ('individual', '逐个修剪：把路径接成一条按顺序走'))
EASES = (('线性', 'linear'), ('缓入', 'ease-in'), ('缓出', 'ease-out'), ('缓入缓出', 'ease-in-out'), ('定格', 'hold'))
MORPH_NOTICE = '变成另一形状：播放头已到结束处，拖画面上的点，把形状改成结束时的样子'


def draw_trim(painter, box, value, ink):
    painter.setPen(ink)
    painter.setFont(font_px(painter.font(), 12.5, True))
    painter.drawText(box, Qt.AlignmentFlag.AlignCenter, tr('路径同时走' if value == 'simultaneous' else '逐个走'))


def _key_state(rows, ms):
    return 'on' if any(row[0] == ms for row in rows or ()) else 'anim' if rows else 'none'


def _bounds(source):
    """(cx, cy, width, height) of a source: the box another kind takes when the user picks it."""
    if source['type'] == 'rect':
        return source['cx'], source['cy'], source['w'], source['h']
    if source['type'] == 'ellipse':
        return source['cx'], source['cy'], 2 * source['rx'], 2 * source['ry']
    if source['type'] == 'star':
        return source['cx'], source['cy'], 2 * source['outer'], 2 * source['outer']
    points = [row[index:index + 2] for row in source['pts'] for index in (0, 2, 4)]
    if not points:
        return 0., 0., 0., 0.
    xs, ys = [point[0] for point in points], [point[1] for point in points]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(xs) - min(xs), max(ys) - min(ys)


class ShapeCard(QObject):
    """The card; ``editor`` (``ShapePenEditor``) is its side on the picture."""

    def __init__(self, page, layout, *, deferred=False):
        super().__init__(page)
        self.page = page
        if not deferred:
            for _ in self.build(layout):
                pass

    def build(self, layout):
        page = self.page
        from ..design.soft_widgets import FoldCard, soft_label
        from .shape_card_parts import (AddButton, Caption, ColourBand, ColourCard, EaseField, FlatButton, KindStrip, ShutterRow, SoftBar,
                                       Surface, TagLayout)
        from .shape_card_widgets import Choice, IconButton, KeyDiamond, PageTab, PageTrack
        from .shape_diagram import ShapeDiagram
        from .shape_key_tracks import KeyTracks
        from .shape_operator_widgets import EffectsPart
        from .shape_preset_widgets import PresetTile, paint_anim, paint_look
        self._updating = False
        self.item_index = 0                 # the chosen shape of the shown clip
        self._clip_id = None
        self.spins, self.keys = {}, {}      # the first box / diamond of each value (geometry and keyed values)
        self.fields, self.diamonds = {}, {}  # every box / diamond of each keyed value (a value shows on two pages)
        self.number_fields = {}             # every field of each keyed value (it shows the key state)
        self.popovers, self._pending = {}, {}
        self.anim_rows = {}                 # kind -> AnimRow of an applied one-click animation
        self._notice = ''                   # a hint after a one-click animation (变成另一形状: drag the points)
        self.linked = False                 # 宽 and 高 change together
        self._tag_state = None
        self.card = FoldCard('形状', expanded=True)
        self.card.setObjectName('videoShapeCard')
        # Install the empty shell first. Reparenting a finished inspector under
        # the live window's style repolishes every descendant in one turn.
        self.card.hide()
        layout.insertWidget(layout.indexOf(page.video_motion_card), self.card)
        self._followed = None
        self.follow = QTimer(self, interval=90)     # keyed values and ◆ follow a paused playhead (as the 变换 rows)
        self.follow.timeout.connect(self._follow_playhead)
        body = self.card.body_layout
        body.setSpacing(10)
        self._KeyDiamond = KeyDiamond

        def line(*widgets, spacing=8):
            """Widgets that share one row evenly (the draft's ``.g2``)."""
            holder = QWidget()
            held = QHBoxLayout(holder)
            held.setContentsMargins(0, 0, 0, 0)
            held.setSpacing(spacing)
            for widget in widgets:
                held.addWidget(widget, 1)
            return holder

        def page_stack():
            page_ = QWidget()
            stack = QVBoxLayout(page_)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(8)
            return page_, stack

        def tile_grid(tiles, columns):
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(6)
            for index, tile in enumerate(tiles):
                grid.addWidget(tile, index // columns, index % columns)
            for column in range(columns):
                grid.setColumnStretch(column, 1)
            return grid

        yield
        # ---- the shapes of the layer, as tags that fill the row (a right click on one: up, down, delete)
        self.tag_row = QWidget()
        self.tag_row.setObjectName('video_shape_items')
        self.tag_flow = TagLayout(self.tag_row)
        self.tags, self.picked = [], []     # picked: the ids of the shapes 「合成一个」 takes
        self.add_button = AddButton(self.tag_row, '加一个形状', '加一个形状：矩形、椭圆、多角星或钢笔路径')
        self.add_button.setObjectName('video_shape_add')
        self.add_menu = QMenu(self.add_button)
        for label, kind in ADD:
            self.add_menu.addAction(tr(label), lambda kind=kind: self.add_item(kind))
        self.add_button.clicked.connect(lambda: self.add_menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft())))
        body.addWidget(self.tag_row)
        self.combine_button = FlatButton(None, '合成一个', None, '把选中的几个形状合成一个，可以相加、相减、相交；以后还能拆开')
        self.combine_button.setObjectName('video_shape_combine')
        self.combine_button.clicked.connect(self._combine)
        self.split_button = FlatButton(None, '拆开', None, '把这个形状里的每条路径变成单独的形状')
        self.split_button.setObjectName('video_shape_split')
        self.split_button.clicked.connect(self._split)
        self.join_row = line(self.combine_button, self.split_button)
        self.combine_button.hide()
        self.split_button.hide()
        self.join_row.hide()
        body.addWidget(self.join_row)

        yield
        # ---- the three pages
        self.track = PageTrack(None)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tabs = []
        for index, (text, icon) in enumerate((('形状', 'shapes'), ('样式', 'palette'), ('动画', 'play'))):
            tab = PageTab(self.track, text, icon)
            tab.setObjectName(f'video_shape_tab_{index}')
            self.tab_group.addButton(tab, index)
            self.track.row.addWidget(tab)
            self.tabs.append(tab)
        self.tab_group.idClicked.connect(self._page_chosen)
        body.addWidget(self.track)
        self.pages = QStackedWidget()
        self.pages.setObjectName('video_shape_pages')
        # The window's sheet gives every stack its own darker ground: a box in the card's box. None here.
        self.pages.setStyleSheet('QStackedWidget#video_shape_pages, QStackedWidget#video_shape_pages > QWidget'
                                 ' { background: transparent; border: none; }')
        body.addWidget(self.pages)

        yield
        # ---- 形状: the kind, the drawing with its numbers, the path's buttons, the path effects
        shape_page, stack = page_stack()
        self.strip = KindStrip(None, KINDS)
        self.kind_tiles = self.strip.tiles
        for kind, text in KINDS:
            self.kind_tiles[kind].setObjectName(f'video_shape_kind_{kind}')
            bind_text(self.kind_tiles[kind], '换成钢笔路径（可以逐点修改）' if kind == 'path' else tr('换成{kind}（位置和大小保留）', kind=tr(text)), property='toolTip')
        self.strip.chosen.connect(self._kind_chosen)
        stack.addWidget(self.strip)
        for field, label, low, high, decimals, suffix in GEOMETRY:
            self.spins[field] = self._spin(f'video_shape_{field}', low, high, decimals, '',
                                           lambda _v, field=field: self._geometry_changed(field, True),
                                           lambda field=field: self._geometry_changed(field, False))
        yield
        self.diagram = ShapeDiagram(self)
        self.link_button = self.diagram.link
        self.link_button.setObjectName('video_shape_link')
        self.link_button.toggled.connect(self._link_toggled)
        stack.addWidget(self.diagram)
        self.convert_button = FlatButton(None, '转成钢笔路径', 'convert', '把矩形、椭圆或多角星变成可以逐点修改的钢笔路径')
        self.convert_button.setObjectName('video_shape_convert')
        self.convert_button.clicked.connect(self._convert)
        self.reverse_button = FlatButton(None, '反向', 'reverse', '把路径的方向倒过来（修剪和虚线从另一头走；非零填充时可用来挖洞）')
        self.reverse_button.setObjectName('video_shape_reverse')
        self.reverse_button.clicked.connect(self._reverse)
        self.first_button = FlatButton(None, '设为起点', 'first', '把选中的点设为闭合路径的起点（修剪从这里开始；变形时点对点对齐）')
        self.first_button.setObjectName('video_shape_first')
        self.first_button.clicked.connect(self._set_first)
        self.path_key = FlatButton(None, '路径关键帧', None, '在播放头处加或删一个路径关键帧；有了以后，在别处改路径会再打一帧，'
                                   '两帧之间路径平滑变形', diamond=True)
        self.path_key.setObjectName('video_shape_path_key')
        self.path_key.clicked.connect(self._path_key_toggled)
        self.closed = FlatButton(None, '闭合', 'closed', '路径首尾相连（闭合的路径才填充）', checkable=True)
        self.closed.setObjectName('video_shape_closed')
        self.closed.toggled.connect(self._closed_toggled)
        self.path_row = QWidget()
        self.path_row.setObjectName('video_shape_path_buttons')
        self.path_grid = QGridLayout(self.path_row)
        self.path_grid.setContentsMargins(0, 0, 0, 0)
        self.path_grid.setSpacing(8)
        for column in (0, 1):
            self.path_grid.setColumnStretch(column, 1)
        self.path_grid.addWidget(self.convert_button, 0, 0)
        self.path_grid.addWidget(self.path_key, 0, 0)
        self.path_grid.addWidget(self.closed, 0, 1)
        self.path_grid.addWidget(self.first_button, 1, 0)
        self.path_grid.addWidget(self.reverse_button, 1, 1)
        stack.addWidget(self.path_row)
        yield
        self.effects = EffectsPart(self)
        stack.addWidget(self.effects)
        stack.addStretch(1)
        self.pages.addWidget(shape_page)

        yield
        # ---- 样式: the looks, a card per colour (its band opens the window with the rest), the soft edge
        style_page, stack = page_stack()
        self.look_tiles = {}
        for kind in sp.LOOK_ORDER:
            name = sp.LOOKS[kind][0]
            tile = PresetTile(None, kind, name, paint_look, tr('套用「{name}」：填充和描边一起换（一步撤销）', name=tr(name)))
            tile.setObjectName(f'video_shape_look_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: self._look_chosen(kind))
            self.look_tiles[kind] = tile
        stack.addLayout(tile_grid(self.look_tiles.values(), 4))
        self.fill_on = IconButton(None, 'eye', '显示填充', eye=True)
        self.fill_on.setObjectName('video_shape_fill_on')
        self.fill_on.toggled.connect(lambda on: self.set_style('fill', 'on', on))
        self.stroke_on = IconButton(None, 'eye', '显示描边', eye=True)
        self.stroke_on.setObjectName('video_shape_stroke_on')
        self.stroke_on.toggled.connect(lambda on: self.set_style('stroke', 'on', on))
        self.style_rows, self.row_keys, self.style_values = {}, {}, {}
        yield
        self.fill_color = ColourBand(None, 'fill', '填充：点开选颜色、透明和填充规则')
        self.stroke_color = ColourBand(None, 'stroke', '描边：点开选颜色、粗细、透明、线型、端点和拐角')
        for section, label, band, eye, name, tip in (('fill', '填充', self.fill_color, self.fill_on, 'fill.opacity', '在播放头处给填充的透明加或删关键帧'),
                                                     ('stroke', '描边', self.stroke_color, self.stroke_on, 'stroke.width',
                                                      '在播放头处给描边的粗细和透明加或删关键帧')):
            band.setObjectName(f'video_shape_{section}_color')
            band.clicked.connect(lambda _on=False, section=section: self.open_popover(section))
            key = KeyDiamond(None, tip)
            key.setObjectName(f'video_shape_row_key_{section}')
            key.clicked.connect(lambda _on=False, section=section: self._row_key_toggled(section))
            self.row_keys[section] = key
            value = self.plain_value(name)
            card = ColourCard(None, label, band, key, value, eye)
            keep = value.sizePolicy()
            keep.setRetainSizeWhenHidden(True)      # the eye stays where it is when the part is off
            value.setSizePolicy(keep)
            card.setObjectName(f'video_shape_{section}_row')
            self.style_values[section] = [value]
            self.style_rows[section] = card
        stack.addSpacing(2)
        stack.addWidget(line(self.style_rows['fill'], self.style_rows['stroke']))
        soft = Surface()                    # 2026-12-11 (M4): the soft edge; a point's own width is set on the picture
        soft.setObjectName('video_shape_feather_row')
        key = KeyDiamond(None, '在播放头处给羽化加或删关键帧')
        key.setObjectName('video_shape_row_key_feather')
        key.clicked.connect(lambda _on=False: self._row_key_toggled('feather'))
        self.row_keys['feather'] = key
        self.soft_bar = SoftBar()
        self.soft_bar.setObjectName('video_shape_feather_bar')
        bind_text(self.soft_bar, '拖右边的把手：边缘往外淡出多远', property='toolTip')
        self.soft_bar.moved.connect(lambda width, done: self.value_changed(cs.FEATHER, None if done else width, not done))
        self.feather_tool = IconButton(None, 'pointer', '在画面上拖出柔和的边：拖一个点，整圈一起变；按住 Shift 只改这一个点', size=30)
        self.feather_tool.setObjectName('video_shape_feather_tool')
        self.feather_tool.clicked.connect(lambda: self._tool_from_card('feather'))
        for widget in (key, Caption('羽化'), self.soft_bar, self.plain_value(cs.FEATHER, width=58), self.feather_tool):
            soft.line.addWidget(widget)
        self.style_rows['feather'] = soft
        stack.addWidget(soft)
        stack.addStretch(1)
        self.pages.addWidget(style_page)

        yield
        # ---- 动画: one-click animations, the keyframe tracks, the trim mode and the ease of the key here
        motion_page, stack = page_stack()
        self.anim_tiles = {}
        for kind in sp.ANIM_ORDER:
            name, what, _length, _curve = sp.ANIMS[kind]
            tile = PresetTile(None, kind, name, paint_anim, tr('{name}：点一下从播放头开始套用，再点一下取消', name=tr(what)))
            tile.setObjectName(f'video_shape_anim_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: self._anim_chosen(kind))
            self.anim_tiles[kind] = tile
        stack.addLayout(tile_grid(self.anim_tiles.values(), 3))
        self.anim_box = QWidget()
        self.anim_box.setObjectName('video_shape_anim_rows')
        self.anim_box_layout = QVBoxLayout(self.anim_box)
        self.anim_box_layout.setContentsMargins(0, 0, 0, 0)
        self.anim_box_layout.setSpacing(6)
        stack.addWidget(self.anim_box)
        self.tracks = KeyTracks()
        for name, label in TRACKS:
            self.tracks.add(name, label, self.value_key(name), self.plain_value(name))
        self.tracks.seek.connect(self._seek_to)
        self.tracks.key_moved.connect(self._key_moved)
        self.tracks.toggled.connect(self._track_toggled)
        stack.addWidget(self.tracks)
        self.trim_mode = Choice(None, TRIM_MODES, draw_trim, style='seg', height=29, expanding=True)
        self.trim_mode.setObjectName('video_shape_trim_mode')
        self.trim_mode.chosen.connect(lambda value: self.set_style('trim', 'mode', value))
        self.ease = EaseField()
        self.ease.setObjectName('video_shape_ease')
        for label, value in EASES:
            self.ease.addItem(tr(label), value)
        self.ease.activated.connect(self._ease_chosen)
        bind_text(self.ease, '播放头处这个形状的关键帧离开时用的缓动', property='toolTip')
        stack.addWidget(line(self.trim_mode, self.ease))
        self.shutter = ShutterRow('video_shape_shutter')
        self.shutter.moved.connect(self._shutter_moved)
        stack.addWidget(self.shutter)
        stack.addStretch(1)
        self.pages.addWidget(motion_page)
        self.tabs[0].setChecked(True)
        self._page_chosen(0)

        self.hint = soft_label('')
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        from .shape_pen_editor import ShapePenEditor
        self.editor = ShapePenEditor(self)
        self.follow.start()

    # ---- widgets
    @staticmethod
    def _spin(name, low, high, decimals, suffix, preview, commit):
        from .shape_card_widgets import CleanSpin
        spin = CleanSpin()
        spin.setObjectName(name)
        spin.setRange(float(low), float(high))
        spin.setDecimals(decimals)
        spin.setSingleStep(1.)
        if suffix:
            spin.setSuffix(suffix)
        spin.valueChanged.connect(preview)
        spin.editingFinished.connect(commit)
        spin.scrubFinished.connect(commit)
        return spin

    def plain_spin(self, name, low, high, decimals, suffix, commit):
        """A number box written when it is let go (no preview): dash lengths, the miter limit."""
        return self._spin(name, low, high, decimals, suffix, lambda _v: None, commit)

    def value_spin(self, name, popover=False):
        """One more box for the keyed value ``name`` (it shows on two pages and in a popover)."""
        _n, _label, low, high, decimals, suffix, _scale = next(row for row in SCALAR_ROWS if row[0] == name)
        shown = self.fields.setdefault(name, [])
        base = f'video_shape_{name.replace(".", "_")}'
        spin = self._spin(base + ('_popover' if popover else f'_{len(shown) + 1}' if shown else ''), low, high, decimals,
                          suffix if popover else '',
                          lambda value: self.value_changed(name, value, True), lambda: self.value_changed(name, None, False))
        shown.append(spin)
        self.spins.setdefault(name, spin)
        return spin

    def value_key(self, name):
        key = self._KeyDiamond(None)
        found = self.diamonds.setdefault(name, [])
        key.setObjectName(f'video_shape_key_{name.replace(".", "_")}' + (f'_{len(found) + 1}' if found else ''))
        key.clicked.connect(lambda _on=False: self._key_toggled(name))
        found.append(key)
        self.keys.setdefault(name, key)
        return key

    def _number(self, label, spin, suffix, *, value_width=34, expanding=False, name=None):
        """A one-piece field (``label | value unit``) around ``spin``; ``name``: a keyed value, its edge shows the key state."""
        from .shape_card_widgets import NumberField, as_label
        field = NumberField(None, label, spin, suffix.strip(), value_width=value_width, expanding=expanding)
        if name is not None:
            self.number_fields.setdefault(name, []).append(field)
            if label != LABEL[name]:
                bind_text(field, as_label(LABEL[name]), property='toolTip')
        return field

    def plain_value(self, name, *, width=None):
        """One more box of the keyed value ``name``, without a frame (a colour card, a track, the soft edge)."""
        from .shape_card_parts import PlainValue
        from .shape_card_widgets import as_label
        value = PlainValue(None, self.value_spin(name), SUFFIX[name].strip(), width=width)
        bind_text(value.spin, '{name}：左右拖动调整；双击可直接输入', property='toolTip', name=as_label(LABEL[name]))
        self.number_fields.setdefault(name, []).append(value)
        return value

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
        if self._notice and hasattr(self, 'hint'):
            self._notice = ''
            self.refresh()

    # ---- what is shown
    def target(self):
        if self.page.project is None:
            return None, None
        return self.page._selected_video_clip()

    def editable(self, track, clip):
        return clip is not None and not video_track_locked(self.page.project, track) and cs.has_shapes(clip.effects or {})

    def usable(self):
        track, clip = self.target()
        return self.editable(track, clip) and self.layer() is not None

    def layer(self):
        """The shown clip's layer as the canvas shows it (with a dragged value), or None."""
        track, clip = self.target()
        if clip is None:
            return None
        effects = dict(clip.effects or {})
        effects.update(self.page._video_effects_preview_overrides.get(clip.id, {}))
        return cs.layer_of(effects)

    def stored_layer(self):
        track, clip = self.target()
        return None if clip is None else cs.layer_of(clip.effects or {})

    def item(self, layer=None):
        layer = layer if layer is not None else self.layer()
        items = layer['doc']['items'] if layer else []
        return items[self.item_index] if 0 <= self.item_index < len(items) else None

    def path_index(self, item):
        """The path the card's pen controls act on: the pen's active one, else the shape's first."""
        index = (self.editor.source_index() if hasattr(self, 'editor') else 0) or 0
        return index if item and 0 <= index < len(item['paths']) else 0

    def source_ms(self):
        """The playhead in the shown clip's source time, held inside the clip."""
        from ..timeline.clip_time_mapper import project_to_source
        track, clip = self.target()
        if clip is None:
            return 0
        playhead = int(self.page.timeline.playhead_ms)
        held = min(max(playhead, int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1)
        mapped = project_to_source(clip, held)
        return int(clip.source_in_ms if mapped is None else mapped)

    def tool(self):
        return getattr(self.editor, 'tool', 'pen' if self.editor.active else 'layer')

    def created(self, asset_id, shape=''):
        """The shape layer just placed for ``asset_id``: chosen, its card open, its handles on the picture (for an
        empty path the pen in the hand)."""
        page = self.page
        found = next(((track, clip) for track in page.project.video_tracks for clip in track.clips
                      if clip.asset_id == asset_id), None)
        if found is None:
            return False
        if not getattr(page.video_compositor, '_paused', True):
            page.video.set_paused(True)
        from .tool_panel_pages import show_tool_panel
        page._video_clip_selected(found[0].id, found[1].id)
        show_tool_panel(page, 'video')
        self.card.set_expanded(True)
        return self.editor.start() if shape == 'path' else self.editor.set_tool('select')

    def _follow_playhead(self):
        """Refresh when the paused playhead moved over a shape layer with keys; nothing while playing."""
        if not self.card.isVisible() or self._updating:
            return
        if self.tracks.isVisible() and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self.tracks.set_now(self.source_ms())                      # its line runs along, playing or not
        if not getattr(self.page.video_compositor, '_paused', True):
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:     # a drag on a row or the canvas is in charge
            return
        track, clip = self.target()
        layer = cs.layer_of(clip.effects or {}) if clip is not None else None
        if layer is None or not cs.is_animated(layer):
            return
        state = clip.id, id(clip.effects), self.item_index, self.source_ms()
        if state != self._followed:
            self._followed = state
            self.refresh()

    def refresh(self):
        track, clip = self.target()
        shown = clip is not None and cs.has_shapes(clip.effects or {})
        self.card.setVisible(shown)
        if not shown:
            for popover in self.popovers.values():
                popover.hide()
            self.editor.sync()
            return
        if clip.id != self._clip_id:
            self._clip_id, self.item_index, self.picked = clip.id, 0, []
        layer = self.layer()
        usable = self.editable(track, clip) and layer is not None
        items = layer['doc']['items'] if layer else []
        self.item_index = min(max(0, self.item_index), max(0, len(items) - 1))
        item = self.item(layer)
        ms = self.source_ms()
        self._updating = True
        try:
            for widget in (self.track, self.pages):     # a layer with no shape yet: only the + and how to begin
                widget.setVisible(bool(items))
            self._show_tags(items, usable)
            self._show_shape(item, usable)
            self._show_values(item, ms, usable)
            self.effects.show_item(item, ms, usable)
            self.shutter.show_angle(layer['doc'].get('shutter', 0.) if layer else 0., usable and bool(items))
            for popover in self.popovers.values():
                if popover.isVisible():
                    popover.refresh()
            self.card.set_summary(tr('{count} 个形状', count=len(items)) if items else tr('空：点「+」加一个，或用画面左边的钢笔画'))
            blocked = getattr(self.editor, 'blocked', lambda: False)()
            bind_text(self.hint, '裁剪或对象蒙版正在用画面：先关掉它们，再用形状工具' if blocked else
                      self._notice if items and self._notice else
                      '' if items else '点「+」加形状，或在画面左边的工具列选钢笔画路径')
            self.hint.setVisible(bool(self.hint.text()))
        finally:
            self._updating = False
        self.editor.sync()

    def _show_tags(self, items, usable):
        from .shape_card_parts import TagChip
        from .shape_card_widgets import kind_of, shown_name
        self.picked = [entry['id'] for entry in items if entry['id'] in self.picked]
        state = (tuple((entry['name'], kind_of(entry), entry['fill']['on'], entry['fill']['color'], entry['stroke']['on'],
                        entry['stroke']['color']) for entry in items), self.item_index, usable, tuple(self.picked),
                 [sg.can_split(entry) for entry in items])
        if state == self._tag_state:
            return
        self._tag_state = state
        while self.tag_flow.count():
            self.tag_flow.takeAt(0)
        while len(self.tags) < len(items):
            chip = TagChip(self.tag_row)
            index = len(self.tags)
            chip.setObjectName(f'video_shape_tag_{index}')
            chip.clicked.connect(lambda _on=False, index=index: self._tag_clicked(index))
            chip.menu_requested.connect(lambda point, index=index: self._tag_menu(index, point))
            bind_text(chip, '点一下选中它；按住 Ctrl 再点可以选几个；右键：上移、下移、删除', property='toolTip')
            self.tags.append(chip)
        for index, chip in enumerate(self.tags):
            if index < len(items):
                entry = items[index]
                filled = bool(entry['fill']['on'])
                colour = entry['fill']['color'] if filled else entry['stroke']['color'] if entry['stroke']['on'] else ''
                chip.set_shape(kind_of(entry), shown_name(entry['name']), colour, filled)
                chip.setChecked(index == self.item_index or entry['id'] in self.picked)
                chip.setEnabled(usable)
                chip.show()
                self.tag_flow.addWidget(chip)
            else:
                chip.hide()
        self.tag_flow.addWidget(self.add_button)
        self.add_button.set_alone(not items)
        self.add_button.setEnabled(usable)
        several = len(self.picked) > 1
        apart = not several and bool(items) and sg.can_split(items[self.item_index])
        for button, shown in ((self.combine_button, several), (self.split_button, apart)):
            button.setVisible(shown)
            button.setEnabled(usable)
        self.join_row.setVisible(several or apart)
        self.tag_flow.invalidate()
        self.tag_row.updateGeometry()

    def _active_source(self, item):
        """(the path the card shows, its kind), (None, '') without one."""
        from .shape_card_widgets import kind_of
        source = item['paths'][self.path_index(item)] if item and item['paths'] else None
        return source, kind_of(dict(paths=[source])) if source else ''

    def _show_geometry(self, item):
        """The drawing and its numbers."""
        source, kind = self._active_source(item)
        if source is not None and source['type'] != 'path':
            values = dict(source)
            if source['type'] == 'ellipse':
                values['w'], values['h'] = 2 * source['rx'], 2 * source['ry']
            for field, *_rest in GEOMETRY:
                if field in values:
                    value = float(values[field]) * (100. if field in PERCENT_GEOMETRY else 1.)
                    if abs(self.spins[field].value() - value) > 1e-6:
                        self.set_quietly(self.spins[field], value)
        self.diagram.setVisible(source is not None)
        if source is None:
            return
        ms, index = self.source_ms(), self.path_index(item)
        chosen = self.editor.selected_vertex() if hasattr(self, 'editor') else None

        def contour(entry):
            sampled = cs.sample_path(entry, ms) if entry['type'] == 'path' else cs.source_to_path(entry)
            return dict(sampled, reverse=entry.get('reverse', False))

        self.diagram.show_source(
            kind, source, item, path=contour(source),
            others=[contour(other) for at, other in enumerate(item['paths']) if at != index],
            vertex=chosen[1] if chosen and chosen[0] == index else None)

    def _show_bands(self, item, ms):
        """The colours of the two cards and the soft edge's bar."""
        fill, stroke = item['fill'], item['stroke']
        self.fill_color.set_colour(fill['color'], fill['on'])
        self.stroke_color.set_colour(stroke['color'], stroke['on'])
        self.fill_color.set_gradient(fill.get('gradient'))
        self.stroke_color.set_gradient(stroke.get('gradient'))
        self.stroke_color.set_line(cs.sample_number(item['keys'].get('stroke.width'), ms, stroke['width']), stroke['dash'], stroke['cap'])
        self.soft_bar.show_width(cs.feather_at(item, ms), fill['color'] if fill['on'] else stroke['color'])

    def _show_live(self):
        """A value is being dragged, here or on the picture: what it changes on the card follows."""
        item = self.item()
        if item is None or self._updating or not self.card.isVisible():
            return
        self._updating = True
        try:
            self._show_geometry(item)
            self._show_bands(item, self.source_ms())
        finally:
            self._updating = False

    def pick_vertex(self, vertex):
        """A point of the pen path was clicked on the drawing: chosen, as by a click on the picture."""
        if not self.usable():
            return
        self._tool_from_card('select', only_from_layer=True)
        self.editor.current, self.editor.selected = self.path_index(self.item()), int(vertex)
        self.editor.changed()
        self.refresh()

    def _show_shape(self, item, usable):
        source, kind = self._active_source(item)
        self.strip.show_kind(kind)
        for tile in self.kind_tiles.values():
            tile.setEnabled(usable and item is not None)
        self._show_geometry(item)
        self.diagram.setEnabled(usable)
        pen = kind == 'path'
        self.path_row.setVisible(source is not None)
        self.convert_button.setVisible(kind in ('rect', 'ellipse', 'star', 'polygon'))
        for widget in (self.closed, self.path_key, self.first_button):
            widget.setVisible(pen)
        row = 1 if pen else 0
        if self.path_grid.getItemPosition(self.path_grid.indexOf(self.reverse_button))[0] != row:
            self.path_grid.addWidget(self.reverse_button, row, 1)
        ms = self.source_ms()
        self.path_key.set_state(_key_state(source.get('keys'), ms) if pen else 'none')
        sampled = cs.sample_path(source, ms) if pen else None
        self.closed.setChecked(bool(sampled and sampled['closed']))
        for widget in (self.reverse_button, self.convert_button):
            widget.setEnabled(usable and item is not None)
        for widget in (self.path_key, self.closed):
            widget.setEnabled(usable and pen)
        self.first_button.setEnabled(usable and pen and bool(sampled['closed']) and self.editor.selected_vertex() is not None)
        self.path_row.updateGeometry()

    def _show_values(self, item, ms, usable):
        for name, spins in self.fields.items():
            for spin in spins:
                spin.setEnabled(usable and item is not None)
        for name, keys in self.diamonds.items():
            for key in keys:
                key.setEnabled(usable and item is not None)
        for widget in (self.fill_color, self.stroke_color, self.fill_on, self.stroke_on, self.trim_mode, self.feather_tool,
                       self.soft_bar, self.tracks, *self.row_keys.values(), *self.look_tiles.values(), *self.anim_tiles.values()):
            widget.setEnabled(usable and item is not None)
        self._show_presets(item, usable)
        animated = 0
        if item:
            for name, spins in self.fields.items():
                still, keyed = cs.scalar(item, name)
                value = cs.sample_number(keyed, ms, still) * SCALE[name]
                for spin in spins:
                    if abs(spin.value() - value) > 1e-6:
                        self.set_quietly(spin, value)
                state = 'on' if any(row[0] == ms for row in keyed) else 'anim' if keyed else 'none'
                for key in self.diamonds.get(name, ()):
                    key.set_state(state)
                for field in self.number_fields.get(name, ()):
                    field.set_state(state)
            self.style_rows['feather'].setVisible(feather_available())
            for section, names in ROW_VALUES.items():
                states = [self.number_fields[name][0].state for name in names]
                self.row_keys[section].set_state('on' if 'on' in states else 'anim' if 'anim' in states else 'none')
                for field in self.style_values.get(section, ()):        # (羽化 is always on; 0 is none)
                    field.setVisible(bool(item[section]['on']))
            ops = item.get('ops') or ()
            animated = (len(item['keys']) + bool(cs.scalar(item, cs.FEATHER)[1]) + sum(1 for source in item['paths'] if source.get('keys')) +
                        sum(len(op.get('keys') or ()) for op in ops))
            self.fill_on.setChecked(item['fill']['on'])
            self.stroke_on.setChecked(item['stroke']['on'])
            self._show_bands(item, ms)
            self._show_tracks(item, ms)
            self.trim_mode.set_value(item['trim']['mode'])
            curve = next((row[2] for rows in (*item['keys'].values(), cs.scalar(item, cs.FEATHER)[1]) for row in rows if row[0] == ms),
                         next((row[2] for source_ in item['paths'] for row in source_.get('keys') or () if row[0] == ms),
                              next((row[2] for op in ops for rows in (op.get('keys') or {}).values() for row in rows
                                    if row[0] == ms), None)))
            self.ease.setEnabled(usable and curve is not None)
            if curve is not None and self.ease.findData(curve) >= 0:
                self.ease.setCurrentIndex(self.ease.findData(curve))
        else:
            self.ease.setEnabled(False)
        self.tabs[2].set_count(animated)

    def _show_tracks(self, item, ms):
        """The keys of every value on its track; a path, the soft edge and the effects have a row while they have keys."""
        from .shape_card_widgets import as_label
        from .shape_operator_widgets import MAIN, REST, SHORT
        rows = {}
        for name, _label in TRACKS:
            keyed = cs.scalar(item, name)[1]
            rows[name] = [row[0] for row in keyed], _key_state(keyed, ms)
        extra = []
        for index, source in enumerate(item['paths']):
            if source.get('keys'):
                words = tr('路径') + (f' {index + 1}' if len(item['paths']) > 1 else '')
                extra.append((('path', index), words, [row[0] for row in source['keys']], _key_state(source['keys'], ms), ''))
        still, keyed = cs.scalar(item, cs.FEATHER)
        if keyed:
            extra.append((('feather',), tr('羽化'), [row[0] for row in keyed], _key_state(keyed, ms),
                          f'{cs.sample_number(keyed, ms, still):.1f}'.rstrip('0').rstrip('.') + ' px'))
        for op in item.get('ops') or ():
            for field, keyed in (op.get('keys') or {}).items():
                entry = next((entry for entry in (MAIN.get(op['type']), *REST.get(op['type'], ())) if entry and entry[0] == field), None)
                if entry is None:
                    continue
                value = f'{cs.sample_number(keyed, ms, op[field]) * entry[6]:.{entry[4]}f}'
                words = tr('{effect}{value}', effect=as_label(SHORT[op['type']]), value=as_label(entry[1]))
                extra.append((('op', op['id'], field), words, [row[0] for row in keyed], _key_state(keyed, ms),
                              f'{value} {tr(entry[5])}'.strip()))
        self.tracks.show_keys(self.clip_source_span(), ms, rows, extra)

    @staticmethod
    def clock(ms):
        return f'{ms // 60000}:{ms % 60000 / 1000:04.1f}'

    def _show_presets(self, item, usable):
        """The looks and animations the chosen shape has are lit; one row per applied animation."""
        for kind, tile in self.look_tiles.items():
            tile.set_lit(bool(item) and sp.look_matches(item, kind) and
                         not any(item[part]['on'] and item[part].get('gradient') for part in ('fill', 'stroke')))
        applied = {anim['kind']: anim for anim in (item.get('anims') or ())} if item else {}
        for kind, tile in self.anim_tiles.items():
            tile.set_lit(kind in applied)
        for kind in [kind for kind in self.anim_rows if kind not in applied]:
            row = self.anim_rows.pop(kind)
            self.anim_box_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        if 'morph' not in applied and self._notice == tr(MORPH_NOTICE):
            self._notice = ''
        from ..timeline.clip_time_mapper import source_to_project
        track, clip = self.target()
        for index, kind in enumerate(kind for kind in sp.ANIM_ORDER if kind in applied):
            row = self.anim_rows.get(kind)
            if row is None:
                from .shape_preset_widgets import AnimRow
                row = self.anim_rows[kind] = AnimRow(self.anim_box, kind, sp.ANIMS[kind][0],
                                                     [(tr(label), value) for label, value in EASES if value != 'hold'])
                row.start_clicked.connect(self._anim_start)
                row.end_clicked.connect(self._anim_end)
                row.ease_chosen.connect(self._anim_ease)
                row.removed.connect(self._anim_removed)
            self.anim_box_layout.insertWidget(index, row)
            anim = applied[kind]
            times = []
            for at in (anim['start'], anim['end']):
                mapped = source_to_project(clip, at) if clip is not None else None
                times.append(self.clock(int(at if mapped is None else mapped)))
            row.show_anim(times[0], times[1], anim['curve'])
            row.setEnabled(usable)
            row.show()
        self.anim_box.setVisible(bool(applied))

    # ---- writing
    def write_layer(self, layer, label, *, preview=False):
        """``layer`` (whole value) shown while dragging, or written as one undo step."""
        page = self.page
        track, clip = self.target()
        if clip is None or not self.editable(track, clip):
            return False
        try:
            value = cs.clean(layer)
        except ValueError as error:
            bind_text(page.save_state, str(error))
            return False
        if preview:
            if self._updating:
                return False
            page._video_effects_preview_overrides[clip.id] = dict(clip.effects or {}, **{cs.KEY: value})
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            self._show_live()
            return True
        page._video_effects_preview_overrides.pop(clip.id, None)
        value = so.pack(sp.prune(value))             # a one-click animation whose keys were changed by hand is done
        if (clip.effects or {}).get(cs.KEY) == value:
            self.refresh()
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            return False
        from ..timeline.clip_composition_edit import edited_clips
        from ..timeline.studio_media_pool import set_clip_effect_keys
        command = edited_clips(page.project, [clip.id], tr(label),
                               lambda working: set_clip_effect_keys(working, track.id, clip.id, {cs.KEY: value}))
        if command is None:
            return False
        self._notice = ''                   # a written edit ends a hint about the one before
        page.undo_stack.push(command)
        page._refresh_video_transform_panel()
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        return True

    def _edited(self, change, label, preview=False):
        """Apply ``change(layer, item)`` to a copy of the stored layer's chosen shape and write it."""
        layer = copy.deepcopy(self.stored_layer())
        if layer is None:
            return False
        item = self.item(layer)
        if item is None:
            return False
        change(layer, item)
        return self.write_layer(layer, label, preview=preview)

    def write_path(self, source_index, path, label, *, preview=False):
        """The chosen shape's pen path ``source_index`` becomes ``path`` (a key at the playhead when keyed)."""
        ms = self.source_ms()

        def change(_layer, item):
            item['paths'][source_index] = cs.edit_path(item['paths'][source_index], ms, path)
        return self._edited(change, label, preview)

    def write_feather(self, source_index, width, shares, *, preview=False):
        """The chosen shape's soft edge (the 羽化 tool): ``width``, a key at the playhead when it is keyed, and
        ``shares`` of the vertices of path ``source_index`` (None: as they are)."""
        ms = self.source_ms()

        def change(_layer, item):
            still, keyed = cs.scalar(item, cs.FEATHER)
            if keyed:
                curve = next((row[2] for row in keyed if row[0] == ms), 'linear')
                if shares is None or width != cs.sample_number(keyed, ms, still):
                    keyed = sorted([row for row in keyed if row[0] != ms] + [[ms, width, curve]], key=lambda row: row[0])
                cs.set_scalar(item, cs.FEATHER, still, keyed)
            else:
                cs.set_scalar(item, cs.FEATHER, width, ())
            if shares is not None:
                source = item['paths'][source_index]
                if source['type'] != 'path':            # only a path's vertices can differ
                    source = dict(type='path', **cs.source_to_path(source),
                                  **{mark: True for mark in ('reverse', 'part') if source.get(mark)})
                item['paths'][source_index] = cs.set_feather(source, ms, shares)
        return self._edited(change, '调整羽化', preview)

    def add_path(self, path, label):
        """A new pen path in the chosen shape (a new shape when the layer has none or it is not a pen shape)."""
        layer = copy.deepcopy(self.stored_layer())
        if layer is None:
            return None
        item = self.item(layer)
        source = dict(type='path', **cs.clean_path(path))
        if item is None or not item['paths'] or item['paths'][0]['type'] != 'path':
            item = cs.new_item(source, len(layer['doc']['items']) + 1)
            item['stroke'] = dict(item['stroke'], on=not path['closed'])
            item['fill'] = dict(item['fill'], on=bool(path['closed']))
            layer['doc']['items'].append(item)
            self.item_index = len(layer['doc']['items']) - 1
            index = 0
        else:
            item['paths'].append(source)
            index = len(item['paths']) - 1
        return index if self.write_layer(layer, label) else None

    def write_source(self, source_index, source, label, *, preview=False):
        """The chosen shape's rectangle / ellipse / star ``source_index`` becomes ``source`` (the canvas handles)."""
        def change(_layer, item):
            if 0 <= source_index < len(item['paths']) and item['paths'][source_index]['type'] != 'path':
                item['paths'][source_index] = dict(source)
        return self._edited(change, label, preview)

    def add_shape(self, source, label):
        """A new shape (``source``: a rectangle, ellipse or star) on top of the layer, chosen; its index or None."""
        layer = copy.deepcopy(self.stored_layer())
        if layer is None:
            return None
        items = layer['doc']['items']
        items.append(cs.new_item(dict(source), len(items) + 1))
        index = len(items) - 1
        if not self.write_layer(layer, label):
            return None
        self.choose_item(index)
        return index

    def choose_item(self, index):
        """Shape ``index`` of the shown layer becomes the chosen one (a click on it on the canvas, or its tag)."""
        if index == self.item_index and not self.picked:
            return
        self.item_index, self.picked = index, []
        self._notice = ''
        self.editor.item_changed()
        self.refresh()

    def insert_vertex(self, source_index, segment, t, label):
        """A vertex on ``segment`` of pen path ``source_index`` at ``t``, in the path and every key (one undo step)."""
        def change(_layer, item):
            item['paths'][source_index] = cs.insert_vertex(item['paths'][source_index], segment, t)
        return self._edited(change, label)

    def remove_vertex(self, source_index, vertex, label):
        def change(_layer, item):
            item['paths'][source_index] = cs.remove_vertex(item['paths'][source_index], vertex)
            if len(item['paths'][source_index]['pts']) == 0:
                del item['paths'][source_index]
        return self._edited(change, label)

    # ---- the shapes
    def _tag_clicked(self, index):
        if self._updating:
            return
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ControlModifier:
            self._pick(index)
            return
        self.picked = []
        self.choose_item(index)
        self._tag_state = None
        self.refresh()
        self._tool_from_card('select', only_from_layer=True)
        self._keys_to_picture()

    def _tag_menu(self, index, point):
        layer = self.layer()
        items = layer['doc']['items'] if layer else []
        if not (len(self.picked) > 1 and index < len(items) and items[index]['id'] in self.picked):
            self._tag_clicked(index)        # a right click on one of several picked ones keeps them
        self._item_menu(point)

    def _pick(self, index):
        """Ctrl and a click: the shape joins the picked ones, or leaves them."""
        layer = self.layer()
        items = layer['doc']['items'] if layer else []
        if not 0 <= index < len(items):
            return
        picked = self.picked or ([items[self.item_index]['id']] if 0 <= self.item_index < len(items) else [])
        this = items[index]['id']
        picked = [one for one in picked if one != this] if this in picked else [*picked, this]
        if this in picked:
            self.item_index = index
        elif picked:
            self.item_index = next(at for at, entry in enumerate(items) if entry['id'] == picked[-1])
        self.picked = picked if len(picked) > 1 else []
        self._notice, self._tag_state = '', None
        self.editor.item_changed()
        self.refresh()

    def _combine(self):
        """The picked shapes become one (一步撤销); the lowest keeps its look and its place."""
        from .shape_operator_widgets import kernel
        layer = self.stored_layer()
        engine = kernel()
        if layer is None:
            return
        try:
            if engine is None:
                raise ValueError(tr('这个版本的动效内核画不了路径效果'))
            indices = [index for index, entry in enumerate(layer['doc']['items']) if entry['id'] in self.picked]
            layer, place = sg.combine(layer, indices, self.source_ms(), engine.shape_outlines)
        except ValueError as error:
            self._notice = str(error)
            self.refresh()
            return
        if self.write_layer(layer, '形状合成一个'):
            self.item_index, self.picked = place, []
            self.editor.item_changed()
            self.refresh()

    def _split(self):
        layer = self.stored_layer()
        if layer is None:
            return
        try:
            layer, _count = sg.split(layer, self.item_index)
        except ValueError as error:
            self._notice = str(error)
            self.refresh()
            return
        if self.write_layer(layer, '拆开形状'):
            self.editor.item_changed()
            self.refresh()

    def _item_menu(self, point):
        menu = QMenu(self.card)
        layer = self.layer()
        count = len(layer['doc']['items']) if layer else 0
        up = menu.addAction(tr('上移（画在更上面）'), lambda: self._move_item(1))
        down = menu.addAction(tr('下移（画在更下面）'), lambda: self._move_item(-1))
        menu.addSeparator()
        item = self.item(layer)
        if len(self.picked) > 1:
            menu.addAction(tr('合成一个'), self._combine)
            menu.addSeparator()
        elif item is not None and sg.can_split(item):
            menu.addAction(tr('拆开'), self._split)
            menu.addSeparator()
        remove = menu.addAction(tr('删除这个形状'), self._remove_item)
        up.setEnabled(self.item_index < count - 1)
        down.setEnabled(self.item_index > 0)
        remove.setEnabled(count > 0)
        menu.exec(point)

    def add_item(self, kind):
        layer = copy.deepcopy(self.stored_layer())
        if layer is None:
            return
        width, height = layer['doc']['size']
        number = len(layer['doc']['items']) + 1
        if kind == 'path':
            self.item_index = len(layer['doc']['items'])
            self.editor.start(new=True)
            return
        source = dict(rect=cs.rect_source, ellipse=cs.ellipse_source, star=cs.star_source)[kind](width, height)
        layer['doc']['items'].append(cs.new_item(source, number))
        self.item_index = number - 1
        self.editor.item_changed()
        if self.write_layer(layer, '添加形状'):
            self._tool_from_card('select', only_from_layer=True)

    def _remove_item(self):
        layer = copy.deepcopy(self.stored_layer())
        if layer is None or not 0 <= self.item_index < len(layer['doc']['items']):
            return
        del layer['doc']['items'][self.item_index]
        self.item_index = max(0, self.item_index - 1)
        self.editor.item_changed()
        self.write_layer(layer, '删除形状')

    def _move_item(self, step):
        layer = copy.deepcopy(self.stored_layer())
        items = layer['doc']['items'] if layer else []
        other = self.item_index + step
        if not (0 <= self.item_index < len(items) and 0 <= other < len(items)):
            return
        items[self.item_index], items[other] = items[other], items[self.item_index]
        self.item_index = other
        self.write_layer(layer, '调整形状顺序')

    def _kind_chosen(self, kind):
        """The chosen shape becomes another kind, in the same place and about the same size."""
        if self._updating:
            return
        item = self.item()
        source = item['paths'][self.path_index(item)] if item and item['paths'] else None
        if source is None:
            return
        from .shape_card_widgets import kind_of
        if kind_of(dict(paths=[source])) == kind:
            return
        if kind == 'path':
            self._convert()
            return
        cx, cy, width, height = _bounds(source)
        width, height = max(width, 1.), max(height, 1.)
        if kind == 'rect':
            made = dict(type='rect', cx=cx, cy=cy, w=width, h=height, r=source.get('r', 0.) if source['type'] == 'rect' else 0.)
        elif kind == 'ellipse':
            made = dict(type='ellipse', cx=cx, cy=cy, rx=width / 2, ry=height / 2)
        else:
            outer = min(width, height) / 2
            star = source if source['type'] == 'star' else {}
            made = dict(type='star', cx=cx, cy=cy, points=star.get('points', 6 if kind == 'polygon' else 5), outer=outer,
                        inner=star.get('inner', outer * .45), outer_round=star.get('outer_round', 0.),
                        inner_round=star.get('inner_round', 0.), rotation=star.get('rotation', 0.), polygon=kind == 'polygon')
        for mark in ('reverse', 'part'):
            if source.get(mark):
                made[mark] = True
        index = self.path_index(item)

        def change(_layer, entry):
            entry['paths'][index] = made
        self._edited(change, '改形状类型')

    def _link_toggled(self, on):
        self.linked = bool(on)
        self.link_button.set_icon('link' if on else 'unlink')

    def _geometry_changed(self, field, preview):
        if self._updating:
            return
        value = self.spins[field].value()
        if field in PERCENT_GEOMETRY:
            value /= 100.
        index = self.path_index(self.item())

        def change(_layer, item):
            source = item['paths'][index] if item['paths'] else None
            if source is None or source['type'] == 'path':
                return
            if source['type'] == 'ellipse' and field in ('w', 'h'):
                axis, other = ('rx', 'ry') if field == 'w' else ('ry', 'rx')
                if self.linked and source[axis] > 1e-9:
                    source[other] *= (value / 2) / source[axis]
                source[axis] = value / 2
                return
            if source['type'] == 'rect' and field in ('w', 'h') and self.linked and source[field] > 1e-9:
                other = 'h' if field == 'w' else 'w'
                source[other] *= value / source[field]
            if field in source or field in ('cx', 'cy'):
                source[field] = int(value) if field == 'points' else value
        self._edited(change, '修改形状', preview)

    # ---- keyed values
    def value_changed(self, name, value, preview):
        """A box or slider of ``name`` moved (``value`` in shown units; None: it was let go)."""
        if self._updating:
            return
        if value is None:
            value = self._pending.pop(name, None)
            if value is None:
                return                                  # left without a change
        else:
            self._pending[name] = value
        for spin in self.fields.get(name, ()):          # the other boxes and the popover's slider follow
            if abs(spin.value() - value) > 1e-6:
                self.set_quietly(spin, value)
        for popover in self.popovers.values():
            field = getattr(popover, 'fields', {}).get(name)
            if field is not None and hasattr(field, 'show_value'):
                field.show_value(value)
        stored = value / SCALE[name]
        ms = self.source_ms()

        def change(_layer, item):
            still, keyed = cs.scalar(item, name)
            if keyed:
                curve = next((row[2] for row in keyed if row[0] == ms), 'linear')
                cs.set_scalar(item, name, still, sorted([row for row in keyed if row[0] != ms] + [[ms, stored, curve]],
                                                        key=lambda row: row[0]))
            else:
                cs.set_scalar(item, name, stored, ())
        self._edited(change, '修改形状', preview)

    def _scalar_changed(self, name, preview):
        """The first box of ``name`` (kept for callers of the first card)."""
        self.value_changed(name, self.spins[name].value(), preview)

    def _key_toggled(self, name):
        if self._updating:
            return
        ms = self.source_ms()

        def change(_layer, item):
            still, keyed = cs.scalar(item, name)
            now = cs.sample_number(keyed, ms, still)
            if any(row[0] == ms for row in keyed):
                keyed = [row for row in keyed if row[0] != ms]
            else:
                keyed = sorted([*keyed, [ms, now, 'linear']], key=lambda row: row[0])
            cs.set_scalar(item, name, still if keyed else now, keyed)
        if not self._edited(change, '形状关键帧'):
            self.refresh()                  # the diamond shows the stored state again

    def _row_key_toggled(self, section):
        """The diamond of a 样式 row: a key here on any of its values → all of them lose theirs; else all get one."""
        if self._updating:
            return
        ms = self.source_ms()
        names = ROW_VALUES[section]

        def change(_layer, item):
            here = any(row[0] == ms for name in names for row in cs.scalar(item, name)[1])
            for name in names:
                still, keyed = cs.scalar(item, name)
                now = cs.sample_number(keyed, ms, still)
                if here:
                    keyed = [row for row in keyed if row[0] != ms]
                elif not any(row[0] == ms for row in keyed):
                    keyed = sorted([*keyed, [ms, now, 'linear']], key=lambda row: row[0])
                cs.set_scalar(item, name, still if keyed else now, keyed)
        if not self._edited(change, '形状关键帧'):
            self.refresh()

    def _path_key_toggled(self, _on=False, index=None):
        """◆ 路径: a path key at the playhead added, or the one there removed (the last one: no keys, the shape kept)."""
        if self._updating:
            return
        ms = self.source_ms()

        def change(_layer, item):
            at = self.path_index(item) if index is None else index
            source = item['paths'][at]
            if source['type'] != 'path':
                return
            keyed = list(source.get('keys') or ())
            if not any(row[0] == ms for row in keyed):
                item['paths'][at] = cs.set_path_key(source, ms, cs.sample_path(source, ms))
                return
            now = cs.sample_path(source, ms)
            left = [row for row in keyed if row[0] != ms]
            base = {key: value for key, value in source.items() if key not in ('keys', 'feather')}
            item['paths'][at] = dict(base, **now, **({'keys': left} if left else {}))
        if not self._edited(change, '路径关键帧'):
            self.refresh()

    # ---- the tracks
    def _track_toggled(self, name):
        """The diamond of a row that is there only while it has keys."""
        if name[0] == 'path':
            self._path_key_toggled(index=name[1])
        elif name[0] == 'feather':
            self._row_key_toggled('feather')
        else:
            self.effects.key_toggled(name[1], name[2])

    def _seek_to(self, ms, _done=True):
        """The playhead to the clip's source time ``ms`` (a click or a drag on the tracks)."""
        from ..timeline.clip_time_mapper import source_to_project
        _track, clip = self.target()
        mapped = source_to_project(clip, int(ms)) if clip is not None else None
        if mapped is None:
            return
        self.page._seek(min(max(int(mapped), int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1) / 1000)
        self.refresh()

    def _key_moved(self, name, old, new):
        """A key dragged to another time; one that stands there gives way."""
        if self._updating:
            return

        def moved(rows):
            kept = [row for row in rows if row[0] not in (old, new)]
            return sorted([*kept, *([new, *row[1:]] for row in rows if row[0] == old)], key=lambda row: row[0])

        def change(_layer, item):
            if isinstance(name, str) or name[0] == 'feather':
                value = name if isinstance(name, str) else cs.FEATHER
                still, keyed = cs.scalar(item, value)
                cs.set_scalar(item, value, still, moved(keyed))
            elif name[0] == 'path':
                item['paths'][name[1]]['keys'] = moved(item['paths'][name[1]]['keys'])
            else:
                op = next(op for op in item['ops'] if op['id'] == name[1])
                op['keys'][name[2]] = moved(op['keys'][name[2]])
        if not self._edited(change, '移动关键帧'):
            self.refresh()

    def _closed_toggled(self, on):
        if self._updating:
            return
        source_index = self.editor.source_index()
        ms = self.source_ms()

        def change(_layer, item):
            source = item['paths'][source_index]
            if source['type'] == 'path' and len(source['pts']) >= 2:
                item['paths'][source_index] = cs.edit_path(source, ms, dict(cs.sample_path(source, ms), closed=on))
        self._edited(change, '闭合路径' if on else '断开路径')

    def _reverse(self):
        source_index = self.path_index(self.item())

        def change(_layer, item):
            source = item['paths'][source_index]
            if source['type'] == 'path':
                flipped = dict(source, **cs.reversed_path(source))
                if source.get('keys'):
                    flipped['keys'] = [[ms, cs.reversed_path(path), curve] for ms, path, curve in source['keys']]
                item['paths'][source_index] = flipped
            else:
                item['paths'][source_index] = dict(source, reverse=not source.get('reverse'))
        self._edited(change, '路径反向')

    def _set_first(self):
        chosen = self.editor.selected_vertex()
        if chosen is None:
            return
        source_index, vertex = chosen

        def change(_layer, item):
            source = item['paths'][source_index]
            if source['type'] != 'path' or not source.get('closed'):
                return
            moved = dict(source, **cs.set_first_vertex(source, vertex))
            if source.get('keys'):
                moved['keys'] = [[ms, cs.set_first_vertex(path, vertex) if path['closed'] else path, curve]
                                 for ms, path, curve in source['keys']]
            item['paths'][source_index] = moved
        if self._edited(change, '设为第一个点'):
            self.editor.vertex_moved_to_front()

    def _convert(self):
        def change(_layer, item):
            item['paths'] = [dict(type='path', **cs.source_to_path(source),
                                  **{mark: True for mark in ('reverse', 'part') if source.get(mark)})
                             if source['type'] != 'path' else source for source in item['paths']]
        self._edited(change, '转为钢笔路径')

    # ---- fill and stroke
    def set_style(self, section, field, value):
        """``item[section][field] = value`` (``field`` None: ``value`` is a dict of fields), one undo step."""
        if self._updating:
            return

        def change(_layer, item):
            if field is None:
                item[section].update(value)
            else:
                item[section][field] = value
        if not self._edited(change, '修改形状'):
            self.refresh()

    _style = set_style

    def chosen_stop(self, section):
        """The colour of the gradient that the popover's bar has chosen."""
        popover = self.popovers.get(section)
        return popover.bar.index if popover is not None else 0

    def set_colour(self, section, colour):
        """The fill's or stroke's colour; of a gradient, its chosen one."""
        stop = self.chosen_stop(section)

        def change(_layer, entry):
            part, name = entry[section], QColor(colour).name()
            if part.get('gradient'):
                stops = part['gradient']['stops']
                stops[min(stop, len(stops) - 1)][1] = name
                name = stops[0][1]
            part.update(color=name, on=True)
        self._edited(change, '修改形状颜色')

    def set_gradient(self, section, gradient, *, preview=False):
        """``gradient`` (None: one colour again). ``color`` stays the first of its colours: programs before M4 show it."""
        def change(_layer, entry):
            part = entry[section]
            if gradient is None:
                part.pop('gradient', None)
            else:
                part.update(gradient=copy.deepcopy(gradient), color=gradient['stops'][0][1], on=True)
        if not self._edited(change, '修改形状颜色', preview) and not preview:
            self.refresh()

    def pick_colour(self, section):
        item = self.item()
        if item is None:
            return
        from ..caption_style.studio_fill_editors import pick_colour
        stops = (item[section].get('gradient') or {}).get('stops')
        now = stops[min(self.chosen_stop(section), len(stops) - 1)][1] if stops else item[section]['color']
        chosen = pick_colour(self.page, QColor(now), tr('填充颜色' if section == 'fill' else '描边颜色'),
                             tr('形状图层'))
        if chosen is not None:
            self.set_colour(section, chosen.name())

    def open_popover(self, section):
        popover = self.popovers.get(section)
        if popover is None:
            from .shape_style_popover import StylePopover
            popover = self.popovers[section] = StylePopover(self, section)
            self.refresh()
        if not current_language().startswith('zh'):
            from .text_card_widgets import fit_labels
            fit_labels(popover)             # room for the words of another language
        popover.open_under(self.fill_color if section == 'fill' else self.stroke_color)
        return popover

    def popover_shown(self, section, shown):
        """A popover opened or closed: its row on the 样式 page is lit while it shows (the draft)."""
        row = getattr(self, 'style_rows', {}).get(section)
        if row is not None:
            row.set_lit(shown)

    # ---- looks and one-click animations
    def clip_source_span(self):
        """The shown clip's source times, first to last (keys live in source time)."""
        from ..timeline.clip_time_mapper import project_to_source
        track, clip = self.target()
        if clip is None:
            return 0, 1
        first = project_to_source(clip, int(clip.timeline_in_ms))
        last = project_to_source(clip, int(clip.timeline_out_ms) - 1)
        start = int(clip.source_in_ms if first is None else first)
        end = int(start if last is None else last) + 1
        return start, max(end, start + 1)

    def _look_chosen(self, kind):
        if self._updating:
            return
        def change(_layer, item):
            sp.apply_look(item, kind)
            for part in (item['fill'], item['stroke']):
                part.pop('gradient', None)          # a look is plain colours
        if not self._edited(change, tr('形状外观：{name}', name=tr(sp.LOOKS[kind][0]))):
            self.refresh()

    def _preset_edit(self, change, label):
        """``_edited`` for the presets: a refused time (too short, end before start) is said on the card."""
        try:
            done = self._edited(change, label)
        except ValueError as error:
            self._notice = str(error)
            done = False
        if not done:
            self.refresh()
        return done

    def _shutter_moved(self, angle, done):
        if self._updating:
            return
        layer = copy.deepcopy(self.stored_layer())
        if layer is not None:
            layer['doc']['shutter'] = angle
            self.write_layer(layer, '运动模糊', preview=not done)

    def _anim_chosen(self, kind):
        if self._updating:
            return
        item = self.item()
        if item is None:
            return
        if sp.anim_of(item, kind) is not None:     # a lit tile: clicked again, taken off
            self._anim_removed(kind)
            return
        start, end = sp.default_span(kind, self.source_ms(), *self.clip_source_span())
        self._notice = ''
        done = self._preset_edit(lambda _layer, entry: sp.apply_anim(entry, kind, start, end),
                                 tr('一键动画：{name}', name=tr(sp.ANIMS[kind][0])))
        if done and kind == 'morph':                # its end key is the shape to make: go there, points showing
            from ..timeline.clip_time_mapper import source_to_project
            track, clip = self.target()
            mapped = source_to_project(clip, end) if clip is not None else None
            if mapped is not None:
                at = min(int(mapped), int(clip.timeline_out_ms) - 1)
                self.page._seek(at / 1000)
            self._notice = tr(MORPH_NOTICE)
            if self.editor.set_tool('select'):      # (not _tool_from_card: 选择 already on would turn it off)
                self._keys_to_picture()
            self.refresh()

    def _anim_removed(self, kind):
        if self._updating:
            return
        self._notice = ''
        self._preset_edit(lambda _layer, item: sp.remove_anim(item, kind), tr('取消一键动画：{name}', name=tr(sp.ANIMS[kind][0])))

    def _anim_start(self, kind):
        ms = self.source_ms()
        self._preset_edit(lambda _layer, item: sp.retime_anim(item, kind, start=ms), '一键动画的开始')

    def _anim_end(self, kind):
        ms = self.source_ms()
        self._preset_edit(lambda _layer, item: sp.retime_anim(item, kind, end=ms), '一键动画的结束')

    def _anim_ease(self, kind, curve):
        if self._updating:
            return
        self._preset_edit(lambda _layer, item: sp.retime_anim(item, kind, curve=curve), '一键动画的缓动')

    def _ease_chosen(self, _index):
        if self._updating:
            return
        curve, ms = self.ease.currentData(), self.source_ms()

        def change(_layer, item):
            for name, rows in item['keys'].items():
                item['keys'][name] = [[at, value, curve if at == ms else old] for at, value, old in rows]
            for source in item['paths']:
                if source.get('keys'):
                    source['keys'] = [[at, path, curve if at == ms else old] for at, path, old in source['keys']]
            still, keyed = cs.scalar(item, cs.FEATHER)
            if keyed:
                cs.set_scalar(item, cs.FEATHER, still, [[at, value, curve if at == ms else old] for at, value, old in keyed])
            for op in item.get('ops') or ():
                for name, rows in (op.get('keys') or {}).items():
                    op['keys'][name] = [[at, value, curve if at == ms else old] for at, value, old in rows]
        self._edited(change, '关键帧缓动')

    # ---- the tools on the picture
    def _tool_from_card(self, tool, only_from_layer=False):
        """A tool on the picture from the card (a click on a tag: 选择 when nothing was on)."""
        if self._updating:
            return
        current = self.tool()
        if only_from_layer and current != 'layer':
            return
        set_tool = getattr(self.editor, 'set_tool', None)
        if set_tool is not None:
            if not set_tool(tool if current != tool or only_from_layer else 'layer'):
                self.refresh()
        elif tool == 'pen' or not only_from_layer:
            self._pen_toggled(not self.editor.active)
        self._keys_to_picture()

    def _keys_to_picture(self):
        """A tool is on: the picture takes the keyboard, so V / P / M … switch tools at once (not the
        window's shortcuts, which a focused tag or button would leave them to)."""
        scene = self.editor.scene()
        if scene is not None and self.editor.active:
            scene.setFocus(Qt.FocusReason.OtherFocusReason)

    def _pen_toggled(self, on):
        if self._updating:
            return
        set_tool = getattr(self.editor, 'set_tool', None)
        if on:
            if set_tool is not None:
                set_tool('pen')
            else:
                self.editor.start()
        elif self.tool() == 'pen':
            if set_tool is not None:
                set_tool('layer')
            else:
                self.editor.stop()

    def editing_started(self):
        self.refresh()

    def editing_stopped(self):
        self.refresh()

    def tool_changed(self, _tool):
        self.refresh()
