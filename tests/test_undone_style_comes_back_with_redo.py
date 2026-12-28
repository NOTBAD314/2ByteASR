"""套用範圍只擴大字幕現在還有的修改：復原就退出，重做就回來（歷史問題 F29）。

一律從真實的樣式面板操作，檢查工程裡每一句字幕最後生效的樣式。
"""
import pytest

from tests.test_presentation_scope_contract import page
from tests.test_studio_interaction_bulk import enlarge, settled
from tests.test_studio_interaction_style import choose, click_scope, select_one
from tests.test_undone_style_stays_undone import look, set_number
from twobyteasr.studio.history_drawer_ui import journal

BLUE = "#FF0066FF"


def test_a_redone_size_can_be_spread_again(page):
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 81)
    page.undo_stack.undo()
    click_scope(page, "all")
    assert look(page) == before and page.undo_stack.canRedo()

    page.undo_stack.redo()
    assert page.style_font_size.value() == 81
    click_scope(page, "all")
    assert set(look(page).values()) == {81.0}


def test_each_undo_takes_back_one_edit_and_leaves_the_earlier_ones(page):
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 60)
    set_number(page, "style_font_size", 81)
    page._set_style_color(page.style_outline_color, BLUE)
    page.undo_stack.undo()
    page.undo_stack.undo()
    assert page.style_font_size.value() == 60
    click_scope(page, "all")
    assert set(look(page).values()) == {60.0}
    assert BLUE not in look(page, "outline_color").values()

    page.undo_stack.undo()
    assert look(page) == {**before, "stable-0": 60.0}
    click_scope(page, "speaker")  # 只復原了擴大，那一句的 60 還在，仍可再擴大
    assert {key for key, size in look(page).items() if size == 60.0} == {
        cue.id for cue in page.project.cues if cue.speaker_id == "A"}


def test_an_edit_after_an_undo_does_not_bring_the_undone_one_back(page):
    """復原後做了新的修改，舊的重做就沒有了；新修改的復原與重做也不可以把它帶回來。"""
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 81)
    page.undo_stack.undo()
    page._set_style_color(page.style_outline_color, BLUE)
    page.undo_stack.undo()
    page.undo_stack.redo()
    click_scope(page, "all")
    assert set(look(page, "outline_color").values()) == {BLUE}
    assert look(page) == before


def test_a_dragged_number_goes_and_comes_back_as_one_step(page):
    select_one(page)
    before = look(page)
    page._begin_style_scrub()
    for size in (50, 66, 81):
        page.style_font_size.setValue(size)
    page._finish_style_scrub()
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    click_scope(page, "all")
    assert look(page) == before
    page.undo_stack.redo()
    click_scope(page, "all")
    assert set(look(page).values()) == {81.0}


def test_an_undone_preset_is_not_applied_by_choosing_a_wider_scope(page, monkeypatch):
    select_one(page)
    before = look(page)
    choose(page, monkeypatch)
    assert look(page) == {**before, "stable-0": 63.0}
    page.undo_stack.undo()
    page._set_style_color(page.style_outline_color, BLUE)
    click_scope(page, "all")
    assert set(look(page, "outline_color").values()) == {BLUE}
    assert look(page) == before


def test_going_back_in_the_history_list_counts_as_an_undo(page):
    select_one(page)
    before = look(page)
    start = journal(page.project)["head"]
    set_number(page, "style_font_size", 81)
    edited = journal(page.project)["head"]
    shown = page.style_font_size.value()

    assert page.undo_stack.checkout(start)
    assert look(page) == before and page.style_font_size.value() != shown
    click_scope(page, "all")
    assert look(page) == before

    assert page.undo_stack.checkout(edited)
    assert page.style_font_size.value() == shown
    click_scope(page, "all")
    assert set(look(page).values()) == {81.0}


@pytest.mark.parametrize("redo", [False, True])
def test_a_long_project_prepared_in_the_background_follows_the_same_rule(page, monkeypatch, redo):
    enlarge(page, monkeypatch)
    before = look(page)
    set_number(page, "style_font_size", 81)
    settled(page)
    assert set(look(page).values()) == {81.0}
    page.undo_stack.undo()
    assert look(page) == before
    if redo:
        page.undo_stack.redo()
    page._set_style_color(page.style_outline_color, BLUE)
    settled(page)
    click_scope(page, "speaker")
    settled(page)
    assert set(look(page, "outline_color").values()) == {BLUE}
    assert look(page) == ({key: 81.0 for key in before} if redo else before)


def test_an_undo_during_the_preparation_also_drops_what_was_never_written(page, monkeypatch):
    """背景還在準備時按了復原：沒寫進字幕的字號，之後不可以跟著套用範圍出現。"""
    enlarge(page, monkeypatch)
    before = look(page)
    page._set_style_color(page.style_outline_color, BLUE)
    set_number(page, "style_font_size", 81)
    assert page._style_application_busy
    page.undo_stack.undo()
    page.style_controller.flush_pending_application()
    assert look(page) == before and not page._style_application_busy
    for scope in ("speaker", "all"):
        click_scope(page, scope)
        page.style_controller.flush_pending_application()
    assert look(page) == before
    assert BLUE not in look(page, "outline_color").values()


def opened(page):
    """測試頁面沒有顯示在螢幕上；做面板顯示時會做的事：有要求更新才更新。"""
    page._style_selection_refresh.settle()


def outline_tip(page):
    return page.style_outline_swatch.findChild(page._style_color_button_type()).toolTip()


def test_undoing_a_spread_shows_the_colours_as_mixed_again(page):
    """復原擴大時，選中的那一句沒有變，但範圍裡其他字幕變了：面板要標示「混合」。"""
    select_one(page)
    page._set_style_color(page.style_outline_color, BLUE)
    click_scope(page, "all")
    opened(page)
    assert "混合" not in outline_tip(page)
    page.undo_stack.undo()
    opened(page)
    assert len(set(look(page, "outline_color").values())) == 2
    assert "混合" in outline_tip(page)
    page.undo_stack.redo()
    opened(page)
    assert "混合" not in outline_tip(page)


def test_undo_updates_the_panel_when_another_caption_of_the_range_is_picked(page):
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 81)
    click_scope(page, "all")
    page.undo_stack.undo()
    page.select_cue("stable-5")
    opened(page)
    assert page.style_font_size.lineEdit().text() == "混合"
    page.undo_stack.undo()
    opened(page)
    assert look(page) == before
    assert page.style_font_size.lineEdit().text() != "混合"


def test_undo_outside_the_range_leaves_the_panel_alone(page, monkeypatch):
    select_one(page)
    set_number(page, "style_font_size", 81)
    page.style_scope.setCurrentIndex(page.style_scope.findData("current"))
    page.select_cue("stable-5")
    opened(page)
    loads = []
    monkeypatch.setattr(page.style_controller.__class__, "_load_style_inspector", lambda *a, **k: loads.append(a))
    page.undo_stack.undo()
    opened(page)
    assert loads == []
