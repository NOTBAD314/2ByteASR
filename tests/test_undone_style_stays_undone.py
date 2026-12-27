"""復原過的樣式修改不可以隨著下一次修改再回來（歷史問題 F29）。

一律從真實的樣式面板操作，檢查工程裡每一句字幕最後生效的字號。
"""
import pytest

from tests.test_presentation_scope_contract import page
from tests.test_studio_interaction_style import click_scope, select_one
from twobyteasr.caption_style.scoped_style import effective_layer_style


def look(page, field="font_size"):
    return {cue.id: getattr(effective_layer_style(page.project, cue, "original"), field) for cue in page.project.cues}


def set_number(page, control, value):
    getattr(page, control).setValue(value)
    page._commit_style_now()


def test_the_next_edit_changes_only_what_was_touched(page):
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 81)
    assert look(page) == {**before, "stable-0": 81.0}
    page.undo_stack.undo()
    assert look(page) == before

    set_number(page, "style_spacing", 4)
    assert look(page) == before
    assert look(page, "spacing")["stable-0"] == 4.0
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert look(page) == before and look(page, "spacing")["stable-0"] != 4.0


def test_a_value_put_back_by_hand_is_not_an_edit_of_the_next_captions(page):
    """在 A 改了又改回來，等於沒改；換到 B 調別的東西，不可以把 A 的字號帶過去。"""
    select_one(page)
    page.cue_controller.set_text("stable-1", "另一句")
    page.select_cue("stable-1")
    set_number(page, "style_font_size", 72)
    before = look(page)
    assert before["stable-1"] == 72.0

    page.select_cue("stable-0")
    shown = page.style_font_size.value()
    page.style_font_size.setValue(shown + 9)
    page.style_font_size.setValue(shown)
    page._commit_style_now()
    page.select_cue("stable-1")
    set_number(page, "style_spacing", 4)
    assert look(page) == before


def test_a_size_with_decimals_survives_an_edit_of_something_else(page):
    """面板上的數字是整數；工程裡的 43.68 不能因為改了間距就變成 44。"""
    select_one(page)
    before = look(page)["stable-0"]
    assert before != page.style_font_size.value()
    set_number(page, "style_spacing", 4)
    assert look(page)["stable-0"] == before


def test_an_edit_after_widening_the_scope_reaches_every_caption(page):
    """先只改一句的字號，再切到「全部」改顏色：顏色要到每一句，不能停在先前那一句。"""
    select_one(page)
    set_number(page, "style_font_size", 81)
    click_scope(page, "all")
    page._set_style_color(page.style_outline_color, "#FF0066FF")
    assert set(look(page, "outline_color").values()) == {"#FF0066FF"}


@pytest.mark.xfail(strict=True, reason="產品現況：復原後，切換套用範圍仍會把復原掉的字號套到全部字幕")
def test_an_undone_size_is_not_spread_by_choosing_a_wider_scope(page):
    select_one(page)
    before = look(page)
    set_number(page, "style_font_size", 81)
    page.undo_stack.undo()
    page._set_style_color(page.style_outline_color, "#FF0066FF")
    click_scope(page, "all")
    assert set(look(page, "outline_color").values()) == {"#FF0066FF"}
    assert look(page) == before


@pytest.mark.xfail(strict=True, reason="產品現況：復原字號後，樣式面板仍顯示復原前的數字")
def test_the_panel_shows_the_size_the_caption_has_after_undo(page):
    select_one(page)
    shown = page.style_font_size.value()
    set_number(page, "style_font_size", 81)
    page.undo_stack.undo()
    assert page.style_font_size.value() == shown
