"""Exercise the installed splitter owner, not an isolated imitation of the workbench."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QRect, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_panel_layout_20261216 import app, own_file, settle, workbench as opened_studio  # noqa: F401
from twobyteasr.studio.workspace_store import WorkspaceStore


@pytest.fixture
def workbench(opened_studio):
    """Let the fixture's own pending preview work finish before disposing its page.

    Immediate teardown, including an in-flight transfer, is tested separately
    without this fixture in test_workspace_window_lifetime.
    """
    yield opened_studio
    for _ in range(140):
        if not opened_studio.media_availability.pending:
            break
        QTest.qWait(25)
    assert not opened_studio.media_availability.pending
    actor = opened_studio._ass_actor
    if actor is not None:
        assert actor.wait_idle(4)


@pytest.fixture(scope='module', autouse=True)
def finish_workspace_teardown(app):
    """The shared fixture posts deletion; pytest does not run QApplication.exec().

    Preserve the shared loop between tests. Process pending pages at the end,
    then the empty windows posted by their destruction, before Python leaves Qt.
    """
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.workspace_preview import WorkspaceWindow
    yield
    for _ in range(2):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not [w for w in app.allWidgets() if isinstance(w, (SubtitleStudioPage, WorkspaceWindow))]


def window_state(page):
    timeline = page.timeline
    return (id(page.project), id(page.video), int(page.video.winId()), tuple(page.loads),
            tuple(page.selected_cue_ids()), page.selected_cue_id, timeline.playhead_ms,
            timeline.visible_start_ms, timeline.visible_duration_ms, timeline._view_mode,
            page.undo_stack.index(), page.undo_stack.count(), page.undo_stack.isClean())


def test_workspace_menu_and_tabs_keep_project_and_manual_zoom(app, workbench, own_file):
    page = workbench
    owner = page.panel_layout
    page.select_cue('cue')
    page.timeline.set_visible_window(2700, 9600)
    before = window_state(page)
    menu = page.workspace_menu_button.menu()
    for key, text, tab in (('highlights', '精华挑选', page.highlight_tab_index),
                           ('style', '字幕样式与动画', 1), ('edit', '视频剪辑', page.media_pool_tab_index),
                           ('audio', '音频处理', None), ('captions', '字幕精校', None),
                           ('picture', '大画面', None), ('default', '默认', None)):
        menu.aboutToShow.emit()
        action = next(a for a in menu.actions() if a.text().split('\t')[0] == text)
        action.trigger()
        settle()
        assert owner.store.active == key
        assert window_state(page) == before
        if tab is not None:
            assert page.context_panel.isVisible() and page.context_drawer.currentIndex() == tab
        if key == 'highlights':
            assert page._highlight_surface.clips_tab_button.isChecked()
            assert page._highlight_surface.clip_scroll.isVisible()
            assert not page._highlight_surface.cut_panel.isVisible()
        if key == 'audio':
            assert not owner.open and page.timeline_host.height() > page.center_splitter.height()
        if key == 'captions':
            assert page.source_tabs.currentIndex() == 0
    assert not owner.custom


def settle_open(page):
    # The source fixture uses one-byte files. Complete the same media
    # check the editor does so its warning band is present on BOTH sides
    # of a pixel-for-pixel size comparison. Do not hide or disable it.
    page.media_availability.check()
    for _ in range(120):
        if not page.media_availability.pending:
            break
        QTest.qWait(25)
    assert not page.media_availability.pending
    settle(150)


def test_copy_reset_previous_and_rapid_divider_changes(app, workbench, own_file):
    page, owner = workbench, workbench.panel_layout
    settle_open(page)
    assert page.width() == 1600
    owner.use('style')
    page.context_drawer.setCurrentIndex(page.motion_tab_index)
    key = owner.save_as('A')
    assert owner.duplicate('B') == 'user:B'
    assert not owner.duplicate('a')
    page.upper_splitter.setSizes([0, 900, 588])
    page.upper_splitter.splitterMoved.emit(900, 2)
    w = page.context_panel.width()
    owner.use('audio')  # before the debounce timer
    assert owner.rename('B', 'C')
    assert owner.restore_previous()
    settle()
    assert owner.store.active == 'user:C'
    assert abs(page.context_panel.width() - w) < 4
    assert page.context_drawer.currentIndex() == page.motion_tab_index
    owner.reset()
    assert owner.store.saved['C'] == owner.store.named(key)
    assert abs(page.context_panel.width() - w) > 10
    owner.store.flush()
    assert WorkspaceStore(own_file).previous[0] == 'user:C'
    assert owner.restore_previous()
    assert abs(page.context_panel.width() - w) < 4
    assert owner.use('user:missing') is False
    assert owner.store.active == 'user:C'


def test_maximize_every_panel_restores_exact_sizes_and_keeps_project_view(app, workbench, own_file):
    page, owner = workbench, workbench.panel_layout
    settle_open(page)
    page.timeline.set_visible_window(2000, 8275)
    page.select_cue('cue')
    owner.move('list', 'bottom_left')
    settle(190)
    for pane in ('list', 'tools', 'timeline', 'preview'):
        before = window_state(page)
        original = page._live_view_fields()['layout']
        viewport = page.workspace_splitter.size()
        sizes = [s.sizes() for s in (page.upper_splitter, page.lower_splitter, page.workspace_splitter)]
        assert owner.maximize(pane)
        settle(175)
        shown = owner.view.widget(pane)
        assert shown.isVisible() and shown.width() >= page.workspace_splitter.width() - 5
        assert shown.height() >= page.workspace_splitter.height() - 5
        assert page._live_view_fields()['layout'] == original
        assert window_state(page) == before
        assert owner.maximize(pane)
        settle()
        assert not owner.view.only
        assert page.workspace_splitter.size() == viewport
        assert window_state(page) == before
        for splitter, saved in zip((page.upper_splitter, page.lower_splitter, page.workspace_splitter), sizes):
            assert max(abs(a-b) for a, b in zip(splitter.sizes(), saved)) <= 2, (
                pane, splitter.objectName(), saved, splitter.sizes(), page.workspace_splitter.size())


def test_merged_panels_focus_and_escape_with_selection(app, workbench, own_file, monkeypatch):
    page, owner = workbench, workbench.panel_layout
    page.select_cue('cue')
    owner.move('tools', 'left')
    page.activateWindow()
    settle()
    assert owner.focus_panel('list')
    assert page.cue_table.hasFocus() and page.source_tabs.isVisible()
    monkeypatch.setattr(owner.view, 'under_pointer', lambda: 'list')
    assert page._dispatch_shortcut_key('F9')
    assert owner.view.only == 'list'
    QTest.keyClick(page.cue_table, Qt.Key.Key_Escape)
    settle()
    assert not owner.view.only and page.selected_cue_id == 'cue'
    assert owner.focus_panel('tools') and page.context_panel.isVisible()
    assert page.context_tools.group.button(page.context_drawer.currentIndex()).hasFocus()
    assert owner.focus_panel('timeline') and page.timeline.hasFocus()


def test_keyboard_reopens_and_focuses_the_selected_visible_tool(app, workbench, own_file):
    page = workbench
    page.activateWindow()
    assert page.panel_layout.use('highlights')
    page.context_fold_button.click()
    settle(80)
    assert not page.context_panel.isVisible()
    page.timeline.setFocus()
    before = window_state(page)
    QTest.keyClick(page.timeline, Qt.Key_2, Qt.AltModifier)
    settle(110)
    active = app.focusWidget()
    assert page.context_panel.isVisible()
    assert active is page.context_tools.group.button(page.highlight_tab_index)
    assert active.isVisible() and active.isChecked()
    QTest.keyClick(active, Qt.Key_4, Qt.AltModifier)
    assert page.timeline.hasFocus()
    assert window_state(page) == before


def test_a_single_inspector_does_not_limit_the_timeline_with_preview_elsewhere(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    assert owner.use('style')
    limit = p.context_panel.maximumWidth()
    assert 0 < limit < p.width()
    before = window_state(p)
    assert owner.set_preview('window')
    settle(110)

    def full_width():
        assert p.workspace_splitter.width() >= p.workspace_host.width() - 2
        assert p.context_panel.width() >= p.workspace_host.width() - 2
        assert p.timeline_host.width() >= p.workspace_host.width() - 2

    full_width()
    assert owner.float_panel('list', True)
    settle(90)
    full_width()
    key = owner.save_as('三屏复核')
    assert owner.use('default')
    settle(90)
    assert p.context_panel.maximumWidth() == limit
    assert owner.use(key)
    settle(120)
    full_width()
    owner.float_panel('list', False)
    settle(60)
    assert p.context_panel.maximumWidth() == limit
    assert p.timeline_host.width() >= p.workspace_host.width() - 2
    assert owner.use('default')
    settle(90)
    assert p.video.window() is p.window()
    assert p.context_panel.maximumWidth() == limit
    assert window_state(p) == before


def test_pair_of_panels_crosses_rows_without_restyling_the_inspector(app, workbench, own_file):
    from PySide6.QtCore import QObject

    page, owner = workbench, workbench.panel_layout
    page.activateWindow()
    page.select_cue('cue')
    settle(100)
    origin = page.upper_splitter, page.lower_splitter
    inspector, source = page.context_panel, page.source_tabs
    hosts = inspector.parentWidget(), source.parentWidget()
    viewport = page.video.parentWidget()
    hold = page.center_splitter.widget(0)
    timeline = page.timeline_host
    page.timeline.set_visible_window(3200, 10100)
    page.timeline.hold_manual_view()
    before = window_state(page)
    changes = []

    class Monitor(QObject):
        def eventFilter(self, widget, event):
            if event.type() == QEvent.Type.ParentChange:
                changes.append(widget.objectName())
            return False

    watch = Monitor(page)
    for box in (source, inspector, hold, page.video):
        box.installEventFilter(watch)
    for key in ('picture', 'default', 'picture', 'captions', 'picture', 'default'):
        assert owner.use(key)
        settle(70)
        assert window_state(page) == before
        assert (inspector.parentWidget(), source.parentWidget()) == hosts
        assert page.video.parentWidget() is viewport and page.center_splitter.widget(0) is hold
        assert page.upper_splitter.widget(1) is page.center_splitter
        assert page.lower_splitter.widget(1) is timeline
        for i, split in enumerate((page.upper_splitter, page.lower_splitter)):
            assert page.workspace_splitter.widget(i) is split
            assert split.count() == 3
            assert split.objectName() == ('studioUpperSplitter', 'studioLowerSplitter')[i]
            assert split.handle(1).property('_drag_state_watched')
        assert page.video.isVisible() and page.timeline.isVisible()
        assert source.parentWidget() is (page.lower_splitter if key == 'picture' else page.upper_splitter)
        assert not changes
    assert (page.upper_splitter, page.lower_splitter) == origin


def test_picture_switch_keeps_the_live_timeline_editor_and_dock_gestures(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    p.activateWindow()
    p.select_cue('cue')
    p.timeline._open_inline_editor(p.project.cues[0], False, '你好')
    draft = p.timeline._inline_editor
    draft.setPlainText('保留时间轴输入')
    draft.setFocus()
    settle(70)
    old = window_state(p)
    for view in ('picture', 'default'):
        assert owner.use(view)
        settle(100)
        assert draft is p.timeline._inline_editor and draft.hasFocus()
        assert draft.toPlainText() == '保留时间轴输入'
        assert p.project.cues[0].text == '你好'
        assert window_state(p) == old
    assert owner.use('picture')
    middle = p.center_splitter.parentWidget()
    owner.move('tools', 'right')
    settle(60)
    assert p.context_panel.parentWidget() is p.upper_splitter
    assert p.source_tabs.parentWidget() is p.lower_splitter
    assert p.center_splitter.parentWidget() is middle
    assert owner.use('default')
    settle(100)
    assert p.context_panel.parentWidget() is p.source_tabs.parentWidget() is p.upper_splitter
    assert window_state(p) == old
    assert draft is p.timeline._inline_editor and draft.toPlainText() == '保留时间轴输入'
    QTest.keyClick(draft, Qt.Key_Escape)
    settle(90)
    assert p.project.cues[0].text == '你好'


def test_menu_mouse_press_preserves_timeline_draft(app, workbench, own_file):
    page, owner = workbench, workbench.panel_layout
    page.activateWindow()
    page.select_cue('cue')
    page.timeline._open_inline_editor(page.project.cues[0], False, '你好')
    editor = page.timeline._inline_editor
    editor.setPlainText('未提交的字幕')
    editor.setFocus()
    settle()
    before = window_state(page)
    button = page.workspace_menu_button
    from PySide6.QtGui import QMouseEvent
    pos = button.rect().center()
    press = QMouseEvent(QEvent.MouseButtonPress, pos, button.mapToGlobal(pos),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    page.eventFilter(button, press)
    assert page.timeline._inline_editor is editor
    owner.use('picture')
    settle()
    assert editor.hasFocus() and editor.toPlainText() == '未提交的字幕'
    assert page.project.cues[0].text == '你好'
    assert window_state(page) == before
    page.timeline._cancel_inline_edit()


def test_editing_and_composition_take_priority_then_draft_resumes(app, workbench, own_file):
    from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
    page = workbench
    page.activateWindow()
    assert begin_list_inline_edit(page, 'cue', 'original')
    settle(25)
    editor = page._list_inline_editor
    field = editor.fields['original']
    field.setPlainText('原字保留')
    field.setFocus()
    settle()
    before = window_state(page)
    QApplication.sendEvent(field, QInputMethodEvent('pin', []))
    assert not page._dispatch_shortcut_key('Ctrl+Alt+2')
    assert not page.panel_layout.use('edit')
    assert editor.is_open and field.hasFocus()
    committed = QInputMethodEvent()
    committed.setCommitString('拼')
    QApplication.sendEvent(field, committed)
    assert not page._dispatch_shortcut_key('F9')
    draft = field.toPlainText()
    assert '拼' in draft
    assert page.panel_layout.use('edit')
    settle(90)
    assert editor.is_open and page.source_tabs.isHidden()
    assert page.panel_layout.restore_previous()
    settle(80)
    assert editor.is_open and field.toPlainText() == draft and field.hasFocus()
    assert window_state(page) == before
    assert page.project.cues[0].text == '你好'
    QTest.keyClick(field, Qt.Key.Key_Escape)


def test_detach_close_and_missing_display_restore(app, workbench, own_file, monkeypatch):
    page, owner = workbench, workbench.panel_layout
    before = window_state(page)
    assert owner.set_preview('window')
    settle()
    window = owner.view.preview.window
    assert window and window.isVisible() and page.video.window() is window
    assert page.upper_splitter.widget(1) is page.center_splitter
    assert window_state(page) == before
    assert owner.maximize('preview')
    assert window.isFullScreen()
    assert owner.maximize('preview')
    assert window.close()
    settle()
    assert not window.isVisible() and page.video.window() is page.window()
    assert window_state(page) == before
    monkeypatch.setattr(owner.view.preview, 'other_screens', lambda: [])
    assert not owner.use('dual')
    assert owner.layout.preview == 'docked'
    assert owner.set_preview('window')
    owner.layout = owner.layout.moved(preview='second', display='gone')
    owner.view.preview.screens_changed()
    settle()
    assert not window.isVisible() and page.video.window() is page.window()
    assert owner.layout.preview == 'docked' and window_state(page) == before


def test_bounds_fit_negative_screen_and_reject_impossible_rect(app):
    from twobyteasr.studio.workspace_preview import fitted_bounds
    rect = QRect(-1600, -50, 1600, 860)
    for old in ((99999, -77000, 4000, 2700), (-1700, 14, 80, 80), (), (-1050, 80, 650, 400)):
        adjusted = fitted_bounds(rect, old)
        assert rect.contains(adjusted)
        assert adjusted.width() >= 360 and adjusted.height() >= 240
    assert fitted_bounds(rect, (-1050, 80, 650, 400)).getRect() == (-1050, 80, 650, 400)


def test_detached_panels_remain_identical_and_close_to_original_dock(app, workbench, own_file):
    from twobyteasr.studio.panel_layout_ui import fill_panel_menu
    page, owner = workbench, workbench.panel_layout
    owner.move('tools', 'bottom_right')
    settle()
    panels = dict(owner.panels)
    before = window_state(page)
    for name, panel in panels.items():
        menu = QMenu()
        fill_panel_menu(owner, name, menu)
        next(a for a in menu.actions() if a.text() == '移到独立窗口').trigger()
        settle()
        win = owner.view.panels.windows[name]
        assert win.isVisible() and panel.window() is win
        assert page.upper_splitter.count() == page.lower_splitter.count() == 3
        assert owner.maximize(name) and win.isMaximized()
        assert owner.maximize(name) and not win.isMaximized()
        assert window_state(page) == before
    key = owner.save_as('分开')
    owner.use('default')
    settle()
    assert all(not win.isVisible() for win in owner.view.panels.windows.values())
    assert owner.use(key)
    settle()
    for name, panel in panels.items():
        win = owner.view.panels.windows[name]
        assert win.isVisible() and panel.window() is win
        assert win.close()
        settle()
        assert not win.isVisible() and panel.window() is page.window()
        assert name not in owner.layout.floating
    assert page.upper_splitter.widget(0) is panels['list'] and page.lower_splitter.widget(2) is panels['tools']
    assert window_state(page) == before


def test_screen_absent_on_restart_never_loses_the_picture_or_panels(app, workbench, own_file, monkeypatch):
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.workspace_store import DEFAULT
    old = WorkspaceStore(own_file)
    old.current = DEFAULT.moved(preview='second', display='N14-missing',
                                floating={'list': ('N14-missing', (99998, -4096, 600, 600))})
    old.active = 'dual'
    old.save(wait=True)
    page = SubtitleStudioPage()
    try:
        monkeypatch.setattr(page, '_generate_waveform', lambda *_a, **_kw: None)
        page.resize(1580, 960)
        page.show()
        page.open_project(workbench.project_path)
        settle(240)
        assert page.panel_layout.layout.preview == 'docked'
        assert not page.panel_layout.layout.floating
        assert page.video.window() is page and page.source_tabs.isVisible()
        assert page.center_splitter.isVisible() and page.timeline.isVisible()
        assert not page.panel_layout.view.preview.outside
    finally:
        page.close_page()
        page.deleteLater()


def test_quick_keys_respect_rebinding_and_native_claim(app, workbench, own_file):
    from twobyteasr.studio import shortcut_registry as registry
    page = workbench
    page.activateWindow()
    page.timeline.setFocus()
    settle()
    old = 'Ctrl+Alt+1'
    values, unbound = registry.load_values({'save_current_frame': old}, 'win32')
    assert values['save_current_frame'] == old and 'workspace_captions' in unbound
    page._shortcut_values['workspace_captions'] = 'Ctrl+Shift+F8'
    page._install_shortcuts()
    assert not page._dispatch_shortcut_key(old)
    assert page._dispatch_shortcut_key('Ctrl+Shift+F8')
    assert page.panel_layout.store.active == 'captions'
    assert page._dispatch_shortcut_key('Shift+F9', timestamp=9001, native=True)
    assert page._dispatch_shortcut_key('Shift+F9', timestamp=9001)
    assert page.panel_layout.view.only == 'timeline'
    assert not page._dispatch_shortcut_key('Shift+F9', timestamp=9002, auto_repeat=True)
    assert page.panel_layout.view.only == 'timeline'
    assert page._dispatch_shortcut_key('Shift+F9', timestamp=9003)
    assert not page.panel_layout.view.only


def test_no_undocked_windows_leak_into_library_or_another_project(app, workbench, own_file):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    page, owner = workbench, workbench.panel_layout
    assert owner.float_panel('list', True)
    assert owner.set_preview('window')
    assert owner.maximize('timeline')
    page.workspace_splitter.hide()
    settle()
    assert not owner.view.preview.window.isVisible()
    assert not owner.view.panels.windows['list'].isVisible()
    page.workspace_splitter.show()
    settle()
    next_doc = SubtitleProject(media=StudioMedia(path=page.project.media.path, duration_ms=18000),
                               cues=[StudioCue('other', 0, 600, '另一个工程')])
    path = save_project(next_doc, page.project_path.with_name('another.2byteproj'))
    page.open_project(path)
    settle(90)
    assert page.project.project_id == next_doc.project_id
    assert not owner.view.only and owner.view.preview.outside
    assert page.video.window() is owner.view.preview.window
    assert page.source_tabs.window() is owner.view.panels.windows['list']
    owner.use('default')
    assert page.video.window() is page and page.source_tabs.window() is page
