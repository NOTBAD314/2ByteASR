"""Windows acceptance for the rough-cut actions and scheme dialogs."""
from __future__ import annotations
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QScrollArea, QWidget

from ..glossary.quick_term_dialog import QuickTermCaptureDialog
from ..projects.series_store import SeriesStore
from ..studio.ai_rough_cut import REASON_RETAKE, active_cut_cue_ids, set_cue_cut_mark
from ..studio.auto_pipeline_ui import AutoPipelineDialog
from ..studio.cut_list import REDO
from ..timeline.studio_edit_sequence import timeline_duration_ms


def _capture(widget, path, check):
    QTest.qWait(120)
    image = widget.grab()
    check(path.stem + " paints in the Windows window",
          widget.isVisible() and not image.isNull() and image.save(str(path)))


def _click_in_rough_cut(bar, button, check, action):
    QTest.qWait(40)
    area = bar.findChild(QScrollArea, 'cutListArea')
    if area.isAncestorOf(button):
        area.ensureWidgetVisible(button, 0, 4)
    QTest.qWait(40)
    check(action + " is reachable", button.isVisibleTo(bar) and button.isEnabled()
          and button.visibleRegion().contains(button.rect().center()))
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)


def run(window, page, output, check):
    page._open_clip_assistant()
    surface = page.highlight_panel
    surface.set_tool("rough")
    bar = surface.cut_panel
    _capture(bar, output / "rough-cut-viewport.png", check)
    ask = bar.findChild(QScrollArea, 'cutAskArea')
    _capture(ask.widget(), output / "rough-cut-options.png", check)
    check("short workbench can reach every choice while the action stays visible",
          ask.viewport().height() > 0 and bar.find_button.isVisible()
          and ask.verticalScrollBar().maximum() + ask.viewport().height() >= ask.widget().height())
    check("linking video is opt-in", not bar.tune.linked.isChecked() and not bar.apply_button.isVisible())
    project = page.project
    target = project.cues[1].id
    set_cue_cut_mark(project, target, marked=True, reason=REASON_RETAKE)
    page._refresh_rough_cut_ui()
    check("marked cue has a reason and enables the preview",
          target in active_cut_cue_ids(project) and bar.play_button.isEnabled()
          and any(row.kind == REDO and row.cut for row in bar.list.rows if row.key == target))
    view = bar.list
    row = next(i for i, item in enumerate(view.rows) if item.key == target)
    area = bar.findChild(QScrollArea, "cutListArea")
    area.ensureWidgetVisible(view)
    view.ensure_visible(row)
    QTest.qWait(80)
    where = view._parts(row)["keep"].center().toPoint()
    check("keep is reachable", view.viewport().visibleRegion().contains(where))
    QTest.mouseClick(view.viewport(), Qt.LeftButton, Qt.NoModifier, where)
    check("keep unmarks the cue", target not in active_cut_cue_ids(project) and page.undo_stack.canUndo())
    # A bare reason mark has no backing search record to show once kept.
    page.undo_stack.undo()
    check("undo restores the retake and its reason", target in active_cut_cue_ids(project)
          and any(row.kind == REDO and row.cut for row in view.rows if row.key == target))
    _capture(bar, output / "rough-cut-with-reason.png", check)
    initial_duration = timeline_duration_ms(project)
    _click_in_rough_cut(bar, bar.play_button, check, "start the seam preview")
    check("preview opens a seam session without changing the edit",
          bool(page._rough_cut_seam_session) and timeline_duration_ms(project) == initial_duration)
    _click_in_rough_cut(bar, bar.play_button, check, "stop the seam preview")
    _click_in_rough_cut(bar, bar.apply_button, check, "apply the cut")
    check("cut shortens the timeline and can be undone",
          timeline_duration_ms(project) < initial_duration and page.undo_stack.canUndo())
    page.undo_stack.undo()
    check("undo restores the original timeline", timeline_duration_ms(project) == initial_duration)
    page._clear_rough_cut_marks()

    store = SeriesStore()
    scheme = store.create("視窗驗收方案")
    store.set_last_selected(scheme.id)
    project.studio_state["series_binding"] = {"series_id": scheme.id, "series_name": scheme.name}
    tabs = page.source_tabs
    panel = page.finish_checklist_panel
    tab_bar = tabs.tabBar()
    QTest.mouseClick(tab_bar, Qt.MouseButton.LeftButton, pos=tab_bar.tabRect(tabs.indexOf(panel)).center())
    # 2026-12-10 (series folder): the bound scheme's card has four pages instead of three stamps.
    check("scheme tab shows the series folder's four pages",
          tabs.currentWidget() is panel and [tab.property("folderTab") for tab in panel.findChildren(QPushButton, "folderTab")]
          == ["new", "terms", "cast", "style"])
    _capture(panel, output / "scheme-cards.png", check)

    modal = {}
    def inspect_pipeline():
        dialog = QApplication.activeModalWidget()
        if not isinstance(dialog, AutoPipelineDialog):
            modal["wrong_widget"] = True
            if isinstance(dialog, QDialog):
                dialog.reject()
            return
        modal["rounded"] = dialog.findChild(QWidget, "roundedDialogRoot") is not None
        modal["captured"] = dialog.grab().save(str(output / "pipeline-rounded.png"))
        modal["switches"] = all(getattr(dialog.panel, name).isVisible()
                                for name in ("cb_glossary", "cb_speakers", "cb_style"))
        dialog.reject()

    QTimer.singleShot(250, inspect_pipeline)
    QTest.mouseClick(panel.pipeline_btn, Qt.MouseButton.LeftButton)
    check("scheme gear opens the rounded three-switch dialog",
          modal == {"rounded": True, "captured": True, "switches": True})

    quick = QuickTermCaptureDialog(library_name="驗收詞庫", parent=page)
    quick.show()
    try:
        _capture(quick, output / "quick-term-rounded.png", check)
        check("quick term capture has its rounded root and visible input",
              quick.findChild(QWidget, "roundedDialogRoot") is not None and quick.panel.input_box.isVisible())
    finally:
        quick.reject()

    _capture(window, output / "studio-schemes-full-window.png", check)
    QTest.mouseClick(surface.clips_tab_button, Qt.MouseButton.LeftButton)
    check("switching tools keeps the candidate controls usable",
          not bar.isVisible() and surface.clip_tools.isVisible())
    QTest.mouseClick(surface.rough_tab_button, Qt.MouseButton.LeftButton)
    check("returning to the cut tool restores its controls", bar.isVisible() and bar.find_button.isVisible())
    # The mark and scheme above were made on this private fixture. The
    # coordinator closes the window immediately and cannot answer Save As.
    if page.project_path and Path(page.project_path).resolve() == (output / "fixture.2byteproj").resolve():
        page.undo_stack.setClean()
