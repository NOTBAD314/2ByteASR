"""聽校頁把字詞刪去之後，被清空的字幕也算已寫入，而且能一步復原。"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_proofread_retention import page  # noqa: F401


def delete(window, word):
    """「替換為」留空、對整個工程「全部替換」時交給頁面寫入的內容。"""
    window.search.setText(word)
    window.replace_input.setText('')
    values = {entry.key: entry.text.replace(word, '') for entry in window._text_entries() if word in entry.text}
    return window._write(values, label='删去', manual=True, operation='find_replace')


@pytest.mark.parametrize('texts, left, count', [(('嗯', '嗯'), ['', ''], 2), (('嗯', '嗯好'), ['', '好'], 2)])
def test_captions_emptied_by_a_deletion_come_back_with_one_undo(page, texts, left, count):  # noqa: F811
    window, project = page
    for cue, text in zip(project.cues, texts):
        cue.text = text
    window._sync_from_project()
    steps = window._live_stack().count()
    assert delete(window, '嗯') == count
    assert [cue.text for cue in project.cues] == left
    assert window._live_stack().count() == steps + 1
    window._undo()
    QApplication.processEvents()
    assert [cue.text for cue in project.cues] == list(texts)
    assert {window._by_id[cue.id]['base'] for cue in project.cues} == set(texts)
    window._redo()
    assert [cue.text for cue in project.cues] == left
