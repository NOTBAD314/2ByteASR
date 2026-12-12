"""Supplement the real mouse entry, using the isolated production Qt page.

2026-12-09: a double-click on the caption list edits in the row; the canvas
card is no longer opened from the list (it stays for canvas clicks, the edit
button and E).
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLineEdit
from tests.test_review_replay_and_window_bounds import _page
from twobyteasr.projects.studio_project import StudioCue,load_project


def wait_for_saved_caption(page, expected):
    from time import monotonic

    deadline = monotonic() + 5.0
    saved = load_project(page.project_path).cues[0].text
    while saved != expected and monotonic() < deadline:
        QTest.qWait(20)
        saved = load_project(page.project_path).cues[0].text
    assert saved == expected, page.save_state.text()


def opened(tmp_path,monkeypatch,mode):
    app,page=_page(tmp_path,monkeypatch,[StudioCue('click-stable',6333,11417,'Nonempty English caption',speaker_id='S00')])
    page.timeline.set_subtitle_layer('original')
    page._set_cue_list_view(mode,remember=False)
    page.select_cue('click-stable')
    index=page.cue_model.index(page.cue_model.row_for_cue_id('click-stable'),3)
    page.cue_table.scrollTo(index);app.processEvents()
    rect=page.cue_table.visualRect(index)
    assert rect.isValid()
    QTest.mouseClick(page.cue_table.viewport(),Qt.LeftButton,pos=rect.center())
    QTest.mouseDClick(page.cue_table.viewport(),Qt.LeftButton,pos=rect.center())
    app.processEvents()
    editor=page._list_inline_editor
    assert page._caption_draft is None
    assert editor.is_open and editor.cue_id=='click-stable'
    assert editor.fields['original'].toPlainText()=='Nonempty English caption'
    assert not page.cue_model.flags(index)&Qt.ItemFlag.ItemIsEditable
    assert not [w for w in page.cue_table.findChildren(QLineEdit) if w.isVisible()]
    return app,page,editor


@pytest.mark.parametrize('mode',['reading','table'])
@pytest.mark.parametrize('trigger',['enter','ctrl_enter','focus_out'])
def test_mouse_double_click_edit_confirm_save_reopen(tmp_path,monkeypatch,mode,trigger):
    app,page,editor=opened(tmp_path,monkeypatch,mode)
    try:
        field=editor.fields['original']
        field.setPlainText('Confirmed from actual double click')
        if trigger=='focus_out':
            page.timeline.setFocus(Qt.FocusReason.MouseFocusReason);QTest.qWait(30)
        elif trigger=='ctrl_enter':QTest.keyClick(field,Qt.Key_Return,Qt.ControlModifier)
        else:QTest.keyClick(field,Qt.Key_Return)
        assert page.project.cues[0].text=='Confirmed from actual double click'
        assert page.undo_stack.count()==1
        assert not editor.is_open
        page.save()
        wait_for_saved_caption(page, page.project.cues[0].text)
        page.undo_stack.undo();assert page.project.cues[0].text=='Nonempty English caption'
        page.undo_stack.redo();assert page.project.cues[0].text=='Confirmed from actual double click'
    finally:page.close_page();page.deleteLater();app.processEvents()


@pytest.mark.parametrize('mode',['reading','table'])
@pytest.mark.parametrize('reason',['lock','conflict'])
@pytest.mark.parametrize('exit_kind',['escape','retry_after_fix'])
def test_mouse_double_click_reject_cancel_keeps_authority(tmp_path,monkeypatch,mode,reason,exit_kind):
    app,page,editor=opened(tmp_path,monkeypatch,mode)
    try:
        field=editor.fields['original']
        field.setPlainText('Rejected draft')
        expected='Nonempty English caption'
        if reason=='lock':page.timeline.locked_speakers={'S00'}
        else:
            expected='Another legitimate write'
            page.cue_controller.set_text('click-stable',expected)
        index,count=page.undo_stack.index(),page.undo_stack.count()
        QTest.keyClick(field,Qt.Key_Return)
        assert editor.is_open and field.toPlainText()=='Rejected draft'
        assert not editor.error_label.isHidden()
        assert page.project.cues[0].text==expected
        assert (page.undo_stack.index(),page.undo_stack.count())==(index,count)
        if exit_kind=='escape':
            QTest.keyClick(field,Qt.Key_Escape)
            assert not editor.is_open and page.project.cues[0].text==expected
        elif reason=='lock':
            page.timeline.locked_speakers=set()
            QTest.keyClick(field,Qt.Key_Return)
            assert not editor.is_open and page.project.cues[0].text=='Rejected draft'
            expected='Rejected draft'
        else:
            QTest.keyClick(field,Qt.Key_Escape)
        QTest.qWait(250)
        assert page._caption_draft is None and not page._live_edit_text_overrides
        page.save()
        wait_for_saved_caption(page, expected)
    finally:page.close_page();page.deleteLater();app.processEvents()
