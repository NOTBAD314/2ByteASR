"""對象蒙版：追蹤完成後，寫著範圍與用時的結果和「再追一次」等按鈕要留在面板上。

面板自己寫進歷史的每一步，下一個畫面循環會回報一次；那不是使用者按了復原，不能當成復原處理。
"""
import pytest
from PySide6.QtTest import QTest

from tests.test_w2e_object_mask_and_tracking import await_gui, movie, moving_scene, studio_masks  # noqa: F401
from twobyteasr.timeline.object_masks import Shape


def draw(control):
    control.commit_shape(Shape.bitmap(moving_scene(0)[1].astype("uint8") * 255))


def run(control):
    control.panel.controls["forward"].click()
    await_gui(lambda: control.tracking is None, control.panel.status.text, seconds=40)
    QTest.qWait(200)


@pytest.fixture
def tracked(studio_masks):  # noqa: F811
    page, control = studio_masks
    draw(control)
    QTest.qWait(200)                      # the outline has been reported before the run starts
    run(control)
    assert len(control.current().keys) == 9
    return page, control


def shown(control):
    return bool(control.track_summary) and control.panel.state_card.isVisible() and control.panel.done_row.isVisible()


def test_the_result_and_its_next_steps_stay(tracked):
    page, control = tracked
    assert shown(control)
    QTest.qWait(400)
    assert shown(control)


def test_a_run_started_right_after_the_outline_goes_to_the_end(studio_masks):  # noqa: F811
    _page, control = studio_masks
    draw(control)
    run(control)
    assert len(control.current().keys) == 9 and shown(control)


def test_undo_takes_the_result_away_and_redo_does_not_invent_one(tracked):
    page, control = tracked
    page.undo_stack.undo()
    QTest.qWait(200)
    assert control.track_summary is None and len(control.current().keys) == 1
    page.undo_stack.redo()
    QTest.qWait(200)
    assert control.track_summary is None and len(control.current().keys) == 9


def test_undo_right_after_a_step_of_the_panel_is_still_an_undo(tracked):
    """Both fall into the same turn, so only one report comes for the two."""
    page, control = tracked
    control.style("feather", control.current().feather + 4)
    page.undo_stack.undo()
    page.undo_stack.undo()
    QTest.qWait(200)
    assert control.track_summary is None and len(control.current().keys) == 1


def test_undo_during_a_run_stops_it(studio_masks):  # noqa: F811
    page, control = studio_masks
    draw(control)
    QTest.qWait(200)
    control.panel.controls["forward"].click()
    assert control.tracking is not None
    page.undo_stack.undo()
    QTest.qWait(400)
    assert control.tracking is None and control.current() is None and not control.track_summary
