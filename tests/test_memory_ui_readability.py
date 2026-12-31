"""Rendered checks for the proofreader and local recognition task."""
from pathlib import Path
import os
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QMainWindow

from twobyteasr.design.studio_theme import build_studio_qss
from twobyteasr.design.home_colours import home_colours
from twobyteasr.design.theme_manager import apply_application_theme
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage, _issue
from twobyteasr.glossary.proofread_caption_list import contrast, mark_colors
from twobyteasr.glossary.terminology import GlossarySnapshot
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_task_panel import SubtitleTaskPanel
from twobyteasr.studio.studio_task_progress import SubtitleTask


def capture(widget, name):
    if directory := os.getenv("TWOBYTEASR_UI_EVIDENCE"):
        assert QApplication.platformName() == "windows"
        assert QTest.qWaitForWindowExposed(widget, 1500)
        QTest.qWait(80)
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        assert widget.grab().save(str(path / f"{name}-{widget.devicePixelRatioF():.2f}.png"))


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("key,width", [("warm", 1370), ("taro", 1150)])
def test_options_and_three_lines(app, key, width, tmp_path):
    theme = apply_application_theme(app, key)
    colors = mark_colors(theme)
    for part in ("error", "fix", "applied"):
        assert contrast(colors[part + "_text"], colors[part + "_fill"]) >= 4.5
    host = QMainWindow()
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    host.setCentralWidget(page)
    try:
        text = "火曜日"
        project = SubtitleProject(StudioMedia("", duration_ms=3000), cues=[StudioCue("multi", 0, 1200, text)])
        page._run = page._persist_soon = page._schedule_local_checks = lambda *a, **k: None
        page._project = project
        page._project_path = str(tmp_path / "copy.2byteproj")
        page._standalone = _StandalonePage(project)
        page._bind_stack(page._standalone.session.undo_stack)
        page._snapshot = GlossarySnapshot()
        page._build_rows(project, start_checks=False)
        page._by_id["multi"]["issues"] = [
            _issue("ai_review", (0, len(text)), text, value, checked=False) for value in ("コンチグ", "チグサ")]
        page._apply_filter()
        host.resize(width, 685)
        host.show()
        QTest.qWait(75)
        # Moving the window to a monitor with another scale can change its
        # initial size. Check both the minimum and the requested logical width.
        host.resize(640, 685)
        QTest.qWait(50)
        capture(host, f"{key}-compact")
        for button in (page.filter_buttons["all"], page.filter_buttons["suggested"], page.ai_button, page.select_all):
            assert button.isVisible() and button.width() >= button.minimumSizeHint().width()
        host.resize(width, 685)
        QTest.qWait(50)
        page.list.repaint()
        block = next(box for box, action, cue, _ in page.list._hit_boxes if action == "block" and cue == "multi")
        QTest.mouseClick(page.list, Qt.MouseButton.LeftButton, pos=block.center().toPoint())
        assert page.list.current == "multi" and project.cues[0].text == text
        QTest.qWait(50)
        page.list.repaint()
        capture(host, f"{key}-proofread")
        actions = [(action, box) for box, action, cue, _ in page.list._hit_boxes
                   if cue == "multi" and action in {"option", "ignore_group", "detail"}]
        actions.sort(key=lambda item: item[1].left())
        assert [action for action, _ in actions] == ["option", "option", "ignore_group", "detail"]
        assert all(left.right() < right.left() for (_, left), (_, right) in zip(actions, actions[1:]))
        assert all(page.list.rect().contains(box.toAlignedRect()) for _, box in actions)
        QTest.mouseClick(page.list, Qt.MouseButton.LeftButton, pos=actions[-1][1].center().toPoint())
        QTest.qWait(50)
        assert page.list.expanded and project.cues[0].text == text
        capture(host, f"{key}-expanded")
        title = page.findChild(QLabel, "proofreadTitle")
        assert title.isVisible() and not title.is_elided()
        home = home_colours()
        assert contrast(title._ink(home), home.window) >= 4.5
    finally:
        page.shutdown()
        host.close()
        host.deleteLater()
    owner = QMainWindow()
    owner.setStyleSheet(build_studio_qss(theme))
    panel = SubtitleTaskPanel(owner)
    try:
        lines = ["第一段对白", "第二段对白", "第三段对白"]
        task = SubtitleTask("局部重新识别", ("a",))
        task.update(dict(range_id="a", cue_ids=["a"], source_rows=[1], status="applied",
                         input_text="\n".join(lines), validated_texts=lines, final_texts=lines, attempts=1))
        task.finish()
        panel.add_task(task)
        panel.resize(width - 310, 675)
        panel.show()
        panel.refresh(force=True)
        panel.table.selectRow(panel._row_indexes["a"])
        QTest.qWait(60)
        capture(panel, f"{key}-task")
        view = panel.final_card.scroll.viewport()
        third = panel.final_card.lines.itemAt(2).widget()
        assert third.text() == lines[2]
        assert third.mapTo(view, third.rect().bottomRight()).y() < view.height()
        assert panel.raw_toggle.isVisible()
        panel.raw_toggle.click()
        assert panel.detail.currentIndex() == 2
    finally:
        panel.close()
        panel.deleteLater()
        owner.deleteLater()
