"""2026-12-16 (user): the tool panel and the subtitle list can sit left, right or beside the tracks, share a place as
tabs, be closed, and the layout can be saved as a workspace. Offscreen; the real-window check (a film playing while the
panels move) is ``scripts/verify_panel_layout_headed.py``."""
from __future__ import annotations

import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_studio_source_monitor_ui import page as workbench  # noqa: F401 - fixture
from twobyteasr.studio import workspace_store
from twobyteasr.studio.workspace_store import DEFAULT, PLACES, WorkspaceStore, read_layout


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def own_file(tmp_path, monkeypatch):
    path = tmp_path / 'panel-workspaces.json'
    real = WorkspaceStore.__init__
    monkeypatch.setattr(WorkspaceStore, '__init__', lambda self, given=None: real(self, given or path))
    return path


def settle(ms=0):
    for _ in range(3):
        QApplication.processEvents()
    if ms:
        QTest.qWait(ms)


def spot(page, panel):
    """Where a panel really is: beside the picture or the tracks, and on which side."""
    widget = {'list': page.source_tabs, 'tools': page.context_panel}[panel]
    if not widget.isVisible():
        return None
    middle = widget.mapTo(page.workspace_host, widget.rect().center())
    tracks = page.timeline_host.mapTo(page.workspace_host, QPoint())
    picture = page.center_splitter.mapTo(page.workspace_host, QPoint())
    low = middle.y() > tracks.y()
    return ('bottom_' if low else '') + ('left' if middle.x() < (tracks if low else picture).x() else 'right')


def picture_parents(page):
    chain, widget = [], page.video
    while widget is not None:
        chain.append(id(widget))
        widget = widget.parentWidget()
    return chain, int(page.video.winId())


def test_an_untouched_layout_is_the_one_before(app, workbench, own_file):
    page = workbench
    assert spot(page, 'list') == 'left' and spot(page, 'tools') == 'right'
    assert page.upper_splitter.widget(0) is page.source_tabs and page.upper_splitter.widget(2) is page.context_panel
    assert page.lower_splitter.sizes()[0] == page.lower_splitter.sizes()[2] == 0
    assert page.timeline_host.width() == page.workspace_splitter.width()
    assert not page.panel_layout.custom and not own_file.exists()


def test_each_panel_goes_to_each_place(app, workbench):
    page, layout = workbench, workbench.panel_layout
    native = picture_parents(page)
    for name in ('list', 'tools'):
        for place in PLACES:
            layout.move(name, place)
            settle()
            other = layout.other(name)
            assert spot(page, name) == place, (name, place)
            joined = layout.together()
            assert joined == (place == DEFAULT.places[other])
            if joined:
                assert not layout.panels[other].isVisible() and layout.group.tabs.count() == 2
            else:
                assert spot(page, other) == DEFAULT.places[other]
            assert picture_parents(page) == native, 'the picture keeps its window and every parent'
            assert page.upper_splitter.count() == page.lower_splitter.count() == 3
            assert page.upper_splitter.widget(1) is page.center_splitter
            assert page.lower_splitter.widget(1) is page.timeline_host
            assert page.center_splitter.width() >= 360
            if place.startswith('bottom'):
                assert layout.panels[name].height() >= 360
            layout.use('default')
            settle()
            assert spot(page, 'list') == 'left' and spot(page, 'tools') == 'right' and not layout.custom


def test_both_below_both_swapped_and_tabs(app, workbench):
    page, layout = workbench, workbench.panel_layout
    layout.move('list', 'bottom_left'); layout.move('tools', 'bottom_right'); settle()
    assert (spot(page, 'list'), spot(page, 'tools')) == ('bottom_left', 'bottom_right')
    assert page.center_splitter.width() == page.workspace_splitter.width(), 'the picture has the whole width'
    layout.move('list', 'right'); layout.move('tools', 'left'); settle()
    assert (spot(page, 'list'), spot(page, 'tools')) == ('right', 'left')
    layout.move('list', 'left'); settle()
    group = layout.group
    assert layout.together() and group.isVisible() and spot(page, 'list') == 'left' and not page.context_panel.isVisible()
    assert not page.context_expand_button.isChecked() and page.cue_list_toggle_button.isChecked()
    page.context_expand_button.click(); settle()
    assert page.context_panel.isVisible() and not page.source_tabs.isVisible() and layout.open == {'list', 'tools'}
    group.tabs.setCurrentIndex(0); settle()
    assert page.source_tabs.isVisible() and not page.context_panel.isVisible()
    layout.close('list'); settle()
    assert page.context_panel.isVisible() and group.tabs.isTabVisible(1) and not group.tabs.isTabVisible(0)
    layout.close('tools'); settle()
    assert not group.isVisible() and page.upper_splitter.sizes()[0] == 0


def test_closing_and_coming_back(app, workbench, own_file):
    page, layout = workbench, workbench.panel_layout
    width = page.context_panel.width()
    layout.close('tools'); settle()
    assert not page.context_panel.isVisible() and not page.context_expand_button.isChecked()
    assert page.upper_splitter.sizes()[2] == 0
    layout.store.flush()
    assert json.loads(own_file.read_text('utf-8'))['current']['closed'] == ['tools']
    # A command that needs a tool page opens it again, where it was.
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    show_tool_panel(page, 'motion'); settle()
    assert spot(page, 'tools') == 'right' and page.context_expand_button.isChecked() and layout.open == {'list', 'tools'}
    assert page.context_drawer.currentIndex() == page.motion_tab_index
    assert abs(page.context_panel.width() - width) <= 3 and width > 400, 'as wide as it was, not its least'
    layout.close('list'); settle()
    menu = QMenu()
    from twobyteasr.studio.panel_layout_ui import fill_workspace_menu
    fill_workspace_menu(layout, menu)
    row = next(action for action in menu.actions() if action.text() == layout.title('list'))
    assert row.isCheckable() and not row.isChecked()
    row.trigger(); settle()
    assert spot(page, 'list') == 'left' and page.cue_list_toggle_button.isChecked()


def test_a_needed_panel_opens_below_too_and_the_shortcut_page_puts_things_back(app, workbench):
    page, layout = workbench, workbench.panel_layout
    layout.move('tools', 'bottom_right'); layout.close('tools'); settle()
    page._toggle_drawer(page.motion_tab_index); settle()
    assert spot(page, 'tools') == 'bottom_right'
    layout.move('tools', 'left'); page.cue_list_toggle_button.click(); settle()
    assert page.source_tabs.isVisible() and layout.together()
    page._show_shortcut_settings(); settle()
    assert page.context_panel.isVisible()
    page._request_close_shortcut_settings(); settle()
    assert page.source_tabs.isVisible() and not page.context_panel.isVisible() and layout.open == {'list', 'tools'}


def test_save_switch_update_rename_delete_and_default(app, workbench, own_file):
    page, layout = workbench, workbench.panel_layout
    layout.move('tools', 'left'); layout.move('list', 'bottom_left'); settle()
    page.upper_splitter.setSizes([520, 1400, 0]); page.workspace_splitter.setSizes([420, 520]); settle()
    key = layout.save_as('  我的  剪辑  ')
    assert key == 'user:我的 剪辑' and layout.store.active == key

    def tracks():                       # a share: the hint line over the workbench may come or go meanwhile
        return page.lower_splitter.height() / page.workspace_splitter.height()
    width, before = page.context_panel.width(), tracks()
    layout.use('picture'); settle()
    assert (spot(page, 'list'), spot(page, 'tools')) == ('bottom_left', 'bottom_right')
    layout.use('captions'); settle()
    assert spot(page, 'tools') is None and page.source_tabs.width() > 600
    layout.use('edit'); settle()
    assert spot(page, 'list') is None and spot(page, 'tools') == 'right'
    layout.use(key); settle()
    assert (spot(page, 'list'), spot(page, 'tools')) == ('bottom_left', 'left')
    assert abs(page.context_panel.width() - width) <= 2 and abs(tracks() - before) < .01
    layout.move('tools', 'right'); layout.save_as('我的 剪辑'); layout.use('default'); layout.use(key); settle()
    assert spot(page, 'tools') == 'right' and len(layout.store.saved) == 1
    layout.save_as('另一个')
    assert not layout.rename('另一个', '我的 剪辑') and layout.rename('另一个', '第二个')
    assert list(layout.store.saved) == ['我的 剪辑', '第二个'] and layout.store.active == 'user:第二个'
    layout.forget('第二个')
    assert layout.store.active == 'default' and spot(page, 'tools') == 'right', 'deleting one leaves the screen alone'
    layout.use('default'); layout.store.flush(); settle()
    kept = json.loads(own_file.read_text('utf-8'))
    assert kept['current'] is None and [row['name'] for row in kept['saved']] == ['我的 剪辑']


def test_the_last_layout_is_there_at_the_next_start(app, workbench, own_file, monkeypatch, tmp_path):
    page, layout = workbench, workbench.panel_layout
    layout.move('list', 'bottom_right'); layout.close('tools'); settle()
    page.lower_splitter.setSizes([0, 1000, 500]); page.lower_splitter.splitterMoved.emit(1000, 2)
    layout._leave()                                            # the app closes before the divider's pause is over
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    again = SubtitleStudioPage()
    try:
        monkeypatch.setattr(again, '_generate_waveform', lambda *_a, **_k: None)
        again.resize(1600, 1000); again.show(); again.open_project(page.project_path); settle()
        assert spot(again, 'list') == 'bottom_right' and spot(again, 'tools') is None
        assert again.panel_layout.custom and not again.context_expand_button.isChecked()
        assert abs(again.source_tabs.width() - page.source_tabs.width()) <= 4
    finally:
        again.close_page(); again.deleteLater()


NEWER = '{"version": 7, "current": {"places": {"list": "ceiling"}}}'


@pytest.mark.parametrize('content', [
    '{"version": 1, "current"', '[]', NEWER, '[' * 100_000,
    '{"version": 1, "current": {"places": {"list": "ceiling", "tools": "left"}}, "saved": [{"name": "x"}, 5, null], "active": "user:gone"}',
    '{"version": 1, "current": {"places": {"list": "left"}}}'],
    ids=['cut off', 'a list', 'newer', 'too deep', 'unknown place', 'a panel missing'])
def test_a_bad_or_newer_file_is_no_layout_and_is_kept(own_file, content):
    own_file.write_text(content, 'utf-8')
    store = WorkspaceStore()
    assert store.current is None and store.saved == {} and store.active == 'default'
    assert own_file.read_text('utf-8') == content, 'not touched until there is something to keep'
    store.current = DEFAULT.moved(places={'list': 'left', 'tools': 'left'})
    store.save(); store.flush()
    assert WorkspaceStore().current.places['tools'] == 'left'
    kept = own_file.with_suffix('.unread.json')
    assert kept.exists() == (not content.startswith('{"version": 1, "current":'))
    if kept.exists():
        assert kept.read_text('utf-8') == content


def test_the_workbench_opens_with_a_newer_file(app, own_file, request):
    own_file.write_text(NEWER, 'utf-8')
    page = request.getfixturevalue('workbench')
    assert spot(page, 'list') == 'left' and spot(page, 'tools') == 'right' and not page.panel_layout.custom
    assert own_file.read_text('utf-8') == NEWER


def test_a_project_keeps_the_sizes_older_versions_read(app, workbench):
    page, layout = workbench, workbench.panel_layout
    own = page._live_view_fields()['layout']['upper_sizes']
    assert own == page.upper_splitter.sizes() and min(own) > 100
    layout.move('list', 'right'); layout.move('tools', 'bottom_left'); settle()
    page.project.studio_state['layout'] = {'upper_sizes': [301, 900, 402]}
    assert page._live_view_fields()['layout']['upper_sizes'] == [301, 900, 402]
    del page.project.studio_state['layout']
    sizes = page._live_view_fields()['layout']['upper_sizes']
    assert len(sizes) == 3 and min(sizes) > 100 and sum(sizes) == sum(page.upper_splitter.sizes())


def test_bad_numbers_fall_back_one_by_one():
    layout = read_layout({'places': {'list': 'right', 'tools': 'right'}, 'closed': 'list', 'front': 3,
                          'widths': {'left': 'wide', 'right': 99, 'bottom_left': float('nan'), 'bottom_right': True},
                          'timeline': None})
    assert layout.places == {'list': 'right', 'tools': 'right'} and layout.closed == frozenset() and layout.front == 'tools'
    assert layout.widths == {**DEFAULT.widths, 'right': .7} and layout.timeline == DEFAULT.timeline
    assert read_layout({'places': {}}) is None and read_layout('x') is None


def test_a_layout_made_on_a_big_screen_opens_in_a_small_window(app, workbench):
    page, layout = workbench, workbench.panel_layout
    page.resize(2560, 1400); settle()
    layout.use('picture'); settle()
    assert (spot(page, 'list'), spot(page, 'tools')) == ('bottom_left', 'bottom_right')
    host = page.workspace_host
    page.setMinimumSize(0, 0); host.setParent(None)            # the bar over it is wider than a small window
    host.setMinimumSize(1, 1)                                  # as the main window lets its pages be smaller than they ask
    try:
        for size in ((1097, 617), (1280, 700), (1536, 820), (2560, 1400)):
            host.resize(*size); host.show(); settle(250)
            assert page.workspace_splitter.width() <= size[0] + 2
            assert page.timeline_host.width() >= layout._middle_width('lower') - 2
            assert page.center_splitter.height() >= 120
            for panel in layout.panels.values():
                assert panel.isHidden() or panel.width() >= layout._least(panel) - 2
            narrow = size[0] < sum(layout._least(p) for p in layout.panels.values()) + layout._middle_width('lower') + 12
            assert layout.together() == narrow
        assert not layout.together(), 'room again: both beside the tracks'
    finally:
        page.layout().addWidget(host); settle()


def test_full_screen_and_back_and_the_export_page_keep_the_layout(app, workbench):
    page, layout = workbench, workbench.panel_layout
    layout.move('tools', 'bottom_right'); settle()
    width = page.context_panel.width()
    page.showFullScreen(); settle(60); page.showNormal(); page.resize(1600, 1000); settle(250)
    assert spot(page, 'tools') == 'bottom_right' and spot(page, 'list') == 'left'
    assert abs(page.context_panel.width() - width) <= 40
    page.workspace_splitter.hide(); page.workspace_splitter.show(); settle()
    assert spot(page, 'tools') == 'bottom_right' and layout.open == {'list', 'tools'}


# ---------------------------------------------------------------- by hand
def mouse(widget, kind, point, buttons=Qt.MouseButton.LeftButton, button=None):
    button = button or (Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton)
    event = QMouseEvent(kind, QPointF(widget.mapFromGlobal(point)), QPointF(point), button, buttons,
                        Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(widget, event)


def grip(page, name):
    """(the widget under the pointer, a global point) on a panel's header."""
    if name == 'list':
        bar = page.source_tabs.tabBar()
        return bar, bar.mapToGlobal(bar.tabRect(0).center())
    panel = page.context_panel
    return panel, panel.mapToGlobal(QPoint(panel.width() // 2, 8))


def drag_to(page, name, place, *, drop=True):
    layout = page.panel_layout
    widget, start = grip(page, name)
    mouse(widget, QEvent.Type.MouseButtonPress, start)
    mouse(widget, QEvent.Type.MouseMove, start + QPoint(30, 12))
    assert layout.drag.panel == name
    rect, _text = layout.drag.guide.zones[place]
    end = layout.drag.guide.mapToGlobal(rect.center())
    mouse(widget, QEvent.Type.MouseMove, end)
    assert layout.drag.guide.target == place and layout.drag.guide.isVisible()
    if drop:
        mouse(widget, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton)
        settle()
    return widget, end


@pytest.mark.parametrize('name,place', [('list', 'bottom_left'), ('list', 'right'), ('tools', 'bottom_right'), ('tools', 'left')])
def test_a_header_dragged_to_a_place(app, workbench, name, place):
    page, layout = workbench, workbench.panel_layout
    sizes = page.upper_splitter.sizes()
    widget, _start = grip(page, name)
    drag_to(page, name, place, drop=False)
    assert page.upper_splitter.sizes() == sizes, 'nothing is laid out while it is dragged'
    mouse(widget, QEvent.Type.MouseButtonRelease, layout.drag.guide.mapToGlobal(layout.drag.guide.zones[place][0].center()),
          Qt.MouseButton.NoButton)
    settle()
    assert spot(page, name) == place and not layout.drag.guide.isVisible() and layout.drag.panel is None
    assert QApplication.overrideCursor() is None


def test_escape_another_button_and_nowhere_leave_it(app, workbench):
    page, layout = workbench, workbench.panel_layout
    widget, end = drag_to(page, 'tools', 'bottom_left', drop=False)
    for kind in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
        QApplication.sendEvent(page, QKeyEvent(kind, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert layout.drag.panel is None and not layout.drag.guide.isVisible()
    mouse(widget, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton); settle()
    assert spot(page, 'tools') == 'right' and not layout.custom
    widget, end = drag_to(page, 'list', 'bottom_left', drop=False)
    mouse(widget, QEvent.Type.MouseButtonPress, end, Qt.MouseButton.LeftButton | Qt.MouseButton.RightButton, Qt.MouseButton.RightButton)
    mouse(widget, QEvent.Type.MouseButtonRelease, end, Qt.MouseButton.NoButton); settle()
    assert spot(page, 'list') == 'left' and QApplication.overrideCursor() is None
    widget, _end = drag_to(page, 'list', 'bottom_left', drop=False)
    over_picture = page.center_splitter.mapToGlobal(page.center_splitter.rect().center())
    mouse(widget, QEvent.Type.MouseMove, over_picture)
    assert layout.drag.guide.target is None
    mouse(widget, QEvent.Type.MouseButtonRelease, over_picture, Qt.MouseButton.NoButton); settle()
    assert spot(page, 'list') == 'left' and not layout.custom


def test_switching_to_another_app_ends_the_drag(app, workbench, monkeypatch):
    """PySide hands the state change over as a plain QEvent: the state itself is the application's to ask."""
    page, drag = workbench, workbench.panel_layout.drag
    drag_to(page, 'list', 'right', drop=False)
    for state, going_on in ((Qt.ApplicationState.ApplicationActive, True), (Qt.ApplicationState.ApplicationInactive, False)):
        monkeypatch.setattr(QApplication, 'applicationState', staticmethod(lambda state=state: state))
        QApplication.sendEvent(app, QEvent(QEvent.Type.ApplicationStateChange))
        assert drag.guide.isVisible() is going_on and (drag.panel is not None) is going_on
    settle()
    assert spot(page, 'list') == 'left' and QApplication.overrideCursor() is None


def test_a_click_on_a_tab_or_the_body_is_no_drag(app, workbench):
    page, layout = workbench, workbench.panel_layout
    bar = page.source_tabs.tabBar()
    QTest.mouseClick(bar, Qt.MouseButton.LeftButton, pos=bar.tabRect(1).center()); settle()
    assert page.source_tabs.currentIndex() == 1 and layout.drag.panel is None
    body = page.context_panel.mapToGlobal(QPoint(40, page.context_panel.height() - 30))
    mouse(page.context_panel, QEvent.Type.MouseButtonPress, body)
    mouse(page.context_panel, QEvent.Type.MouseMove, body + QPoint(90, 0))
    assert layout.drag.panel is None
    mouse(page.context_panel, QEvent.Type.MouseButtonRelease, body, Qt.MouseButton.NoButton)


def test_the_header_menu_moves_joins_and_closes(app, workbench):
    from twobyteasr.studio.panel_layout_ui import fill_panel_menu
    page, layout = workbench, workbench.panel_layout

    def choose(name, text):
        menu = QMenu()
        fill_panel_menu(layout, name, menu)
        next(action for action in menu.actions() if action.text() == text).trigger()
        settle()
        return menu
    menu = choose('tools', '右下（时间轴右边）')
    assert spot(page, 'tools') == 'bottom_right'
    fill_panel_menu(layout, 'tools', menu)
    assert [action.text() for action in menu.actions() if action.isChecked()] == ['右下（时间轴右边）']
    choose('tools', '和「字幕列表」放在一起')
    assert layout.together() and page.context_panel.isVisible()
    menu = choose('tools', '右侧')
    assert spot(page, 'tools') == 'right' and spot(page, 'list') == 'left' and menu.actions()[-1].menu() is not None
    choose('list', '关闭「字幕列表」')
    assert spot(page, 'list') is None
    assert workspace_store.FILE.endswith('.json')


def test_a_folded_toolbar_still_has_the_workspaces(app, workbench):
    """The narrow top bar puts the 工作区 button's own menu into •••."""
    page = workbench
    menu = page.workspace_menu_button.menu()
    menu.aboutToShow.emit()
    texts = [action.text() for action in menu.actions()]
    assert '默认' in texts and '恢复默认布局' in texts and page.panel_layout.title('tools') in texts
    assert page.workspace_menu_button in page._studio_toolbar_collapse_order


def test_the_texts_have_a_place_in_every_language():
    """The parts joined at run time: each is one text of its own for the catalogs."""
    from twobyteasr.studio.panel_layout_ui import PLACE_NAMES
    assert set(PLACE_NAMES) == set(PLACES) and len(set(PLACE_NAMES.values())) == 4
    assert [key for key, _name, _layout in workspace_store.BUILT_IN] == ['default', 'edit', 'captions', 'picture']
