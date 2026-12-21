"""What the menus of the 2026-12-20 timeline bar hold: 「更多」, 「显示」, 「音频处理」, the picture's 「截图」 and 「…」.

User (toolbar layout 甲): the bar keeps what is used all the time; the rest is one or two clicks away. Nothing here
does the work itself: every entry clicks or toggles the control that always did it, which stays on the page (hidden),
so shortcuts, undo and what other modules call are the same as before.
"""
from __future__ import annotations

from ..i18n import tr


def cue_header(page) -> str:
    """「当前字幕 #5」 over the single-subtitle commands: the number the bar's pill used to show."""
    badge = getattr(page, 'cue_capsule_badge', None)
    return str(tr('当前字幕 {number}', number=badge.text() if badge is not None else '#—'))


def add_cue_jumps(page, menu) -> None:
    """跳到当前字幕起点 / 终点 after the edits: their buttons left the bar, Alt+J goes on working."""
    for name in ('cue_start_button', 'cue_end_button'):
        button = getattr(page, name, None)
        if button is None:
            continue
        action = menu.addAction(button.icon(), button.toolTip())
        action.setEnabled(button.isEnabled())
        action.triggered.connect(lambda _checked=False, button=button: button.click())


def _mirror(menu, switch, label):
    """A check mark that shows ``switch`` and sets it."""
    action = menu.addAction(str(tr(label)))
    action.setCheckable(True)
    action.setChecked(switch.isChecked())
    action.setEnabled(switch.isEnabled())
    action.setToolTip(switch.toolTip())
    action.toggled.connect(switch.setChecked)
    return action


# (the page's switch, what the menu calls it): how the timeline looks, then how it follows and snaps.
SHOWN = (('waveform_toggle', '波形'), ('filmstrip_toggle', '缩略图'), ('spectrogram_toggle', '频谱'),
         ('word_times_toggle', '词时码'), ('uncertain_edges_toggle', '待核时码'), ('sound_event_toggle', '声音事件'))
FOLLOWS = (('selection_center_toggle', '播放头持续居中'), ('follow_playhead_toggle', '跟随播放头'),
           ('snap_toggle', '自动吸附'), ('precise_timing_toggle', '精细打轴'))


def fill_display_menu(page, menu) -> None:
    """「显示」: the display switches that stood on the bar as icons, then 次要角色."""
    from ..design.rich_menu import add_header
    menu.clear()
    add_header(menu, tr('时间轴上显示'))
    for name, label in SHOWN:
        switch = getattr(page, name, None)
        if switch is not None:
            _mirror(menu, switch, label)
    events = getattr(page, 'sound_event_toggle', None)
    if events is not None and events.menu() is not None:
        menu.addActions(events.menu().actions())                 # 编辑声音事件…
    menu.addSeparator()
    add_header(menu, tr('播放头与吸附'))
    for name, label in FOLLOWS:
        switch = getattr(page, name, None)
        if switch is not None:
            _mirror(menu, switch, label)
    menu.addSeparator()
    add_header(menu, tr('次要角色'))
    if getattr(page, 'project', None) is None:
        menu.addAction(tr('没有次要角色分组')).setEnabled(False)
        return
    from .studio_speaker_roles import group_actions
    group_actions(page, menu)
    roles = getattr(page, 'secondary_group_button', None)
    if roles is not None and roles.menu() is not None:
        each = roles.menu()                                       # fills itself when it opens (set_click_menu)
        each.setTitle(tr('展开、收起和每个角色的显示'))
        menu.addMenu(each)


def loudness_words(page) -> str:
    """「现在 −14.2 LUFS」 when a measurement still holds, else nothing."""
    button = getattr(page, 'project_loudness_button', None)
    readout = getattr(button, 'readout', None)
    if not readout:
        return ''
    return str(tr('现在 {value} LUFS', value=f'{readout[0]:.1f}'.replace('-', '−')))


def fill_audio_menu(page, menu) -> None:
    """「音频处理」 on the title bar: the project's loudness and the three sound tools that hung on its button."""
    from .studio_widgets import _icon
    menu.clear()

    def loudness():
        from .project_loudness_panel import show_project_loudness
        show_project_loudness(page)

    def split(tab):
        from .vocal_separation_ui import open_panel
        open_panel(page, tab)

    def dub():
        from .dubbing_ui import open_dubbing
        open_dubbing(page)

    words = loudness_words(page)
    first = menu.addAction(_icon('fa5s.tachometer-alt'), str(tr('工程音量 / 响度…')) + (f'\t{words}' if words else ''), loudness)
    first.setToolTip(tr('把整部片调到平台建议的响度'))
    menu.addSeparator()
    menu.addAction(_icon('fa5s.microphone-alt'), tr('人声分离…'), lambda: split(0))
    menu.addAction(_icon('fa5s.music'), tr('BGM 自动闪避与关键帧…'), lambda: split(1))
    menu.addSeparator()
    menu.addAction(_icon('fa5s.comment-dots'), tr('AI 配音…'), dub)
    menu.setToolTipsVisible(True)


def fill_capture_menu(page, menu) -> None:
    """「截图」 under the picture: 保存当前帧 with its choices, then the three ways to make a cover."""
    from ..design.rich_menu import add_header
    from .studio_widgets import _icon
    menu.clear()
    frame, cover = getattr(page, 'save_frame_button', None), getattr(page, 'make_cover_button', None)
    if frame is not None:
        from .shortcut_registry import display, key_for
        bound = key_for('save_current_frame')
        key = display(bound) if bound else ''
        save = menu.addAction(_icon('fa5s.camera'), str(tr('保存当前帧')) + (f'\t{key}' if key else ''), frame.click)
        save.setToolTip(frame.toolTip())
        if frame.menu() is not None:
            menu.addActions(frame.menu().actions())
    if cover is not None and cover.menu() is not None:
        menu.addSeparator()
        add_header(menu, tr('制作封面'))
        menu.addActions(cover.menu().actions())
    menu.setToolTipsVisible(True)


VIEW_COUNTS = ((1, '只看摄像机画面'), (2, '两个视图：摄像机和顶视图'), (4, '四个视图：摄像机、顶视图、前视图、自定义视图'))


def fill_picture_menu(page, menu) -> None:
    """「…」 under the picture, in a column too narrow for the three side by side: 标尺 and 截图 as submenus (their
    own menus), then how many 3D views."""
    from ..design.rich_menu import add_header
    menu.clear()
    rulers = getattr(getattr(page, 'canvas_guides', None), 'menu', None)
    if rulers is not None:
        rulers.setTitle(tr('标尺与参考线'))
        menu.addMenu(rulers)
    capture = getattr(page, 'capture_menu_button', None)
    if capture is not None and capture.menu() is not None:
        capture.menu().setTitle(tr('截图'))
        menu.addMenu(capture.menu())
    grid = getattr(page, 'space_views', None)
    if grid is not None:
        menu.addSeparator()
        add_header(menu, tr('3D 视图'))
        for count, label in VIEW_COUNTS:
            action = menu.addAction(str(tr(label)))
            action.setCheckable(True)
            action.setChecked(grid.count == count)
            action.triggered.connect(lambda _checked=False, count=count: grid.set_count(count))
