"""批量替换：取消勾選的字幕，「替换下一个」要跳過；清單重建之後，勾選照使用者改過的樣子。"""
import pytest
from PySide6.QtCore import Qt

from tests.test_batch_replace_locked_tracks import _await, _find, _ready, app, studio  # noqa: F401  the window itself
from tests.test_smart_find_and_palette_questions import card, engine, make_project, rows, search  # noqa: F401  the card in the editor

CUES = ('free', 'locked_cue', 'track_a', 'track_b')
OLD, NEW = '迪莫来了', '迪摩来了'


@pytest.fixture
def window(studio):  # noqa: F811
    page, dialog = studio()
    dialog.lock_box.setChecked(False)
    assert _find(dialog, '迪莫', '迪摩') == set(CUES)
    return page, dialog


def ticks(dialog):
    return {dialog._preview_row_hits[at][0].cue_id: dialog.preview.item(at).checkState() == Qt.CheckState.Checked
            for at in range(dialog.preview.count())}


def tick(dialog, *cues, on=False):
    for at in range(dialog.preview.count()):
        if dialog._preview_row_hits[at][0].cue_id in cues:
            dialog.preview.item(at).setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)


def texts(page):
    return {cue.id: cue.text for cue in page.project.cues}


def replaced(page):
    return {cue for cue, text in texts(page).items() if text != OLD}


def step(page, dialog):
    """按一次「替换下一个」，等清單重新列好。"""
    count = page.session.undo_stack.count()
    dialog.next_button.click()
    _await(lambda: page.session.undo_stack.count() == count + 1 and _ready(dialog))


def test_the_unticked_caption_is_passed_over(window):
    page, dialog = window
    tick(dialog, 'free')
    step(page, dialog)
    assert replaced(page) == {'locked_cue'}
    assert ticks(dialog) == {'free': False, 'track_a': True, 'track_b': True}


def test_also_when_the_unticked_caption_is_the_one_selected(window):
    page, dialog = window
    page.select_cue('track_a')
    _await(lambda: _ready(dialog))
    tick(dialog, 'track_a')
    step(page, dialog)
    assert 'track_a' not in replaced(page) and len(replaced(page)) == 1


def test_stepping_to_the_end_changes_every_ticked_caption_and_no_other(window):
    page, dialog = window
    tick(dialog, 'free', 'track_a')
    step(page, dialog)
    step(page, dialog)
    assert replaced(page) == {'locked_cue', 'track_b'}
    assert ticks(dialog) == {'free': False, 'track_a': False}
    assert not dialog.next_button.isEnabled()          # 剩下的都沒勾：沒有下一個
    dialog._do_replace_next()
    _await(lambda: _ready(dialog))
    assert replaced(page) == {'locked_cue', 'track_b'}


def test_ticking_it_again_makes_it_the_next_one(window):
    page, dialog = window
    dialog.select_none_button.click()
    assert not dialog.next_button.isEnabled()
    tick(dialog, 'track_b', on=True)
    assert dialog.next_button.isEnabled()
    step(page, dialog)
    assert replaced(page) == {'track_b'}


def test_undo_brings_the_caption_back_and_leaves_the_ticks(window):
    page, dialog = window
    tick(dialog, 'free')
    step(page, dialog)
    page.session.undo_stack.undo()
    _await(lambda: _ready(dialog) and len(ticks(dialog)) == 4)
    assert ticks(dialog) == {'free': False, 'locked_cue': True, 'track_a': True, 'track_b': True}
    assert not replaced(page)


def test_a_new_replacement_text_keeps_the_ticks(window):
    page, dialog = window
    tick(dialog, 'free')
    _find(dialog, '迪莫', '蒂莫')
    assert not ticks(dialog)['free']
    step(page, dialog)
    assert texts(page)['free'] == OLD and texts(page)['locked_cue'] == '蒂莫来了'


def test_searching_for_other_words_starts_with_every_row_ticked(window):
    _page, dialog = window
    tick(dialog, 'free')
    _find(dialog, '来了', '到了')
    assert all(ticks(dialog).values())
    _find(dialog, '迪莫', '迪摩')
    assert all(ticks(dialog).values())


def test_two_matches_in_one_caption_go_one_after_the_other(window):
    page, dialog = window
    page.project.cues[1].text = '迪莫和迪莫'
    _find(dialog, '迪莫', '迪摩')
    tick(dialog, 'free')
    step(page, dialog)
    assert texts(page)['locked_cue'] == '迪摩和迪莫'
    step(page, dialog)
    assert texts(page)['locked_cue'] == '迪摩和迪摩'
    assert replaced(page) == {'locked_cue'}


def test_replacing_the_ticked_ones_leaves_the_others_unticked_when_the_new_words_hold_the_old(window):
    page, dialog = window
    _find(dialog, '迪莫', '小迪莫')
    tick(dialog, 'free')
    count = page.session.undo_stack.count()
    dialog.all_button.click()
    _await(lambda: page.session.undo_stack.count() == count + 1 and _ready(dialog))
    assert texts(page) == {'free': OLD, **{cue: '小' + OLD for cue in CUES[1:]}}
    assert ticks(dialog)['free'] is False


def test_replacing_while_the_list_is_being_made_again_keeps_the_ticks(window):
    page, dialog = window
    tick(dialog, 'free')
    count = page.session.undo_stack.count()
    dialog._do_preview()
    dialog._do_replace_all()
    _await(lambda: page.session.undo_stack.count() == count + 1 and _ready(dialog))
    assert replaced(page) == set(CUES[1:])


def test_a_search_broken_off_halfway_does_not_forget_the_ticks(window):
    page, dialog = window
    dialog.SEARCH_BUDGET_S = 0                          # 每列一條就停一次
    tick(dialog, 'track_b')
    dialog._do_preview()
    while not 0 < dialog.preview.count() < len(CUES):   # 自己一步一步走，停在列到一半的地方
        dialog._slice_timer.stop()
        dialog._run_search_slice()
    dialog._do_preview()
    _await(lambda: _ready(dialog))
    assert ticks(dialog) == {'free': True, 'locked_cue': True, 'track_a': True, 'track_b': False}


def test_the_window_opened_again_starts_with_every_row_ticked(window):
    page, dialog = window
    tick(dialog, 'free')
    dialog.close()
    _await(lambda: not dialog.isVisible() and not dialog._preview_hits)
    dialog.show()
    _await(lambda: _ready(dialog) and dialog.preview.count() == len(CUES))
    assert all(ticks(dialog).values())


def test_replacing_the_ticked_ones_again_does_not_take_the_others(window):
    page, dialog = window
    tick(dialog, 'free', 'track_b')
    count = page.session.undo_stack.count()
    dialog.all_button.click()
    _await(lambda: page.session.undo_stack.count() == count + 1 and _ready(dialog))
    assert ticks(dialog) == {'free': False, 'track_b': False}
    assert not dialog.all_button.isEnabled() and not dialog.next_button.isEnabled()
    dialog._do_apply_preview()
    assert replaced(page) == {'locked_cue', 'track_a'} and page.session.undo_stack.count() == count + 1


def test_a_guess_of_the_smart_search_stays_ticked_until_its_turn(card):  # noqa: F811
    page, dialog = card
    dialog.smart_box.click()
    search(dialog, '迪莫', '迪摩')
    for at, (words, _ticked) in enumerate(rows(dialog)):          # 猜的要，照字面的不要
        dialog.preview.item(at).setCheckState(Qt.CheckState.Checked if words == ['底墨'] else Qt.CheckState.Unchecked)
    for left in (1, 0):
        count = page.session.undo_stack.count()
        dialog.next_button.click()
        _await(lambda: page.session.undo_stack.count() == count + 1 and _ready(dialog))
        assert sorted(rows(dialog)) == [(['底墨'], True)] * left + [(['迪莫'], False)] * 2
    assert page.texts() == ['迪莫来了', '迪摩走了，迪莫也走了', '没有人', '这个技能很强', '迪摩回来了']


def test_another_project_starts_with_every_row_ticked(card):  # noqa: F811
    page, dialog = card
    search(dialog, '迪莫', '迪摩')
    dialog.preview.item(0).setCheckState(Qt.CheckState.Unchecked)
    page.session.project = page.project = make_project()         # 同樣編號的字幕，另一份工程
    search(dialog, '迪莫', '迪摩')
    assert [ticked for _words, ticked in rows(dialog)] == [True, True]
