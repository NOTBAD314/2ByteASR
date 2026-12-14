"""Double-click a caption list row edits it in place (2026-12-09).

The canvas caption card stays for canvas clicks / the edit button / E; the
list edits right in the row: one field, or translation over original in the
bilingual view (Tab switches), Enter commits, Ctrl+Enter commits and moves to
the next caption with a seek, Esc discards and gives the keyboard back.
"""
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem

from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st


def _cues():
    return [
        StudioCue('c1', 1000, 3000, 'first caption', speaker_id='S01'),
        StudioCue('c2', 3200, 5200, 'second caption', speaker_id='S01'),
        StudioCue('c3', 5400, 7400, 'third caption', speaker_id='S02'),
    ]


def _row_point(page, cue_id, where='center'):
    app = QApplication.instance()
    index = page.cue_model.index(page.cue_model.row_for_cue_id(cue_id), 3)
    page.cue_table.scrollTo(index)
    app.processEvents()
    rect = page.cue_table.visualRect(index)
    assert rect.isValid()
    if where == 'center':
        return rect.center()
    option = QStyleOptionViewItem()
    option.rect = rect
    option.font = page.cue_table.font()
    cue = page.cue_model.cue_at(index.row())
    layout = page.cue_reading_delegate._bilingual_layout(option, page.cue_model, cue)
    top = layout['primary_top'] if where == 'primary' else layout['secondary_top']
    return QPointF(rect.left() + 40, top + 4).toPoint()


def _double_click(page, cue_id, where='center'):
    point = _row_point(page, cue_id, where)
    QTest.mouseClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.mouseDClick(page.cue_table.viewport(), Qt.MouseButton.LeftButton, pos=point)
    QTest.qWait(40)
    return page._list_inline_editor


def _bilingual(page):
    page.project.generation_metadata['language'] = 'en'
    page.project.generation_metadata['translations'] = {'c1': '第一句', 'c2': '第二句', 'c3': '第三句'}
    st.migrate(page.project)
    page.cue_model.set_project(page.project)
    page._set_cue_list_view('reading', remember=False)
    from twobyteasr.studio.studio_bilingual import sync_cue_list_layer_controls
    sync_cue_list_layer_controls(page)
    QApplication.instance().processEvents()
    QTest.qWait(250)


def test_double_click_edits_in_the_row_without_the_canvas_card(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('reading', remember=False)
        page.timeline.set_subtitle_layer('original')
        start = page.undo_stack.index()
        editor = _double_click(page, 'c2')
        assert editor is not None and editor.is_open and editor.cue_id == 'c2'
        assert getattr(page, '_caption_draft', None) is None
        field = editor.fields['original']
        assert field.isVisible() and not editor.fields['translation'].isVisible()
        assert field.toPlainText() == 'second caption'
        assert page._editing_has_focus()
        row_rect = page.cue_table.visualRect(page.cue_model.index(page.cue_model.row_for_cue_id('c2'), 3))
        assert row_rect.top() <= editor.geometry().top() <= row_rect.bottom()
        field.selectAll()
        QTest.keyClicks(field, 'second caption, edited')
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert page.project.cues[1].text == 'second caption, edited'
        assert page.undo_stack.index() == start + 1
        assert not editor.is_open
        assert QApplication.focusWidget() is page.cue_table
        assert not page._editing_has_focus()
        page.undo_stack.undo()
        assert page.project.cues[1].text == 'second caption'
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_escape_discards_and_returns_the_keyboard(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('table', remember=False)
        start = page.undo_stack.index()
        editor = _double_click(page, 'c1')
        field = editor.fields['original']
        QTest.keyClicks(field, ' typed')
        QTest.keyClick(field, Qt.Key.Key_Escape)
        assert not editor.is_open
        assert page.project.cues[0].text == 'first caption'
        assert page.undo_stack.index() == start
        assert QApplication.focusWidget() is page.cue_table
        assert not page._editing_has_focus()
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_ctrl_enter_commits_seeks_and_continues_with_separate_undo_steps(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('reading', remember=False)
        page.timeline.set_subtitle_layer('original')
        seeks = []
        original_seek = page._seek
        monkeypatch.setattr(page, '_seek', lambda seconds, **kw: (seeks.append(seconds), original_seek(seconds, **kw)))
        start = page.undo_stack.index()
        editor = _double_click(page, 'c1')
        field = editor.fields['original']
        field.setPlainText('first caption A')
        QTest.keyClick(field, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
        assert page.project.cues[0].text == 'first caption A'
        assert editor.is_open and editor.cue_id == 'c2'
        assert seeks and abs(seeks[-1] - 3.2) < 1e-6
        assert page.session.selected_cue_id == 'c2'
        assert editor.fields['original'].hasFocus() or QApplication.focusWidget() is editor.fields['original']
        editor.fields['original'].setPlainText('second caption B')
        # Ctrl+Shift+Enter goes back; editing c1 again must not merge into its first edit.
        QTest.keyClick(editor.fields['original'], Qt.Key.Key_Return,
                       Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        assert editor.cue_id == 'c1'
        editor.fields['original'].setPlainText('first caption C')
        QTest.keyClick(editor.fields['original'], Qt.Key.Key_Return)
        assert [cue.text for cue in page.project.cues[:2]] == ['first caption C', 'second caption B']
        assert page.undo_stack.index() == start + 3
        page.undo_stack.undo()
        assert page.project.cues[0].text == 'first caption A'
        page.undo_stack.undo()
        assert page.project.cues[1].text == 'second caption'
        page.undo_stack.undo()
        assert page.project.cues[0].text == 'first caption'
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_bilingual_card_edits_both_layers_as_one_step_and_tab_switches(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        _bilingual(page)
        assert page.cue_model.text_layer == 'bilingual'
        start = page.undo_stack.index()
        editor = _double_click(page, 'c1', 'primary')
        assert editor.is_open
        assert editor.fields['translation'].isVisible() and editor.fields['original'].isVisible()
        assert editor.focus_layer == 'translation'
        assert editor.fields['translation'].toPlainText() == '第一句'
        assert editor.fields['original'].toPlainText() == 'first caption'
        editor.fields['translation'].setPlainText('第一句（改）')
        QTest.keyClick(editor.fields['translation'], Qt.Key.Key_Tab)
        assert editor.focus_layer == 'original'
        assert QApplication.focusWidget() is editor.fields['original']
        editor.fields['original'].setPlainText('first caption edited')
        QTest.keyClick(editor.fields['original'], Qt.Key.Key_Backtab, Qt.KeyboardModifier.ShiftModifier)
        assert editor.focus_layer == 'translation'
        QTest.keyClick(editor.fields['translation'], Qt.Key.Key_Return)
        assert page.project.cues[0].text == 'first caption edited'
        assert st.records_of(page.project)['c1']['text'] == '第一句（改）'
        assert page.undo_stack.index() == start + 1
        page.undo_stack.undo()
        assert page.project.cues[0].text == 'first caption'
        assert st.records_of(page.project)['c1']['text'] == '第一句'
        # Double-clicking the secondary line focuses the original field.
        editor = _double_click(page, 'c2', 'secondary')
        assert editor.is_open and editor.focus_layer == 'original'
        editor.cancel()
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_locked_track_and_conflicting_write_keep_the_typed_text(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('reading', remember=False)
        page.timeline.set_subtitle_layer('original')
        editor = _double_click(page, 'c1')
        field = editor.fields['original']
        field.setPlainText('draft that must survive')
        page.cue_controller.set_text('c1', 'another legitimate write')
        index = page.undo_stack.index()
        QTest.keyClick(field, Qt.Key.Key_Return)
        assert editor.is_open and field.toPlainText() == 'draft that must survive'
        assert page.project.cues[0].text == 'another legitimate write'
        assert page.undo_stack.index() == index
        assert not editor.error_label.isHidden()
        editor.cancel()
        page.timeline.locked_speakers = {'S01'}
        editor = _double_click(page, 'c2')
        assert not editor.is_open
        assert page.project.cues[1].text == 'second caption'
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_clicking_elsewhere_commits(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('reading', remember=False)
        editor = _double_click(page, 'c3')
        editor.fields['original'].setPlainText('third caption, committed by focus')
        page.timeline.setFocus(Qt.FocusReason.MouseFocusReason)
        QTest.qWait(30)
        assert not editor.is_open
        assert page.project.cues[2].text == 'third caption, committed by focus'
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_seal_undo_merge_separates_text_runs_of_one_caption():
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand, seal_undo_merge
    QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(path='seal.mp4', duration_ms=5000), cues=[StudioCue('a', 0, 1000, 'one', speaker_id='S01')])
    stack = QUndoStack()
    stack.push(SetCueFieldsCommand(project, 'a', {'text': 'one two'}, 'Edit subtitle'))
    stack.push(SetCueFieldsCommand(project, 'a', {'text': 'one two three'}, 'Edit subtitle'))
    assert stack.count() == 1
    seal_undo_merge(stack)
    stack.push(SetCueFieldsCommand(project, 'a', {'text': 'four'}, 'Edit subtitle'))
    assert stack.count() == 2
    stack.undo()
    assert project.cues[0].text == 'one two three'
    stack.undo()
    assert project.cues[0].text == 'one'


def test_save_includes_unsubmitted_list_draft_and_rejects_preedit(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        page._set_cue_list_view('reading', remember=False)
        editor = _double_click(page, 'c1')
        field = editor.fields['original']
        field.setPlainText('save this draft')
        assert page.project_controller.dirty_guard.is_dirty()
        field.composing = True
        assert page.save() is None
        assert editor.is_open and load_project(page.project_path).cues[0].text == 'first caption'
        field.composing = False
        done = []
        page.save(on_finished=lambda path, error: done.append(error))
        for _ in range(300):
            if done:
                break
            QTest.qWait(10)
        assert done == [None] and not editor.is_open
        assert load_project(page.project_path).cues[0].text == 'save this draft'
        page.undo_stack.undo()
        assert page.project.cues[0].text == 'first caption'
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
