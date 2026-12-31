"""Short Studio drawers must expose complete controls, even with the Studio sheet applied."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from twobyteasr.design.presentation import prepare_controls
from twobyteasr.design.theme_scopes import prepare_steps
from twobyteasr.studio import cut_list as cuts
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel

APP = QApplication.instance() or QApplication([])


def settle():
    for _ in range(5):
        APP.processEvents()


@pytest.fixture
def drawer():
    host = QWidget()
    host.setObjectName("subtitleStudio")
    host.resize(480, 190)
    surface = HighlightAssistantPanel(host, deferred=True)
    surface.set_tool("rough")
    surface.resize(host.size())
    prepare_controls(host)
    for _ in prepare_steps(host):
        pass
    host.show()
    settle()
    try:
        yield surface
    finally:
        host.close()
        host.deleteLater()


def assert_visible(widget):
    settle()
    assert widget.isVisible()
    ancestor = widget.parentWidget()
    while ancestor is not None:
        bounds = widget.rect().translated(widget.mapTo(ancestor, QPoint()))
        assert ancestor.rect().contains(bounds), (widget, bounds, ancestor, ancestor.rect())
        ancestor = ancestor.parentWidget()


@pytest.mark.parametrize("width,height", [(360, 180), (480, 190)])
def test_cut_list_actions(drawer, width, height):
    drawer.resize(width, height)
    panel = drawer.cut_panel
    rows = [cuts.Row(str(i), cuts.HAND, i * 2000, i * 2000 + 1500, "手工标记", cut=True,
                     members=(f"cue:{i}",)) for i in range(3)]
    panel.show_rows(rows, cut_ms=4500)
    settle()
    print("DPR", drawer.devicePixelRatioF(), "drawer", drawer.size(), "panel", panel.size(),
          "list", panel.list.geometry(), "title", panel.list_title.shown(),
          "apply", panel.apply_button.geometry(), "bottom",
          panel.apply_button.mapTo(drawer, panel.apply_button.rect().bottomLeft()).y())
    assert_visible(panel.apply_button)
    assert_visible(panel.play_button)
    assert not panel.list_title.is_elided()
    assert panel.list.height() >= 56
    for widget in (panel.order, panel.chips, panel.batch_button, panel.list):
        assert not widget.geometry().intersects(panel.list_title.geometry())
    assert not panel.chips.geometry().intersects(panel.duration_note.geometry())
    assert not panel.list.geometry().intersects(panel.batch_button.geometry())
    area = panel.findChild(QScrollArea, "cutListArea")
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    assert_visible(panel.list)
    assert_visible(panel.apply_button)
    panel.list.look_at(2)
    assert panel.list._rect(2).bottom() <= panel.list.viewport().height()
    drawer.parentWidget().resize(480, 660)
    drawer.resize(480, 660)
    settle()
    assert area.verticalScrollBar().maximum() == 0
    assert panel.list.height() > 250
    assert_visible(panel.list_title)
    assert_visible(panel.apply_button)


def test_cut_workflow_actions(drawer):
    panel = drawer.cut_panel
    panel.warn("操作失败，请检查音轨与工程时长。")
    assert_visible(panel.find_button)
    panel.tune_button.click()
    assert_visible(panel.tune.done)
    panel.show_finding("prepare_cut")
    assert_visible(panel.cancel_button)
    panel.show_done(35000, 30000)
    assert_visible(panel.put_back_button)
    assert_visible(panel.once_more_button)


def test_clip_assistant_candidates(drawer):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of

    project = SubtitleProject(media=StudioMedia(path="candidate.mp4", duration_ms=30000),
                              cues=[StudioCue("sample", 6000, 7000, "剪辑候选")])
    sequence_of(project).clip_candidates = [HighlightCandidate(
        id="first", title="clip", source_path="candidate.mp4", source_duration_ms=30000,
        source_in_ms=5000, source_out_ms=13000, status="accepted")]
    drawer.set_project_status(project)
    drawer.set_tool("clips")
    settle()
    area = drawer.clip_scroll
    assert area.verticalScrollBar().maximum() > 0
    assert area.widget().width() <= area.viewport().width()
    area.verticalScrollBar().setValue(area.verticalScrollBar().maximum())
    assert_visible(drawer.generate_button)
    assert_visible(drawer.clear_bin_button)
