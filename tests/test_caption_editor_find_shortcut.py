"""Ctrl+F in the E caption editor opens 批量替换 with the chosen text (2026-11-19)."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from tests.test_editor_download_repair import page, select
from twobyteasr.studio.studio_find_replace import FindReplaceDialog


@pytest.fixture
def opened(monkeypatch):
    dialogs = []
    present = FindReplaceDialog.present

    def observe_panel(dialog, text=''):
        present(dialog, text)
        dialogs.append(dialog)

    monkeypatch.setattr(FindReplaceDialog, 'present', observe_panel)
    yield dialogs
    for dialog in dialogs:
        dialog.reject()


def press(widget, key=Qt.Key_F):
    QApplication.setActiveWindow(widget.window()); widget.setFocus()
    QTest.keyClick(widget, key, Qt.ControlModifier)
    QTest.keyRelease(widget, key)
    QApplication.processEvents()


@pytest.mark.parametrize('key', [Qt.Key_F, Qt.Key_H])
def test_selection_prefills_find_and_draft_is_committed(page, opened, key):
    e = page.subtitle_edit_input
    select(page, len(e.toPlainText())); e.insertPlainText('啊')
    index = page.undo_stack.index()
    select(page, 3, 4)  # 他
    press(e, key)
    assert len(opened) == 1
    dialog = opened[0]
    assert dialog.find_edit.text() == '他' and dialog.replace_edit.text() == ''
    assert dialog.focusWidget() is dialog.replace_edit
    # The pending edit reached the project before the replace can read it.
    assert page.project.cues[0].text == '😀她说他和它，其他人弹吉他。啊'
    assert page._caption_draft is None and not page._caption_following
    assert page.undo_stack.index() == index + 1
    assert page._caption_consumed_commit_key is None


def test_no_selection_opens_empty_search_like_the_page_shortcut(page, opened):
    e = page.subtitle_edit_input
    select(page, 2)
    press(e)
    assert len(opened) == 1
    assert opened[0].find_edit.text() == ''
    assert opened[0].focusWidget() is opened[0].find_edit
    assert page.project.cues[0].text == '😀她说他和它，其他人弹吉他。'


def test_multiline_selection_keeps_first_line_and_rebound_key(page, opened):
    e = page.subtitle_edit_input
    e.setPlainText('第一行\n第二行'); select(page, 1, 6)
    page._shortcut_values = dict(page._shortcut_values, find='Ctrl+G')
    press(e, Qt.Key_F)
    assert not opened and page._caption_draft is not None
    press(e, Qt.Key_G)
    assert opened and opened[0].find_edit.text() == '一行'
    assert page.project.cues[0].text == '第一行\n第二行'


def _replaced(page, find, replacement):
    """One replacement with the keyboard, the way the user does it; the card closes."""
    dialog = page._find_dialog
    dialog.find_edit.setText(find); dialog.replace_edit.setText(replacement)
    before = page.project.cues[0].text
    dialog.apply_and_close()
    for _ in range(100):                     # the search runs in slices
        if not dialog.isVisible() and page.project.cues[0].text != before:
            return dialog
        QTest.qWait(20)
    raise AssertionError('not replaced')


def test_the_next_word_does_not_inherit_the_replacement_of_the_last_one(page, opened):
    """2027-01-01 (user): 冰狐宝 → 冰虎宝, then Ctrl+F on another word still offered 冰虎宝."""
    page._open_find_replace()
    dialog = _replaced(page, '吉他', '钢琴')
    assert page.project.cues[0].text.endswith('弹钢琴。')
    page._open_find_replace_with('他')         # what the key does with a selection, see the tests above
    assert dialog.focusWidget() is dialog.replace_edit
    assert (dialog.find_edit.text(), dialog.replace_edit.text()) == ('他', '')
    assert page.project.cues[0].text == '😀她说他和它，其他人弹钢琴。'


def test_typing_another_word_also_starts_with_an_empty_replacement(page, opened):
    page._open_find_replace()
    dialog = _replaced(page, '吉他', '钢琴')
    page._open_find_replace()
    assert (dialog.find_edit.text(), dialog.replace_edit.text()) == ('吉他', '钢琴')       # nothing else chosen yet
    dialog.find_edit.selectAll()
    QTest.keyClicks(dialog.find_edit, 'a')
    assert (dialog.find_edit.text(), dialog.replace_edit.text()) == ('a', '')


def test_the_same_word_and_the_swap_button_keep_what_was_typed(page, opened):
    page._open_find_replace()
    dialog = _replaced(page, '吉他', '钢琴')
    page._open_find_replace_with('吉他')
    assert dialog.replace_edit.text() == '钢琴'
    dialog._swap_fields()
    assert (dialog.find_edit.text(), dialog.replace_edit.text()) == ('钢琴', '吉他')
    dialog.replace_edit.setText('古筝')                                   # typed for this search: stays while it is refined
    dialog.find_edit.setText('钢琴。')
    assert dialog.replace_edit.text() == '古筝'
