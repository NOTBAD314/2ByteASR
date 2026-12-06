"""Approved A editor: keyboard context, transactions, Unicode and layout ownership."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from types import SimpleNamespace
import pytest
from PySide6.QtCore import Qt, QPoint, QEvent
from PySide6.QtGui import QFont, QInputMethodEvent, QPalette, QTextCursor, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.studio.caption_editor import qt_position
from twobyteasr.subtitle_rules.review_suggestions import ReviewSuggestion, SuggestionOption


@pytest.fixture
def page(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch, [
        StudioCue('a', 0, 5000, '她说在营第等一下，吉它留在营地。'),
        StudioCue('b', 5100, 8000, '第二条保持不变')])
    page.select_cue('a')
    page._open_caption_editor('a', 'original')
    QTest.qWait(35)
    yield page
    page.close_page()
    page.deleteLater()
    app.processEvents()


def key(widget, value):
    QTest.keyClick(widget, value, Qt.KeyboardModifier.ShiftModifier)


def seed_candidates(page, monkeypatch):
    from twobyteasr.studio import caption_editor as module
    monkeypatch.setattr(module, 'review_suggestions', lambda *args, **kwargs: [])
    monkeypatch.setattr(module, 'published_issue_view', lambda *args: SimpleNamespace(for_cue=lambda *a, **kw: ()))
    monkeypatch.setattr(page, '_review_suggestions_for', lambda *args, **kwargs: ())
    text = page.subtitle_edit_input.toPlainText()
    def row(word, *options):
        start = text.index(word)
        return ReviewSuggestion(start, start+len(word), word, tuple(SuggestionOption(v) for v in options), 'model')
    draft = page._caption_draft
    draft.suggestions = (row('营第', '营地', '营区'), row('吉它', '吉他'))
    draft.suggestion_text = text
    page._refresh_editor_suggestions()
    return text


def test_shift_r_in_draft_confirms_bound_caption_and_closes(page):
    page.subtitle_edit_input.setPlainText('原文已改好')
    page.select_cue('b')
    key(page.subtitle_edit_input, Qt.Key.Key_R)
    assert page.project.cues[0].text == '原文已改好'
    assert page.project.cues[1].text == '第二条保持不变'
    assert page._caption_draft is None and not page.subtitle_edit_dock.isVisible()
    page.undo_stack.undo()
    assert page.project.cues[0].text == '她说在营第等一下，吉它留在营地。'
    page.undo_stack.redo()
    assert page.project.cues[0].text == '原文已改好'


def test_shift_ad_is_uppercase_text_without_candidate_context(page):
    editor = page.subtitle_edit_input
    editor.setPlainText('甲😀乙\n丙')
    cursor=editor.textCursor();cursor.setPosition(0);editor.setTextCursor(cursor)
    QApplication.sendEvent(editor,QKeyEvent(QEvent.KeyPress,Qt.Key_D,Qt.ShiftModifier,'D'))
    QApplication.sendEvent(editor,QKeyEvent(QEvent.KeyPress,Qt.Key_A,Qt.ShiftModifier,'A'))
    assert editor.toPlainText() == 'DA甲😀乙\n丙'


@pytest.mark.parametrize('direction,letter', [(Qt.Key.Key_A, 'A'), (Qt.Key.Key_D, 'D')])
def test_shift_ad_replaces_plain_text_selection_normally(page, direction, letter):
    editor=page.subtitle_edit_input;editor.setPlainText('甲😀乙')
    cursor=editor.textCursor();cursor.setPosition(0);cursor.setPosition(3,QTextCursor.KeepAnchor);editor.setTextCursor(cursor)
    QApplication.sendEvent(editor,QKeyEvent(QEvent.KeyPress,direction,Qt.ShiftModifier,letter))
    assert editor.toPlainText()==letter+'乙'


def test_complete_left_hand_candidate_path_then_confirm(page, monkeypatch):
    before=seed_candidates(page,monkeypatch);view=page.caption_suggestion_text
    target=next(i for i,r in enumerate(page._caption_draft.suggestions) if r.original=='营第')
    row=page._caption_draft.suggestions[target]
    page._locate_caption_suggestion(row.start,row.end)
    view.selected=target,0;view.focus_current()
    key(QApplication.focusWidget(),Qt.Key.Key_A)
    assert view.selected==(target,1)
    key(QApplication.focusWidget(),Qt.Key.Key_D)
    assert view.selected==(target,0)
    key(QApplication.focusWidget(),Qt.Key.Key_D)
    # The focused candidate is a button. Space explicitly applies it. Shift+E
    # now confirms the current draft and closes the editor, just like Enter.
    QTest.keyClick(QApplication.focusWidget(),Qt.Key.Key_Space)
    assert page._caption_draft is not None and page.subtitle_edit_input.toPlainText()==before.replace('营第','营区')
    assert page.project.cues[0].text==before
    key(QApplication.focusWidget(),Qt.Key.Key_S)
    assert page.subtitle_edit_input.hasFocus() and view.isHidden()
    key(page.subtitle_edit_input,Qt.Key.Key_E)
    assert page._caption_draft is None and page.project.cues[0].text==before.replace('营第','营区')


def test_candidate_left_up_and_mouse_apply_stay_in_current_draft(page, monkeypatch):
    before = seed_candidates(page, monkeypatch)
    view = page.caption_suggestion_text
    key(page.subtitle_edit_input, Qt.Key.Key_W)
    key(QApplication.focusWidget(), Qt.Key.Key_D)
    key(QApplication.focusWidget(), Qt.Key.Key_A)
    assert view.selected == (0, 0)
    key(QApplication.focusWidget(), Qt.Key.Key_D)
    key(QApplication.focusWidget(), Qt.Key.Key_D)
    key(QApplication.focusWidget(), Qt.Key.Key_D)
    key(QApplication.focusWidget(), Qt.Key.Key_D)
    key(QApplication.focusWidget(), Qt.Key.Key_W)
    assert view.current_row().row.start == 0
    target=next(i for i,r in enumerate(page._caption_draft.suggestions) if r.original=='营第')
    button = view.candidate_button(target, 1)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert page.subtitle_edit_input.toPlainText() == before.replace('营第', '营区')
    assert len([r for r in page._caption_draft.suggestions if r.kind!='pronoun']) == 1 and page.project.cues[0].text == before


def test_manual_text_cannot_apply_old_offsets_and_shift_r_confirms_current_text(page, monkeypatch):
    seed_candidates(page, monkeypatch)
    editor = page.subtitle_edit_input
    editor.setPlainText('前面插入新内容：营第和吉它')
    assert not page._apply_editor_suggestion(0, 0)
    key(editor, Qt.Key.Key_R)
    assert page.project.cues[0].text == '前面插入新内容：营第和吉它'
    assert page._caption_draft is None and not page.subtitle_edit_dock.isVisible()


def test_tool_panel_is_near_video_bottom_and_text_is_bold_left_aligned(page):
    card, host = page.subtitle_edit_card, page.video_overlay_host
    assert card.parentWidget() is page.subtitle_edit_dock
    assert not host.isAncestorOf(card)
    QTest.qWait(10)
    card_top = card.mapToGlobal(QPoint()).y()
    host_top = host.mapToGlobal(QPoint()).y()
    assert page.subtitle_edit_dock.isWindow() and card_top >= host_top
    # 2026-11-09 (user): the editor sits on the picture over the subtitle;
    # it never reaches below the video, so every track stays visible.
    dock=page.subtitle_edit_dock
    row_top=page.timeline.mapToGlobal(QPoint(0,page.timeline.RULER_HEIGHT)).y()
    assert dock.y()+dock.height()<=min(row_top-4, host_top+host.height())
    assert dock.y()+dock.height()//2>host_top+host.height()//2
    assert page.subtitle_edit_input.font().weight() >= QFont.Weight.DemiBold
    assert page.subtitle_edit_input.font().pixelSize() == card.TEXT_PX
    assert page.subtitle_edit_input.document().defaultTextOption().alignment() & Qt.AlignmentFlag.AlignHCenter
    assert page.subtitle_edit_input.palette().color(QPalette.ColorRole.Base) != card.palette().color(QPalette.ColorRole.Window)


def test_failure_is_readable_retains_text_and_has_collapsed_technical_details(page, monkeypatch):
    kind = type(page.cue_controller)
    original = kind.set_text
    def broken(*args, **kwargs):
        raise ValueError('isolated write validation failure')
    monkeypatch.setattr(kind, 'set_text', broken)
    page.subtitle_edit_input.setPlainText('失败后仍保留')
    key(page.subtitle_edit_input, Qt.Key.Key_R)
    panel = page.subtitle_edit_card
    assert page._caption_draft is not None
    assert panel.editor.toPlainText() == '失败后仍保留'
    assert '输入内容已保留' in panel.error_label.text()
    assert 'isolated' not in panel.error_label.text()
    assert 'isolated' in panel.error_detail.text() and not panel.error_detail.isVisible()
    monkeypatch.setattr(kind, 'set_text', original)
    key(page.subtitle_edit_input, Qt.Key.Key_R)
    assert not page._caption_edit_locked and page.project.cues[0].text == '失败后仍保留'


def test_shift_r_during_preedit_does_not_confirm_caption(page):
    editor = page.subtitle_edit_input
    QApplication.sendEvent(editor, QInputMethodEvent('ni', []))
    key(editor, Qt.Key.Key_R)
    assert page._caption_draft is not None
    commit = QInputMethodEvent();commit.setCommitString('你')
    QApplication.sendEvent(editor, commit)
    QTest.qWait(5)
    key(editor, Qt.Key.Key_R)
    assert not page._caption_edit_locked and '你' in page.project.cues[0].text


def test_translation_edit_action_binds_live_editor_before_ime(page):
    from shiboken6 import isValid
    from twobyteasr.studio.studio_translation_edit import edit_translation
    from twobyteasr.subtitle_rules.subtitle_translation import records_of

    original = page.project.cues[0].text
    edit_translation(page, "a")
    assert page._caption_draft.target.layer == "translation"
    editor = page.subtitle_edit_input
    assert editor is not None and isValid(editor)
    QApplication.sendEvent(editor, QInputMethodEvent("ni", []))
    key(editor, Qt.Key.Key_R)
    assert page._caption_draft is not None
    commit = QInputMethodEvent()
    commit.setCommitString("你")
    QApplication.sendEvent(editor, commit)
    QTest.qWait(5)
    key(editor, Qt.Key.Key_R)
    assert records_of(page.project)["a"]["text"] == "你"
    assert page.project.cues[0].text == original
    page.undo_stack.undo()
    assert "a" not in records_of(page.project)


@pytest.mark.parametrize('button', ['caption_cancel_button'])
def test_mouse_exit_works_during_preedit_without_result_page(page, button):
    before = page.project.cues[0].text
    page.subtitle_edit_input.setPlainText('放弃这次编辑')
    QApplication.sendEvent(page.subtitle_edit_input, QInputMethodEvent('ni', []))
    QTest.mouseClick(getattr(page, button), Qt.MouseButton.LeftButton)
    assert page._caption_draft is None and page.project.cues[0].text == before
    assert not page.subtitle_edit_dock.isVisible()


def test_explicit_close_discards_composition_and_late_commit_has_no_model_target(page):
    editor = page.subtitle_edit_input
    before=page.project.cues[0].text
    index=page.undo_stack.index()
    editor.setPlainText('需要保存')
    QApplication.sendEvent(editor, QInputMethodEvent('ni', []))
    QTest.mouseClick(page.caption_close_button, Qt.MouseButton.LeftButton)
    assert page._caption_draft is None and page.project.cues[0].text == before
    commit = QInputMethodEvent();commit.setCommitString('你')
    QApplication.sendEvent(editor, commit)
    QTest.mouseClick(page.caption_close_button, Qt.MouseButton.LeftButton)
    assert page._caption_draft is None and page.project.cues[0].text == before
    assert page.undo_stack.index()==index


def test_pronoun_target_is_local_and_old_p_is_text(page):
    editor = page.subtitle_edit_input
    editor.setPlainText('她在营地等其他人，吉他在门口。')
    editor.moveCursor(QTextCursor.MoveOperation.End)
    QTest.keyClick(editor, Qt.Key.Key_P)
    assert editor.toPlainText().startswith('她在') and editor.toPlainText().lower().endswith('p')
    cursor = editor.textCursor();cursor.setPosition(qt_position(editor.toPlainText(), 0));editor.setTextCursor(cursor)
    key(editor, Qt.Key.Key_F)
    assert editor.toPlainText() == '它在营地等其他人，吉他在门口。p'
    key(editor, Qt.Key.Key_F)
    assert editor.toPlainText() == '他在营地等其他人，吉他在门口。p'
    key(editor, Qt.Key.Key_E)
    assert page._caption_draft is None
    assert page.project.cues[0].text == '他在营地等其他人，吉他在门口。p'


def test_hidden_panel_supports_no_argument_theme_refresh_callback(page):
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    previous = theme_key()
    try:
        page._set_subtitle_editor_visible(False)
        apply_theme('grape')
        page.subtitle_edit_card.refresh_theme_palette()
        page._set_subtitle_editor_visible(True)
        QTest.qWait(5)
        assert page.subtitle_edit_card.isVisible()
        assert page.subtitle_edit_input.font().weight() >= QFont.Weight.DemiBold
        assert page.subtitle_edit_input.palette().color(QPalette.ColorRole.Base) != page.subtitle_edit_card.palette().color(QPalette.ColorRole.Window)
    finally:
        apply_theme(previous)


def test_paused_late_clock_sample_cannot_clear_new_target_but_explicit_navigation_can(page):
    page.video.set_paused(True)
    page.timeline.set_playhead(5500)
    page._open_caption_editor('b','original')
    draft=page._caption_draft
    page._follow_caption_editor(0,clock_sample=True)
    assert page._caption_draft is draft and draft.target.cue_id=='b'
    page._follow_caption_editor(0)
    assert page._caption_draft.target.cue_id=='a'


def test_first_pronoun_click_does_not_synchronously_scan_cold_suggestions(page,monkeypatch):
    editor=page.subtitle_edit_input
    page._caption_draft.suggestion_text=''
    def forbidden(*args,**kwargs):raise AssertionError('cold synchronous suggestion scan')
    monkeypatch.setattr(page,'_refresh_editor_suggestions',forbidden)
    page.caption_pronoun_button.click()
    assert editor.toPlainText().startswith('她')
    assert page.caption_suggestion_text.has_rows()
    # Deferred work is owned by the timer and is stopped before teardown.
    page._caption_suggestion_timer.stop()


def test_commit_signal_reentry_does_not_bind_or_paint_another_caption(page,monkeypatch):
    editor=page.subtitle_edit_input;before=page.project.cues[0].text
    editor.setPlainText('确认当前这句')
    kind=type(page.cue_controller);original=kind.set_text;observed=[]
    editor.textChanged.connect(lambda:observed.append(editor.toPlainText()))
    def reentrant(controller,*args,**kwargs):
        result=original(controller,*args,**kwargs)
        page._open_caption_editor('b','original')
        return result
    monkeypatch.setattr(kind,'set_text',reentrant)
    index=page.undo_stack.index();page._caption_trigger_commit('test_reentry')
    assert page.project.cues[0].text=='确认当前这句' and page.project.cues[1].text=='第二条保持不变'
    assert '第二条保持不变' not in observed and page._caption_draft is None
    assert page.undo_stack.index()==index+1
    page.undo_stack.undo();assert page.project.cues[0].text==before
