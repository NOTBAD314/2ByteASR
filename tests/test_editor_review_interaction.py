"""Session shortcuts and real click-to-fix commands, including the empty state."""
import pytest
from PySide6.QtCore import Qt, QEvent, QPoint
from PySide6.QtGui import QKeyEvent, QInputMethodEvent, QTextCursor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from tests.test_editor_download_repair import page, select
from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.projects.studio_project import StudioCue, save_project, load_project
from twobyteasr.subtitle_rules.pronouns import edit_pronoun_target


def focus(widget):
    QApplication.setActiveWindow(widget.window()); widget.setFocus(); QApplication.processEvents()


def key(widget, value):
    QTest.keyClick(widget, value, Qt.ShiftModifier)


@pytest.mark.parametrize('selected', ['a', 'b', 'c'])
def test_review_caret_split_keeps_the_new_part_in_arrow_order(tmp_path, monkeypatch, selected):
    cues = [StudioCue(name, 1000 + i * 5000, 5000 + i * 5000, '甲乙丙丁戊己庚辛')
            for i, name in enumerate('abc')]
    app, studio = _page(tmp_path, monkeypatch, cues)
    try:
        studio._set_cue_filter('all')
        studio.select_cue(selected)
        studio._set_review_mode(True)
        studio.timeline.set_subtitle_layer('original')
        focus(studio.timeline)
        QTest.keyClick(studio.timeline, Qt.Key_E)
        for _ in range(3):
            editor = studio.subtitle_edit_input
            cursor = editor.textCursor()
            cursor.setPosition(2)
            editor.setTextCursor(cursor)
            key(editor, Qt.Key_C)
        parts = [cue for cue in studio.project.cues if cue.id == selected or cue.id.startswith(selected + '-split-')]
        assert len(parts) == 4
        assert studio.selected_cue_id == parts[-1].id
        assert all(studio.cue_model.row_for_cue_id(part.id) >= 0 for part in parts)
        assert all(part.original_text == part.text for part in parts)
        QTest.keyClick(studio.subtitle_edit_input, Qt.Key_Return)
        assert studio._caption_draft is None
        focus(studio.timeline)
        QTest.keyClick(studio.timeline, Qt.Key_Up)
        assert studio.selected_cue_id == parts[-2].id
        QTest.keyClick(studio.timeline, Qt.Key_Down)
        assert studio.selected_cue_id == parts[-1].id
        if app.platformName() == 'windows' and selected == 'b':
            assert studio.grab().save(str(tmp_path / 'review-split.png'))
        QTest.keyClick(studio.timeline, Qt.Key_Z, Qt.ControlModifier)
        assert [cue.id for cue in studio.project.cues] == list('abc')
        QTest.keyClick(studio.timeline, Qt.Key_Y, Qt.ControlModifier)
        assert all(studio.cue_model.row_for_cue_id(part.id) >= 0 for part in parts)
        assert [cue.id for cue in load_project(save_project(studio.project, tmp_path / 'split.2byteproj')).cues] == [
            cue.id for cue in studio.project.cues]
    finally:
        studio.close_page()
        studio.deleteLater()
        app.processEvents()


def test_review_split_on_3000_rows_keeps_filtered_neighbor_and_indexes(tmp_path, monkeypatch, record_property):
    from time import perf_counter
    from PySide6.QtCore import QPersistentModelIndex

    cues = [StudioCue(str(i), i * 5000, i * 5000 + 4000, '这里有甲 乙丙丁')
            for i in range(3000)]
    app, studio = _page(tmp_path, monkeypatch, cues)
    try:
        studio._set_cue_filter('all')
        studio.cue_search.setText('甲')
        studio.select_cue('1500')
        studio._set_review_mode(True)
        studio.timeline.set_subtitle_layer('original')
        stable = QPersistentModelIndex(studio.cue_model.index(1501, 3))
        resets = []
        studio.cue_model.modelReset.connect(lambda: resets.append(True))
        focus(studio.timeline)
        QTest.keyClick(studio.timeline, Qt.Key_E)
        cursor = studio.subtitle_edit_input.textCursor()
        cursor.setPosition(5)
        studio.subtitle_edit_input.setTextCursor(cursor)
        started = perf_counter()
        key(studio.subtitle_edit_input, Qt.Key_C)
        record_property('split_key_ms', round((perf_counter() - started) * 1000, 2))
        half = studio._caption_draft.target.cue_id
        assert half != '1500' and studio.cue_model.row_for_cue_id(half) == -1, (
            studio.cue_model.query, studio.cue_model.review_anchor_id, [(cue.id, cue.text)
                for cue in studio.project.cues[1499:1503]])
        assert studio.timeline.explicit_subtitle_id == half
        QTest.keyClick(studio.subtitle_edit_input, Qt.Key_Return)
        assert studio.selected_cue_id == '1501'
        assert studio.cue_model.rowCount() == 3000
        assert stable.isValid() and studio.cue_model.cue_at(stable.row()).id == '1501'
        focus(studio.timeline)
        QTest.keyClick(studio.timeline, Qt.Key_Up)
        assert studio.selected_cue_id == '1500'
        QTest.keyClick(studio.timeline, Qt.Key_E)
        cursor = studio.subtitle_edit_input.textCursor()
        cursor.setPosition(2)
        studio.subtitle_edit_input.setTextCursor(cursor)
        key(studio.subtitle_edit_input, Qt.Key_C)
        QTest.keyClick(studio.subtitle_edit_input, Qt.Key_Escape)
        assert len(studio.project.cues) == 3001 and studio.selected_cue_id == '1500'
        assert resets == []
    finally:
        studio.close_page()
        studio.deleteLater()
        app.processEvents()


def test_review_split_recomputes_the_terminology_suggestion_for_its_own_part(tmp_path, monkeypatch):
    from twobyteasr.subtitle_rules.current_issues import current_issue_view
    from twobyteasr.subtitle_rules.studio_qc import TerminologyEntry

    first = '正常的一句。'
    second = '精凌在这里等候。'
    app, studio = _page(tmp_path, monkeypatch, [StudioCue('a', 1000, 7000, first + second)])
    try:
        studio._qc_terminology = (TerminologyEntry('精灵', ('精凌',)),)
        studio._refresh_review_risks(cue_ids={'a'}, sync=True)
        issues = current_issue_view(studio.project)
        assert any(issue.kind == 'terminology_mismatch' for issue in issues.for_cue('a'))
        studio._set_cue_filter('all')
        studio.select_cue('a')
        studio._set_review_mode(True)
        studio.timeline.set_subtitle_layer('original')
        focus(studio.timeline)
        QTest.keyClick(studio.timeline, Qt.Key_E)
        cursor = studio.subtitle_edit_input.textCursor()
        cursor.setPosition(len(first))
        studio.subtitle_edit_input.setTextCursor(cursor)
        key(studio.subtitle_edit_input, Qt.Key_C)
        right = studio._caption_draft.target.cue_id
        issues = current_issue_view(studio.project)
        assert not any(issue.kind == 'terminology_mismatch' for issue in issues.for_cue('a'))
        issue = next(issue for issue in issues.for_cue(right) if issue.kind == 'terminology_mismatch')
        assert any(option.text == '精灵' for mark in issue.suggestions for option in mark.options)
        QTest.keyClick(studio.subtitle_edit_input, Qt.Key_Return)
        studio.undo_stack.undo()
        issues = current_issue_view(studio.project)
        assert not issues.for_cue(right)
        assert any(issue.kind == 'terminology_mismatch' for issue in issues.for_cue('a'))
    finally:
        studio.close_page()
        studio.deleteLater()
        app.processEvents()


@pytest.mark.parametrize('caret', [0, 9, 7])
def test_no_selection_direct_cycle_keeps_caret_focus_and_draft(page, caret):
    e = page.subtitle_edit_input
    e.setPlainText('她打不出什么东西'); select(page, caret if caret < 9 else len(e.toPlainText()))
    focus(e); pos = e.textCursor().position()
    for value in '它他她':
        key(e, Qt.Key_F)
        assert e.toPlainText() == value + '打不出什么东西'
        assert e.hasFocus() and not e.textCursor().hasSelection()
        assert e.textCursor().position() == pos
        assert page.project.cues[0].text.startswith('😀她')
        row = page.caption_suggestion_text.current_row().row
        assert row.start == 0 and row.options[page.caption_suggestion_text.selected[1]].text == value
    assert e.extraSelections()


@pytest.mark.parametrize('owner', ['body', 'toolbar', 'candidate', 'review'])
def test_single_shift_e_commits_from_every_session_owner(page, owner, tmp_path):
    e = page.subtitle_edit_input; select(page, 1, 2); focus(e)
    key(e, Qt.Key_F); expected = e.toPlainText()
    if owner == 'toolbar': target = page.caption_pronoun_button
    elif owner == 'candidate':
        page._show_editor_pronouns(); target = QApplication.focusWidget()
        # Changing a candidate highlight must not implicitly accept it on E.
        key(target, Qt.Key_D); target = QApplication.focusWidget()
    elif owner == 'review':
        page._review_mode = True; page.review_summary_strip.show()
        target = page.review_summary_text
        target.setFocusPolicy(Qt.StrongFocus)
    else: target = e
    focus(target); key(target, Qt.Key_E)
    assert page._caption_draft is None and not page.subtitle_edit_dock.isVisible()
    assert not page._caption_following and page.project.cues[0].text == expected
    page._open_caption_editor('a', 'original')
    assert e.toPlainText() == expected
    page._cancel_canvas_inline_edit()
    path = save_project(page.project, tmp_path / 'saved.2byteproj')
    assert load_project(path).cues[0].text == expected


@pytest.mark.parametrize('trigger', ['enter', 'shift_e', 'button'])
def test_all_confirm_commands_save_same_draft_and_undo(page, trigger):
    e = page.subtitle_edit_input; before = page.project.cues[0].text
    select(page, 1, 2); focus(e); key(e, Qt.Key_F)
    expected = e.toPlainText(); index = page.undo_stack.index()
    if trigger == 'enter': QTest.keyClick(e, Qt.Key_Return)
    elif trigger == 'shift_e': key(e, Qt.Key_E)
    else: page.caption_confirm_button.click()
    assert page.project.cues[0].text == expected and page._caption_draft is None
    assert page.undo_stack.index() == index + 1
    page.undo_stack.undo(); assert page.project.cues[0].text == before
    page.undo_stack.redo(); assert page.project.cues[0].text == expected


def test_target_stays_single_and_tracks_document_edits(page):
    e = page.subtitle_edit_input
    e.setPlainText('他告诉她们今天晚点来，其他人弹吉他。'); select(page, 3, 4); focus(e)
    key(e, Qt.Key_F); assert e.toPlainText().startswith('他告诉它们')
    select(page, len(e.toPlainText())); key(e, Qt.Key_F)
    assert e.toPlainText().startswith('他告诉他们')
    # A manual prefix insertion shifts the live target, it does not retarget.
    select(page, 2); e.insertPlainText('今天'); select(page, len(e.toPlainText()))
    key(e, Qt.Key_F); assert e.toPlainText().startswith('他告今天诉她们')
    select(page, 0, 1); key(e, Qt.Key_F)
    assert e.toPlainText().startswith('她告今天诉她们')
    assert e.toPlainText().endswith('其他人弹吉他。')


def test_repeat_no_pronoun_cancel_and_preedit(page):
    e = page.subtitle_edit_input; focus(e); select(page, 1, 2)
    key(e, Qt.Key_F); before = e.toPlainText()
    QApplication.sendEvent(e, QKeyEvent(QEvent.KeyPress, Qt.Key_F, Qt.ShiftModifier, 'F', True))
    assert e.toPlainText() == before
    QTest.keyClick(e, Qt.Key_Z, Qt.ControlModifier); assert e.toPlainText() != before
    QTest.keyClick(e, Qt.Key_Y, Qt.ControlModifier); assert e.toPlainText() == before
    e.setPlainText('其他人弹吉他，没有代称'); select(page, 6)
    key(e, Qt.Key_F); assert e.toPlainText() == '其他人弹吉他，没有代称'
    QApplication.sendEvent(e, QInputMethodEvent('ni', [])); before = e.toPlainText()
    key(e, Qt.Key_F); assert e._preediting and e.toPlainText() == before
    # First confirmation finishes composition, never submits the subtitle.
    key(e, Qt.Key_E); assert page._caption_draft is not None
    QTest.keyClick(e, Qt.Key_Escape)
    assert page._caption_draft is None and page.project.cues[0].text.startswith('😀她')
    assert not page._caption_editor_key(QKeyEvent(QEvent.KeyPress, Qt.Key_E, Qt.ShiftModifier, 'E'))


def test_toolbar_f_after_dismissal_and_candidates_keep_one_target(page):
    e=page.subtitle_edit_input; e.setPlainText('他告诉她今天晚点来');select(page,6);focus(e)
    key(e,Qt.Key_F);assert e.toPlainText().startswith('他告诉它')
    focus(page.caption_pronoun_button); key(page.caption_pronoun_button,Qt.Key_F)
    assert e.toPlainText().startswith('他告诉他') and page.caption_pronoun_button.hasFocus()
    key(page.caption_pronoun_button,Qt.Key_D)
    assert page.caption_suggestion_text.candidate_mode
    key(QApplication.focusWidget(),Qt.Key_S)
    before=e.toPlainText();assert page.caption_suggestion_text.dismissed
    key(e,Qt.Key_F)
    assert e.toPlainText().startswith('他告诉她') and page.caption_suggestion_text.dismissed
    assert e.hasFocus()
    current=e.toPlainText();key(e,Qt.Key_S)
    assert e.toPlainText()==current and e.hasFocus()


@pytest.mark.parametrize('text,position,previous,expected', [
    ('他告诉她', 2, None, 0), ('他告诉她', 4, None, 3),
    ('她们在弹吉他', 6, None, 0), ('其他和吉他', 1, None, None),
    ('他告诉她', 4, 0, 0), ('她告诉它', 2, 99, 0)])
def test_shared_target_rules(text, position, previous, expected):
    assert edit_pronoun_target(text, position, previous=previous) == expected


def test_review_real_red_click_keeps_widgets_offsets_and_empty_exit(tmp_path, monkeypatch):
    from twobyteasr.studio import studio_review_ui
    from twobyteasr.studio.studio_cards import ReviewCandidateCard
    from twobyteasr.subtitle_rules.studio_qc import QCCandidate
    app, p = _page(tmp_path, monkeypatch, [StudioCue('a', 0, 4000, '坏猫在这里等错狗'), StudioCue('b', 5000, 8000, '下一句')])
    monkeypatch.setattr(studio_review_ui, 'review_candidates', lambda project, cue:
        (QCCandidate(cue.text, ('Current',)), QCCandidate('可爱猫在这里等好狗', ())) if cue.id == 'a'
        else (QCCandidate(cue.text, ('Current',)),))
    try:
        p._review_all_explicit = (p.project.project_id, p.session.generation)
        p._set_review_mode(True); p.select_cue('a'); p._refresh_review_summary_strip(); app.processEvents()
        card = p._review_inline_card
        assert isinstance(card, ReviewCandidateCard) and len(p._review_suggestions) == 2
        original = p.project.cues[0].text; clock = p.timeline.playhead_ms
        binding = p._review_suggestions_binding
        def click_first():
            rect = card.text_label.chip_rects()[(0, 0)]
            QTest.mouseClick(card, Qt.LeftButton, Qt.NoModifier, card.text_label.mapTo(card, rect.center().toPoint()))
            app.processEvents()
        click_first()
        assert p.project.cues[0].text == '可爱猫在这里等错狗'
        assert p._review_inline_card is card and getattr(p, '_canvas_editor', None) is None
        assert getattr(p, '_caption_draft', None) is None and not p.subtitle_edit_dock.isVisible()
        assert p.selected_cue_id == 'a' and p.timeline.playhead_ms == clock
        assert len(p._review_suggestions) == 1 and p._review_suggestions[0].start == 7
        index = p.undo_stack.index()
        assert not p._apply_review_suggestion(0, binding=binding) and p.undo_stack.index() == index
        click_first()
        assert p.project.cues[0].text == '可爱猫在这里等好狗'
        assert not p._review_suggestions and p._review_inline_card is card
        p.undo_stack.undo(); assert p.project.cues[0].text == '可爱猫在这里等错狗'
        p.undo_stack.undo(); assert p.project.cues[0].text == original
        p.undo_stack.redo(); p.undo_stack.redo()
        for exit_kind in ('enter', 'shift_e', 'cancel', 'close', 'return'):
            p._open_caption_editor('a', 'original'); focus(p.subtitle_edit_input)
            p.subtitle_edit_input.insertPlainText('改')
            if exit_kind == 'enter': QTest.keyClick(p.subtitle_edit_input, Qt.Key_Return)
            elif exit_kind == 'shift_e': key(p.subtitle_edit_input, Qt.Key_E)
            elif exit_kind == 'cancel': QTest.keyClick(p.subtitle_edit_input, Qt.Key_Escape)
            elif exit_kind == 'close': p.caption_close_button.click()
            else: p._set_review_mode(False)
            assert p._caption_draft is None and not p.subtitle_edit_dock.isVisible()
            if exit_kind != 'return': assert p._review_mode
        p._set_review_mode(True); p._step_cue(1)
        assert p.selected_cue_id == 'b'
        focus(p.review_mode_button); QTest.keyClick(p.review_mode_button, Qt.Key_Escape)
        assert not p._review_mode
    finally:
        p.close_page(); p.deleteLater(); app.processEvents()


def test_same_red_pixel_twice_does_not_confirm_caption(tmp_path, monkeypatch):
    from twobyteasr.studio import studio_review_ui
    from twobyteasr.subtitle_rules.studio_qc import QCCandidate
    app,p=_page(tmp_path,monkeypatch,[StudioCue('a',0,4000,'坏猫在这里等错狗'),StudioCue('b',5000,8000,'下一句')])
    monkeypatch.setattr(studio_review_ui,'review_candidates',lambda project,cue:
        (QCCandidate(cue.text,('Current',)),QCCandidate('可爱猫在这里等好狗',())) if cue.id=='a' else (QCCandidate(cue.text,('Current',)),))
    try:
        p._review_all_explicit=(p.project.project_id,p.session.generation)
        p._set_review_mode(True);p.select_cue('a');p._refresh_review_summary_strip();app.processEvents()
        card=p._review_inline_card
        rect=card.text_label.chip_rects()[(0,0)];point=card.text_label.mapTo(card,rect.center().toPoint())
        QTest.mouseClick(card,Qt.LeftButton,Qt.NoModifier,point);app.processEvents()
        before=(p.project.cues[0].text,p.undo_stack.index(),p.selected_cue_id)
        QTest.mouseClick(card,Qt.LeftButton,Qt.NoModifier,point);app.processEvents()
        QTest.mouseDClick(card,Qt.LeftButton,Qt.NoModifier,point);app.processEvents()
        after=(p.project.cues[0].text,p.undo_stack.index(),p.selected_cue_id)
        assert before==after,(before,after)
    finally:p.close_page();p.deleteLater();app.processEvents()
