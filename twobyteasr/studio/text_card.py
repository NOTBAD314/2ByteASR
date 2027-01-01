"""The 「文字」 card of the 视频 page (2026-12-11, motion workbench M2).

Shows for a clip with a text layer (``clip.effects['contentLayer']``, ``timeline/content_text``). It is built
from the parts of the 形状 card (``shape_card_widgets``), after the draft ``tmp/motion-m2-drafts/text-draft.png``:

* on top the words in a small box. The characters chosen there or on the picture are what the style controls
  change (「改：「爬山」」); with none chosen they change the whole text;
* 文字: font, weight, size, colour, spacing, alignment, the text's path; rarely used typography folded away;
* 样式: eight looks drawn by the text kernel in the layer's own font, then one row per part (fill, every
  stroke, shadow, glow, box): a colour chip that opens ``text_popover``, its main number, shown or not;
* 动画: eight one-click animations that play under the pointer, entrance or exit, the applied ones as rows;
  folded below, the selector and the covered look of one animator with keyframe diamonds.

The picture side (typing in place, the frame's handles, the path's start) is ``text_canvas_editor``.

One value, three states. ``stored_layer()`` is the document. While something is dragged, or typed and not yet
an undo step, ``layer()`` is the newer value, shown through ``page._video_effects_preview_overrides`` without
touching the project. While the words are edited on the picture the animators are left out of what is shown, so
a title can be typed at a moment its entrance has not reached. Typing becomes one undo step after a pause
(``PAUSE_MS``), when the caret is moved, or before anything else is written.
"""
from __future__ import annotations

import copy

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import (QApplication, QButtonGroup, QFileDialog, QGridLayout, QHBoxLayout, QMenu, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from ..i18n import bind_text, join_text, tr
from ..playback import content_layer, text_fonts
from ..timeline import content_shapes as cs
from ..timeline import content_text as ct
from ..timeline import text_presets as tp
from ..timeline.content_shapes import sample_number
from ..timeline.studio_clip_edit import video_track_locked
from . import text_font_picker as picker
from . import text_paths
from .text_editing import edit_between
from .text_layout_map import LayoutMap, anchor_for, framed, unframed

PAUSE_MS = 700                      # typing stops for this long: one undo step
# value -> (label, lowest, highest, decimals, unit, shown per stored, step of a drag)
NUMBERS = {
    'style.size': ('字号', 1, 4000, 0, 'px', 1., 1.), 'style.tracking': ('字距', -1000, 10000, 0, '‰', 1., 5.),
    'para.leading': ('行高', .1, 10, 2, '倍', 1., .01), 'style.baseline': ('基线', -4000, 4000, 0, 'px', 1., 1.),
    'style.scale_x': ('字宽', 5, 2000, 0, '%', 100., 1.), 'style.scale_y': ('字高', 5, 2000, 0, '%', 100., 1.),
    'para.indent': ('首行缩进', -4000, 4000, 0, 'px', 1., 1.),
    'para.space': ('段后', -4000, 4000, 0, 'px', 1., 1.), 'frame.w': ('框宽', 0, 16384, 0, 'px', 1., 1.),
    'path.offset': ('起点', -100000, 100000, 0, 'px', 1., 1.), 'path.first': ('首留', -100000, 100000, 0, 'px', 1., 1.),
    'path.last': ('尾留', -100000, 100000, 0, 'px', 1., 1.),
    'fill.opacity': ('透明', 0, 100, 0, '%', 100., 1.), 'fill.angle': ('角度', -360, 360, 0, '°', 1., 1.),
    'stroke.width': ('宽', 0, 1000, 1, 'px', 1., 1.), 'stroke.opacity': ('透明', 0, 100, 0, '%', 100., 1.),
    'stroke.angle': ('角度', -360, 360, 0, '°', 1., 1.),
    'shadow.blur': ('模糊', 0, 500, 1, 'px', 1., 1.), 'shadow.opacity': ('透明', 0, 100, 0, '%', 100., 1.),
    'shadow.dx': ('右', -4000, 4000, 1, 'px', 1., 1.), 'shadow.dy': ('下', -4000, 4000, 1, 'px', 1., 1.),
    'glow.blur': ('大小', 0, 500, 1, 'px', 1., 1.), 'glow.spread': ('加粗', 0, 500, 1, 'px', 1., 1.),
    'glow.opacity': ('透明', 0, 100, 0, '%', 100., 1.),
    'plate.r': ('圆角', 0, 4000, 1, 'px', 1., 1.), 'plate.opacity': ('透明', 0, 100, 0, '%', 100., 1.),
    'plate.pad_x': ('左右', 0, 4000, 1, 'px', 1., 1.), 'plate.pad_y': ('上下', 0, 4000, 1, 'px', 1., 1.),
    'range.start': ('开始', -10000, 10000, 0, '%', 1., 1.), 'range.end': ('结束', -10000, 10000, 0, '%', 1., 1.),
    'range.offset': ('偏移', -10000, 10000, 0, '%', 1., 1.), 'range.amount': ('强度', -100, 100, 0, '%', 1., 1.),
    'range.ease_low': ('缓起', -100, 100, 0, '%', 1., 1.), 'range.ease_high': ('缓落', -100, 100, 0, '%', 1., 1.),
    'props.x': ('X', -100000, 100000, 0, 'px', 1., 1.), 'props.y': ('Y', -100000, 100000, 0, 'px', 1., 1.),
    'props.opacity': ('透明', 0, 100, 0, '%', 100., 1.), 'props.scale_x': ('宽', 0, 10000, 0, '%', 100., 1.),
    'props.scale_y': ('高', 0, 10000, 0, '%', 100., 1.), 'props.rotation': ('旋转', -36000, 36000, 0, '°', 1., 1.),
    'props.tracking': ('字距', -1000, 10000, 0, '‰', 1., 5.),
    'wiggle.min': ('最小', -100, 100, 0, '%', 1., 1.), 'wiggle.max': ('最大', -100, 100, 0, '%', 1., 1.),
    'wiggle.rate': ('每秒', 0, 60, 1, '次', 1., .5), 'wiggle.correlation': ('一起动', 0, 100, 0, '%', 1., 1.),
}
STROKE_WIDTH = [f'stroke.{index}.width' for index in range(ct.MAX_STROKES)]         # the rows; 'stroke.x' is the popover's
# values that can have keyframes: name -> (whose ``keys``, the name there)
KEYED = {**{f'{section}.{field}': ('doc', name) for name, (section, field, *_limits) in ct.SCALARS.items()
            if section != 'paint' and name != 'frame.h'},
         **{f'{section}.{field}': ('animator', name) for name, (section, field, _low, _high) in ct.ANIMATOR_SCALARS.items()}}
MAIN = {'shadow': 'shadow.blur', 'glow': 'glow.blur', 'plate': 'plate.r'}          # the one number of a style row
PARTS = {'shadow': '阴影', 'glow': '发光', 'plate': '背景框'}
ALIGNS = (('start', '靠左'), ('center', '居中'), ('end', '靠右'), ('justify', '两端对齐（拖出文字框后，每行拉满框宽）'))
VALIGNS = (('top', '加行时往下长'), ('middle', '加行时上下一起长'), ('bottom', '加行时往上长'))
COLUMN_ALIGNS = (('start', '靠上'), ('center', '居中'), ('end', '靠下'), ('justify', '两端对齐（拖出文字框后，每列拉满框高）'))
COLUMN_VALIGNS = (('top', '加列时往左长'), ('middle', '加列时左右一起长'), ('bottom', '加列时往右长'))
DIRECTIONS = (('horizontal', '横排'), ('vertical', '竖排：从上往下写，一列一列往左排'))
DIGITS = {0: '关', 2: '2 位', 3: '3 位', 4: '4 位'}              # 纵中横, for the whole text
TOGETHER = {'auto': '自动', 'on': '合成一格', 'off': '不合'}         # and for the characters chosen
COUNTED = {'chars': '字', 'chars_no_space': '实字', 'words': '词', 'lines': '行'}
KINSOKU = {'strict': '严格', 'normal': '普通', 'loose': '宽松', 'off': '关'}
COVERS = (('square', '范围里的字全盖住'), ('ramp_up', '从前往后越来越多'), ('ramp_down', '从前往后越来越少'),
          ('triangle', '中间最多，两头没有'), ('round', '圆顶：中间一片都多'), ('smooth', '两头慢慢没有'))
EASES = (('线性', 'linear'), ('缓入', 'ease-in'), ('缓出', 'ease-out'), ('缓入缓出', 'ease-in-out'), ('定格', 'hold'))


class TextCard(QObject):
    """The card; ``editor`` (``TextCanvasEditor``) is its side on the picture."""

    fonts_read = Signal()               # from a worker: fonts the picture waits for are there

    def __init__(self, page):
        super().__init__(page)
        self.page = page
        self.anchor = self.caret = 0            # the chosen characters of the shown layer (code points)
        self.preedit = ('', 0)                  # an input method's unfinished letters on the picture, and its caret
        self.stroke_index = 0                   # the stroke the popover shows
        self.animator_id = None                 # the animator 自己调 shows
        self.out = False                        # 一键动画: 退场
        self._updating = False
        self._clip_id = None
        self._draft = self._draft_clip = self._draft_base = None    # typed, not yet in the document
        self._dragged = None                    # a value being dragged
        self._parsed = self._laid = self._seen = None
        self._pending, self._followed, self._tiles, self._tile_state = {}, None, [], {}
        self.spins, self.fields, self.diamonds, self.number_fields, self.sliders = {}, {}, {}, {}, {}
        self.popovers, self.anim_rows, self.axis_rows, self.feature_buttons = {}, {}, {}, {}
        self._abilities = None
        self._notice = ''
        self.pause = QTimer(self, interval=PAUSE_MS, singleShot=True)
        self.pause.timeout.connect(self.flush)
        self.follow = QTimer(self, interval=90)
        self.follow.timeout.connect(self._follow_playhead)
        self.tile_timer = QTimer(self, interval=0, singleShot=True)
        self.tile_timer.timeout.connect(self._draw_tile)
        self.fonts_read.connect(self._fonts_ready, Qt.ConnectionType.QueuedConnection)

    def build(self, layout):
        """The widgets, in parts: a ``yield`` after each lets the window breathe while the page is built."""
        from ..design.soft_widgets import FoldCard, soft_label
        from . import text_card_widgets as tw
        from .mask_draft_kit import px
        from .shape_card_parts import BUTTON, EaseField, PlainValue, ShutterRow, Surface
        from .shape_card_widgets import FoldBar, IconButton, KeyDiamond, PageTab, PageTrack, PillButton, SwatchButton, Text, Toggle, as_label
        from .text_popover import SLIDERS
        page = self.page
        self.scope = tw.ScopeLine()
        self.card = FoldCard('文字', expanded=True, trailing=self.scope)
        self.card.toggled.connect(self.scope.setVisible)        # folded, the summary is said there
        self.card.setObjectName('videoTextCard')
        # Install the empty shell first. Reparenting a finished inspector under
        # the live window's style repolishes every descendant in one turn.
        self.card.hide()
        layout.insertWidget(layout.indexOf(page.video_motion_card), self.card)
        body = self.card.body_layout
        body.setSpacing(px(7))
        self._KeyDiamond, self._px = KeyDiamond, px

        def row(*widgets, spacing=7, height=None):
            """Widgets on one line, which always reaches the right edge; ``None`` among them is a stretch, and those
            that can grow share the room (by their policy's stretch, if they have one)."""
            holder = QWidget()
            line = QHBoxLayout(holder)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(px(spacing))
            for widget in widgets:
                if widget is None:
                    line.addStretch(1)
                else:
                    policy = widget.sizePolicy()
                    grows = policy.horizontalPolicy() == QSizePolicy.Policy.Expanding
                    line.addWidget(widget, (policy.horizontalStretch() or 1) if grows else 0)
            if height:
                holder.setFixedHeight(px(height))
            return holder

        def page_stack(spacing=6):
            widget = QWidget()
            stack = QVBoxLayout(widget)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(px(spacing))
            return widget, stack

        def growing(widget, share=0):
            policy = widget.sizePolicy()
            policy.setHorizontalPolicy(QSizePolicy.Policy.Expanding)
            policy.setHorizontalStretch(share)
            widget.setSizePolicy(policy)
            return widget

        def choice(name, choices, draw, chosen, share=0):
            made = tw.Segments(None, choices, draw)
            made.setObjectName(f'video_text_{name}')
            made.chosen.connect(chosen)
            return growing(made, share)

        def slider(name, reach):
            """The slider beside a number that would stand alone; the box takes more than its ``reach``."""
            made = tw.RowSlider()
            made.setObjectName(f'video_text_{name.replace(".", "_")}_slider')
            made.setRange(*reach)
            made.setAccessibleName(tr(NUMBERS[self._kind(name)][0]))

            def slid(value):
                self.changed(name, float(value), True)
                if not made.isSliderDown():             # the arrow keys: a step each
                    self.changed(name, None, False)
            made.valueChanged.connect(slid)
            made.sliderReleased.connect(lambda: self.changed(name, None, False))
            self.sliders[name] = made
            return growing(made)

        # ---- the words, and what the controls change
        self.words = tw.WordsBox()
        self.words.edited.connect(self._box_edited)
        self.words.moved.connect(self._box_moved)
        self.words.undo_wanted.connect(self._history)
        self.words.left.connect(self.flush)
        body.addWidget(self.words)

        track = PageTrack(None)
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tabs = []
        for index, (text, icon) in enumerate((('文字', 'letter'), ('样式', 'palette'), ('动画', 'play'))):
            tab = PageTab(track, text, icon)
            tab.setObjectName(f'video_text_tab_{index}')
            self.tab_group.addButton(tab, index)
            track.row.addWidget(tab)
            self.tabs.append(tab)
        self.tab_group.idClicked.connect(self._page_chosen)
        body.addWidget(track)
        self.pages = QStackedWidget()           # the window's sheet gives a stack and its pages a ground of their own
        self.pages.setObjectName('videoTextPages')
        self.pages.setStyleSheet('QStackedWidget#videoTextPages, QWidget#videoTextPage { background: transparent; }')
        body.addWidget(self.pages)

        yield
        # ---- 文字
        text_page, stack = page_stack()
        self.font_combo = picker.TextFontCombo()
        self.font_combo.setObjectName('video_text_font')
        self.font_combo.setProperty('fieldWidth', 'own')
        self.font_combo.setFixedHeight(px(34))
        self.font_combo.setMinimumWidth(px(120))
        self.font_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.font_combo.fontPicked.connect(self._family_picked)
        self.font_combo.importRequested.connect(self.import_font)
        self.import_button = IconButton(None, 'import', '导入字体文件（TTF、OTF、TTC、WOFF、WOFF2），不用装到系统里', size=32)
        self.import_button.setObjectName('video_text_import')
        self.import_button.clicked.connect(self.import_font)
        stack.addWidget(row(self.font_combo, self.import_button))
        self.font_note = soft_label('')
        self.font_note.setWordWrap(True)
        stack.addWidget(self.font_note)
        yield
        self.style_box = tw.Chip()
        self.style_box.setObjectName('video_text_style')
        bind_text(self.style_box, '这个字体的字重和样式', property='toolTip')
        self.style_box.activated.connect(self._style_picked)
        self.ink = SwatchButton(None, '文字颜色：点开选颜色或渐变')
        self.ink.setObjectName('video_text_colour')
        self.ink.clicked.connect(lambda: self.open_popover('fill', self.ink))
        stack.addWidget(row(self.style_box, self.number('style.size'), self.ink, spacing=6))
        stack.addWidget(row(self.number('style.tracking'), self.number('para.leading'), spacing=6))
        self.columns = False                # what the controls of this page are named and drawn for
        turned = lambda: self.columns
        self.align = choice('align', ALIGNS, tw.glyphs(tw.ALIGN_GLYPHS, turned), self._align_chosen, 4)
        self.valign = choice('valign', VALIGNS, tw.glyphs(tw.VALIGN_GLYPHS, turned), self._valign_chosen, 3)
        self.direction = choice('direction', DIRECTIONS, tw.glyphs(tw.DIRECTION_GLYPHS), self._direction_chosen, 2)
        stack.addWidget(row(self.align, self.direction, self.valign, spacing=6))
        stack.addWidget(row(Text('沿路径', 'sec'), None, height=26))
        yield
        self.path_tiles, tiles = {}, []
        for kind, text in (('line', '直线'), ('arc', '弧线'), ('circle', '圆'), ('wave', '波浪'), ('shape', '形状图层')):
            tile = tw.GlyphTile(None, kind, text, tw.glyphs(tw.PATH_GLYPHS), {
                'line': '照常一行行排', 'shape': '沿着一个形状图层的路径走（抄一份过来，之后各改各的）',
                'arc': '文字沿着弧线走', 'circle': '文字沿着圆走', 'wave': '文字沿着波浪走'}[kind])
            tile.setObjectName(f'video_text_path_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: self._path_chosen(kind))
            self.path_tiles[kind] = tile
            tiles.append(tile)
        stack.addWidget(row(*tiles, spacing=6))
        self.path_options = QWidget()
        options = QVBoxLayout(self.path_options)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(px(5))
        options.addWidget(row(*(self.number(name) for name in ('path.offset', 'path.first', 'path.last')), spacing=5))
        self.path_switches = {}
        switches = []
        for field, text, tip in (('reverse', '反向', '从路径的另一头走，字翻到另一侧'),
                                 ('perpendicular', '字跟着转', '每个字垂直于路径；关掉后字都正着'),
                                 ('force', '撑满整条', '拉开字距，把整条路径占满')):
            button = tw.FlatButton(None, text, checkable=True)
            button.setObjectName(f'video_text_path_{field}')
            bind_text(button, tip, property='toolTip')
            button.clicked.connect(lambda on, field=field: self._edited(
                lambda layer: self._with(layer, 'path', {field: bool(on)}), '文字路径'))
            self.path_switches[field] = button
            switches.append(button)
        options.addWidget(row(*switches, spacing=6))
        stack.addWidget(self.path_options)

        yield
        self.more_bar = FoldBar(None, '更多排版')
        self.more_bar.setObjectName('video_text_more_bar')
        self.more_bar.setChecked(False)
        stack.addWidget(self.more_bar)
        self.more, more = page_stack(5)
        self.more.setObjectName('video_text_more')
        self.more.hide()
        self.more_bar.toggled.connect(self._more_toggled)
        stack.addWidget(self.more)
        more.addWidget(row(self.number('style.baseline'), self.number('para.indent'), spacing=5))
        more.addWidget(row(self.number('style.scale_x'), self.number('style.scale_y'), spacing=5))
        width = self.number('frame.w')
        width.spin.setSpecialValueText(tr('不限'))
        self.width_field = width
        bind_text(width, '文字框多宽，写满就换行；0 是不限。画面上拖左右白块也行', property='toolTip')
        more.addWidget(row(self.number('para.space'), width, spacing=5))
        self.digits = choice('digits', [(value, tip) for value, tip in zip(DIGITS, (
            '数字都横躺着', '「12月」的 12 竖着放进一格；更长的数字横躺', '最多三位数字放进一格', '最多四位数字放进一格，四位会压得很窄'))],
            tw.words(DIGITS), lambda value: self._para(tcy=value))
        self.together = choice('together', [(value, tip) for value, tip in zip(TOGETHER, (
            '照整段的设置', '选中的字并排挤进一格（最多 8 个）', '选中的数字横躺着'))],
            tw.words(TOGETHER), lambda value: self.set_style(dict(tcy=dict(auto=None, on=True, off=False)[value]), '纵中横'))
        self.digit_row = row(Text('纵中横', 'lab', width=44), self.digits, self.together)
        more.addWidget(self.digit_row)
        self.kinsoku = choice('kinsoku', tuple(zip(KINSOKU, ('行首不放标点和小字，行尾不放开引号', '只管常见的标点', '只管最不能分开的', '不管'))),
                              tw.words(KINSOKU), lambda value: self._para(kinsoku=value))
        self.squeeze = Toggle(scale=.72)
        self.squeeze.setObjectName('video_text_squeeze')
        bind_text(self.squeeze, '连着的标点挤掉多余的空', property='toolTip')
        self.squeeze.clicked.connect(lambda on: self._para(squeeze=bool(on)))
        more.addWidget(row(Text('避头尾', 'lab', width=44), self.kinsoku, Text('标点挤压', 'note'), self.squeeze))
        self.feature_row = QWidget()
        line = QHBoxLayout(self.feature_row)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(px(7))
        label = Text('字体项', 'lab', width=44)
        label.setFixedHeight(BUTTON)                # beside the first line of switches
        line.addWidget(label, 0, Qt.AlignmentFlag.AlignTop)
        self.feature_box, self.feature_stack = page_stack(5)
        line.addWidget(self.feature_box, 1)
        more.addWidget(self.feature_row)
        self.axis_box, self.axis_stack = page_stack(0)
        more.addWidget(self.axis_box)
        self.convert_button = tw.FlatButton(None, '转成形状图层', 'shapes')
        self.convert_button.setObjectName('video_text_convert')
        bind_text(self.convert_button, '每个字变成一个形状，可以用钢笔改笔画；文字就不能再打字改了（一步撤销）', property='toolTip')
        self.convert_button.clicked.connect(self.convert_to_shapes)
        stack.addWidget(self.convert_button)
        stack.addStretch(1)
        text_page.setObjectName('videoTextPage')
        self.pages.addWidget(text_page)
        yield

        # ---- 样式
        style_page, stack = page_stack(5)
        self.look_tiles = self._tile_grid(stack, tp.LOOK_ORDER, 4, tw.KernelTile, self._look_picture, self._look_chosen, 'look',
                                          {kind: (look[0], tr('套用「{name}」：填充、描边、阴影一起换（一步撤销）', name=tr(look[0]))) for kind, look in tp.LOOKS.items()})
        self.style_rows, self.swatches, self.eyes, self.add_buttons, self.row_parts = {}, {}, {}, {}, {}

        def style_row(section, label, number):
            whole = section in PARTS                    # shadow, glow and plate are there, or are a button below
            line = Surface(height=38, margins=(8, 0, 6, 0), spacing=8)
            line.setObjectName(f'video_text_{section.replace(".", "_")}_row')
            swatch = SwatchButton(None, tr('{name}：点开改颜色和其它', name=tr(label)))
            swatch.setObjectName(f'video_text_{section.replace(".", "_")}_colour')
            swatch.clicked.connect(lambda: self.open_popover(section, swatch))
            eye = (IconButton(None, 'x', tr('去掉{name}', name=tr(label)), size=24) if whole else
                   IconButton(None, 'eye', tr('显示{name}', name=tr(label)), eye=True))
            eye.setObjectName(f'video_text_{section.replace(".", "_")}_on')
            eye.clicked.connect(lambda on: self.set_part(section, dict(on=bool(on))))
            kind, field = number.split('.')[0], number.split('.')[-1]
            reach = next(reach for name, _text, reach in SLIDERS[kind] if name == field)
            words, _low, _high, _decimals, unit, _scale, _step = NUMBERS[self._kind(number)]
            self.row_parts[section] = Text(label, 'sec'), Text(words, 'note')
            for widget in (swatch, *self.row_parts[section]):
                line.line.addWidget(widget)
            line.line.addWidget(slider(number, reach), 1)
            spin = self.spin(number)
            spin.setSuffix('')
            line.line.addWidget(PlainValue(None, spin, tr(unit), width=58))
            if kind == 'stroke':
                index = int(section.split('.')[1])
                close = IconButton(None, 'x', '去掉这层描边', size=24)
                close.setObjectName(f'video_text_{section.replace(".", "_")}_remove')
                close.clicked.connect(lambda: self.remove_stroke(index))
                line.line.addWidget(close)
                line.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                line.customContextMenuRequested.connect(lambda point: self._stroke_menu(index, line.mapToGlobal(point)))
            line.line.addWidget(eye)
            self.style_rows[section], self.swatches[section], self.eyes[section] = line, swatch, eye
            stack.addWidget(line)
        yield
        style_row('fill', '填充', 'fill.opacity')
        for index in range(ct.MAX_STROKES):
            style_row(f'stroke.{index}', tr('描边 {number}', number=index + 1), STROKE_WIDTH[index])
        yield
        for section, label in PARTS.items():
            style_row(section, label, MAIN[section])
        for section, label, tip in (('stroke', '描边', '在最外面再加一层描边'), *((name, label, tr('加上{name}', name=as_label(label))) for name, label in PARTS.items())):
            button = tw.FlatButton(None, as_label(label), 'plus')
            button.setObjectName(f'video_text_add_{section}')
            bind_text(button, tip, property='toolTip')
            button.clicked.connect(self.add_stroke if section == 'stroke' else
                                   lambda _on=False, section=section: self.set_part(section, dict(on=True)))
            self.add_buttons[section] = button
        self.add_stroke_button = self.add_buttons['stroke']
        self.add_row = row(*self.add_buttons.values(), spacing=6)
        stack.addWidget(self.add_row)
        stack.addStretch(1)
        style_page.setObjectName('videoTextPage')
        self.pages.addWidget(style_page)
        yield

        # ---- 动画
        motion_page, stack = page_stack(6)
        self.side = choice('side', (('in', '字怎么出来'), ('out', '字怎么离开')), tw.words({'in': '入场', 'out': '退场'}), self._side_chosen)
        stack.addWidget(self.side)
        self.anim_tiles = self._tile_grid(stack, tp.ANIM_ORDER, 4, tw.PlayingTile, self._anim_picture, self._anim_chosen, 'anim',
                                          {kind: (anim[0], tr('{name}：点一下从播放头开始套用，再点一下取消', name=tr(anim[0]))) for kind, anim in tp.ANIMS.items()})
        self.anim_box, self.anim_stack = page_stack(6)
        self.anim_box.setObjectName('video_text_anim_rows')
        stack.addWidget(self.anim_box)
        self.shutter = ShutterRow('video_text_shutter')
        self.shutter.moved.connect(self._shutter_moved)
        stack.addWidget(self.shutter)
        self.keys_bar = FoldBar(None, '自己调')
        self.keys_bar.setObjectName('video_text_keys_bar')
        self.keys_bar.setChecked(False)
        stack.addWidget(self.keys_bar)
        self.keys_body, own = page_stack(5)
        self.keys_body.hide()
        self.keys_bar.toggled.connect(self._keys_toggled)
        stack.addWidget(self.keys_body)
        yield
        self.animator_box = tw.Chip()
        self.animator_box.setObjectName('video_text_animator')
        bind_text(self.animator_box, '调哪一个逐字动画', property='toolTip')
        self.animator_box.activated.connect(lambda _index: self._animator_picked(self.animator_box.currentData()))
        self.add_animator_button = PillButton(None, 'plus', '新建一个逐字动画，从头自己调')
        self.add_animator_button.setObjectName('video_text_animator_add')
        self.add_animator_button.clicked.connect(self.add_animator)
        self.animator_on = IconButton(None, 'eye', '开或关这个逐字动画', eye=True)
        self.animator_on.setObjectName('video_text_animator_on')
        self.animator_on.clicked.connect(lambda on: self._animator_edit(lambda item: item.update(on=bool(on)), '逐字动画开关'))
        self.remove_animator_button = IconButton(None, 'x', '删掉这个逐字动画', size=24)
        self.remove_animator_button.setObjectName('video_text_animator_remove')
        self.remove_animator_button.clicked.connect(self.remove_animator)
        self.animator_none = tw.FlatButton(None, '新建逐字动画', 'plus')
        self.animator_none.setObjectName('video_text_animator_first')
        self.animator_none.clicked.connect(self.add_animator)
        own.addWidget(row(self.animator_box, self.animator_none, self.add_animator_button, self.remove_animator_button,
                          self.animator_on))
        yield
        self.animator_body, inner = page_stack(5)
        own.addWidget(self.animator_body)
        self.based_on = choice('based_on', tuple(zip(COUNTED, ('一个字一个字算', '一个字一个字算，空格不算', '按词（空格隔开）', '一行一行算'))),
                               tw.words(COUNTED), lambda value: self._range(based_on=value))
        self.random = Toggle(scale=.72)
        self.random.setObjectName('video_text_random')
        bind_text(self.random, '不按前后顺序，打乱着来', property='toolTip')
        self.random.clicked.connect(lambda on: self._range(random=bool(on)))
        inner.addWidget(row(Text('范围', 'lab', width=30), self.based_on, Text('乱序', 'note'), self.random))
        self.cover_shape = choice('cover_shape', COVERS, tw.glyphs(tw.COVER_GLYPHS), lambda value: self._range(shape=value))
        inner.addWidget(row(Text('形状', 'lab', width=30), self.cover_shape))

        def value_grid(rows):
            grid = QGridLayout()
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(px(5))
            grid.setVerticalSpacing(px(5))
            for line, names in enumerate(rows):
                for column, name in enumerate(names):
                    grid.addWidget(self.number(name), line, column)
            for column in range(3):
                grid.setColumnStretch(column, 1)
            self.value_grids.append(grid)
            return grid
        self.value_grids = []
        inner.addLayout(value_grid((('range.start', 'range.end', 'range.offset'), ('range.amount', 'range.ease_low', 'range.ease_high'))))
        yield
        self.cover_colour = SwatchButton(None, '盖住的字变成什么颜色')
        self.cover_colour.setObjectName('video_text_cover_colour')
        self.cover_colour.clicked.connect(lambda: self.open_popover('cover', self.cover_colour))
        inner.addWidget(row(Text('盖住的字长这样', 'head'), None, Text('颜色', 'note'), self.cover_colour, height=30))
        props = value_grid((('props.x', 'props.y', 'props.opacity'), ('props.scale_x', 'props.scale_y', 'props.rotation'),
                            ('props.tracking',)))
        props.addWidget(slider('props.tracking', (-200, 1000)), 2, 1, 1, 2)
        inner.addLayout(props)
        self.wiggle_box, wiggle = page_stack(5)
        wiggle.addWidget(Text('一直晃', 'head'))
        wiggle.addWidget(row(*(self.number(name) for name in ('wiggle.min', 'wiggle.max')), spacing=5))
        wiggle.addWidget(row(*(self.number(name) for name in ('wiggle.rate', 'wiggle.correlation')), spacing=5))
        inner.addWidget(self.wiggle_box)
        self.ease = EaseField()
        self.ease.setProperty('fieldWidth', 'own')
        self.ease.setObjectName('video_text_ease')
        for label, value in EASES:
            self.ease.addItem(tr(label), value)
        self.ease.activated.connect(self._ease_chosen)
        bind_text(self.ease, '播放头处的关键帧离开时用的缓动', property='toolTip')
        from .shape_key_tracks import KeyTracks
        self.tracks = KeyTracks()
        self.tracks.setObjectName('video_text_tracks')
        self.tracks.seek.connect(self._seek_key)
        self.tracks.key_moved.connect(self._move_key)
        self.tracks.toggled.connect(self._key_toggled)
        stack.insertWidget(stack.indexOf(self.keys_bar), self.tracks)
        stack.insertWidget(stack.indexOf(self.keys_bar), self.ease)
        stack.addStretch(1)
        motion_page.setObjectName('videoTextPage')
        self.pages.addWidget(motion_page)
        yield
        self.tabs[0].setChecked(True)

        self.hint = soft_label('')
        self.hint.setWordWrap(True)
        body.addWidget(self.hint)
        from .text_canvas_editor import TextCanvasEditor
        self.editor = TextCanvasEditor(self)
        self._page_chosen(0)
        tw.fit_words(text_page)
        tw.fit_words(style_page)
        tw.fit_words(motion_page)
        tw.fit_grids(self.value_grids)
        self._even_rows()
        self.card.retranslate_ui = self._retranslate        # called by i18n when the language changes
        text_fonts.watch(self._fonts_told)
        self.follow.start()

    def _even_rows(self):
        """The names of the 样式 rows shown as wide as the widest of them, and what their numbers are called too: the
        sliders stand under each other and get the rest."""
        shown = [parts for section, parts in self.row_parts.items() if not self.style_rows[section].isHidden()]
        for part in (0, 1):
            wide = max((parts[part].sizeHint().width() for parts in shown), default=0)
            for parts in shown:
                if parts[part].width() != wide or parts[part].minimumWidth() != wide:
                    parts[part].setFixedWidth(wide)

    def _retranslate(self):
        from . import text_card_widgets as tw
        tw.retranslate(self.card)
        for name, fields in self.number_fields.items():
            for field in fields:
                field.value.unit = tr(NUMBERS[self._kind(name)][4])
                field.setLabelText(field.text())            # laid out again
        self.width_field.spin.setSpecialValueText(tr('不限'))
        for root in (*(self.pages.widget(index) for index in range(self.pages.count())), *self.popovers.values()):
            tw.fit_words(root)
        tw.fit_grids(self.value_grids)
        self._even_rows()
        self.refresh()

    # ---------------------------------------------------------------- widgets
    def spin(self, name, popover=False):
        from .shape_card_widgets import CleanSpin
        _label, low, high, decimals, unit, _scale, step = NUMBERS[self._kind(name)]
        shown = self.fields.setdefault(name, [])
        spin = CleanSpin()
        spin.setObjectName(f'video_text_{name.replace(".", "_")}' + ('_popover' if popover else f'_{len(shown) + 1}' if shown else ''))
        spin.setRange(float(low), float(high))
        spin.setDecimals(decimals)
        spin.setSingleStep(step)
        spin.setProperty('fieldWidth', 'own')       # the window's sweep over number boxes leaves its width alone
        if popover:
            spin.setSuffix(' ' + tr(unit) if unit != '°' else unit)
        spin.valueChanged.connect(lambda value: self.changed(name, value, True))
        spin.editingFinished.connect(lambda: self.changed(name, None, False))
        spin.scrubFinished.connect(lambda: self.changed(name, None, False))
        shown.append(spin)
        self.spins.setdefault(name, spin)
        return spin

    def number(self, name, label=None, *, popover=False):
        """``◇ label … value`` on one surface; the diamond when the value can have keyframes."""
        from .text_card_widgets import Field
        words, _low, _high, _decimals, unit, _scale, _step = NUMBERS[self._kind(name)]
        spin = self.spin(name, popover)
        spin.setSuffix('')
        field = Field(None, label or words, spin, tr(unit), key=self.key(name) if name in KEYED and not popover else None)
        self.number_fields.setdefault(name, []).append(field)
        return field

    def key(self, name):
        key = self._KeyDiamond(None)
        key.setObjectName(f'video_text_key_{name.replace(".", "_")}')
        key.clicked.connect(lambda _on=False: self._key_toggled(name))
        self.diamonds.setdefault(name, []).append(key)
        return key

    def _tile_grid(self, stack, order, columns, tile_class, make, chosen, name, texts):
        grid, tiles = QGridLayout(), {}
        grid.setContentsMargins(0, 0, 0, self._px(3))
        grid.setHorizontalSpacing(self._px(6))
        grid.setVerticalSpacing(self._px(6))
        for index, kind in enumerate(order):
            tile = tile_class(None, kind, texts[kind][0], make, texts[kind][1])
            tile.setObjectName(f'video_text_{name}_{kind}')
            tile.clicked.connect(lambda _on=False, kind=kind: chosen(kind))
            grid.addWidget(tile, index // columns, index % columns)
            tiles[kind] = tile
        stack.addLayout(grid)
        return tiles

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
        self._notice = ''
        self.refresh()

    def _more_toggled(self, on):
        self.more.setVisible(on)
        self.refresh()

    def _keys_toggled(self, on):
        self.keys_body.setVisible(on)
        self.refresh()

    def say(self, message, **values):
        show = getattr(self.page, '_show_studio_hint', None)
        words = tr(message)
        if show is not None:
            show(words.format(**values) if values else words)

    # ---------------------------------------------------------------- the layer
    def target(self):
        if self.page.project is None:
            return None, None
        return self.page._selected_video_clip()

    def editable(self, track, clip):
        return clip is not None and not video_track_locked(self.page.project, track) and ct.has_text(clip.effects or {})

    def usable(self):
        track, clip = self.target()
        return self.editable(track, clip) and self.layer() is not None

    def _find(self, clip_id):
        for track in getattr(self.page.project, 'video_tracks', ()) if self.page.project is not None else ():
            for clip in track.clips:
                if clip.id == clip_id:
                    return track, clip
        return None, None

    def stored_layer(self):
        _track, clip = self.target()
        value = (clip.effects or {}).get(ct.KEY) if clip is not None else None
        if value is None:
            return None
        if self._parsed is None or self._parsed[0] is not value:
            self._parsed = value, ct.layer_of(clip.effects)
        return self._parsed[1]

    def layer(self):
        """The shown clip's layer with what is being typed or dragged, or None."""
        _track, clip = self.target()
        if clip is None:
            return None
        if self._draft is not None and self._draft_clip == clip.id:
            return self._draft
        return self._dragged if self._dragged is not None and self._clip_id == clip.id else self.stored_layer()

    def seen_layer(self):
        """As the words look on the picture: an input method's unfinished letters included."""
        layer = self.layer()
        if layer is None or not self.preedit[0]:
            return layer
        state = layer, self.selection(), self.preedit[0]
        if self._seen is None or self._seen[0][0] is not layer or self._seen[0][1:] != state[1:]:
            try:
                self._seen = state, ct.replaced(layer, *state[1], state[2])
            except ValueError:
                self._seen = state, layer
        return self._seen[1]

    def source_ms(self):
        """The playhead in the shown clip's source time, held inside the clip."""
        from ..timeline.clip_time_mapper import project_to_source
        _track, clip = self.target()
        if clip is None:
            return 0
        held = min(max(int(self.page.timeline.playhead_ms), int(clip.timeline_in_ms)), int(clip.timeline_out_ms) - 1)
        mapped = project_to_source(clip, held)
        return int(clip.source_in_ms if mapped is None else mapped)

    def clip_source_span(self):
        from ..timeline.clip_time_mapper import project_to_source
        _track, clip = self.target()
        if clip is None:
            return 0, 1
        first, last = project_to_source(clip, int(clip.timeline_in_ms)), project_to_source(clip, int(clip.timeline_out_ms) - 1)
        start = int(clip.source_in_ms if first is None else first)
        return start, max(int(start if last is None else last) + 1, start + 1)

    def map(self):
        """Where the seen characters are (``LayoutMap``), or None without the kernel or before its fonts are read."""
        layer, ms = self.seen_layer(), self.source_ms()
        if layer is None:
            return None
        if self._laid is not None and self._laid[0] is layer and self._laid[1] == ms:
            return self._laid[2]
        kernel = content_layer.module('layout_text')
        if kernel is None or not text_fonts.ready(layer):
            return None
        try:
            made = LayoutMap(kernel.layout_text(self._described(layer, ms)), layer)
        except Exception as error:                  # a frame the kernel refuses: no caret, never a crash
            content_layer._warn('layout_text', error)
            return None
        self._laid = layer, ms, made
        return made

    @staticmethod
    def _described(layer, ms):
        return ct.frame_json(layer, ms, text_fonts.registered_key, text_fonts.registered_fallback(layer))

    # ---------------------------------------------------------------- what is chosen
    def selection(self):
        """(start, end) of the chosen characters, sorted; equal when there are none."""
        return min(self.anchor, self.caret), max(self.anchor, self.caret)

    def chosen_words(self):
        layer = self.layer()
        low, high = self.selection()
        if layer is None or low == high or (low == 0 and high >= len(layer['doc']['text'])):
            return ''                               # all of it is the whole text
        return layer['doc']['text'][low:high]

    def _range_to_style(self):
        layer = self.layer()
        low, high = self.selection()
        return (low, high) if self.chosen_words() else (0, len(layer['doc']['text']) if layer else 0)

    def select(self, anchor, caret):
        """Another choice of characters, from the picture or the box (typing so far becomes a step)."""
        layer = self.layer()
        length = len(layer['doc']['text']) if layer else 0
        anchor, caret = min(max(0, anchor), length), min(max(0, caret), length)
        if (anchor, caret) == (self.anchor, self.caret):
            return
        self.flush()
        self.anchor, self.caret = anchor, caret
        self._show_words()
        self._show_style()
        self.editor.follow_selection()

    # ---------------------------------------------------------------- typing
    def type_text(self, text, *, until=None):
        """``text`` in place of the chosen characters (of ``until`` = (start, end) when given)."""
        layer = self.layer()
        if layer is None or not self.usable():
            return False
        low, high = self.selection() if until is None else until
        try:
            text = ct.clean_text(text)
            return self._typed(ct.replaced(layer, low, high, text), low + len(text))
        except ValueError as error:
            self.say(str(error))
            return False

    def _typed(self, layer, caret):
        _track, clip = self.target()
        if self._draft is None:
            self._draft_clip, self._draft_base = clip.id, (clip.effects or {}).get(ct.KEY)
        self._draft, self._dragged = layer, None
        self.anchor = self.caret = caret
        self.pause.start()
        self._show_words()
        self.put()
        self.editor.follow_selection()
        return True

    def set_preedit(self, text, caret):
        if (text, caret) == self.preedit:
            return
        self.preedit = text, caret
        self.page._studio_ime_composing = bool(text)
        self.put()
        self.editor.follow_selection()

    def flush(self):
        """What was typed becomes one undo step."""
        self.pause.stop()
        if self._draft is None:
            return False
        layer, clip_id, base = self._draft, self._draft_clip, self._draft_base
        self._draft = self._draft_clip = self._draft_base = None
        track, clip = self._find(clip_id)
        if clip is None or (clip.effects or {}).get(ct.KEY) is not base:
            return False                            # the clip went away, or an undo came in between
        return self._write(track, clip, layer, '输入文字')

    def _box_edited(self):
        if self._updating:
            return
        layer = self.layer()
        if layer is None:
            return
        new, (_anchor, caret) = self.words.toPlainText(), self.words.selection()
        start, end, typed = edit_between(layer['doc']['text'], new, caret)
        if not self.type_text(typed, until=(start, end)):
            self._show_words()
        elif self.caret != caret:
            self._show_words()

    def _box_moved(self, anchor, caret):
        layer = self.layer()
        if self._updating or layer is None or self.words.toPlainText() != layer['doc']['text']:
            return                                  # a key is being typed: ``_box_edited`` follows
        self.select(anchor, caret)

    def _history(self, redo):
        self.flush()
        stack = self.page.undo_stack
        stack.redo() if redo else stack.undo()

    # ---------------------------------------------------------------- showing and writing
    def put(self):
        """Show ``seen_layer`` on the picture when it is not the stored value; no project work."""
        page = self.page
        _track, clip = self.target()
        if clip is None:
            return
        layer, shown = self.seen_layer(), page._video_effects_preview_overrides
        if layer is None:
            return
        still = self.editor.editing and any(item['on'] for item in layer['doc']['animators'])
        if layer is self.stored_layer() and not still:
            if ct.KEY in shown.get(clip.id, {}) and self._own_override == clip.id:
                shown.pop(clip.id, None)
                self._own_override = None
                page._sync_video_compositor(int(page.timeline.playhead_ms))
            return
        if still:
            layer = dict(layer, doc=dict(layer['doc'], animators=[]))
        before = shown.get(clip.id, {}).get(ct.KEY)
        if before is not None and before == layer:
            return
        self._own_override = clip.id
        shown[clip.id] = dict(clip.effects or {}, **{ct.KEY: layer})
        page._sync_video_compositor(int(page.timeline.playhead_ms))

    _own_override = None            # the clip whose preview override this card put there

    def _write(self, track, clip, layer, label, key=ct.KEY):
        """``layer`` becomes the clip's value: one undo step."""
        page = self.page
        page._video_effects_preview_overrides.pop(clip.id, None)
        self._own_override = None
        if video_track_locked(page.project, track):
            return False
        value = tp.prune(layer) if layer['kind'] == ct.KIND else layer
        if (clip.effects or {}).get(key) == value:
            self.refresh()
            page._sync_video_compositor(int(page.timeline.playhead_ms))
            return False
        from ..timeline.clip_composition_edit import edited_clips
        from ..timeline.studio_media_pool import set_clip_effect_keys
        command = edited_clips(page.project, [clip.id], tr(label),
                               lambda working: set_clip_effect_keys(working, track.id, clip.id, {key: value}))
        if command is None:
            return False
        page.undo_stack.push(command)
        page._refresh_video_transform_panel()
        page._sync_video_compositor(int(page.timeline.playhead_ms))
        return True

    def write_layer(self, layer, label, *, preview=False):
        """``layer`` (a checked document) shown while dragging, or written as one undo step."""
        track, clip = self.target()
        if clip is None or not self.editable(track, clip):
            return False
        if preview:
            if self._updating:
                return False
            self._dragged = layer
            self.put()
            self.editor.follow_selection()
            return True
        self._dragged = None
        self._notice = ''
        return self._write(track, clip, layer, label)

    def _edited(self, change, label, preview=False):
        """``change(layer) -> layer`` applied to the stored layer, after what was typed is in it."""
        if self._updating:
            return False
        if self._draft is not None:
            self.flush()
        layer = self.stored_layer()
        if layer is None or not self.usable():
            return False
        try:
            layer = change(layer)
        except ValueError as error:
            self._notice = str(error)
            self.refresh()
            return False
        done = self.write_layer(layer, label, preview=preview)
        if not done and not preview:
            self.refresh()                          # a switch shows the stored state again
        return done

    @staticmethod
    def _with(layer, section, fields):
        layer = ct.deep(layer)
        layer['doc'][section].update(fields)
        return ct.clean(layer)

    def _para(self, **fields):
        self._edited(lambda layer: self._with(layer, 'para', fields), '文字排版')

    # ---------------------------------------------------------------- numbers
    @staticmethod
    def _kind(name):
        """``stroke.2.width`` is the kind ``stroke.width``."""
        parts = name.split('.')
        return f'{parts[0]}.{parts[2]}' if len(parts) == 3 else name

    def _slot(self, doc, name):
        """(dict, field) a number lives in, or None when the layer has no such part now."""
        parts = name.split('.')
        section, field = parts[0], parts[-1]
        if section in ('style', 'para', 'frame'):
            return doc[section], 'h' if name == 'frame.w' and ct.is_vertical(dict(doc=doc)) else field      # columns wrap at a height
        if section == 'path':
            return (doc['path'], field) if doc['path'] is not None else None
        if section in ('range', 'props', 'wiggle'):
            item = self.animator(doc)
            return (item[section], field) if item is not None and item[section] is not None else None
        paint = doc['paint']
        if section == 'stroke':
            index = int(parts[1]) if len(parts) == 3 else self.stroke_index
            part = paint['strokes'][index] if index < len(paint['strokes']) else None
        else:
            part = paint[section]
        if part is not None and field == 'angle':
            part = part['gradient']
        return (part, field) if part is not None else None

    def _keys_of(self, doc, name):
        """(the ``keys`` mapping, the name in it) of a value that can have keyframes, else None."""
        if name == 'frame.w' and ct.is_vertical(dict(doc=doc)):
            return doc['keys'], 'frame.h'
        found = KEYED.get(name)
        if found is None:
            return None
        owner = doc if found[0] == 'doc' else self.animator(doc)
        return None if owner is None else (owner['keys'], found[1])

    def value(self, name, layer=None):
        """The number as shown, for the characters chosen and the moment at the playhead; None: no such part."""
        layer = layer or self.layer()
        if layer is None:
            return None
        doc, scale = layer['doc'], NUMBERS[self._kind(name)][5]
        section, field = name.split('.')[0], name.split('.')[-1]
        if self.chosen_words() and (section == 'style' or name == 'fill.opacity'):
            return ct.style_at(layer, self.selection()[0])[field] * scale
        slot = self._slot(doc, name)
        if slot is None:
            return None
        keys, stored = self._keys_of(doc, name), slot[0].get(slot[1]) or 0.
        if keys is not None:
            stored = sample_number(keys[0].get(keys[1]), self.source_ms(), stored)
        return stored * scale

    def _with_value(self, layer, name, value):
        stored = value / NUMBERS[self._kind(name)][5]
        section, field = name.split('.')[0], name.split('.')[-1]
        chosen = bool(self.chosen_words())
        if chosen and name == 'fill.opacity':
            low, high = self.selection()
            return ct.styled(layer, low, high, dict(color=ct.style_at(layer, low)['color'], opacity=stored))
        if section == 'frame':
            keys, key = self._keys_of(layer['doc'], name)
            if not keys.get(key):
                return self._wrapped(layer, stored)
        if section == 'style' and (chosen or not layer['doc']['keys'].get(field)):
            return ct.styled(layer, *self._range_to_style(), {field: stored})
        layer = ct.deep(layer)
        slot, keys = self._slot(layer['doc'], name), self._keys_of(layer['doc'], name)
        if slot is None:
            return layer
        if keys is not None and keys[0].get(keys[1]):
            ct.set_key(*keys, self.source_ms(), stored)
        else:
            slot[0][slot[1]] = stored
        return ct.clean(layer)

    def _wrapped(self, layer, width):
        """The layer wrapping at ``width``, or as point text again for 0; the words stay where they are."""
        placed, doc, columns = self.map(), layer['doc'], ct.is_vertical(layer)
        if placed is None:
            return layer
        if width < 1:
            frame = (unframed(doc['frame'], placed.box(), doc['para']['align'], columns)
                     if doc['frame']['h' if columns else 'w'] is not None else doc['frame'])
        else:
            frame = framed(doc['frame'], placed.box(), width, doc['para']['align'], columns=columns)
        return self._with(layer, 'frame', frame)

    def changed(self, name, value, preview):
        """A box or a slider moved (``value`` as shown; None: write what it shows)."""
        if self._updating:
            return
        if value is None:
            value = self._pending.pop(name, None)
            if value is None:
                return                              # left without a change
        else:
            self._pending[name] = value
        for spin in self.fields.get(name, ()):      # the other boxes and the popover's slider follow
            if abs(spin.value() - value) > 1e-6:
                self.set_quietly(spin, value)
        if name in self.sliders:
            self._show_slider(name, value)
        for popover in self.popovers.values():
            if name in popover.fields:
                popover.fields[name].show_value(value)
        label = {'style': '文字样式', 'para': '文字排版', 'frame': '文字框', 'path': '文字路径', 'range': '逐字动画', 'props': '逐字动画',
                 'wiggle': '逐字动画'}.get(name.split('.')[0], '文字外观')
        self._edited(lambda layer: self._with_value(layer, name, value), label, preview)

    def _show_slider(self, name, value):
        slider = self.sliders[name]
        blocked = slider.blockSignals(True)
        slider.setValue(round(min(max(value, slider.minimum()), slider.maximum())))
        slider.blockSignals(blocked)
        slider.update()

    def _key_toggled(self, name):
        """◇: a key with the value shown here; ◆: that key taken away (the last one leaves its value)."""
        ms = self.source_ms()

        def change(layer):
            layer = ct.deep(layer)
            slot, (keys, key) = self._slot(layer['doc'], name), self._keys_of(layer['doc'], name)
            now = sample_number(keys.get(key), ms, slot[0].get(slot[1]) or 0.)
            if any(row[0] == ms for row in keys.get(key) or ()):
                ct.remove_key(keys, key, ms)
                if key not in keys:
                    slot[0][slot[1]] = None if name == 'frame.w' and now < 1 else now
            else:
                ct.set_key(keys, key, ms, now)
            return ct.clean(layer)
        if self._slot(self.layer()['doc'], name) is None or not self._edited(change, '文字关键帧'):
            self.refresh()

    def _seek_key(self, ms, _done=True):
        from ..timeline.clip_time_mapper import source_to_project
        _, clip = self.target()
        at = source_to_project(clip, ms) if clip is not None else None
        if at is not None:
            self.page._seek(min(max(at, clip.timeline_in_ms), clip.timeline_out_ms - 1) / 1000)
            self.refresh()

    def _move_key(self, name, old, new):
        def change(layer):
            layer = ct.deep(layer)
            keys, key = self._keys_of(layer['doc'], name)
            rows = keys.get(key, ())
            moving = next((row for row in rows if row[0] == old), None)
            if moving and not any(row[0] == new for row in rows):
                ct.remove_key(keys, key, old)
                ct.set_key(keys, key, new, moving[1], moving[2])
            return ct.clean(layer)
        self._edited(change, '移动文字关键帧')

    def _ease_chosen(self, _index):
        curve, ms = self.ease.currentData(), self.source_ms()

        def change(layer):
            layer = ct.deep(layer)
            for keys in self._key_tables(layer['doc']):
                for name, rows in keys.items():
                    keys[name] = [[at, value, curve if at == ms else old] for at, value, old in rows]
            return ct.clean(layer)
        self._edited(change, '关键帧缓动')

    def _key_tables(self, doc):
        item = self.animator(doc)
        return [doc['keys'], *([item['keys']] if item is not None else [])]

    # ---------------------------------------------------------------- the font
    def set_style(self, fields, label='文字样式', preview=False):
        low, high = self._range_to_style()
        return self._edited(lambda layer: ct.styled(layer, low, high, fields), label, preview)

    def _style_now(self):
        layer = self.layer()
        return ct.style_at(layer, self._range_to_style()[0]) if layer is not None else None

    def _take_font(self, font):
        """``font`` for the chosen characters, once its file is read (a worker), so nothing flashes or waits."""
        low, high = self._range_to_style()
        clip_id = self._clip_id

        def write():
            if self._clip_id == clip_id:
                self._edited(lambda layer: ct.styled(layer, low, high, dict(font=font, axes={})), '换字体')
        if text_fonts.prepare([font], self.fonts_read.emit):
            self._waiting.append(write)
        else:
            write()

    @property
    def _waiting(self):
        return self.__dict__.setdefault('_waiting_writes', [])

    def _fonts_told(self):              # called on the worker
        try:
            self.fonts_read.emit()
        except RuntimeError:            # the page is closing
            pass

    def _fonts_ready(self):
        writes, self._waiting_writes = self._waiting, []
        for write in writes:
            write()
        self._laid = None
        if self.page.project is None or not self.card.isVisible() and not self._waits_for_fonts:
            return
        self._waits_for_fonts = False
        self.refresh()
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))

    _waits_for_fonts = True             # the first pictures of a project come when its fonts are read

    def _family_picked(self, family, _weight):
        style = self._style_now()
        if self._updating or style is None:
            return
        now = text_fonts.face(style['font'])
        if family.casefold() in (now.family.casefold(), style['font']['family'].casefold()):
            return
        face = picker.face_for(family, now.weight, style['font']['style'])
        font = text_fonts.font_of(face) if face is not None else ct.clean_font(dict(family=family))
        self._take_font(font)

    def _style_picked(self, index):
        face = self.style_box.itemData(index)
        if face is not None:
            self._take_font(text_fonts.font_of(face))

    def import_font(self):
        path, _kind = QFileDialog.getOpenFileName(self.page, tr('导入字体'), '', tr('字体文件') + f' ({picker.FILES})')
        if path:
            self.take_font_file(path)

    def take_font_file(self, path):
        """The font file ``path`` goes into the app's store and onto the chosen characters."""
        try:
            fonts = text_fonts.import_font(path)
        except (ValueError, OSError) as error:
            self.say(str(error))
            return False
        text_fonts.forget()
        self.font_combo.fonts_changed()
        self._take_font(fonts[0])
        return True

    def _axis_moved(self, tag, value, preview):
        style = self._style_now()
        if style is not None:
            self.set_style(dict(axes=dict(style['axes'], **{tag: value})), '字体可变轴', preview)

    def _feature_clicked(self, tag, on):
        style = self._style_now()
        features = dict(style['features'])
        features.pop(tag, None)
        if int(on) != picker.FEATURES[tag][1]:
            features[tag] = int(on)
        self.set_style(dict(features=features), '字体特性')

    # ---------------------------------------------------------------- alignment and path
    def _align_chosen(self, align):
        placed = self.map()

        def change(layer):
            doc, layer = layer['doc'], ct.deep(layer)
            layer['doc']['para']['align'] = align
            side, along = ('y', 'h') if ct.is_vertical(layer) else ('x', 'w')
            if doc['frame'][along] is None and placed is not None and doc['path'] is None:   # the words stay, their edge is held
                layer['doc']['frame'][side] = anchor_for(placed.box(), align, doc['frame']['valign'], side == 'y')['xy'.index(side)]
            return ct.clean(layer)
        self._edited(change, '文字对齐')

    def _valign_chosen(self, valign):
        placed = self.map()

        def change(layer):
            doc, layer = layer['doc'], ct.deep(layer)
            layer['doc']['frame']['valign'] = valign
            columns = ct.is_vertical(layer)
            free = doc['frame']['w'] is None or columns and doc['frame']['h'] is None
            if free and placed is not None and doc['path'] is None:
                side = 'x' if columns else 'y'
                layer['doc']['frame'][side] = anchor_for(placed.box(), doc['para']['align'], valign, columns)['xy'.index(side)]
            return ct.clean(layer)
        self._edited(change, '文字对齐')

    def _direction_chosen(self, direction):
        placed, vertical = self.map(), direction == 'vertical'

        def change(layer):
            made = tp.set_direction(layer, vertical)
            if placed is None or placed.track is not None:
                return made
            kernel = content_layer.module('layout_text')
            try:                                    # how large it is now decides where its corner goes
                after = LayoutMap(kernel.layout_text(self._described(made, self.source_ms())), made)
            except Exception as error:
                content_layer._warn('layout_text', error)
                return made
            x, y, width, height = placed.box()
            return tp.moved_to(made, after.box(), (x + width / 2, y + height / 2))
        self._edited(change, '竖排' if vertical else '横排')

    def _path_chosen(self, kind):
        if kind == 'shape':
            self._shape_path_menu()
            self.refresh()
            return
        self.set_path(kind)

    def set_path(self, kind, source=None):
        """The text on a fresh line of ``kind``, or on a pen path ``source``; ``line``: off its path."""
        placed = self.map()

        def change(layer):
            columns = ct.is_vertical(layer)         # a path has its own direction: animations turn with it
            layer = ct.deep(layer)
            doc = layer['doc']
            if kind == 'line':
                doc['path'] = None
                return tp.turned(ct.clean(layer), columns)
            size = doc['style']['size']
            if placed is None:
                box = doc['frame']['x'], doc['frame']['y'], size * 4, size
            elif placed.columns:
                (x, y, width, height), wide = placed.box(), max(line['w'] for line in placed.lines)
                box = x + (width - wide) / 2, y + (height - size) / 2, wide, size
            elif placed.track is None:
                box = placed.box()
            else:                                   # from one path to another: round the same middle
                (xs, ys), wide = zip(*placed.track.points), placed.lines[0]['w']
                box = (min(xs) + max(xs) - wide) / 2, (min(ys) + max(ys) - size) / 2, wide, size
            made = source or text_paths.new_source(kind, box, size, doc['size'])
            old = doc['path'] or {}
            doc['path'] = dict(source=made, offset=0., first=0., last=0., reverse=False,
                               perpendicular=old.get('perpendicular', True), force=old.get('force', False))
            if kind == 'circle':                    # its line starts at the top: put the middle of the words there
                doc['path']['offset'] = text_paths.top_of_circle(made, box[2], doc['para']['align'])
            doc['keys'] = {name: rows for name, rows in doc['keys'].items() if not name.startswith('path.')}
            return tp.turned(ct.clean(layer), columns)
        self._edited(change, '文字沿路径')

    def _shape_path_menu(self):
        menu = QMenu(self.card)
        _track, own = self.target()
        for name, clip, item in text_paths.shape_paths(self.page.project):
            menu.addAction(name, lambda clip=clip, item=item: self._take_shape_path(clip, item, own))
        if menu.isEmpty():
            menu.addAction(tr('工程里还没有形状图层')).setEnabled(False)
        tile = self.path_tiles['shape']
        menu.exec(tile.mapToGlobal(tile.rect().bottomLeft()))
        menu.deleteLater()

    def _take_shape_path(self, clip, item, own):
        layer = self.layer()
        if layer is not None and own is not None:
            self.set_path('shape', text_paths.borrowed(self.page, clip, item, own, layer['doc']['size']))

    # ---------------------------------------------------------------- the look
    def strokes(self):
        layer = self.layer()
        return layer['doc']['paint']['strokes'] if layer is not None else []

    def part(self, section):
        """The shown part (``fill``, ``stroke`` (the popover's), ``stroke.2``, ``shadow`` …) as a dict, or None."""
        layer = self.layer()
        if layer is None:
            return None
        doc = layer['doc']
        if section == 'cover':
            item = self.animator(doc)
            colour = item['props']['color'] if item is not None else None
            return None if item is None else dict(on=colour is not None, color=colour or '#ffd25a')
        if section == 'fill' and self.chosen_words():
            style = ct.style_at(layer, self.selection()[0])
            return dict(on=doc['paint']['fill']['on'], color=style['color'], opacity=style['opacity'], gradient=None)
        if section.startswith('stroke'):
            index = int(section.split('.')[1]) if '.' in section else self.stroke_index
            strokes = doc['paint']['strokes']
            return strokes[index] if index < len(strokes) else None
        return doc['paint'][section]

    def set_part(self, section, fields, *, preview=False):
        """``fields`` of one part, one undo step (a preview while something is dragged)."""
        if self._updating:
            return
        if section == 'cover':
            def cover(item):
                if 'on' in fields and not fields['on']:
                    item['props']['color'] = None
                else:
                    item['props']['color'] = fields.get('color') or item['props']['color'] or '#ffd25a'
            self._animator_edit(cover, '逐字动画颜色')
            return
        low, high = self.selection()
        partly = section == 'fill' and bool(self.chosen_words()) and 'color' in fields

        def change(layer):
            if partly:
                return ct.styled(layer, low, high, dict(color=fields['color'], opacity=ct.style_at(layer, low)['opacity']))
            if section == 'fill' and 'color' in fields:     # a colour for the whole text: single characters lose theirs
                layer = ct.styled(layer, 0, len(layer['doc']['text']), dict(color=fields['color'], opacity=None))
            layer = ct.deep(layer)
            paint = layer['doc']['paint']
            if section.startswith('stroke'):
                part = paint['strokes'][int(section.split('.')[1]) if '.' in section else self.stroke_index]
            else:
                part = paint[section]
            part.update(fields)
            return ct.clean(layer)
        self._edited(change, '文字外观', preview)

    def set_gradient(self, section, on):
        """Between one colour and a gradient that starts from it."""
        part = self.part(section)
        if part is None or bool(part.get('gradient')) == on:
            return
        if not on:
            stops = part['gradient']['stops']
            self.set_part(section, dict(gradient=None, color=min(stops, key=lambda stop: abs(stop[0] - .5))[1]))
            return
        colour = QColor(part['color'])
        other = colour.darker(160) if colour.lightness() > 110 else colour.lighter(220)
        if colour.lightness() < 12:                 # black has no lighter shade of its own
            other = QColor('#6b7280')
        self.set_part(section, dict(on=True, gradient=dict(stops=[[0., colour.name(), 1.], [1., other.name(), 1.]], angle=90.,
                                                           space='line')))

    def pick_colour(self, section, stop=None):
        part = self.part(section)
        if part is None:
            return
        from ..caption_style.studio_fill_editors import pick_colour
        gradient = part.get('gradient')
        now = gradient['stops'][stop][1] if stop is not None and gradient else part['color']
        chosen = pick_colour(self.page, QColor(now), tr('文字颜色'), tr('文字图层'))
        if chosen is None:
            return
        if stop is not None and gradient:
            stops = copy.deepcopy(gradient['stops'])
            stops[stop][1] = chosen.name()
            self.set_part(section, dict(gradient=dict(gradient, stops=stops)))
        else:
            self.set_part(section, dict(color=chosen.name(), on=True))

    def _strokes_edit(self, change, label):
        def edit(layer):
            layer = ct.deep(layer)
            change(layer['doc']['paint']['strokes'])
            return ct.clean(layer)
        return self._edited(edit, label)

    def add_stroke(self):
        layer = self.layer()
        if layer is None or len(self.strokes()) >= ct.MAX_STROKES:
            return
        strokes = self.strokes()
        dark = bool(strokes) and QColor(strokes[-1]['color']).lightness() < 110
        made = dict(ct.DEFAULT_STROKE, color='#ffffff' if dark else '#14161b', width=float(max(1, round(layer['doc']['style']['size'] * .06))))
        self._strokes_edit(lambda rows: rows.append(made), '加描边')

    def remove_stroke(self, index):
        if 0 <= index < len(self.strokes()):
            self._strokes_edit(lambda rows: rows.pop(index), '去掉描边')

    def move_stroke(self, index, step):
        """Stroke ``index`` one layer out (``step`` 1) or in (-1)."""
        other = index + step
        if not (0 <= index < len(self.strokes()) and 0 <= other < len(self.strokes())):
            return

        def swap(rows):
            rows[index], rows[other] = rows[other], rows[index]
        self.stroke_index = other
        self._strokes_edit(swap, '调整描边顺序')

    def _stroke_menu(self, index, point):
        menu = QMenu(self.card)
        menu.addAction(tr('往外移一层'), lambda: self.move_stroke(index, 1)).setEnabled(index < len(self.strokes()) - 1)
        menu.addAction(tr('往里移一层'), lambda: self.move_stroke(index, -1)).setEnabled(index > 0)
        menu.addSeparator()
        menu.addAction(tr('删除这层描边'), lambda: self.remove_stroke(index))
        menu.exec(point)
        menu.deleteLater()

    def open_popover(self, section, under):
        if section.startswith('stroke.'):
            self.stroke_index, section = int(section.split('.')[1]), 'stroke'
        popover = self.popovers.get(section)
        if popover is None:
            from .text_card_widgets import fit_words
            from .text_popover import TextPopover
            popover = self.popovers[section] = TextPopover(self, section)
            fit_words(popover)
        self.refresh()
        popover.open_under(under)
        return popover

    def popover_shown(self, section, shown):
        """The row a popover belongs to is lit while it is open (the draft)."""
        for name, row in getattr(self, 'style_rows', {}).items():
            row.set_lit(shown and name == (f'stroke.{self.stroke_index}' if section == 'stroke' else section))

    def _look_chosen(self, kind):
        self._edited(lambda layer: tp.apply_look(layer, kind), tr('文字外观：{name}', name=tr(tp.LOOKS[kind][0])))

    # ---------------------------------------------------------------- animation
    def animator(self, doc=None):
        """The animator 自己调 shows: the chosen one, else the last."""
        if doc is None:
            layer = self.layer()
            if layer is None:
                return None
            doc = layer['doc']
        return next((item for item in doc['animators'] if item['id'] == self.animator_id), doc['animators'][-1] if doc['animators'] else None)

    def _animator_edit(self, change, label, preview=False):
        def edit(layer):
            layer = ct.deep(layer)
            item = self.animator(layer['doc'])
            if item is not None:
                change(item)
            return ct.clean(layer)
        return self._edited(edit, label, preview)

    def _range(self, **fields):
        self._animator_edit(lambda item: item['range'].update(fields), '逐字动画')

    def _animator_picked(self, identity):
        self.animator_id = identity
        self.refresh()

    def add_animator(self):
        layer = self.layer()
        if layer is None:
            return
        item = ct.clean_animator(dict(name=f'{tr("逐字动画")} {len(layer["doc"]["animators"]) + 1}', props=dict(opacity=.3)))
        self.animator_id = item['id']

        def change(layer):
            layer = ct.deep(layer)
            layer['doc']['animators'].append(item)
            return ct.clean(layer)
        if self._edited(change, '新建逐字动画'):
            self.keys_bar.setChecked(True)

    def remove_animator(self):
        item = self.animator()
        if item is not None:
            def change(layer):
                layer = ct.deep(layer)
                layer['doc']['animators'] = [other for other in layer['doc']['animators'] if other['id'] != item['id']]
                return ct.clean(layer)
            self._edited(change, '删除逐字动画')

    def _side_chosen(self, side):
        self.out = side == 'out'
        self.refresh()

    def _anim_chosen(self, kind):
        layer = self.layer()
        if layer is None:
            return
        out = self.out and kind not in tp.LOOPS
        if tp.animator_of(layer, kind, out) is not None:        # a lit tile clicked again: taken off
            self._edited(lambda layer: tp.remove_anim(layer, kind, out), tr('取消动画：{name}', name=tr(tp.anim_name(layer, kind))))
            return
        start, end = tp.default_span(layer, kind, self.source_ms(), *self.clip_source_span(), out=out)
        made = []

        def change(layer):
            layer = tp.apply_anim(layer, kind, start, end, out=out)
            made.append(tp.animator_of(layer, kind, out)['id'])
            return layer
        if self._edited(change, tr('一键动画：{name}', name=tr(tp.anim_name(layer, kind)))):
            self.animator_id = made[-1]
            self.refresh()

    def _anim_times(self, key, **times):
        kind, out = self._anim_key(key)
        self._edited(lambda layer: tp.retime_anim(layer, kind, out=out, **times), '一键动画的时间')

    @staticmethod
    def _anim_key(key):
        return (key[:-4], True) if key.endswith('_out') else (key, False)

    # ---------------------------------------------------------------- the tiles' pictures
    def _sample(self, words, size, wide=128., tall=68.):
        """A small layer in the shown layer's font for a tile's picture."""
        layer = self.layer()
        base = layer['doc']['style']
        return ct.clean(dict(kind=ct.KIND, doc=dict(size=[wide, tall], text=words,
                                                    style=dict(font=base['font'], axes=base['axes'], size=size))))

    def _tile_words(self, count):
        layer = self.layer()
        words = ''.join(layer['doc']['text'].split())[:count] if layer is not None else ''
        return words if len(words) >= min(2, count) else '文字动画'[:count]

    def _tile_image(self, layer, ms, tile):
        kernel = content_layer.module('render_text')
        if kernel is None or not text_fonts.ready(layer):
            return None
        width, height = tile.picture_size()
        try:
            data = kernel.render_text(self._described(layer, ms), width, height, content_layer.LAYOUT)
        except Exception as error:
            content_layer._warn('tile', error)
            return None
        return QImage(data, width, height, width * 4, QImage.Format.Format_ARGB32).copy()

    def _look_picture(self, tile, _moment):
        if self.layer() is None:
            return None
        sample = self._sample(self._tile_words(2), 44. if tile.kind != 'plate' else 34.)
        return self._tile_image(tp.apply_look(sample, tile.kind), 0, tile)

    def _anim_picture(self, tile, moment):
        if self.layer() is None:
            return None
        words, columns = self._tile_words(4), ct.is_vertical(self.layer())
        if columns:                                 # two columns of two: what moves, moves as it will in the picture
            words, size = words[:2] + '\n' + (words[2:] or words[:2]), 27.
        elif tile.kind == 'lines':
            words, size = words[:2] + '\n' + (words[2:] or words[:2]), 25.
        elif tile.kind == 'words':
            words, size = words[:2] + ' ' + (words[2:] or words[:2]), 27.
        else:
            size = 30.
        out = self.out and tile.kind not in tp.LOOPS
        sample = self._sample(words, size)
        if columns:
            sample['doc']['para'].update(dir='vertical')
        sample['doc']['paint']['fill']['color'] = '#ffd25a' if tile.lit else '#f1ebdc'
        sample = tp.apply_anim(sample, tile.kind, 0, 900, out=out)
        ms = (130 if tile.kind in tp.LOOPS else 480) if moment is None else moment if tile.kind in tp.LOOPS else min(900, moment % 1500)
        return self._tile_image(sample, ms, tile)

    def _queue_tiles(self):
        """The visible page's tiles whose picture is out of date, drawn one per turn of the event loop."""
        tiles = [None, self.look_tiles, self.anim_tiles][self.pages.currentIndex()]
        layer = self.layer()
        if tiles is None or layer is None or not self.card.isVisible():
            self._tiles = []
            return
        style = layer['doc']['style']
        base = repr((style['font'], style['axes'])), self.card.devicePixelRatioF()
        for kind, tile in tiles.items():
            state = base + ((self._tile_words(2),) if tiles is self.look_tiles else (self._tile_words(4), self.out, tile.lit, ct.is_vertical(layer)))
            if self._tile_state.get(tile) != state or tile.image is None:
                self._tile_state[tile] = state
                if tile not in self._tiles:
                    self._tiles.append(tile)
        if self._tiles:
            self.tile_timer.start()

    def _draw_tile(self):
        if not self._tiles:
            return
        tile = self._tiles.pop(0)
        if not tile.redraw():
            self._tile_state.pop(tile, None)        # asked for again when the fonts are there
        if self._tiles:
            self.tile_timer.start()

    # ---------------------------------------------------------------- becoming a shape layer
    def convert_to_shapes(self):
        """The title as a shape layer, one undo step; says what a shape layer cannot hold."""
        from ..timeline.text_to_shape import convert
        self.flush()
        layer, placed = self.stored_layer(), self.map()
        track, clip = self.target()
        kernel = content_layer.module('outline_text')
        if layer is None or not self.usable():
            return False
        if kernel is None or placed is None:
            self.say('缺少动效内核，转不了形状')
            return False
        plate, boxes = layer['doc']['paint']['plate'], []
        if plate['on']:
            rows = [placed.block] if plate['mode'] == 'block' or placed.track is not None else placed.line_boxes()
            boxes = [[x - plate['pad_x'], y - plate['pad_y'], width + 2 * plate['pad_x'], height + 2 * plate['pad_y']]
                     for x, y, width, height in rows]
        try:
            shape, lost = convert(layer, kernel.outline_text(self._described(layer, self.source_ms())), boxes)
        except ValueError as error:
            self.say(str(error))
            return False
        self.editor.stop()
        if not self._write(track, clip, cs.clean(shape), '转成形状图层'):
            return False
        if lost:
            self.say('已转成形状图层；没带过来：{lost}', lost=tr('、').join(map(tr, lost)))
        else:
            self.say('已转成形状图层')
        return True

    # ---------------------------------------------------------------- a new one
    def created(self, asset_id):
        """The text layer just placed for ``asset_id``: selected, its card open, its placeholder ready to be typed over."""
        page = self.page
        found = next(((track, clip) for track in page.project.video_tracks for clip in track.clips
                      if clip.asset_id == asset_id and ct.has_text(clip.effects or {})), None)
        if found is None:
            return False
        if not getattr(page.video_compositor, '_paused', True):
            page.video.set_paused(True)
        from .tool_panel_pages import show_tool_panel
        page._video_clip_selected(found[0].id, found[1].id)
        show_tool_panel(page, 'video')
        self.card.set_expanded(True)
        self.tabs[0].click()
        QTimer.singleShot(0, self._into_view)
        return self.editor.start(select_all=True)

    def _into_view(self):
        from PySide6.QtWidgets import QScrollArea
        parent = self.card.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None and self.card.isVisible():
            parent.ensureWidgetVisible(self.tabs[0], 0, 160)

    # ---------------------------------------------------------------- showing
    def _follow_playhead(self):
        """Keep the key track cursor moving during playback without rebuilding the card."""
        if self.tracks.isVisible() and QApplication.mouseButtons() == Qt.MouseButton.NoButton:
            self.tracks.set_now(self.source_ms())
        if not self.card.isVisible() or self._updating or self._draft is not None or not getattr(self.page.video_compositor, '_paused', True):
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        layer = self.stored_layer()
        if layer is None or not ct.is_animated(layer):
            return
        state = id(self._parsed[0]), self.source_ms()
        if state != self._followed:
            self._followed = state
            self.refresh()

    def refresh(self):
        if not hasattr(self, 'editor'):
            return
        _track, clip = self.target()
        shown = clip is not None and ct.has_text(clip.effects or {})
        if self._draft is not None and (clip is None or clip.id != self._draft_clip):
            self.flush()                            # another clip was chosen with a word just typed
            _track, clip = self.target()
        self.card.setVisible(shown)
        if not shown:
            for popover in self.popovers.values():
                popover.hide()
            self._clip_id = None
            self._dragged = None
            self.editor.sync()
            return
        if clip.id != self._clip_id:
            self._clip_id, self._dragged, self.anchor, self.caret, self.preedit = clip.id, None, 0, 0, ('', 0)
            self.animator_id, self.stroke_index = None, 0
        if self._draft is not None and (clip.effects or {}).get(ct.KEY) is not self._draft_base:
            self._draft = self._draft_clip = self._draft_base = None        # an undo came in between
            self.pause.stop()
        layer = self.layer()
        length = len(layer['doc']['text']) if layer else 0
        self.anchor, self.caret = min(self.anchor, length), min(self.caret, length)
        self._show_words()
        self._show_style()
        self.editor.sync()
        self.put()

    def _show_words(self):
        layer, usable = self.layer(), self.usable()
        text = layer['doc']['text'] if layer else ''
        self.words.setReadOnly(not usable)
        self.words.show_words(text, self.anchor, self.caret)
        self.scope.show_scope(self.chosen_words())
        lines = text.count('\n') + 1
        unit = tr('列') if layer is not None and ct.is_vertical(layer) else tr('行')
        self.card.set_summary(f'{len("".join(text.split()))} {tr("个字")} · {lines} {unit}' if text else tr('空'))

    def _show_style(self):
        """Every control of the page shown, for the characters chosen and the moment at the playhead."""
        layer, usable = self.layer(), self.usable()
        if layer is None:
            return
        doc, ms = layer['doc'], self.source_ms()
        self._updating = True
        try:
            for name, spins in self.fields.items():
                value = self.value(name, layer)
                for spin in spins:
                    spin.setEnabled(usable and value is not None)
                    if value is not None and abs(spin.value() - value) > 1e-6 and not (spin.hasFocus() and name in self._pending):
                        self.set_quietly(spin, value)
                if name in self.sliders:
                    self.sliders[name].setEnabled(usable and value is not None)
                    if value is not None and not self.sliders[name].isSliderDown():
                        self._show_slider(name, value)
            for name, keys in self.diamonds.items():
                table = self._keys_of(doc, name)
                rows = (table[0].get(table[1]) or ()) if table is not None else ()
                state = 'on' if any(row[0] == ms for row in rows) else 'anim' if rows else 'none'
                for key in keys:
                    key.set_state(state)
                    key.setEnabled(usable and table is not None and not (name.startswith('style.') and bool(self.chosen_words())))
                for field in self.number_fields.get(name, ()):
                    field.set_state(state)
            (self._show_text_page, self._show_style_page, self._show_motion_page)[self.pages.currentIndex()](layer, usable)
            self.tabs[2].set_count(len([item for item in doc['animators'] if item['on']]) + len(doc['keys']))
            for popover in self.popovers.values():
                if popover.isVisible():
                    popover.refresh()
            blocked = self.editor.blocked()
            bind_text(self.hint, '裁剪或对象蒙版正在用画面：先关掉它们，再在画面上打字' if blocked else self._notice)
            self.hint.setVisible(bool(self.hint.text()))
        finally:
            self._updating = False
        self._queue_tiles()

    def _show_text_page(self, layer, usable):
        doc = layer['doc']
        style = self._style_now()
        ready = text_fonts.ready(layer)
        for widget in (self.font_combo, self.import_button, self.style_box, self.ink, self.align, self.valign, self.kinsoku, self.squeeze,
                       self.digits, self.together,
                       self.convert_button, *self.path_tiles.values(), *self.path_switches.values()):
            widget.setEnabled(usable)
        fill = self.part('fill')
        gradient = fill.get('gradient')
        self.ink.set_colour(gradient['stops'][0][1] if gradient else fill['color'], fill['on'])
        self._name_for(ct.is_vertical(layer))
        self.direction.set_value(doc['para'].get('dir', 'horizontal'))
        self.direction.setEnabled(usable)
        self.direction.setVisible(doc['path'] is None)          # a path has its own way to go
        self.align.set_value(doc['para']['align'])
        self.valign.set_value(doc['frame']['valign'])
        kind = text_paths.kind_of(doc['path'])
        for name, tile in self.path_tiles.items():
            tile.setChecked(name == kind)
        self.path_options.setVisible(doc['path'] is not None)
        if doc['path'] is not None:
            for field, button in self.path_switches.items():
                button.setChecked(doc['path'][field])
        if ready:
            self._show_font(style, layer)
        else:
            self._waits_for_fonts = True
            self.font_combo.set_preview_face(style['font']['family'], style=style['font']['style'])
            self.font_combo.setEditText(style['font']['family'])
        if not self.more_bar.isChecked():
            return
        chosen = bool(self.chosen_words())
        self.digit_row.setVisible(self.columns)
        self.digits.setVisible(not chosen)
        self.together.setVisible(chosen)
        self.digits.set_value(doc['para'].get('tcy', ct.TCY))
        self.together.set_value({None: 'auto', True: 'on', False: 'off'}[style.get('tcy')])
        self.kinsoku.set_value(doc['para']['kinsoku'])
        self.squeeze.setChecked(doc['para']['squeeze'])
        self.squeeze.update()
        if ready:
            self._show_abilities(style, usable)

    def _name_for(self, columns):
        """The alignment buttons and the box's length say top and bottom for columns, left and right for lines."""
        if columns == self.columns:
            return
        self.columns = columns
        for widget, tips in ((self.align, COLUMN_ALIGNS if columns else ALIGNS), (self.valign, COLUMN_VALIGNS if columns else VALIGNS)):
            for value, tip in tips:
                bind_text(widget.buttons[value], tip, property='toolTip')
                widget.buttons[value].update()
        bind_text(self.width_field, '框高' if columns else '框宽', property='labelText')
        bind_text(self.width_field, '文字框多高，写满就换列；0 是不限。画面上拖上下白块也行' if columns
                  else '文字框多宽，写满就换行；0 是不限。画面上拖左右白块也行', property='toolTip')

    def _show_font(self, style, layer):
        font = style['font']
        face = text_fonts.face(font)
        self.font_combo._suppress_filter = True
        self.font_combo.setEditText(face.family if not face.note else font['family'])
        self.font_combo._suppress_filter = False
        self.font_combo.set_preview_face(self.font_combo.currentText(), weight=face.weight, style=face.style, filename=face.file, face_index=face.index)
        faces = picker.faces_of(face.family)
        names = [other.display_style or other.style for other in faces] or [face.style]
        if [self.style_box.itemText(index) for index in range(self.style_box.count())] != names:
            self.style_box.clear()
            for other, name in zip(faces or [None], names):
                self.style_box.addItem(name, other)
            self.style_box.updateGeometry()
        index = next((index for index, other in enumerate(faces) if (other.file, other.index) == (face.file, face.index)), -1)
        self.style_box.setCurrentIndex(index if index >= 0 else next((i for i, o in enumerate(faces) if o.style == face.style), 0))
        self.style_box.setVisible(len(names) > 1)
        placed = self.map()
        notes = text_fonts.notes(layer)
        if placed is not None and placed.missing:
            notes.append(tr('没有字体有这些字：') + ' '.join(placed.missing[:8]))
        bind_text(self.font_note, join_text(notes, str(tr('；'))))
        self.font_note.setVisible(bool(notes))

    def _show_abilities(self, style, usable):
        """The switches and sliders this face has; made again only for another face."""
        from .text_card_widgets import FlatButton, PlainSlider
        face = text_fonts.face(style['font'])
        axes, features = picker.abilities(face.file, face.index)
        if self._abilities != (face.file, face.index):
            self._abilities = face.file, face.index
            while self.feature_stack.count():
                self.feature_stack.takeAt(0).widget().deleteLater()
            while self.axis_stack.count():
                self.axis_stack.takeAt(0).widget().deleteLater()
            self.feature_buttons, self.axis_rows = {}, {}
            for tag in features:
                button = FlatButton(None, picker.FEATURES[tag][0], checkable=True)
                button.setObjectName(f'video_text_feature_{tag}')
                button.clicked.connect(lambda on, tag=tag: self._feature_clicked(tag, on))
                self.feature_buttons[tag] = button
            buttons = list(self.feature_buttons.values())
            columns = 3 if len(buttons) != 4 and all(button.sizeHint().width() <= self._px(94) for button in buttons) else 2
            for start in range(0, len(buttons), columns):           # equal shares; the last line is filled as well
                holder = QWidget(self.feature_box)
                line = QHBoxLayout(holder)
                line.setContentsMargins(0, 0, 0, 0)
                line.setSpacing(self._px(5))
                for button in buttons[start:start + columns]:
                    line.addWidget(button, 1)
                self.feature_stack.addWidget(holder)
            for tag, low, default, high in axes:
                slider = PlainSlider(self.axis_box, picker.AXES.get(tag, tag), low, high, default, 0 if high - low > 20 else 2)
                slider.setObjectName(f'video_text_axis_{tag}')
                slider.moved.connect(lambda value, preview, tag=tag: self._axis_moved(tag, value, preview))
                self.axis_stack.addWidget(slider)
                self.axis_rows[tag] = slider, default
        self.feature_row.setVisible(bool(features))
        self.axis_box.setVisible(bool(axes))
        for tag, button in self.feature_buttons.items():
            button.setChecked(bool(style['features'].get(tag, picker.FEATURES[tag][1])))
            button.setEnabled(usable)
        for tag, (slider, default) in self.axis_rows.items():
            slider.show_value(style['axes'].get(tag, default))
            slider.setEnabled(usable)

    def _show_style_page(self, layer, usable):
        paint = layer['doc']['paint']
        look = tp.look_of(layer)
        for kind, tile in self.look_tiles.items():
            tile.set_lit(kind == look)
            tile.setEnabled(usable)
        adds = dict(stroke=len(paint['strokes']) < ct.MAX_STROKES, **{section: not paint[section]['on'] for section in PARTS})
        for section, button in self.add_buttons.items():
            button.setVisible(adds[section])
            button.setEnabled(usable)
        self.add_row.setVisible(any(adds.values()))
        for section, row in self.style_rows.items():
            part = self.part(section)
            row.setVisible(part is not None and (bool(part['on']) or section not in PARTS))
            for widget in (self.swatches[section], self.eyes[section]):
                widget.setEnabled(usable and part is not None)
            if part is None:
                continue
            on, gradient = bool(part['on']), part.get('gradient')
            self.swatches[section].set_colour(gradient['stops'][0][1] if gradient else part['color'], on)
            self.eyes[section].setChecked(on)
        self._even_rows()

    def _shutter_moved(self, angle, done):
        self._edited(lambda layer: ct.clean(dict(layer, doc=dict(layer['doc'], shutter=angle))), '运动模糊', preview=not done)

    def _show_motion_page(self, layer, usable):
        from .shape_card_widgets import shown_name
        doc = layer['doc']
        self.shutter.show_angle(doc.get('shutter', 0.), usable)
        self.side.set_value('out' if self.out else 'in')
        for kind, tile in self.anim_tiles.items():
            bind_text(tile, tp.anim_name(layer, kind))
            tile.set_lit(tp.animator_of(layer, kind, self.out and kind not in tp.LOOPS) is not None)
            tile.setEnabled(usable)
        self._show_anim_rows(doc, usable)
        ms = self.source_ms()
        curve = next((row[2] for keys in self._key_tables(doc) for rows in keys.values() for row in rows if row[0] == ms), None)
        self.ease.setEnabled(usable and curve is not None)
        self.ease.setVisible(any(rows for keys in self._key_tables(doc) for rows in keys.values()))
        if curve is not None and self.ease.findData(curve) >= 0:
            self.ease.setCurrentIndex(self.ease.findData(curve))
        extra = []
        for name, (owner, _) in KEYED.items():
            if owner != 'doc':
                continue
            keys, key = self._keys_of(doc, name)
            times = tuple(row[0] for row in keys.get(key, ()))
            if times:
                label, _, _, digits, unit, *_ = NUMBERS[name]
                if key == 'frame.h':
                    label = '框高'
                slot, field = self._slot(doc, name)
                number = sample_number(keys[key], ms, slot.get(field) or 0.) * NUMBERS[name][5]
                extra.append((name, label, times, 'on' if ms in times else 'anim', f'{number:.{digits}f}{unit}'))
        self.tracks.show_keys(self.clip_source_span(), ms, {}, extra)
        self.tracks.setEnabled(usable)
        self.tracks.setVisible(bool(extra))
        item = self.animator(doc)
        if not self.keys_bar.isChecked():
            return
        self.animator_box.setVisible(item is not None)
        self.animator_none.setVisible(item is None)
        self.add_animator_button.setVisible(item is not None)
        self.animator_body.setVisible(item is not None)
        for widget in (self.animator_none, self.add_animator_button, self.animator_on, self.remove_animator_button):
            widget.setEnabled(usable)
        self.animator_on.setVisible(item is not None)
        self.remove_animator_button.setVisible(item is not None)
        if item is None:
            return
        rows = [(str(tr(shown_name(other['name']))), other['id']) for other in doc['animators']]
        if [(self.animator_box.itemText(i), self.animator_box.itemData(i)) for i in range(self.animator_box.count())] != rows:
            self.animator_box.clear()
            for name, identity in rows:
                self.animator_box.addItem(name, identity)
            self.animator_box.updateGeometry()
        self.animator_box.setCurrentIndex(self.animator_box.findData(item['id']))
        self.animator_on.setChecked(item['on'])
        self.based_on.set_value(item['range']['based_on'])
        self.cover_shape.set_value(item['range']['shape'])
        self.random.setChecked(item['range']['random'])
        self.random.update()
        colour = item['props']['color']
        self.cover_colour.set_colour(colour or '#ffd25a', colour is not None)
        for widget in (self.based_on, self.cover_shape, self.random, self.cover_colour):
            widget.setEnabled(usable)
        self.wiggle_box.setVisible(item['wiggle'] is not None)

    def _show_anim_rows(self, doc, usable):
        from ..timeline.clip_time_mapper import source_to_project
        from .text_card_widgets import TextAnimRow
        applied = {item['preset']['kind'] + ('_out' if item['preset']['out'] else ''): item for item in doc['animators'] if item['preset']}
        for key in [key for key, row in self.anim_rows.items() if key not in applied or row.title != applied[key]['name']]:
            row = self.anim_rows.pop(key)
            self.anim_stack.removeWidget(row)
            row.hide()
            row.deleteLater()
        _track, clip = self.target()
        for index, (key, item) in enumerate(applied.items()):
            row = self.anim_rows.get(key)
            if row is None:
                row = self.anim_rows[key] = TextAnimRow(self.anim_box, key, item['name'], [(tr(label), value) for label, value in EASES if value != 'hold'])
                row.start_clicked.connect(lambda key: self._anim_times(key, start=self.source_ms()))
                row.end_clicked.connect(lambda key: self._anim_times(key, end=self.source_ms()))
                row.ease_chosen.connect(lambda key, curve: self._anim_times(key, curve=curve))
                row.removed.connect(lambda key: self._edited(lambda layer: tp.remove_anim(layer, *self._anim_key(key)), '取消动画'))
            self.anim_stack.insertWidget(index, row)
            times = [source_to_project(clip, item['preset'][side]) for side in ('start', 'end')]
            times = [item['preset'][side] if at is None else at for at, side in zip(times, ('start', 'end'))]
            loop = item['preset']['kind'] in tp.LOOPS
            row.show_anim(tr('一直动') if loop else self.clock(int(times[0])), self.clock(int(times[1])), item['preset']['curve'])
            for widget in (row.arrow, row.end, row.ease):
                widget.setVisible(not loop)
            row.start.setEnabled(not loop)
            row.setEnabled(usable)
            row.show()
        self.anim_box.setVisible(bool(applied))

    @staticmethod
    def clock(ms):
        return f'{ms // 60000}:{ms % 60000 / 1000:04.1f}'

    # ---------------------------------------------------------------- the editor tells
    def editing_changed(self):
        self.put()
        self._show_style()
