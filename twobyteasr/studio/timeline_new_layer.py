"""「图层」 on the timeline bar: 文字, 形状 and 画笔 with a button each, every kind of new layer behind the last one.

2026-12-12 (user): making a layer took the way through the media pool's menu. The bar only asks; the layer is made by
the media pool (``StudioMediaPoolPanel._generate``), so undo, track and place are the same from both. On a narrow
window the three buttons go first (``studio_toolbar_layout``), what they do stays behind 「图层」.
"""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt

from ..design.studio_theme import create_studio_menu
from ..design.tool_menu import set_click_menu, set_hold_menu
from ..design.themed_icons import install_themed_icon
from ..i18n import bind_text, tr

SHAPES = (('fa5s.square', '矩形', 'rect'), ('fa5s.circle', '椭圆', 'ellipse'),
          ('fa5s.draw-polygon', '多边形', 'polygon'), ('fa5s.star', '多角星', 'star'),
          ('fa5s.pen-nib', '钢笔路径（空白）', 'path'))


def make(page, kind, **how):
    """A new layer of ``kind`` at the playhead, chosen and ready to be worked on."""
    panel = getattr(page, 'media_pool_panel', None)
    if panel is None or page.project is None:
        page._show_studio_hint(tr('请先打开字幕工程。'))
        return
    if kind == 'paint':
        from ..playback import paint_store
        if not paint_store.available():
            page._show_studio_hint(tr('缺少动效内核，画笔图层画不出来；请安装完整版本'))
            return
    panel._generate(kind, **how)


def _select_shape(page, shape):
    button = page.new_shape_button
    button.shape = shape
    icon, label, _ = next(item for item in SHAPES if item[2] == shape)
    install_themed_icon(button, icon)
    bind_text(button, '形状图层 · {shape} · 单击新建，长按选择，Alt + 单击切换',
              shape=tr(label), property='toolTip')


def _new_shape(page, shape):
    _select_shape(page, shape)
    make(page, 'shape', shape=shape)


def _shape_button(page):
    button = page.new_shape_button = page._tool_button('fa5s.square', '形状图层', None)
    menu = create_studio_menu(button)

    def prepare():
        menu.clear()
        _fill_shapes(page, menu)

    def cycle():
        index = next(i for i, item in enumerate(SHAPES) if item[2] == button.shape)
        _select_shape(page, SHAPES[(index + 1) % len(SHAPES)][2])

    _select_shape(page, 'rect')
    set_hold_menu(button, menu, prepare, lambda: make(page, 'shape', shape=button.shape), cycle)


def _fill_shapes(page, menu):
    from .studio_widgets import _icon
    for icon, label, shape in SHAPES:
        menu.addAction(_icon(icon), tr(label), lambda shape=shape: _new_shape(page, shape))


def _fill_all(page, menu):
    from . import puppet_entry
    from .studio_widgets import _icon
    menu.addAction(_icon('fa5s.font'), tr('文字图层'), lambda: make(page, 'text'))
    menu.addAction(_icon('fa5s.paint-brush'), tr('画笔图层'), lambda: make(page, 'paint'))
    menu.addSeparator()
    _fill_shapes(page, menu)
    menu.addSeparator()
    menu.addAction(_icon('fa5s.layer-group'), tr('调整图层'), lambda: make(page, 'adjustment'))
    menu.addAction(_icon('fa5s.fill-drip'), tr('色块…'), lambda: make(page, 'matte'))
    menu.addAction(_icon('fa5s.adjust'), tr('渐变…'), lambda: make(page, 'matte', gradient=True))
    if puppet_entry.entry_visible():
        from . import puppet_toolbar
        puppet_toolbar.fill(page, menu)


def _with_menu(button, fill):
    menu = create_studio_menu(button)

    def prepare():
        menu.clear()
        fill(menu)
    set_click_menu(button, menu, prepare)
    return button


def build(page) -> list:
    """The buttons, the first of the group first; they are also ``page.new_text_button`` and so on."""
    page.new_text_button = page._tool_button('fa5s.font', '文字图层 · 在播放头新建，直接在画面上打字', lambda: make(page, 'text'))
    _shape_button(page)
    page.new_paint_button = page._tool_button('fa5s.paint-brush', '画笔图层 · 在播放头新建，直接在画面上画', lambda: make(page, 'paint'))
    page.new_layer_button = _with_menu(page._tool_button('fa5s.plus', '新建图层 · 文字、形状、画笔、调整图层、色块和渐变', None),
                                       lambda menu: _fill_all(page, menu))
    bind_text(page.new_layer_button, '图层')
    page.new_layer_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    page.new_layer_button.setIconSize(QSize(12, 12))
    from . import puppet_entry
    quick = [page.new_text_button, page.new_shape_button, page.new_paint_button]
    if puppet_entry.entry_visible():
        from . import puppet_toolbar
        page.puppet_tool_button = puppet_toolbar.build(page)
        quick.append(page.puppet_tool_button)
    return [*quick, page.new_layer_button]


QUICK = -1                               # of ``build``: these fold on a narrow window
