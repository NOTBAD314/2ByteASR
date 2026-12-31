"""Cross-panel handoffs and failure cases for the existing Studio page."""
from __future__ import annotations

import json

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from tests.test_panel_layout_20261216 import app, own_file, settle, workbench as opened_studio  # noqa: F401
from tests.test_workspace_coordination import finish_workspace_teardown, workbench  # noqa: F401
from twobyteasr.studio.workspace_store import WorkspaceStore


def test_both_toolbar_folds_and_per_task_width_memory(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    p.upper_splitter.setSizes([535, 1000, 555])
    settle()
    sizes = p.upper_splitter.sizes()
    for name in ('cue_list', 'context'):
        p._set_major_panel_visible(name, False)
        settle()
        p._set_major_panel_visible(name, True)
        settle()
        assert max(abs(a-b) for a, b in zip(p.upper_splitter.sizes(), sizes)) <= 2
    assert not owner.custom
    owner.use('captions')
    settle()
    original = p.source_tabs.width()
    p.upper_splitter.setSizes([450, 1600, 0])
    p.upper_splitter.splitterMoved.emit(450, 1)
    desired = p.source_tabs.width()
    assert abs(original - desired) > 20
    owner.use('style')
    owner.store.flush()
    assert 'captions' in WorkspaceStore(own_file).sizes
    owner.use('captions')
    settle()
    assert abs(p.source_tabs.width() - desired) <= 2
    owner.reset()
    settle()
    assert abs(p.source_tabs.width() - original) <= 2


def test_unsaved_draft_in_folded_list_is_still_owned_by_formal_save(app, workbench, own_file):
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.studio.cue_list_inline_edit import begin_list_inline_edit
    p = workbench
    # The source fixture declares audio on one-byte placeholder files. Do
    # not start an audio output for this text-only edit and save.
    p.audio_engine.set_output_suppressed(True)
    p._silent_preview_selected = True
    p.activateWindow()
    assert begin_list_inline_edit(p, 'cue', 'original')
    editor = p._list_inline_editor
    field = editor.fields['original']
    field.setPlainText('自己按保存才提交')
    old = p.undo_stack.index()
    assert p.panel_layout.use('audio')
    settle()
    assert not editor.isVisible() and editor.has_pending_changes() and editor.is_open
    assert p.cue_model.cue_at(0).text == '你好' and p.undo_stack.index() == old
    done = []
    p.save(on_finished=lambda path, error: done.append((path, error)))
    for _ in range(200):
        if done:
            break
        QTest.qWait(20)
    assert done and done[0][1] is None
    assert p.cue_model.cue_at(0).text == '自己按保存才提交'
    assert load_project(done[0][0]).cues[0].text == '自己按保存才提交'
    assert p.undo_stack.index() == old + 1
    assert not editor.is_open
    p.panel_layout.use('default')
    p.undo_stack.undo()
    assert p.project.cues[0].text == '你好'


def test_pointer_over_panel_wins_over_focus_and_restores_on_second_press(app, workbench, own_file, monkeypatch):
    p, owner = workbench, workbench.panel_layout
    p.activateWindow()
    p.timeline.setFocus()
    # Supply only the pointer position. Qt must find the actual child under it.
    point = p.cue_table.viewport().mapToGlobal(QPoint(35, 35))
    monkeypatch.setattr(QCursor, 'pos', staticmethod(lambda: point))
    assert owner.view.under_pointer() == 'list'
    assert p._dispatch_shortcut_key('F9')
    settle()
    assert owner.view.only == 'list' and p.source_tabs.width() > p.width() * .9
    point = p.workspace_menu_button.mapToGlobal(QPoint(2, 2))
    assert p._dispatch_shortcut_key('F9')
    settle()
    assert not owner.view.only and p.timeline.isVisible()
    assert owner.focus_panel('preview')
    assert p._dispatch_shortcut_key('Ctrl+F9')
    assert owner.view.only == 'preview'
    assert p._dispatch_shortcut_key('Ctrl+F9')
    assert not owner.view.only


def test_switching_does_not_discard_unapplied_shortcuts_or_custom_names(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    owner.use('captions')
    key = owner.save_as('我 & 朋友')
    p._show_shortcut_settings()
    active = p._shortcut_settings_panel
    assert not owner.use('style')
    assert p._shortcut_settings_panel is active and owner.store.active == key
    p._request_close_shortcut_settings()
    settle()
    assert owner.use('style')
    assert owner.cycle_saved() and owner.store.active == key
    assert owner.rename('我 & 朋友', 'A')
    assert owner.use('audio')
    owner.forget('A')
    assert not owner.restore_previous()
    owner.store.flush()
    assert json.loads(own_file.read_text(encoding='utf8'))['saved'] == []


def test_rebuilding_menus_keeps_only_the_live_submenus(app, workbench, own_file):
    from PySide6.QtCore import QCoreApplication, QEvent
    p = workbench
    p.panel_layout.save_as('One')
    menu = p.workspace_menu_button.menu()
    def prepare():
        menu.aboutToShow.emit()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        return len(menu.findChildren(QMenu))
    baseline = prepare()
    for _ in range(12):
        count = prepare()
    assert count == baseline and count < 6
    assert p.panel_layout.store.active == 'user:One'


def test_reset_during_pending_divider_and_bad_display_do_not_change_selection(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    p.select_cue('cue')
    owner.use('edit')
    p.upper_splitter.setSizes([0, 1010, 520])
    p.upper_splitter.splitterMoved.emit(1010, 2)
    assert owner.reset()
    assert 'edit' not in owner.store.sizes
    assert not owner.set_preview('second', 'N14-no-display')
    assert not owner.view.preview.outside
    assert p.selected_cue_id == 'cue'
    assert not owner.set_preview('broken')
    assert owner.store.active == 'edit'
    owner.store.flush()
    reloaded = WorkspaceStore(own_file)
    assert reloaded.current.preview == 'docked'
    assert not reloaded.sizes


def test_window_creation_failure_keeps_every_original_widget(app, workbench, own_file, monkeypatch):
    from twobyteasr.studio import workspace_panels
    p, owner = workbench, workbench.panel_layout
    original = p.video, p.cue_table, p.context_panel, p.timeline, list(p.loads)

    def fail(*args):
        raise RuntimeError('simulated window allocation failure')

    with monkeypatch.context() as patch:
        patch.setattr(owner.view.preview, '_create', fail)
        patch.setattr(workspace_panels, 'PanelWindow', fail)
        assert not owner.set_preview('window')
        assert not owner.float_panel('tools', True)
    settle()
    assert (p.video, p.cue_table, p.context_panel, p.timeline, p.loads) == original
    assert p.video.window() is p.window() and owner.layout.preview == 'docked'
    assert p.context_panel.window() is p.window() and not owner.layout.floating
    assert owner._busy == 0 and not owner.view.changing
    assert owner.use('edit') and owner.restore_previous()


def test_document_view_never_records_an_empty_borrowed_center(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    owner.use('audio')
    before = p._live_view_fields()['layout']
    assert owner.set_preview('window')
    settle()
    visible = p._live_view_fields()['layout']
    assert visible['center_sizes'] == before['center_sizes']
    assert len(visible['workspace_sizes']) == 2 and all(v > 0 for v in visible['workspace_sizes'])
    assert len(visible['upper_sizes']) == 3 and visible['upper_sizes'][1] > 0
    assert owner.set_preview('docked')
    assert p.center_splitter.count() == 1


def test_rebinding_updates_the_workspace_button_hint(app, workbench, own_file):
    p = workbench
    assert 'F9' in p.workspace_menu_button.toolTip()
    p._shortcut_values['workspace_maximize'] = 'Ctrl+F10'
    p._install_shortcuts()
    assert 'Ctrl+F10' in p.workspace_menu_button.toolTip() and 'F9' not in p.workspace_menu_button.toolTip()


def test_narrow_toolbar_keeps_the_end_command_and_restores_translations(app, workbench, own_file):
    p = workbench
    p.resize(1024, 660)
    settle(240)
    assert p.width() == 1024
    for button in (p.studio_render_button, p.workspace_more_button, p.studio_close_button):
        assert button.isVisible() and button.parentWidget().rect().contains(button.geometry())
    if not p.bilingual_toggle_button.isVisible():
        menu = p.workspace_more_button.menu()
        menu.aboutToShow.emit()
        assert any(a.menu() is p.bilingual_toggle_button.menu() for a in menu.actions())
    p.resize(2100, 1050)
    settle(220)
    assert p.bilingual_toggle_button.isVisible() and p.workspace_menu_button.isVisible()
    assert p.studio_export_button.isVisible()


def test_repeated_preset_keeps_the_previous_snapshot_and_dock_width(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    assert owner.use('captions')
    width = p.source_tabs.width()
    assert owner.float_panel('list', True)
    owner.view.panels.windows['list'].resize(492, 680)
    settle(40)
    assert owner.float_panel('list', False)
    settle()
    assert abs(p.source_tabs.width() - width) <= 2
    assert owner.use('style')
    assert owner.use('style')
    assert owner.restore_previous() and owner.store.active == 'captions'
    assert owner.restore_previous() and owner.store.active == 'style'


def test_text_selection_direction_and_tool_page_across_hidden_panels(app, workbench, own_file):
    p, owner = workbench, workbench.panel_layout
    p.activateWindow()
    assert owner.use('captions')
    field = p.cue_search
    field.setFocus()
    field.setText('你好')
    settle(140)
    field.setSelection(2, -2)
    assert field.cursorPosition() == 0 and field.selectedText() == '你好'
    assert owner.use('audio') and owner.restore_previous()
    settle(60)
    assert field.hasFocus() and field.cursorPosition() == 0 and field.selectedText() == '你好'
    assert owner.use('highlights')
    panel = p._highlight_surface
    assert panel.clips_tab_button.isChecked()
    panel.rough_tab_button.click()
    assert panel.cut_panel.isVisible()
    assert owner.use('style') and owner.restore_previous()
    assert panel.cut_panel.isVisible() and panel.rough_tab_button.isChecked()


def test_caption_float_draft_is_not_committed_by_workspaces(app, workbench, own_file):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    p = workbench
    p.select_cue('cue')
    p._open_caption_editor('cue', 'original')
    settle(70)
    p.subtitle_edit_input.setPlainText('草稿〇')
    draft = p._caption_draft
    assert draft is not None
    button = p.workspace_menu_button
    pos = button.rect().center()
    event = QMouseEvent(QEvent.MouseButtonPress, pos, button.mapToGlobal(pos),
                        Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    p.eventFilter(button, event)
    assert p.panel_layout.use('audio')
    settle(120)
    assert p._caption_draft is draft and p.subtitle_edit_input.toPlainText() == '草稿〇'
    assert p.project.cues[0].text == '你好' and p.undo_stack.isClean()
    p._cancel_canvas_inline_edit()
