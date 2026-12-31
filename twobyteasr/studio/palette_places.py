"""The pages, cards and windows of the workbench that 万能秒搜 can open (2026-12-16).

Commands with a shortcut come from ``shortcut_registry``; these are the rest. Opening one changes nothing in the
project, except the 新建 ones, which make a layer the way the timeline's 「图层」 button does.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QPoint, QTimer
from PySide6.QtWidgets import QScrollArea

from .studio_context_tabs import CONTEXT_TAB_IDS
from .tool_panel_pages import PAGE_TITLES, RETIRED_PAGES, WITHDRAWN_PAGES


@dataclass(frozen=True)
class Place:
    id: str
    title: str
    note: str
    icon: str
    open: Callable


def _card(page, card):
    """Unfold a card of the 视频 page and bring its title to the top."""
    if card is None:
        return
    card.set_expanded(True)
    area = card.parentWidget()
    while area is not None and not isinstance(area, QScrollArea):
        area = area.parentWidget()

    def to_top():
        inner = area.widget()
        if inner is not None and inner.isAncestorOf(card):
            area.verticalScrollBar().setValue(max(0, card.mapTo(inner, QPoint(0, 0)).y() - 6))
    if area is not None:
        QTimer.singleShot(0, to_top)


def _video_card(page, find, *, clip=False):
    """``clip``: the card belongs to a video clip; without one selected, the film at the playhead is."""
    from .tool_panel_pages import show_tool_panel
    said = _film_at_playhead(page) if clip and not page.timeline.selected_video_clip_id else ''
    show_tool_panel(page, 'video')
    _card(page, find(page))
    if said:
        page._show_studio_hint(said)


def _film_at_playhead(page):
    """Selects what the colour page would grade and answers what to tell the user."""
    from ..i18n import tr
    from .color_grading_ui import color_target
    try:
        track, clip = color_target(page)
    except ValueError:
        return str(tr('播放头处没有视频：先在时间轴上点一个视频片段'))
    page.timeline.selected_segment_ids = {clip.id}
    page.timeline.video_clip_selected.emit(track.id, clip.id)       # a caption gives the 视频 page back with it
    page.timeline.update()
    name = next((asset.display_name for asset in page.project.media_pool if asset.asset_id == clip.asset_id), track.name)
    return str(tr('没有选中视频，现在打开的是播放头处的「{name}」', name=name))


def open_clip_retime(page):
    """Reveal the inspector without replacing the user's selection by the playhead."""
    from ..i18n import tr
    from .tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'video')
    card = page.clip_speed_card
    page._sync_video_tab_selection()
    _card(page, card)
    card.refresh()
    t = page.timeline
    if not (t.selected_segment_ids or t.selected_video_clip_id or t.selected_audio_clip_ids):
        page._show_studio_hint(str(tr('请在时间轴选择视频或音频片段，再调整片段速度与音高。')))


def _green_screen(page):
    _video_card(page, lambda page: getattr(page, 'video_chroma_card', None), clip=True)


def _transform(page):
    _video_card(page, lambda page: getattr(page, 'video_motion_card', None))


def _crop(page):
    _video_card(page, lambda page: getattr(getattr(page, 'layer_cards', None), 'crop_card', None), clip=True)


def _page(page_id):
    def show(page):
        from .tool_panel_pages import show_tool_panel
        show_tool_panel(page, page_id)
    return show


def _motion(index):
    def show(page):
        from .tool_panel_pages import show_effects_library, show_tool_panel
        if index:
            show_effects_library(page, ('effect', 'transition')[index - 1])
        else:
            show_tool_panel(page, 'motion')
            page.motion_page.show_segment(0)
    return show


def _call(module, name, *args, **how):
    """``name(page, ...)`` of a module of this package, imported when it is first asked for."""
    def run(page):
        from importlib import import_module
        getattr(import_module('.' + module, __package__), name)(page, *args, **how)
    return run


def _picture_tools(page):
    QTimer.singleShot(0, page, lambda: page.picture_bar_layout.show_tools())        # once the search is gone


PAGE_NOTES = {'ai': 'AI 按画面和台词设计字幕', 'style': '字幕的字体、颜色、描边和位置', 'motion': '字幕动效、画面效果和过渡',
              'video': '变换、裁剪、蒙版、绿幕抠像', 'highlight': '剪掉停顿和废话，找精彩片段', 'media': '工程里的媒体',
              'library': '本机的素材文件夹', 'color': '基础校正、色轮、曲线、HSL 和 LUT'}
PAGE_TILES = {'ai': 'fa5s.magic', 'style': 'fa5s.font', 'motion': 'fa5s.film', 'video': 'fa5s.video', 'highlight': 'fa5s.cut',
              'media': 'fa5s.photo-video', 'library': 'fa5s.folder-open', 'color': 'fa5s.adjust'}

PLACES: tuple[Place, ...] = (
    Place('shot_review', '镜头检测', '查找切镜、黑场、闪帧和剪点残帧', 'fa5s.film', _call('shot_review_ui', 'open_shot_review')),
    *(Place('page:' + item, PAGE_TITLES[item], PAGE_NOTES.get(item, ''), PAGE_TILES.get(item, 'fa5s.columns'), _page(item))
      for item in CONTEXT_TAB_IDS if item not in RETIRED_PAGES | WITHDRAWN_PAGES),
    Place('green_screen', '绿幕抠像', '把绿色或蓝色背景变透明 · 视频页', 'fa5s.eraser', _green_screen),
    Place('mask', '对象蒙版', '框出对象来打码、模糊或压字 · 视频页', 'fa5s.mask', _page('mask')),
    Place('clip_retime', '片段变速与音高', '改变选中片段和成片的时长或音高 · 视频页', 'fa5s.tachometer-alt', open_clip_retime),
    Place('transform', '变换', '位置、缩放、旋转、不透明度 · 视频页', 'fa5s.arrows-alt', _transform),
    Place('crop', '裁剪', '裁掉画面的边 · 视频页', 'fa5s.crop-alt', _crop),
    Place('keyframes', '蒙版与效果关键帧', '视频页', 'fa5s.key', _page('keyframes')),
    Place('captions_motion', '字幕动效', '动效页', 'fa5s.closed-captioning', _motion(0)),
    Place('effects', '画面效果', '动效页', 'fa5s.magic', _motion(1)),
    Place('transitions', '过渡', '动效页', 'fa5s.random', _motion(2)),
    Place('picture_tools', '画面工具', '画质、播放音量、标尺、3D 视图、截图，也可以换位置', 'fa5s.image', _picture_tools),
    Place('looks', 'Looks 工作室', '给选中的片段调一套风格', 'fa5s.palette', _call('looks_studio_dialog', 'open_looks_studio')),
    Place('background', '画布背景', '画面没铺满时后面放什么', 'fa5s.image', _call('canvas_background_ui', 'open_canvas_background')),
    Place('loudness', '工程音量 / 响度', '把整部片调到平台建议的响度', 'fa5s.volume-up', _call('project_loudness_panel', 'show_project_loudness')),
    Place('vocals', '人声分离', '人声和背景声分成两条音轨', 'fa5s.microphone', _call('vocal_separation_ui', 'open_panel', 0)),
    Place('mix_quality', '混音检查', '查找人声被盖住、削波和静音，试听后采用智能混音', 'fa5s.headphones', _call('vocal_separation_ui', 'open_panel', 2)),
    Place('ducking', 'BGM 自动闪避与关键帧', '有人说话时自动压低音乐', 'fa5s.music', _call('vocal_separation_ui', 'open_panel', 1)),
    Place('dubbing', 'AI 配音', '把字幕读出来', 'fa5s.headphones', _call('dubbing_ui', 'open_dubbing')),
    Place('onscreen_text', '画面文字（花字）', '识别画面里已有的字', 'fa5s.font', _call('onscreen_text_ui', 'open_onscreen_text')),
    Place('karaoke', 'K 轴编辑', '逐字对上歌声', 'fa5s.music', _call('karaoke_editor_ui', 'open_karaoke_editor')),
    Place('plugins', '插件中心', '导入和管理插件', 'fa5s.puzzle-piece', _call('plugin_manager_ui', 'open_plugins')),
    Place('subtitle_sync', '字幕时间同步', '整体平移或按参考对齐', 'fa5s.clock', _call('subtitle_sync_ui', 'open_subtitle_sync')),
    Place('subtitle_diff', '与外部字幕比较', '挑一份字幕文件来对照', 'fa5s.columns', _call('subtitle_diff_ui', 'open_subtitle_diff')),
    Place('punctuation', '字幕标点', '画面和导出里标点怎么显示', 'fa5s.quote-right', _call('studio_punctuation', 'open_style_dialog')),
    Place('new_text', '新建文字图层', '在播放头处，直接在画面上打字', 'fa5s.font', _call('timeline_new_layer', 'make', 'text')),
    Place('new_shape', '新建形状图层', '在播放头处', 'fa5s.shapes', _call('timeline_new_layer', 'make', 'shape')),
    Place('new_paint', '新建画笔图层', '在播放头处，直接在画面上画', 'fa5s.paint-brush', _call('timeline_new_layer', 'make', 'paint')),
    Place('new_adjustment', '新建调整图层', '效果和调色作用于下面所有画面', 'fa5s.layer-group', _call('timeline_new_layer', 'make', 'adjustment')),
    Place('new_matte', '新建色块', '挑一个颜色', 'fa5s.fill-drip', _call('timeline_new_layer', 'make', 'matte')),
    Place('new_gradient', '新建渐变', '挑两个颜色', 'fa5s.adjust', _call('timeline_new_layer', 'make', 'matte', gradient=True)),
    Place('new_camera', '新建摄像机', '让 3D 图层有透视', 'fa5s.video', _call('space_ui', 'new_camera')),
)
