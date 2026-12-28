"""R12: the mask tool must not take its own write for an undo.

Since 1.3.0 the history stack reports media changes on the next GUI turn. ``MaskController.history_changed`` still tells
its own writes from an undo by a flag that is only set while the command is being pushed, so every write of the tool comes
back as somebody else's. What a person sees: the card that says how a run went, with its next steps, is gone at once.

The run started in the same turn as the outline is only possible from code: a click always comes a turn later. The project's
own unchanged tests do it, which is why they fail.

The project, the film and the page come from the fixtures of the version under test.
"""
import pytest

try:
    from tests.test_w2e_object_mask_and_tracking import await_gui, movie, moving_scene, studio_masks  # noqa: F401
    from twobyteasr.timeline.object_masks import Shape
except ImportError:
    pytest.skip("HRM: 此版沒有對象蒙版", allow_module_level=True)

from PySide6.QtTest import QTest


def draw(control):
    control.commit_shape(Shape.bitmap(moving_scene(0)[1].astype("uint8") * 255))


def run(control):
    control.panel.controls["forward"].click()
    await_gui(lambda: control.tracking is None, control.panel.status.text, seconds=40)


def test_result_of_a_finished_run_stays_on_the_panel(studio_masks):
    _page, control = studio_masks
    if not hasattr(control, "track_summary"):
        pytest.skip("HRM: 此版沒有追蹤結果卡")
    draw(control)
    QTest.qWait(200)                      # the outline has been reported before the run starts
    run(control)
    assert len(control.current().keys) == 9 and control.track_summary
    QTest.qWait(200)
    assert control.track_summary, "追蹤完成的結果在下一個畫面循環就被清掉"
    assert control.panel.state_card.isVisible() and control.panel.done_row.isVisible()


def test_run_started_right_after_the_outline_is_not_cancelled(studio_masks):
    _page, control = studio_masks
    draw(control)
    run(control)
    QTest.qWait(200)
    assert len(control.current().keys) == 9, "追蹤被靜默取消，狀態仍顯示：" + control.panel.status.text()


def test_undo_still_removes_the_result(studio_masks):
    """The other side: a real undo has to forget the run."""
    page, control = studio_masks
    if not hasattr(control, "track_summary"):
        pytest.skip("HRM: 此版沒有追蹤結果卡")
    draw(control)
    QTest.qWait(200)
    run(control)
    page.undo_stack.undo()
    QTest.qWait(200)
    assert control.track_summary is None and len(control.current().keys) == 1
