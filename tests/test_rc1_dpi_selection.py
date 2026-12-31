"""Selecting distant cues should not redraw the interval between them."""
import pytest
from PySide6.QtCore import QPoint

from tests.test_timeline_static_damage import _full, _patched, _project, _timeline


@pytest.mark.parametrize("dpr", [1.0, 1.25, 1.5, 1.75, 2.0])
def test_separated_selection_matches_full_redraw(dpr):
    timeline = _timeline(_project())
    try:
        timeline.set_visible_window(6500, 24000)
        timeline.set_selected("c4")  # partially visible on the left
        _full(timeline, dpr)
        timeline.set_selected("c16")
        lane = timeline._track_layout()[0]["S00"]
        middle = QPoint(round(timeline._time_to_x(15500)), round(lane.center().y()))
        assert not timeline._static_damage.contains(middle)
        assert _patched(timeline, dpr) == _full(timeline, dpr)
        timeline.set_selected_ids(["c6", "c16", "c18"], "c6")
        assert _patched(timeline, dpr) == _full(timeline, dpr)
    finally:
        timeline.close()
