"""The timeline toolbar in layout 甲 (2026-12-20, the user's pick of three drafts).

One row of three parts in capsules; what is about the picture stands under the picture, the sound tools are on the
title bar, the rest is in 「更多」 and 「显示」. Nothing that left became unreachable or changed what it does, and a
narrow window gives way in a fixed order without anything overlapping.
"""
import os
import re

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QToolButton, QVBoxLayout, QWidget

from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.studio import timeline_bar_jia as jia

ROLES = ['editing', 'layers', 'more', 'transport', 'navigation', 'view', 'display']


@pytest.fixture
def bare():
    """The workbench with no project: enough for where things are and how the bar fits."""
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        yield app, page
    finally:
        page.close_page(); page.close(); page.deleteLater(); app.processEvents()


@pytest.fixture(scope='module')
def looked_at():
    """The same workbench for the tests that only look at the bar: building it costs seconds."""
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        yield app, page
    finally:
        page.close_page(); page.close(); page.deleteLater(); app.processEvents()


def _open(tmp_path, monkeypatch):
    from tests.test_review_replay_and_window_bounds import _page
    return _page(tmp_path, monkeypatch, [StudioCue('a', 10000, 13000, '甲'), StudioCue('b', 14000, 16000, '乙')])


def _groups(page):
    return {group.property('commandGroup'): widgets
            for group, widgets in zip(page._timeline_group_widgets, page._timeline_command_groups)}


def _selectors(sheet):
    return [part.strip() for head in re.findall(r'(?m)^([^{}\n][^{}]*)\{', sheet) for part in head.split(',')]


def test_one_row_of_three_parts_each_group_in_the_same_capsule(looked_at):
    from twobyteasr.design.tray_colours import tray_colours
    from twobyteasr.design.ui_theme import theme_definition
    from twobyteasr.studio.preview_foot_bar import foot_qss
    app, page = looked_at
    bar = page._timeline_command_bar
    bar.resize(2600, bar.height())                  # room for every word (a page not shown is 640 px wide)
    bar.refit()
    groups = _groups(page)
    assert list(groups) == ROLES
    tools = [page.selection_tool_button, page.track_forward_tool_button, page.razor_tool_button,
             page.merge_tool_button, page.object_mask_tool_button]
    assert groups['editing'][1:6] == tools and groups['editing'][0].text() == '工具'
    assert all(button.text() == '' or button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly for button in tools)
    made = groups['layers']
    assert made[0].text() == '新增' and made[1] is page.add_subtitle_button and made[-1] is page.new_layer_button
    assert [button.text() for button in made[1:]] == ['字幕', '文字', '形状', '画笔', '图层'] or \
        [button.text() for button in made[1:]] == ['字幕', '文字', '形状', '画笔', '木偶', '图层']
    assert all(button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonTextBesideIcon and not button.icon().isNull()
               for button in made[1:])
    assert groups['more'] == [page.cue_more_button] and page.cue_more_button.text() == '更多'
    transport = groups['transport']
    assert page.play_button in transport and page.timecode_input in transport
    assert transport[-2:] == [page.timeline_duration_label, page.speed_box]
    assert groups['navigation'] == [page.selection_center_toggle] and page.selection_center_toggle.text() == '居中'
    zoom = groups['view']
    assert zoom[0].text() == '缩放' and zoom[2] is page.timeline_zoom_slider and zoom[-1] is page.timeline_fit_button
    assert page.timeline_fit_button.text() == '适应窗口'
    assert groups['display'] == [page.timeline_options_button] and page.timeline_options_button.text() == '显示'
    # One look for every frame: the same height, a styled ground, and colours worked out from the theme.
    frames = page._timeline_group_widgets
    assert {frame.height() for frame in frames} == {jia.CAPSULE} or {frame.maximumHeight() for frame in frames} == {jia.CAPSULE}
    assert all(frame.testAttribute(Qt.WidgetAttribute.WA_StyledBackground) for frame in frames)
    assert len({frame.layout().contentsMargins().top() for frame in frames}) == 1
    sheets = {}
    for key in ('sand', 'cinema', 'bunny_day', 'bunny_night'):
        theme, tray = theme_definition(key), tray_colours(theme_definition(key))
        sheet = sheets[key] = jia.bar_qss(theme)
        frame = next(body for head, body in re.findall(r'(?m)^([^{}\n][^{}]*)\{([^}]*)\}', sheet) if 'commandGroup="display"' in head)
        assert tray.capsule in frame and f'1px solid {tray.capsule_line}' in frame and f'border-bottom: 3px solid {tray.lip}' in frame
        assert all(f'commandGroup="{role}"' in sheet for role in ROLES)
        assert tray.accent in sheet and tray.on_accent in sheet and tray.accent_deep in sheet
        assert theme.shell in foot_qss(theme) and tray.picture not in foot_qss(theme)      # 2026-12-23: no black strip
        # A button's menu is its child: every rule names the bar's own controls, so no menu takes these colours.
        assert all(selector.startswith('QWidget#studioTimelineCommandBar') for selector in _selectors(sheet))
        assert all(selector.startswith('QFrame#previewFootBar') for selector in _selectors(foot_qss(theme)))
        assert all(' > ' in selector for selector in _selectors(sheet)[1:])
    assert len(set(sheets.values())) == len(sheets)
    from twobyteasr.design.theme_manager import theme_key
    assert tray_colours(theme_definition(theme_key())).capsule in page._timeline_command_bar.styleSheet()


def test_what_left_the_bar_stands_where_it_is_used_and_does_the_same(tmp_path, monkeypatch):
    app, page = _open(tmp_path, monkeypatch)
    try:
        foot = page.preview_foot_bar
        assert foot.isVisible() and foot.parentWidget() is page.video_overlay_host.parentWidget().parentWidget() \
            or foot.isVisible()
        # Under the picture, in the same column, right below the views.
        assert foot.mapTo(page, foot.rect().topLeft()).y() >= page.video.mapTo(page, page.video.rect().bottomLeft()).y() - 2
        assert page.preview_scale_box.parentWidget() is foot and page.volume_slider.parentWidget() is foot
        assert page.ruler_button.parentWidget().parentWidget() is foot and page.capture_menu_button.parentWidget() is foot
        assert all(widget.isVisible() for widget in (page.preview_scale_box, page.volume_slider, page.ruler_button,
                                                      page.space_view_switch, page.capture_menu_button))
        # Left to right as in the draft: 画质, 音量 | 标尺, 3D 视图, 截图.
        order = [widget.mapTo(foot, widget.rect().topLeft()).x() for widget in (
            page.preview_scale_box, page.volume_slider, page.ruler_button, page.space_view_switch, page.capture_menu_button)]
        assert order == sorted(order)
        scales = []
        monkeypatch.setattr(page, '_set_preview_scale', lambda value, **_how: scales.append(value))
        page.preview_scale_box.setCurrentIndex(1 if page.preview_scale_box.currentIndex() != 1 else 2)
        assert scales and scales[-1] == float(page.preview_scale_box.currentData())
        counts = []
        monkeypatch.setattr(page.space_views, 'set_count', lambda count, **_how: counts.append(count))
        for count in (2, 4, 1):
            page.space_view_switch.buttons[count].click()
        assert counts == [2, 4, 1]
        page.space_views.count_changed.emit(4)
        assert page.space_view_switch.buttons[4].isChecked() and not page.space_view_switch.buttons[1].isChecked()
        rulers = page.canvas_guides
        was = rulers.requested
        rulers.actions['shown'].trigger()
        assert bool(foot.ruler_chip.property('active')) == (not was) == bool(page.ruler_button.property('active'))
        rulers.actions['shown'].trigger()
        assert bool(foot.ruler_chip.property('active')) == was
        # Off the bar, still the page's: hidden, and what they did is behind the menus (the other tests click them).
        gone = ('space_views_button', 'save_frame_button', 'make_cover_button', 'cue_capsule_badge', 'cue_start_button',
                'cue_end_button', 'secondary_group_button', 'waveform_toggle', 'filmstrip_toggle', 'spectrogram_toggle',
                'word_times_toggle', 'uncertain_edges_toggle', 'sound_event_toggle', 'follow_playhead_toggle',
                'snap_toggle', 'precise_timing_toggle')
        for name in gone:
            widget = getattr(page, name)
            assert widget.parentWidget() is page and not widget.isVisible(), name
        bar = page._timeline_command_bar
        assert not [widget for name in (*gone, 'preview_scale_box', 'volume_slider', 'ruler_button')
                    for widget in [getattr(page, name)] if bar.isAncestorOf(widget)]
        # 音频处理 on the title bar, beside 对象蒙版与追踪; it stands for the old loudness button.
        audio = page.audio_process_button
        assert audio.text() == '音频处理' and audio.parentWidget() is page.object_mask_button.parentWidget()
        track = audio.parentWidget().layout()
        assert track.indexOf(audio) == track.indexOf(page.object_mask_button) + 1
        assert page.project_loudness_button is audio and page._refresh_loudness_button == audio.refresh
        order = list(page._studio_toolbar_collapse_order)
        assert order.index(audio) > order.index(page.punctuation_button)       # it stays on a 2000 px window
        calls = []
        from twobyteasr.studio import dubbing_ui, project_loudness_panel, vocal_separation_ui
        monkeypatch.setattr(project_loudness_panel, 'show_project_loudness', lambda owner: calls.append(('loudness', owner)))
        monkeypatch.setattr(vocal_separation_ui, 'open_panel', lambda owner, tab: calls.append(('split', owner, tab)))
        monkeypatch.setattr(dubbing_ui, 'open_dubbing', lambda owner: calls.append(('dub', owner)))
        menu = audio.menu()
        menu.aboutToShow.emit()
        rows = [action for action in menu.actions() if action.text()]
        assert [action.text().split('\t')[0] for action in rows] == [
            '工程音量 / 响度…', '人声分离…', 'BGM 自动闪避与关键帧…', 'AI 配音…']
        for action in rows:
            action.trigger()
        assert calls == [('loudness', page), ('split', page, 0), ('split', page, 1), ('dub', page)]
        audio.readout = (-14.24, -1.0, -14.0)
        monkeypatch.setattr(audio, 'refresh', lambda: None)
        menu.aboutToShow.emit()
        assert menu.actions()[0].text() == '工程音量 / 响度…\t现在 −14.2 LUFS'
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()


def test_the_bar_under_the_picture_gives_way_in_a_narrow_column_and_cuts_nothing(tmp_path, monkeypatch):
    """The picture's column is 370 px wide in a 1280 px window; the controls under it need 546 with all their words."""
    from twobyteasr.design.studio_theme import create_studio_menu
    from twobyteasr.studio import preview_foot_bar as under
    from twobyteasr.studio.toolbar_more_menu import fill_picture_menu
    app, page = _open(tmp_path, monkeypatch)
    try:
        foot = page.preview_foot_bar
        assert under.STEPS == ('volume', 'caption', 'words', 'tight', 'fold')
        assert foot.sizePolicy().horizontalPolicy() == foot.sizePolicy().Policy.Ignored      # never widens the column
        # The test sets the width itself (in the window the picture's column does): showing a control again makes
        # Qt lay the column out on the spot, which would put the bar back to the column's width.
        foot.parentWidget().layout().removeWidget(foot)
        last = len(under.STEPS)
        needs = []
        for level in range(last + 1):
            foot._put(level)
            needs.append(foot.needed())
        assert needs == sorted(needs, reverse=True) and len(set(needs)) == len(needs), needs
        text, icon = Qt.ToolButtonStyle.ToolButtonTextBesideIcon, Qt.ToolButtonStyle.ToolButtonIconOnly
        three = (foot.ruler_chip, foot.view_switch, foot.capture_button)

        def look():
            return dict(volume=page.volume_slider.width(), caption=not foot.view_switch.caption.isHidden(),
                        capture=foot.capture_button.toolButtonStyle(), ruler=page.ruler_button.toolButtonStyle(),
                        three=[not held.isHidden() for held in three], fold=not foot.fold_button.isHidden())

        def held_whole(width):
            foot.row.activate()
            shown = [foot.row.itemAt(i).widget() for i in range(foot.row.count())]
            shown = [widget for widget in shown if widget is not None and not widget.isHidden()]
            spans = sorted((widget.x(), widget.x() + widget.width()) for widget in shown)
            assert spans[0][0] >= 0 and spans[-1][1] <= width, (width, spans)
            assert all(a[1] <= b[0] for a, b in zip(spans, spans[1:])), (width, spans)
            assert not [(type(widget).__name__, widget.width()) for widget in shown
                        if widget.width() < min(widget.sizeHint().width(), widget.maximumWidth())], width

        seen = {}
        for level, need in enumerate(needs):
            foot.resize(need, under.HEIGHT)                 # exactly enough: this step, no more
            assert foot.level == level, (level, need, foot.level)
            seen[level] = look()
            held_whole(need)
            foot.resize(need - 1, under.HEIGHT)             # one pixel short: the next step
            assert foot.level == min(level + 1, last)
        assert seen[0] == dict(volume=under.VOLUME_WIDTH, caption=True, capture=text,
                               ruler=Qt.ToolButtonStyle.ToolButtonTextOnly, three=[True] * 3, fold=False)
        assert seen[1] == dict(seen[0], volume=under.VOLUME_NARROW)
        assert seen[2] == dict(seen[1], caption=False)
        assert seen[3] == dict(seen[2], capture=icon, ruler=icon)
        assert seen[4] == dict(seen[3], volume=under.VOLUME_TIGHT)
        assert seen[5] == dict(seen[4], three=[False] * 3, fold=True)
        # The quality box and the volume never leave, and 1 / 2 / 4 stay until the last step.
        assert not page.preview_scale_box.isHidden() and not page.volume_slider.isHidden()
        assert all(not button.isHidden() for button in page.space_view_switch.buttons.values())
        # Folded, the three are behind 「…」: 标尺 and 截图 with their own menus, the views as three entries.
        menu = create_studio_menu(foot.fold_button, theme_on_show=False)
        fill_picture_menu(page, menu)
        rows = menu.actions()
        assert [action.menu() for action in rows[:2]] == [page.canvas_guides.menu, page.capture_menu_button.menu()]
        assert [action.text() for action in rows[:2]] == ['标尺与参考线', '截图']
        views = [action for action in rows if action.isCheckable()]
        assert [action.text() for action in views] == ['只看摄像机画面', '两个视图：摄像机和顶视图',
                                                       '四个视图：摄像机、顶视图、前视图、自定义视图']
        assert [action.isChecked() for action in views] == [page.space_views.count == count for count in (1, 2, 4)]
        counts = []
        monkeypatch.setattr(page.space_views, 'set_count', lambda count, **_how: counts.append(count))
        views[1].trigger()
        assert counts == [2]
        # Wide again: everything as it was.
        foot.resize(needs[0] + 300, under.HEIGHT)
        assert foot.level == 0 and look() == seen[0]
        held_whole(needs[0] + 300)
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()


def test_display_menu_sets_the_same_switches_and_holds_the_secondary_roles(tmp_path, monkeypatch):
    from twobyteasr.studio.toolbar_more_menu import FOLLOWS, SHOWN
    app, page = _open(tmp_path, monkeypatch)
    try:
        menu = page.timeline_options_button.menu()
        menu.aboutToShow.emit()
        rows = {action.text(): action for action in menu.actions() if action.text()}
        for name, label in (*SHOWN, *FOLLOWS):
            switch, action = getattr(page, name), rows[label]
            assert action.isCheckable() and action.isChecked() == switch.isChecked(), label
            if not switch.isEnabled():
                assert not action.isEnabled()
                continue
            before = switch.isChecked()
            action.trigger()
            assert switch.isChecked() != before, label
            action.trigger()
            assert switch.isChecked() == before, label
        # The switches' own keys are untouched: the tooltip that names the key travels with the entry.
        assert rows['自动吸附'].toolTip() == page.snap_toggle.toolTip()
        texts = [action.text() for action in menu.actions()]
        roles = texts[texts.index('次要角色') + 1:]
        assert roles and roles[-1] == '展开、收起和每个角色的显示'
        assert menu.actions()[-1].menu() is page.secondary_group_button.menu()
        menu.aboutToShow.emit()                                 # a second opening keeps the shared submenu alive
        assert menu.actions()[-1].menu() is page.secondary_group_button.menu()
    finally:
        page.close_page(); page.deleteLater(); app.processEvents()


def _shell(app, page, width):
    """The bar under its own timeline host in a plain window, allocated by Qt (as the parent-allocation test)."""
    bar = page._timeline_command_bar
    host = bar.parentWidget()
    host.setParent(None)
    shell = QWidget()
    shell.setObjectName('subtitleStudio')
    shell.setStyleSheet(page.styleSheet())
    outer = QVBoxLayout(shell)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.addWidget(host)
    shell.resize(width, 420)
    shell.show()
    for _ in range(4):
        app.processEvents()
    return shell, bar


def _row(app, page, shell, bar, width):
    shell.resize(width, 420)
    for _ in range(4):
        app.processEvents()
    frames = [frame for frame in page._timeline_group_widgets if frame.isVisible()]
    rects = [(frame.mapTo(bar, frame.rect().topLeft()).x(), frame.mapTo(bar, frame.rect().topLeft()).y(), frame.width(),
              frame.height()) for frame in frames]
    controls = [widget for widgets in page._timeline_command_groups for widget in widgets if widget.isVisible()]
    for widget in controls:
        point = widget.mapTo(bar, widget.rect().topLeft())
        assert point.x() >= 0 and point.y() >= 0 and point.x() + widget.width() <= bar.width() \
            and point.y() + widget.height() <= bar.height(), (width, widget.objectName(), point, widget.size(), bar.size())
    rows = {}
    for x, y, w, _h in rects:
        rows.setdefault(y, []).append((x, w))
    for y, cells in rows.items():
        cells.sort()
        assert all(a[0] + a[1] <= b[0] for a, b in zip(cells, cells[1:])), (width, y, cells)       # nothing overlaps
    return dict(rows=len(rows), level=page._timeline_bar_fit.level, roles=[frame.property('commandGroup') for frame in frames],
                rects=rects)


def test_a_narrow_window_gives_way_in_order_and_nothing_overlaps_or_is_cut(bare):
    app, page = bare
    fit = page._timeline_bar_fit
    shell, bar = _shell(app, page, 1920)
    try:
        captions = list(page._timeline_bar_captions.values())
        quick = [button for button in (page.new_text_button, page.new_shape_button, page.new_paint_button,
                                       getattr(page, 'puppet_tool_button', None)) if button in _groups(page)['layers']]
        new_words = [page.add_subtitle_button, *quick]
        side = [page.cue_more_button, page.selection_center_toggle, page.timeline_fit_button, page.timeline_options_button]
        worded = [*new_words, *side, page.new_layer_button]
        text, icon = Qt.ToolButtonStyle.ToolButtonTextBesideIcon, Qt.ToolButtonStyle.ToolButtonIconOnly

        wide = _row(app, page, shell, bar, 1920)
        assert wide['rows'] == 1 and wide['level'] == 0 and wide['roles'] == ROLES
        assert all(not caption.isHidden() for caption in captions)
        assert all(button.toolButtonStyle() == text and not button.isHidden() for button in worded)
        assert page.timeline_zoom_slider.width() == jia.SLIDER_WIDE
        # A button is as wide as its icon and words need: nothing is drawn shortened.
        for button in worded:
            needed = button.iconSize().width() + 4 + button.fontMetrics().horizontalAdvance(button.text())
            assert button.width() == jia.button_width(button, True)
            assert button.width() - 2 - 2 * jia.PAD - (jia.CARET_PAD - jia.PAD if button.property('barMenu') else 0) >= needed

        laptop = _row(app, page, shell, bar, 1280)
        assert laptop['rows'] == 1 and laptop['roles'] == ROLES and 1 <= laptop['level'] <= 4
        assert all(not button.isHidden() for button in worded)          # every button is still there at 1280
        assert all(caption.isHidden() for caption in captions)
        assert page.timeline_zoom_slider.width() == (jia.SLIDER_NARROW if laptop['level'] >= 2 else jia.SLIDER_WIDE)

        # Each step, at the widest bar that needs it: only what that step names has changed.
        plans = [fit.row_width(level) for level in range(len(jia.STEPS) + 1)]
        assert plans == sorted(plans, reverse=True) and len(set(plans)) == len(plans)
        seen = {}
        assert jia.STEPS == ('captions', 'slider', 'side-words', 'new-words', 'new-quick')
        for level in range(1, len(jia.STEPS) + 1):
            got = _row(app, page, shell, bar, plans[level - 1] + jia.SLACK - 1)
            assert got['level'] == level and got['rows'] == 1 and got['roles'] == ROLES, (level, got)
            seen[level] = dict(captions=[c.isHidden() for c in captions], new=[b.toolButtonStyle() for b in new_words],
                               side=[b.toolButtonStyle() for b in side], slider=page.timeline_zoom_slider.width(),
                               quick=[b.isHidden() for b in quick])
            assert not page.new_layer_button.isHidden() and page.new_layer_button.toolButtonStyle() == text
            assert not page.add_subtitle_button.isHidden()
        # Captions, then the slider, then the side words; the 「新增」 words the user asked for stay longest.
        assert seen[1] == dict(captions=[True] * 3, new=[text] * len(new_words), side=[text] * 4, slider=jia.SLIDER_WIDE,
                               quick=[False] * len(quick))
        assert seen[2] == dict(seen[1], slider=jia.SLIDER_NARROW)
        assert seen[3] == dict(seen[2], side=[icon] * 4)
        assert seen[4] == dict(seen[3], new=[icon] * len(new_words))
        assert seen[5] == dict(seen[4], quick=[True] * len(quick))
        # One pixel more room and the step is not taken.
        assert _row(app, page, shell, bar, plans[0] + jia.SLACK)['level'] == 0

        # Narrower than the last step the row wraps by whole groups; still nothing overlaps or leaves the bar.
        tight = _row(app, page, shell, bar, plans[-1] - 120)
        assert tight['rows'] >= 2 and tight['level'] == len(jia.STEPS) and tight['roles'] == ROLES

        # The answer belongs to the width, not to what was folded before.
        assert _row(app, page, shell, bar, 1280) == laptop
        assert _row(app, page, shell, bar, 1920) == wide
    finally:
        shell.close(); shell.deleteLater()


def test_the_tool_in_use_is_filled_and_its_icon_reads_on_the_fill(looked_at):
    app, page = looked_at
    tools = [page.selection_tool_button, page.track_forward_tool_button, page.razor_tool_button, page.merge_tool_button]
    for button in tools:
        button.setChecked(True)
        assert button.property('_themed_icon')[1] == 'on_accent'
        others = [other for other in tools if other is not button and other.isCheckable() and not other.isChecked()]
        assert all(other.property('_themed_icon')[1] == 'primary' for other in others)
    # The mask tool shows the shape a drag makes, turned on and then told its shape as mask editing does (2026-12-23: its
    # icon was dark on the wine fill, and a theme change drew the first shape again).
    from twobyteasr.studio import object_mask_tool as masks
    mask = page.object_mask_tool_button
    masks.sync_buttons(page, True)
    for shape in masks.SHAPES:
        masks.reflect_shape(page, shape)
        assert tuple(mask.property('_themed_icon')) == (masks.SHAPE_ICONS[shape], 'on_accent')
    masks.sync_buttons(page, False)
    assert tuple(mask.property('_themed_icon')) == (masks.SHAPE_ICONS['pen'], 'primary')
    centre = page.selection_center_toggle
    centre.setChecked(True)
    assert centre.property('_themed_icon')[1] == 'on_accent' and centre.property('barToggle')
    centre.setChecked(False)
    assert centre.property('_themed_icon')[1] == 'primary'
    assert ':checked' in jia.bar_qss() and isinstance(centre, QToolButton)
    assert not [label for label in page._timeline_command_bar.findChildren(QLabel) if label.text() == '时间轴']


def test_choosing_a_clip_never_moves_the_timeline_for_one_paint(bare):
    """「已选 1 个片段」 joins a row that is exactly full. The bar must give way before anything is drawn: it wrapped
    for one paint, and the timeline was resized and drawn twice on every selection and undo."""
    from PySide6.QtCore import QEvent, QObject

    app, page = bare
    shell, bar = _shell(app, page, 1920)
    fit = page._timeline_bar_fit
    try:
        shell.resize(fit.row_width(0) + jia.SLACK + 1, 420)
        app.processEvents(); app.processEvents()
        assert fit.level == 0 and page.clip_selection_count.isHidden()
        seen = []

        class Watch(QObject):
            def eventFilter(self, watched, event):
                if event.type() in (QEvent.Type.Resize, QEvent.Type.Move):
                    seen.append((watched.objectName(), event.type()))
                return False
        watch = Watch()
        height = bar.height()
        for widget in (bar, page.timeline):
            widget.installEventFilter(watch)
        for count in (1, 3, 0, 2, 0):
            page.timeline.selection_count_changed.emit(count)
            # Already in its final place, with no turn of the event loop between.
            assert page.clip_selection_count.isHidden() == (not count)
            assert bar.height() == height and fit.level == bool(count)
            app.processEvents(); app.processEvents()
            assert bar.height() == height
            groups = [group.geometry() for group in page._timeline_group_widgets]
            assert all(a.right() < b.left() for a, b in zip(groups, groups[1:]))
        assert not seen
        assert page.clip_selection_count.text() == ''

        # Every control takes its new place in one step, not by way of the group's old width.
        sizes = []

        class Steps(QObject):
            def eventFilter(self, watched, event):
                if event.type() == QEvent.Type.Resize and not watched.isHidden():
                    sizes.append(watched)
                return False
        steps = Steps()
        for group in page._timeline_group_widgets:
            for widget in (group, *group.findChildren(QWidget)):
                widget.installEventFilter(steps)
        page.timeline.selection_count_changed.emit(2)
        settled = [group.geometry() for group in page._timeline_group_widgets]
        app.processEvents(); app.processEvents()
        assert settled == [group.geometry() for group in page._timeline_group_widgets]
        assert sizes and len(sizes) == len(set(map(id, sizes)))
    finally:
        shell.close(); shell.deleteLater()
