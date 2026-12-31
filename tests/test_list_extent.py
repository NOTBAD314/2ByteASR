"""Jump and count use the published visible model even before review summaries run."""
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QSpinBox
from twobyteasr.studio.studio_review_ui import StudioReviewMixin


class Model:
    def __init__(self, size):
        self.project = object()
        self.size = size
        self.filter_status = "all"
        self.reads = []

    def rowCount(self):
        return self.size

    def row_for_cue_id(self, key):
        return self.size - 1 if key == "tail" else -1

    def cue_at(self, row):
        self.reads.append(row)
        return self.project, row


class Page:
    _sync_list_extent = StudioReviewMixin._sync_list_extent
    _jump_to_row = StudioReviewMixin._jump_to_row
    _sync_jump_position = StudioReviewMixin._sync_jump_position

    def __init__(self):
        self.cue_model = Model(100000)
        self.project = self.cue_model.project
        self.selected_cue_id = "tail"
        self.cue_controller = SimpleNamespace(current_cue_id=lambda: self.selected_cue_id)
        self.jump_spin = QSpinBox()
        self.jump_spin.valueChanged.connect(lambda _: setattr(self, "_jump_pending", True))
        self.cue_total_label = QLabel()
        self.cue_filter_buttons = {"all": QPushButton()}
        self.went = []
        self._go_to_listed_cue = self.went.append


def test_visible_extent_and_jump_are_bounded():
    app = QApplication.instance() or QApplication([])
    page = Page()
    model = page.cue_model
    page._sync_list_extent()
    assert page.jump_spin.value() == page.jump_spin.maximum() == 100000
    assert not page._jump_pending and not model.reads
    page.jump_spin.setValue(4)
    model.size += 1
    page._sync_list_extent()
    page._sync_jump_position()
    assert page.jump_spin.value() == 4
    page._jump_to_row()
    assert page.went == [(page.project, 3)] and model.reads == [3]
    page.jump_spin.setValue(2)
    page.project = model.project = object()
    model.size = 3
    page._sync_list_extent()
    page._jump_to_row()
    assert len(page.went) == 1 and page.jump_spin.value() == 3
    model.filter_status = "priority"
    model.size = 0
    page._sync_list_extent()
    assert page.cue_total_label.text() == "/ 0" and page.jump_spin.maximum() == 1
    assert page.cue_filter_buttons["all"].text().endswith(" 3")
    assert app is QApplication.instance()
