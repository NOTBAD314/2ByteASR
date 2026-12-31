"""A table selection already damages the timeline, but only for that exact publish."""
from PySide6.QtCore import QItemSelectionModel
import pytest

from tests.test_studio_cue_controller import _page, _finish


@pytest.mark.parametrize("variant", ["same", "fallback", "changed", "revision", "programmatic"])
def test_click_reuses_only_the_unchanged_selection_outline(tmp_path, monkeypatch, variant):
    monkeypatch.setenv("TWOBYTE_TABLE_ACTIVATION", "1")
    monkeypatch.setenv("TWOBYTE_SELECTION_MIRROR", "0" if variant == "fallback" else "1")
    page = _page(tmp_path, monkeypatch)
    try:
        timeline = page.timeline
        damages, invalidations, seeks = [], [], []
        previous = timeline.invalidate_cue
        edges = timeline._damage_selection_change

        def record(key, **kwargs):
            invalidations.append(key)
            return previous(key, **kwargs)

        def damage(state):
            damages.append((state[0], timeline.selected_id))
            return edges(state)

        monkeypatch.setattr(timeline, "invalidate_cue", record)
        monkeypatch.setattr(timeline, "_damage_selection_change", damage)
        monkeypatch.setattr(page, "_seek", seeks.append)
        row = page.cue_model.index(page.cue_model.row_for_cue_id("b"), 3)
        mode = QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows
        page.cue_table.selectionModel().setCurrentIndex(row, mode)
        assert page.session.selected_cue_id == timeline.selected_id == "b"
        assert ("a", "b") in damages and not invalidations
        if variant == "programmatic":
            page.select_cue("b")
            assert invalidations == ["b"] and not seeks
            return
        page.cue_controller.table_activated(row)
        if variant == "changed":
            # A new scope with the same ID need not have the same timeline.
            timeline.selection_scope = timeline.selection_scope.with_active("b")
        if variant == "revision":
            monkeypatch.setattr(page.session.runtime, "revision", page.session.runtime.revision+1)
        page.cue_controller.flush_table_activation()
        assert page.session.selected_cue_id == timeline.selected_id == "b"
        assert page.cue_text.toPlainText() == "第二句"
        assert seeks == [1.4]
        assert invalidations == ([] if variant == "same" else ["b"])
    finally:
        _finish(page)
