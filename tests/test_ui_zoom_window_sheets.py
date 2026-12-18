"""Windows that write their own style sheet are re-polished once, not on every opening (2026-12-10).

A user's report (125 % interface zoom) had 0.47-0.63 s freezes at ``ui_zoom._apply_sheet`` each
time the Looks studio, the chapter bar window or the problem report opened. Each wrote its sheet
in logical px; the zoom pass at the window's Show found a sheet it had not scaled and replaced it
with the scaled copy, re-polishing every widget in the window a second time (measured in a real
window: the chapter bar re-set ~300 widgets twice per opening, 340-910 ms each; the problem report
three times, ending on the unscaled sheet because its frame re-dressed itself after the zoom).
Written through ``ui_zoom.set_sheet`` the sheet is already at the zoom when the window shows, and
an unchanged sheet is not written again.
"""
from __future__ import annotations

import os
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QObject  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QPushButton, QVBoxLayout, QWidget  # noqa: E402

from twobyteasr.app import ui_zoom  # noqa: E402

APP = QApplication.instance() or QApplication([])
SHEET = "QPushButton { padding: 4px 10px; font-size: 13px; font-weight: 700; } QDialog { border-radius: 16px; }"


class _StyleChanges(QObject):
    """Counts re-polishes (StyleChange) of the watched widgets."""

    def __init__(self, widgets):
        super().__init__()
        self.count = 0
        self.watched = set(map(id, widgets))
        APP.installEventFilter(self)

    def eventFilter(self, watched, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.StyleChange and id(watched) in self.watched:
            self.count += 1
        return False

    def close(self):
        APP.removeEventFilter(self)


@pytest.fixture
def zoom_125(monkeypatch):
    monkeypatch.setitem(ui_zoom._state, "percent", 125)
    monkeypatch.setitem(ui_zoom._state, "touched", True)
    return 1.25


def _window():
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    buttons = [QPushButton(f"b{index}") for index in range(30)]
    for button in buttons:
        layout.addWidget(button)
    return dialog, buttons


def test_a_sheet_written_at_the_zoom_is_left_alone_when_the_window_shows(zoom_125):
    dialog, buttons = _window()
    ui_zoom.set_sheet(dialog, SHEET, emphasis=False)
    assert dialog.styleSheet() == ui_zoom.scale_qss(SHEET, zoom_125)
    assert "padding: 5px 12px" in dialog.styleSheet() and "font-weight: 700" in dialog.styleSheet()
    dialog.ensurePolished()                            # as Qt does just before the Show event
    changes = _StyleChanges(buttons)
    try:
        ui_zoom.window_shown(dialog)
        assert changes.count == 0, "the window's widgets were re-polished by the zoom pass"
        assert dialog.styleSheet() == ui_zoom.scale_qss(SHEET, zoom_125)
    finally:
        changes.close()
        dialog.deleteLater()


def test_the_old_way_cost_a_second_polish_of_the_whole_window(zoom_125):
    """What the reports measured: an unscaled sheet makes the Show pass re-polish everything."""
    dialog, buttons = _window()
    dialog.setStyleSheet(SHEET)
    dialog.ensurePolished()
    changes = _StyleChanges(buttons)
    try:
        ui_zoom.window_shown(dialog)
        assert changes.count >= len(buttons)
    finally:
        changes.close()
        dialog.deleteLater()


def test_writing_the_same_sheet_again_costs_nothing(zoom_125):
    dialog, buttons = _window()
    ui_zoom.set_sheet(dialog, SHEET, emphasis=False)
    dialog.ensurePolished()
    changes = _StyleChanges(buttons)
    try:
        ui_zoom.set_sheet(dialog, SHEET, emphasis=False)
        assert changes.count == 0
        ui_zoom.set_sheet(dialog, SHEET.replace("16px", "18px"), emphasis=False)
        assert changes.count >= len(buttons)          # a real change is still applied
        assert "border-radius: 22px" in dialog.styleSheet()
    finally:
        changes.close()
        dialog.deleteLater()


def test_the_logical_sheet_is_what_code_wrote(zoom_125):
    widget = QWidget()
    ui_zoom.set_sheet(widget, SHEET, emphasis=False)
    assert ui_zoom.logical_sheet(widget) == SHEET
    other = QWidget()
    other.setStyleSheet(SHEET)
    ui_zoom.apply_to(other, zoom_125)                  # scaled by the zoom pass, not by set_sheet
    assert other.styleSheet() != SHEET and ui_zoom.logical_sheet(other) == SHEET
    other.setStyleSheet("QWidget { margin: 8px; }")    # replaced by code since: that text
    assert ui_zoom.logical_sheet(other) == "QWidget { margin: 8px; }"
    widget.deleteLater()
    other.deleteLater()


class _Dressed(QDialog):
    """A frame that writes its own rules again when its style changes (as the problem report does)."""

    def __init__(self):
        super().__init__()
        self.writes = 0
        layout = QVBoxLayout(self)
        for index in range(10):
            layout.addWidget(QPushButton(f"b{index}"))
        self.dress()

    def dress(self):
        if ui_zoom.logical_sheet(self) != SHEET:
            self.writes += 1
            ui_zoom.set_sheet(self, SHEET, emphasis=False)

    def changeEvent(self, event):  # noqa: N802 - Qt override
        if event.type() == QEvent.Type.StyleChange:
            self.dress()
        super().changeEvent(event)


def test_a_frame_that_dresses_itself_on_style_changes_keeps_the_zoomed_sheet(zoom_125):
    dialog = _Dressed()
    dialog.ensurePolished()
    ui_zoom.window_shown(dialog)
    ui_zoom.window_shown(dialog)
    assert dialog.writes == 1
    assert dialog.styleSheet() == ui_zoom.scale_qss(SHEET, zoom_125)
    dialog.deleteLater()


# ---- the problem report window itself


def _pump_until(predicate, seconds=6):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(.003)
        if predicate():
            return
    assert predicate()


@pytest.fixture(params=[110, 125])
def hooked_zoom(request, monkeypatch):
    from twobyteasr.design import typography
    monkeypatch.setitem(ui_zoom._state, "percent", request.param)
    monkeypatch.setitem(ui_zoom._state, "touched", True)
    monkeypatch.setattr(QWidget, "setStyleSheet", QWidget.setStyleSheet)
    monkeypatch.setattr(typography, "_ORIGINAL_SET_SHEET", typography._ORIGINAL_SET_SHEET)
    typography.install_emphasis_hook()
    return request.param / 100


def test_prepared_sheet_survives_zoom_changes_with_emphasis_hook(hooked_zoom):
    from twobyteasr.design.typography import emphasis_qss
    widget = QWidget()
    try:
        widget.setStyleSheet(SHEET)
        assert widget.styleSheet() == emphasis_qss(SHEET) != SHEET
        ui_zoom.set_sheet(widget, SHEET, emphasis=False)
        for factor in (hooked_zoom, 1.0, 1.5, hooked_zoom):
            ui_zoom.apply_to(widget, factor)
            assert widget.styleSheet() == ui_zoom.scale_qss(SHEET, factor)
            assert ui_zoom.logical_sheet(widget) == SHEET
    finally:
        widget.deleteLater()


def _check_frame(dialog, factor):
    from PySide6.QtTest import QTest
    expected = dialog.styleSheet()
    assert expected == dialog.property("_uiZoomSheetLast")
    assert expected == ui_zoom.scale_qss(ui_zoom.logical_sheet(dialog), factor)
    changes = _StyleChanges([dialog])
    try:
        for _ in range(3):
            QCoreApplication.sendEvent(dialog, QEvent(QEvent.Type.StyleChange))
            ui_zoom.window_shown(dialog)
            QCoreApplication.processEvents()
        assert changes.count == 3
        assert dialog.styleSheet() == expected
        if APP.platformName() == "windows":
            assert QTest.qWaitForWindowExposed(dialog)
            QTest.qWait(2100)
            assert dialog.isVisible() and dialog.styleSheet() == expected
            if folder := os.getenv("ZOOM_TEST_SCREENSHOTS"):
                assert dialog.grab().scaledToWidth(520).save(f"{folder}/{dialog.objectName()}-{factor}.png")
    finally:
        changes.close()


@pytest.mark.parametrize("kind", ["looks", "chapters"])
def test_studio_windows_keep_one_sheet(hooked_zoom, kind):
    from tests.test_chapter_wizard import _page
    from twobyteasr.studio.chapter_wizard import ChapterWizard
    from twobyteasr.studio.looks_studio_dialog import LooksStudioDialog
    page = _page()
    dialog = (ChapterWizard(page) if kind == "chapters" else
              LooksStudioDialog(page, (id(page.project), "video", "clip"), None, [], 0, 16/9))
    try:
        dialog.show()
        _check_frame(dialog, hooked_zoom)
        assert ui_zoom.logical_sheet(dialog).count(dialog._style()) == 1
    finally:
        dialog.reject()
        page.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_problem_report_opens_at_the_zoom_with_one_write_of_its_frame(hooked_zoom, tmp_path, monkeypatch):
    from twobyteasr.design import typography
    from shiboken6 import isValid
    from twobyteasr.diagnostics import editor_diagnostics
    from twobyteasr.diagnostics.event_log import EventStore
    from twobyteasr.diagnostics.support_dialog import open_support_dialog
    store = EventStore(tmp_path / "logs")
    store.record("fixture", {})
    monkeypatch.setattr(editor_diagnostics, "_INSTANCE", store)
    monkeypatch.setattr(editor_diagnostics, "install_early", lambda: store)
    writes = []
    original = typography._ORIGINAL_SET_SHEET

    def counted(widget, sheet):
        if widget.objectName() == "diagnosticsDialog":
            writes.append(sheet)
        return original(widget, sheet)
    monkeypatch.setattr(typography, "_ORIGINAL_SET_SHEET", counted)
    owner = QWidget()
    dialog = open_support_dialog(owner)
    try:
        ui_zoom.window_shown(dialog)                    # the theme manager's Show hook, in the app
        QCoreApplication.processEvents()
        assert dialog.styleSheet() == dialog.property("_uiZoomSheetLast"), "the frame lost the zoom"
        _check_frame(dialog, hooked_zoom)
        assert len(writes) == 1, f"the frame's sheet was written {len(writes)} times"
        ui_zoom.window_shown(dialog)
        assert len(writes) == 1
    finally:
        dialog.reject()
        _pump_until(lambda: not isValid(dialog) or not dialog.isVisible())
        _pump_until(lambda: not any(t.name in {"diagnostic-view", "diagnostic-export", "diagnostic-cleanup"}
                                    and t.is_alive() for t in threading.enumerate()))
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close_store(clean=True)
