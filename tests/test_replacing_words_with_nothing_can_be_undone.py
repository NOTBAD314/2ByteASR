"""把字詞取代成空白之後，被清空的字幕也算已改、也能一步復原。

寫入後的核對以前看不到空白的字幕，於是當成沒有寫入：全部清空時不留復原步驟，原文就回不來了。
"""
import pytest

from tests.test_batch_replace_locked_tracks import _await, _find, _ready, studio  # noqa: F401  the window itself
from tests.test_results_that_come_late_leave_locked_captions_alone import (  # noqa: F401
    LANGUAGE, page, texts, translations)
from tests.test_history_returns_to_every_step import app, content  # noqa: F401  app 是自動套用的
from twobyteasr.studio.studio_bilingual import set_manual_translation
from twobyteasr.studio.studio_find_replace import TextReplaceBinding, apply_occurrences
from twobyteasr.studio.studio_text_tools import _compile_needle, match_text_entries
from twobyteasr.studio.subtitle_text_targets import entry_lookup, text_entries
from twobyteasr.studio.text_edit_submission import submit_text_changes


def replace(page, needle, new, *, mode='original'):
    hits = match_text_entries(text_entries(page.project, mode=mode),
                              _compile_needle(needle, case_sensitive=True, whole_word=False, regex=False), new)
    return apply_occurrences(page, hits, title=needle, binding=TextReplaceBinding.capture(page.project))


def back_and_forth(page, before):
    after = content(page.project)
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert content(page.project) == before
    page.undo_stack.redo()
    assert content(page.project) == after


@pytest.mark.parametrize('new', ['', ' '])
def test_a_caption_that_becomes_empty_is_told_and_undone(page, new):
    page.project.cues[0].text = page.project.cues[1].text = '嗯'
    before = content(page.project)
    assert replace(page, '嗯', new) == (2, 2)
    assert [cue.text for cue in page.project.cues][:2] == [new, new]
    assert set(page._last_text_edit_result.states.values()) == {'changed'}
    back_and_forth(page, before)


def test_captions_that_become_empty_beside_others_are_all_told(page):
    page.project.cues[0].text, page.project.cues[1].text = '嗯', '嗯好'
    before = content(page.project)
    assert replace(page, '嗯', '') == (2, 2)
    assert [cue.text for cue in page.project.cues][:2] == ['', '好']
    back_and_forth(page, before)


@pytest.mark.parametrize('needle, left', [('了', '說話'), ('說話 了', '')])
def test_a_translation_is_checked_as_it_is_stored(page, needle, left):
    """譯文存進去時會去掉頭尾的空白。"""
    set_manual_translation(page, 'c0', '說話 了', target=LANGUAGE)
    page.undo_stack.clear()
    before = content(page.project)
    assert replace(page, needle, '', mode='translation') == (1, 1)
    assert translations(page.project).get('c0', '') == left
    back_and_forth(page, before)


def test_a_translation_that_is_stored_the_same_is_no_step(page):
    set_manual_translation(page, 'c0', '說話', target=LANGUAGE)
    page.undo_stack.clear()
    seen = entry_lookup(page.project, cue_ids={'c0'}, mode='translation')
    result = submit_text_changes(page, {key: ' 說話 ' for key in seen}, seen, label='same')
    assert set(result.states.values()) == {'already_target'}
    assert page.undo_stack.count() == 0


def test_the_card_tells_and_undoes_captions_it_cleared(studio):
    window, dialog = studio()
    assert _find(dialog, '迪莫来了', '') == {'free', 'track_a', 'track_b'}
    dialog._do_apply_preview()
    assert dialog._replacement_summary == (3, 3, 3)     # 套用當下；之後卡片會自己再找一次
    _await(lambda: _ready(dialog))
    assert window.session.undo_stack.count() == 1
    window.session.undo_stack.undo()
    assert {cue.text for cue in window.project.cues} == {'迪莫来了'}
