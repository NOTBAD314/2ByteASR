"""The timeline toolbar in one row of three parts (2026-12-20, the user picked layout 甲 of three drafts).

Left: 「工具」 (选择, 向前选, 剃刀, 合并, 蒙版; the tool in use is filled with the accent), 「新增」 with words
(字幕, 文字, 形状, 画笔, 木偶, 图层) and 「更多」. Middle: playback, the time, the speed. Right: 居中, 缩放 and 「显示」.
Every group stands in one capsule: a fine edge with a darker lower lip (``design.tray_colours``).

What else stood on the bar moved to where it is used, each still one or two clicks away:
 - 预览画质, 播放音量, 标尺, 3D 视图, 保存当前帧 / 制作封面: the bar under the picture (``preview_foot_bar``);
 - 工程音量 / 响度, 人声分离, BGM 自动闪避与关键帧, AI 配音: 「音频处理」 on the title bar;
 - the 当前字幕 number, 波纹向前 / 向后合并, 删除当前字幕, 字幕起点 / 终点: 「更多」;
 - the display switches and 次要角色: 「显示」 (``toolbar_more_menu``).
The buttons that left are still ``page.<name>``, hidden: their shortcuts, tooltips and callers work as before.

A window too narrow for all of it gives way in the order of ``STEPS``, each step only when the ones before it were
not enough: the three group captions go, the zoom slider gets shorter, the words of 更多 / 居中 / 适应窗口 / 显示
become icons, the words of 「新增」 become icons (the user asked for those words, so they stay longest), and last
文字 / 形状 / 画笔 / 木偶 fold behind 「图层」, whose menu makes all of them. In the real window that is: everything
from 1755 px, all the words down to 1585, the 「新增」 words down to 1426, every button down to 1261. Narrower than
1117 the row wraps by whole groups as it always did; nothing overlaps or is cut.

2026-12-23: the user may put 预览画质 and 播放音量 into the playback capsule (``picture_bar_layout``). They then give way
too, in ``PICTURE_STEPS``: the volume slider gets shorter after the zoom slider, 画质 goes behind the capsule's 「画面工具」 before
the words of 「新增」 become icons, and 音量, which is used all the time, after them. Playing, the time, the speed and the
tools never go.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QToolButton

from ..i18n import bind_text

ROLES = ('editing', 'layers', 'more', 'transport', 'navigation', 'view', 'display')
STEPS = ('captions', 'slider', 'side-words', 'new-words', 'new-quick')
PICTURE_STEPS = ('captions', 'slider', 'volume', 'side-words', 'quality-away', 'new-words', 'volume-away', 'new-quick')
SLIDER_WIDE, SLIDER_NARROW = 84, 48
VOLUME_WIDE, VOLUME_NARROW = 72, 48
SLACK = 2                                # px the row keeps free, so a rounding never wraps it
CAPSULE = 42                             # a group: 32 px of controls, 3 px of air, the edge and the lip
SQUARE = 34                              # an icon button: 1 px edge, 8 px of air, a 16 px icon, on both sides
PAD, CARET_PAD = 8, 20                   # the sheet's side padding of a bar button; its right padding with a caret
_TEXT, _ICON = Qt.ToolButtonStyle.ToolButtonTextBesideIcon, Qt.ToolButtonStyle.ToolButtonIconOnly


def _caret(colour: str) -> str:
    from ..design.soft_qss import qss_svg
    return qss_svg('bar-caret', '<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 16 16">'
                                f'<path d="M3 5.5 L8 11 L13 5.5 Z" fill="{colour}"/></svg>')


def bar_qss(theme=None) -> str:
    """The bar's own sheet: capsules, flat buttons in them, the tool in use and the play button in the accent.

    Every rule names the bar's own controls (``>``): a button's menu is its child too and keeps the page's look."""
    from ..design.tray_colours import tray_colours
    from ..design.ui_theme import blend_hex, theme_definition
    if theme is None:
        from ..design.theme_manager import theme_key
        theme = theme_definition(theme_key())
    c = tray_colours(theme)
    hover, pressed = blend_hex(c.capsule, c.ink, 0.08), blend_hex(c.capsule, c.ink, 0.15)
    knob = '#ffffff' if c.light else blend_hex(c.ink, c.window, 0.08)
    caret = _caret(c.ink_mute)
    from .preview_foot_bar import foot_colours, slider_rules
    bar = 'QWidget#studioTimelineCommandBar'
    inside = f'{bar} > QWidget'
    tool, combo, zoom = f'{inside} > QToolButton#studioTool', f'{inside} > QComboBox', f'{inside} > QSlider#timelineZoomSlider'
    timecode = f'{inside} > QLineEdit#timelineTimecodeInput'
    groups = ',\n'.join(f'{bar} > QWidget[commandGroup="{role}"]' for role in ROLES)
    return f"""
{bar} {{ background: {theme.shell}; border: 0; border-top: 1px solid {c.tray_line}; border-bottom: 1px solid {c.tray_line}; }}
{groups} {{
    background: {c.capsule}; border: 1px solid {c.capsule_line}; border-bottom: 3px solid {c.lip}; border-radius: 13px; }}
{inside} > QLabel#timelineGroupCaption {{ background: transparent; border: 0; color: {c.ink_mute};
    font-size: 12px; font-weight: 800; padding: 0 5px 0 7px; }}
{inside} > QFrame#timelineBarRule {{ background: {c.capsule_line}; border: 0; margin: 0 4px;
    min-width: 1px; max-width: 1px; min-height: 20px; max-height: 20px; }}
{tool} {{ background: transparent; color: {c.ink}; border: 1px solid transparent; border-bottom: 2px solid transparent;
    border-radius: 10px; min-width: 14px; min-height: 29px; max-height: 29px; padding: 0 {PAD}px;
    font-size: 13px; font-weight: 800; }}
{tool}:hover {{ background: {hover}; border-color: transparent; }}
{tool}:pressed {{ background: {pressed}; border-color: transparent; }}
{tool}:checked {{ background: {c.accent}; color: {c.on_accent}; border-color: {c.accent}; border-bottom-color: {c.accent_deep}; }}
{tool}:checked:hover {{ background: {theme.accent_hover}; }}
{tool}:disabled {{ background: transparent; color: {theme.disabled}; border-color: transparent; }}
{tool}[barMenu="true"] {{ padding-right: {CARET_PAD}px; }}
{tool}[barMenu="true"]::menu-indicator {{ image: url({caret}); subcontrol-origin: padding;
    subcontrol-position: right center; right: 7px; width: 9px; height: 9px; }}
{tool}[barToggle="true"] {{ background: {c.button}; border: 1px solid {c.button_line}; border-bottom: 2px solid {c.button_line};
    border-radius: 9px; min-height: 27px; max-height: 27px; }}
{tool}[barToggle="true"]:hover {{ background: {hover}; border-color: {c.button_line}; }}
{tool}[barToggle="true"]:checked {{ background: {c.accent}; color: {c.on_accent}; border-color: {c.accent_deep}; }}
{tool}[barToggle="true"]:checked:hover {{ background: {theme.accent_hover}; border-color: {c.accent_deep}; }}
{tool}[transportRole="play"] {{ background: {c.accent}; color: {c.on_accent}; border: 0; border-bottom: 2px solid {c.accent_deep};
    border-radius: 15px; padding: 0; min-width: 38px; max-width: 38px; min-height: 30px; max-height: 30px; }}
{tool}[transportRole="play"]:hover {{ background: {theme.accent_hover}; border-color: {c.accent_deep}; }}
{tool}[transportRole="play"]:pressed {{ background: {theme.accent_pressed}; border-color: {c.accent_deep}; }}
{timecode} {{ background: {theme.input_surface}; color: {c.ink}; border: 1px solid {c.button_line};
    border-radius: 9px; min-height: 28px; max-height: 28px; padding: 0 8px; font-size: 15px; font-weight: 600; }}
{timecode}:hover {{ background: {theme.input_surface}; border-color: {theme.focus}; }}
{timecode}:focus {{ background: {theme.input_surface}; border-color: {c.accent}; }}
{inside} > QLabel#timelineDuration {{ background: transparent; border: 0; color: {c.ink_mute}; padding: 0 4px 0 4px; }}
{combo} {{ background: {c.button}; color: {c.ink}; border: 1px solid {c.button_line}; border-radius: 9px;
    min-height: 28px; max-height: 28px; padding: 0 2px 0 9px; font-size: 13px; font-weight: 600; }}
{combo}:hover {{ background: {hover}; border-color: {c.button_line}; }}
{combo}:focus {{ background: {c.button}; border-color: {c.accent}; }}
{combo}::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 16px; height: 16px;
    margin-right: 5px; border: 0; border-radius: 0; background: transparent; }}
{combo}::drop-down:hover {{ background: transparent; }}
{combo}::down-arrow, {combo}::down-arrow:on {{ image: url({caret}); width: 9px; height: 9px; }}
{zoom} {{ min-height: 20px; }}
{zoom}::groove:horizontal {{ height: 6px; border: 0; border-radius: 3px; background: {c.track}; }}
{zoom}::sub-page:horizontal {{ height: 6px; border-radius: 3px; background: {c.track}; }}
{zoom}::add-page:horizontal {{ height: 6px; border-radius: 3px; background: {c.track}; }}
{zoom}::handle:horizontal {{ image: none; width: 12px; height: 12px; margin: -6px 0;
    border-radius: 9px; background: {knob}; border: 3px solid {c.accent}; }}
{zoom}::handle:horizontal:hover {{ border-color: {theme.accent_hover}; }}
{zoom}:disabled::handle:horizontal {{ border-color: {theme.disabled}; }}
{inside} > QLabel#pictureVolumeGlyph {{ background: transparent; border: 0; }}
{slider_rules(f'{inside} > QSlider[pictureVolume="true"]', foot_colours(theme)).strip()}
"""


def button_width(button: QToolButton, words: bool) -> int:
    """How wide a bar button is with its words, or as the icon alone. The bar sets these widths itself: Qt's own
    hint adds two spaces after the words, which reads as a lopsided button, and the row is planned with the same
    numbers it is laid out with."""
    extra = CARET_PAD - PAD if button.property('barMenu') else 0
    if not words or not button.text() or button.icon().isNull():
        return SQUARE + extra
    button.ensurePolished()
    return 2 + PAD + button.iconSize().width() + 4 + button.fontMetrics().horizontalAdvance(button.text()) + 3 + PAD + extra


def _hint(widget) -> int:
    return widget.sizeHint().expandedTo(widget.minimumSizeHint()).expandedTo(widget.minimumSize()).boundedTo(
        widget.maximumSize()).width()


class BarFit(QObject):
    """Which of ``STEPS`` a bar of some width needs, worked out from the controls' own sizes (never from what is
    folded now, so the answer cannot swing), and the controls put that way."""

    def __init__(self, bar, flow, groups, *, captions, new_words, side_words, slider, quick, worded=()):
        super().__init__(bar)
        self.bar, self.flow, self.groups, self.slider = bar, flow, list(groups), slider
        # step -> (what it does, to which controls)
        self.steps = (('hide', tuple(captions)), ('narrow', (slider,) if slider is not None else ()),
                      ('icon', tuple(side_words)), ('icon', tuple(new_words)), ('hide', tuple(quick)))
        self.worded = {*new_words, *side_words, *worded}      # the bar sets these buttons' widths
        self.hides = {*captions, *quick}
        self.sliders = {slider: (SLIDER_WIDE, SLIDER_NARROW)} if slider is not None else {}
        self._own = self.steps, set(self.hides), dict(self.sliders)
        self.level = None
        self._sizes = {}
        self._states_of = None
        self.artwork = frozenset()
        self.mask_tool = None
        self.minimal = False
        bar.installEventFilter(self)

    def set_minimal(self, minimal):
        if self.minimal != minimal:
            self.settle(lambda: setattr(self, 'minimal', minimal))

    def mask_changed(self, _checked):
        if self.minimal:
            self.refit()

    def take_picture(self, quality=None, volume=None, glyph=None) -> None:
        """The picture's controls joined the playback capsule (``PICTURE_STEPS``), or left it again (no arguments)."""
        steps, hides, sliders = self._own
        self.steps, self.hides, self.sliders = steps, set(hides), dict(sliders)
        if volume is not None:
            captions, zoom, side, new, quick = steps
            sound = tuple(widget for widget in (glyph, volume) if widget is not None)
            self.steps = (captions, zoom, ('narrow', (volume,)), side, ('hide', (quality,) if quality is not None else ()),
                          new, ('hide', sound), quick)
            self.hides.update(sound if quality is None else (quality, *sound))
            self.sliders[volume] = (VOLUME_WIDE, VOLUME_NARROW)

    # ------------------------------------------------------------------ measuring
    def _state(self, widget, level) -> str:
        # Drawing can still own the canvas. Keep its checked tool visible
        # until the user leaves it, without cancelling work or tracking.
        if self.minimal and widget in self.artwork and not (widget is self.mask_tool and widget.isChecked()):
            return 'hide'
        if self._states_of is not self.steps:           # every control's answer at every level, once per set of steps
            self._states_of, self._states = self.steps, {}
            for each in {widget for _, widgets in self.steps for widget in widgets}:
                row, found = [''], ''
                for kind, widgets in self.steps:
                    if each in widgets and found != 'hide':
                        found = kind
                    row.append(found)
                self._states[each] = row
        row = self._states.get(widget)
        return row[level] if row else ''

    def _width(self, widget, level):
        state = self._state(widget, level)
        if state == 'hide':
            return None
        if widget in self.sliders:
            return self.sliders[widget][state == 'narrow']
        if widget in self.worded:
            key = (id(widget), state != 'icon', widget.text(), widget.iconSize().width(), widget.font().key())
            width = self._sizes.get(key)
            if width is None:
                width = self._sizes[key] = button_width(widget, state != 'icon')
            return width
        if widget.isHidden() and widget not in self.hides and widget not in self.artwork:
            return None                                             # hidden for a reason of its own
        return _hint(widget)

    def group_width(self, group, level) -> int:
        inner = group.layout()
        widths = []
        for index in range(inner.count()):
            item = inner.itemAt(index)
            widget = item.widget()
            width = item.sizeHint().width() if widget is None else self._width(widget, level)
            if width is not None:
                widths.append(width)
        if not widths:
            return 0
        margins = inner.contentsMargins()
        return margins.left() + margins.right() + sum(widths) + inner.spacing() * (len(widths) - 1)

    def row_width(self, level) -> int:
        """The width one row of every group needs at ``level``."""
        widths = [width for width in (self.group_width(group, level) for group in self.groups if not group.isHidden())
                  if width]
        left, _top, right, _bottom = self.flow.getContentsMargins()
        return left + right + sum(widths) + self.flow.spacing() * max(0, len(widths) - 1)

    def level_for(self, width) -> int:
        # Measure each live control once per distinct state, not once per
        # folding level. LayoutRequest is also emitted during clip selection.
        # Keep this local so translated text, visibility and font changes
        # between requests cannot inherit obsolete widths.
        groups = []
        for group in self.groups:
            if group.isHidden():
                continue
            inner = group.layout()
            margins = inner.contentsMargins()
            items = []
            for i in range(inner.count()):
                item = inner.itemAt(i)
                widget = item.widget()
                items.append((widget, {'': item.sizeHint().width()} if widget is None else {}))
            groups.append((margins.left()+margins.right(), inner.spacing(), items))
        left, _, right, _ = self.flow.getContentsMargins()
        gap = self.flow.spacing()
        for level in range(len(self.steps) + 1):
            total = left + right
            shown = 0
            for padding, spacing, items in groups:
                count = size = 0
                for widget, widths in items:
                    state = self._state(widget, level) if widget is not None else ''
                    if state not in widths:
                        widths[state] = self._width(widget, level)
                    if widths[state] is not None:
                        size += widths[state]
                        count += 1
                if count:
                    total += padding + size + spacing * (count-1) + (gap if shown else 0)
                    shown += 1
            if total + SLACK <= width:
                return level
        return len(self.steps)

    # ------------------------------------------------------------------ applying
    def refit(self) -> None:
        """Put every control the way this width needs. Each change is made only where it differs, so calling it
        again (it is called on every layout request) changes nothing and ends there."""
        level = self.level = self.level_for(self.bar.width())
        for widget in {*self.worded, *self.hides, *self.sliders, *self.artwork}:
            state = self._state(widget, level)
            if (widget in self.hides or widget in self.artwork) and widget.isHidden() != (state == 'hide'):
                widget.setVisible(state != 'hide')
            if widget in self.worded and state != 'hide':
                style = _ICON if state == 'icon' else _TEXT
                if widget.toolButtonStyle() != style:
                    widget.setToolButtonStyle(style)
                wanted = self._width(widget, level)
                if wanted is not None and widget.maximumWidth() != wanted:
                    widget.setFixedWidth(wanted)
            if widget in self.sliders and state != 'hide':
                wanted = self.sliders[widget][state == 'narrow']
                if widget.maximumWidth() != wanted:
                    widget.setFixedWidth(wanted)

    def settle(self, change) -> None:
        """Make ``change`` to a control and give the row its final place in the same turn.

        Showing a control lays the bar out at once, with the widths from before ``refit``. The row wrapped for one
        paint, the timeline under it lost a row's height, and both were laid out and drawn again one turn later."""
        layouts = [group.layout() for group in self.groups] + [self.flow]
        for layout in layouts:
            layout.setEnabled(False)
        try:
            change()
            self.refit()
        finally:
            for layout in layouts:
                layout.setEnabled(True)
        for layout in layouts:
            layout.invalidate()
        for group in self.groups:
            group.updateGeometry()              # the row keeps each group's last size hint until it is told
        for layout in reversed(layouts):        # the row first, or a group squeezes its new controls into its old width
            layout.activate()
        host = self.bar.parentWidget()
        if host is not None and host.layout() is not None:
            host.layout().activate()

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        kind = event.type()
        if kind in (QEvent.Type.StyleChange, QEvent.Type.FontChange, QEvent.Type.LanguageChange):
            self._sizes.clear()
        if kind in (QEvent.Type.LayoutRequest, QEvent.Type.StyleChange, QEvent.Type.FontChange,
                    QEvent.Type.LanguageChange):
            self.refit()            # a control changed its size (a new language, 「已选 3 个片段」 showing)
        return False


def _caption(text: str) -> QLabel:
    label = QLabel()
    label.setObjectName('timelineGroupCaption')
    bind_text(label, text)
    return label


def _words(button, text, *, icon='', size=16, menu=False) -> None:
    from ..design.themed_icons import install_themed_icon
    if icon:
        install_themed_icon(button, icon)
    bind_text(button, text)
    button.setToolButtonStyle(_TEXT)
    button.setIconSize(QSize(size, size))
    if menu:
        button.setProperty('barMenu', True)


def _follow_checked(button) -> None:
    """The icon of the tool in use is drawn in the colour that reads on the accent."""
    from ..design.themed_icons import install_themed_icon

    def tint(checked):
        installed = button.property('_themed_icon')
        if installed:
            install_themed_icon(button, str(installed[0]), 'on_accent' if checked else 'primary')
    button.toggled.connect(tint)
    tint(button.isChecked())


def restyle(page) -> None:
    bar = getattr(page, '_timeline_command_bar', None)
    if bar is None:
        return
    sheet = bar_qss()
    if getattr(bar, '_bar_sheet', None) != sheet:
        bar._bar_sheet = sheet
        bar.setStyleSheet(sheet)
    placed = getattr(page, 'picture_bar_layout', None)
    if placed is not None:
        placed.refresh_look()


def arrange_steps(page, timeline_layout, flat, transport_start, view_start, new_layers, pace=None):
    """Put the controls built on ``flat`` in layout 甲 and group them (``build_steps`` yields from this)."""
    from ..design.themed_icons import install_themed_icon
    from .studio_toolbar_layout import install_command_groups

    def pause():
        if pace is not None:
            yield from pace.checkpoint()

    old = [flat.itemAt(index).widget() for index in range(flat.count())]
    while flat.count():
        flat.takeAt(0)
    tools = [page.selection_tool_button, page.track_forward_tool_button, page.razor_tool_button,
             page.merge_tool_button, page.object_mask_tool_button]
    transport = [widget for widget in old[old.index(transport_start):old.index(page.speed_box) + 1]
                 if widget is not None]
    captions = {role: _caption(text) for role, text in (('editing', '工具'), ('layers', '新增'), ('view', '缩放'))}
    rule = QFrame()
    rule.setObjectName('timelineBarRule')
    slider = page.timeline_zoom_slider
    order = [captions['editing'], *tools, page.clip_selection_count,
             captions['layers'], page.add_subtitle_button, *new_layers,
             page.cue_more_button,
             *transport,
             page.selection_center_toggle,
             captions['view'], page.timeline_zoom_out_button, slider, page.timeline_zoom_in_button, rule,
             page.timeline_fit_button,
             page.timeline_options_button]
    yield from pause()
    # What leaves the bar. The picture's controls go under the picture; the rest stays on the page, hidden.
    foot = getattr(page, 'preview_foot_bar', None)
    to_foot = [getattr(page, name, None) for name in ('preview_scale_box', 'volume_slider', 'ruler_button')] if foot else []
    volume = getattr(page, 'volume_slider', None)
    volume_icon = old[old.index(volume) - 1] if volume in old and old.index(volume) > 0 else None
    for widget in old:
        if widget is None or widget in order or widget in to_foot:
            continue
        widget.setParent(page)
        widget.hide()
        if widget is volume_icon and isinstance(widget, QLabel):
            widget.deleteLater()                                    # the bar under the picture draws its own
    if foot is not None:
        foot.fill()
    audio = getattr(page, 'audio_process_button', None)
    if audio is not None:
        # 工程音量 / 响度 is the first line of 「音频处理」 on the title bar; that button stands for the old one
        # (hidden above with its 人声分离 / BGM / AI 配音 menu), keeping ``readout`` and ``refresh``.
        page.project_loudness_button = audio
        page._refresh_loudness_button = audio.refresh
    yield from pause()
    for widget in order:
        flat.addWidget(widget)
    # Words. The icons are the draft's; 字幕 had only its key's letter before.
    _words(page.add_subtitle_button, '字幕', icon='fa5s.closed-captioning')
    quick = list(new_layers[:-1])
    names = {id(getattr(page, name, None)): text for name, text in (
        ('new_text_button', '文字'), ('new_shape_button', '形状'), ('new_paint_button', '画笔'),
        ('puppet_tool_button', '木偶'))}
    for button in quick:
        _words(button, names.get(id(button), ''))
    _words(new_layers[-1], '图层', size=12, menu=True)
    _words(page.cue_more_button, '更多', menu=True)
    _words(page.selection_center_toggle, '居中', icon='fa5s.crosshairs')
    page.selection_center_toggle.setProperty('barToggle', True)
    _words(page.timeline_fit_button, '适应窗口')
    _words(page.timeline_options_button, '显示', menu=True)
    yield from pause()
    for button, icon in ((page.timeline_zoom_out_button, 'fa5s.minus'), (page.timeline_zoom_in_button, 'fa5s.plus')):
        install_themed_icon(button, icon)
        button.setToolButtonStyle(_ICON)
        button.setIconSize(QSize(12, 12))
    for button in (*tools, *transport, page.timeline_zoom_out_button, page.timeline_zoom_in_button):
        if isinstance(button, QToolButton) and button.property('transportRole') != 'play':
            if button not in (page.timeline_zoom_out_button, page.timeline_zoom_in_button):
                button.setIconSize(QSize(16, 16))
            button.setFixedWidth(SQUARE)
    for button in (*tools, page.selection_center_toggle):
        _follow_checked(button)
    slider.setFixedWidth(SLIDER_WIDE)
    yield from pause()
    install_command_groups(page, timeline_layout, flat, transport_start, view_start, fold=(), gap=8, boundaries={
        captions['layers']: 'layers', page.cue_more_button: 'more', transport_start: 'transport',
        page.selection_center_toggle: 'navigation', captions['view']: 'view', page.timeline_options_button: 'display'})
    bar, flow = page._timeline_command_bar, page._timeline_command_layout
    bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    flow.setContentsMargins(10, 5, 10, 5)                           # 42 px capsules in a 52 px bar
    roles = [group.property('commandGroup') for group in page._timeline_group_widgets]
    for role, group in zip(roles, page._timeline_group_widgets):
        group.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        inner = group.layout()
        # 1 px edge and the 2 px lip under it are drawn inside the group: 32 px of controls, 3 px of air round them.
        inner.setContentsMargins(*((7, 4, 7, 6) if role == 'transport' else (4, 4, 4, 6)))
        inner.setSpacing(4 if role == 'transport' else 2)
        group.setFixedHeight(CAPSULE)
    flow.stretch_after = {roles.index('more')}                      # a wrapped row keeps tools left, the rest right
    flow.push_right = {roles.index('navigation')}
    yield from pause()
    restyle(page)
    bar.refresh_theme_palette = lambda: restyle(page)               # the theme manager calls it after a switch
    fit = page._timeline_bar_fit = BarFit(
        bar, flow, page._timeline_group_widgets, captions=captions.values(),
        new_words=[page.add_subtitle_button, *quick],
        side_words=[page.cue_more_button, page.selection_center_toggle, page.timeline_fit_button,
                    page.timeline_options_button],
        slider=slider, quick=quick, worded=[new_layers[-1]])
    bar._refit = fit.refit
    fit.artwork = frozenset((page.object_mask_tool_button, *new_layers))
    fit.mask_tool = page.object_mask_tool_button
    fit.mask_tool.toggled.connect(fit.mask_changed)
    page._timeline_bar_captions = captions
    yield from pause()
    from .picture_bar_layout import install
    install(page)
