"""One-click workspace presets exercise the existing layout, draft and shortcut owners."""
from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QInputMethodEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_workspace_coordination import (  # noqa: F401 - isolated Studio fixtures
    app, own_file, opened_studio, workbench, finish_workspace_teardown, settle_open, window_state,
)
from tests.test_panel_layout_20261216 import settle, spot
from tests.test_w2e_object_mask_and_tracking import movie, studio_masks  # noqa: F401
from twobyteasr.studio.studio_context_tabs import CONTEXT_TAB_IDS
from twobyteasr.studio.workspace_store import (
    DEFAULT, MODES, PROFESSIONAL_MODE, SUBTITLE_MODE, WorkspaceStore,
)


def test_older_layouts_are_left_alone_and_both_choices_are_localized(own_file):
    from twobyteasr.studio.shortcut_registry import ACTIONS
    assert not own_file.exists()
    assert WorkspaceStore().current is None
    original = DEFAULT.moved(timeline=.59, tool='motion', closed=frozenset({'list'}))
    raw = dict(version=1, active='user:既有', current=original.as_dict(),
               saved=[dict(name='既有', layout=original.as_dict())])
    body = json.dumps(raw).encode('utf-8')
    own_file.write_bytes(body)
    old = WorkspaceStore()
    assert old.current == original == old.named(old.active)
    assert old.active == 'user:既有' and own_file.read_bytes() == body
    for key, label, layout in MODES:
        assert layout.tool == 'style' and layout.source == 'captions' and not layout.closed
        binding = next(a for a in ACTIONS if a.id == 'workspace_' + key)
        assert binding.label == label and not binding.default
    locales = Path(__file__).resolve().parents[1] / 'twobyteasr' / 'locales'
    for lang in ('de', 'en', 'es', 'fr', 'it', 'ja', 'ko', 'pt', 'ru', 'zh-Hant'):
        strings = json.loads((locales / (lang + '.json')).read_text('utf-8'))
        for label in ('极简字幕', '极简字幕模式', '专业剪辑', '专业剪辑模式', '画面工具'):
            assert strings.get(label, '').strip(), (lang, label)


def pick(page, key):
    button = page.workspace_modes.buttons[key]
    assert button.isVisible() and button.isEnabled()
    QTest.mouseClick(button, Qt.LeftButton)
    settle(65)
    assert page.panel_layout.store.active == key
    assert [k for k, b in page.workspace_modes.buttons.items() if b.isChecked()] == [key]


def test_minimal_hides_only_entry_points_and_restores_personal_order(workbench, own_file):
    from twobyteasr.studio.picture_bar_layout import INLINE, FULL
    from twobyteasr.studio.toolbar_more_menu import fill_picture_menu
    page = workbench
    settle_open(page)
    owner = page.panel_layout
    assert not owner.custom and not any(b.isChecked() for b in page.workspace_modes.buttons.values())
    selector = page.context_tools
    style = CONTEXT_TAB_IDS.index('style')
    motion = page.motion_tab_index
    selector.set_layout([motion, style], [0, motion])
    order, hidden = selector.order[:], selector.hidden.copy()
    page.select_cue('cue')
    page.timeline.set_visible_window(2400, 9200)
    before = window_state(page)
    pick(page, SUBTITLE_MODE)
    assert spot(page, 'list') == 'left' and spot(page, 'tools') == 'right'
    assert page.context_drawer.currentIndex() == style
    assert page.cue_table.isVisible() and page.source_tabs.currentIndex() == 0
    assert page.studio_export_button.isVisible() and page.studio_export_button.isEnabled()
    assert page.studio_export_button.property('emphasis') == 'accent'
    assert page.studio_render_button.property('emphasis') != 'accent'
    assert page.context_title.text() == '字幕样式' and not selector.isVisible()
    header = owner.drag._headers[id(page.context_panel)]
    assert header(page.context_header.geometry().center()) == 'tools'
    assert header(QPoint(12, page.context_header.geometry().bottom() + 1)) is None
    for width in (1280, 1920, 1600):
        page.resize(width, 900)
        settle(100)
        for widget in (page.object_mask_button, page.object_mask_tool_button, page.new_layer_button,
                       page.output_add_button, page.audio_process_button, *page._timeline_bar_fit.artwork):
            assert not widget.isVisible(), widget.toolTip()
        assert page.add_subtitle_button.isVisible()
    page.picture_bar_layout.choose(INLINE, remember=False)
    assert '3D' not in page.picture_more_button.toolTip()
    menu = QMenu(page)
    fill_picture_menu(page, menu)
    assert not any('3D' in action.text() for action in menu.actions())
    page.picture_bar_layout.choose(FULL, remember=False)
    assert not page.space_view_switch.isVisible()
    page.context_drawer.setCurrentIndex(motion)
    settle()
    assert [i for i, button in enumerate(selector.buttons) if button.isVisible()] == [style, motion]
    assert not selector.manage_button.isVisible()
    selector.buttons[style].click()
    settle()
    assert not selector.isVisible()
    owner.close('list')
    pick(page, SUBTITLE_MODE)
    assert page.source_tabs.isVisible() and owner.store.previous[0] == 'default'
    owner.store.flush()
    assert WorkspaceStore().active == SUBTITLE_MODE
    pick(page, PROFESSIONAL_MODE)
    assert (selector.order, selector.hidden) == (order, hidden)
    assert selector.isVisible() and selector.manage_button.isVisible()
    assert not selector.buttons[motion].isVisible()
    assert page.object_mask_tool_button.isVisible() and page.new_layer_button.isVisible()
    assert page.output_add_button.isVisible() and page.studio_render_button.property('emphasis') == 'accent'
    assert '3D' in page.picture_more_button.toolTip()
    menu.clear()
    fill_picture_menu(page, menu)
    assert any('3D' in action.text() for action in menu.actions())
    assert window_state(page) == before
    owner.store.flush()
    restored = WorkspaceStore(own_file)
    assert restored.active == PROFESSIONAL_MODE and restored.previous[0] == SUBTITLE_MODE
    assert owner.restore_previous()
    assert page.workspace_modes.buttons[SUBTITLE_MODE].isChecked() and not selector.isVisible()


def test_ime_rejection_and_uncommitted_draft_survive_button_menu_and_shortcut(workbench, own_file):
    from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
    page = workbench
    settle_open(page)
    page.activateWindow()
    page.resize(1280, 820)
    pick(page, PROFESSIONAL_MODE)
    assert begin_list_inline_edit(page, 'cue', 'original')
    settle(40)
    editor = page._list_inline_editor
    field = editor.fields['original']
    field.setPlainText('草稿')
    field.setFocus()
    settle()
    before = window_state(page)
    QApplication.sendEvent(field, QInputMethodEvent('pin', []))
    QTest.mouseClick(page.workspace_modes.buttons[SUBTITLE_MODE], Qt.LeftButton)
    assert page.panel_layout.store.active == PROFESSIONAL_MODE
    assert page.workspace_modes.buttons[PROFESSIONAL_MODE].isChecked()
    assert not page.workspace_modes.buttons[SUBTITLE_MODE].isChecked()
    committed = QInputMethodEvent()
    committed.setCommitString('拼')
    QApplication.sendEvent(field, committed)
    draft = field.toPlainText()
    assert '拼' in draft
    pick(page, SUBTITLE_MODE)
    assert editor.is_open and field.hasFocus() and field.toPlainText() == draft
    assert editor.width() == editor._row_area().width()
    assert page.cue_table.viewport().rect().contains(editor.geometry())
    menu = page.workspace_menu_button.menu()
    menu.aboutToShow.emit()
    actions = [a for a in menu.actions() if a.isCheckable() and a.data()]
    assert [a.data() for a in actions[:2]] == [SUBTITLE_MODE, PROFESSIONAL_MODE]
    assert actions[0].isChecked()
    actions[1].trigger()
    settle()
    assert page.workspace_modes.buttons[PROFESSIONAL_MODE].isChecked()
    assert editor.is_open and field.hasFocus() and field.toPlainText() == draft
    assert editor.width() == editor._row_area().width()
    assert page.cue_table.viewport().rect().contains(editor.geometry())
    assert editor.rect().contains(editor.hint_label.geometry())
    row = page.cue_model.row_for_cue_id(editor.cue_id)
    if page.cue_table.reading and editor.height() <= page.cue_table.rowHeight(row):
        assert page.cue_table.visualRect(page.cue_model.index(row, 3)).contains(editor.geometry())
    assert window_state(page) == before and page.project.cues[0].text == '你好'
    editor.cancel()
    page._command_callbacks['workspace_subtitles']()
    assert page.workspace_modes.buttons[SUBTITLE_MODE].isChecked()
    page._command_callbacks['workspace_professional']()
    assert page.workspace_modes.buttons[PROFESSIONAL_MODE].isChecked()


def test_restore_disabled_and_previous_custom_layout(workbench, own_file, monkeypatch):
    page = workbench
    owner = page.panel_layout
    settle_open(page)
    owner.move('tools', 'bottom_right')
    assert owner.save_as('个人') == 'user:个人'
    pick(page, SUBTITLE_MODE)
    assert owner.restore_previous()
    assert owner.store.active == 'user:个人' and spot(page, 'tools') == 'bottom_right'
    assert page.object_mask_tool_button.isVisible()
    pick(page, SUBTITLE_MODE)
    monkeypatch.setattr(page, '_studio_preferences', lambda: {'restore_layout': False})
    owner.open_for_project()
    settle()
    assert owner.store.active == 'default' and not page._minimal_workspace
    assert not any(b.isChecked() for b in page.workspace_modes.buttons.values())
    assert page.context_tools.isVisible() and page.new_layer_button.isVisible()
    assert owner.store.saved['个人'].places['tools'] == 'bottom_right'


def test_active_mask_remains_visible_until_user_leaves_it(studio_masks, own_file):
    from tests.test_w2e_object_mask_and_tracking import drag
    page, controller = studio_masks
    assert page.object_mask_button.isVisible()
    controller.set_tool('rect')
    drag(controller, (30, 20), (90, 60))
    current = controller.current()
    assert current is not None
    before = page.undo_stack.index()
    pick(page, SUBTITLE_MODE)
    assert controller.opened and controller.current() == current
    assert page.object_mask_tool_button.isChecked() and page.object_mask_tool_button.isVisible()
    assert page.undo_stack.index() == before
    page._set_timeline_tool('selection')
    settle()
    assert not controller.opened and not page.object_mask_tool_button.isVisible()
    pick(page, PROFESSIONAL_MODE)
    assert page.object_mask_tool_button.isVisible() and page.object_mask_button.isVisible()
    assert page.undo_stack.index() == before
    assert not page.object_mask_tool_button.isChecked()
