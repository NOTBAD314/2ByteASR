"""Copying captions in the real workbench page, with real mouse and key events (2026-12-30).

After a jump typed into the time field or into "go to caption number", the keyboard stayed in that field and Ctrl+V did
nothing. An Alt copy dropped on another track stayed on its own.
"""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TWOBYTEASR_DIAGNOSTIC_NO_PLAYER", "1")
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests import test_review_replay_and_window_bounds as studio
from twobyteasr.projects.studio_project import StudioCue, load_project, save_project
from twobyteasr.studio.caption_clipboard import MIME

ALT, CTRL, NONE = Qt.KeyboardModifier.AltModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


@pytest.fixture
def bench(tmp_path, monkeypatch):
    app, page = studio._page(tmp_path, monkeypatch, [
        StudioCue("a", 1000, 2000, "第一句", speaker_id="S1"), StudioCue("b", 2200, 3000, "第二句", speaker_id="S1"),
        StudioCue("c", 5000, 5800, "第三句", speaker_id="S1"), StudioCue("d", 9000, 9800, "乙的話", speaker_id="S2")])
    page.timeline.set_visible_window(0, 16_000)
    page.timeline.snap_enabled = False
    page.activateWindow()
    app.processEvents()
    yield page
    QApplication.clipboard().clear()
    page.close_page()
    app.processEvents()


def spot(page, milliseconds, speaker):
    t = page.timeline
    return QPoint(round(t._time_to_x(milliseconds)), round(t._track_layout()[0][speaker].center().y()))


def click(page, milliseconds, speaker, modifiers=NONE):
    QTest.mouseClick(page.timeline, LEFT, modifiers, spot(page, milliseconds, speaker))
    QApplication.processEvents()


def ruler(page, milliseconds):
    QTest.mouseClick(page.timeline, LEFT, NONE, QPoint(round(page.timeline._time_to_x(milliseconds)), 8))
    QApplication.processEvents()


def press(page, key, modifiers=CTRL):
    """The key goes to the widget that has the focus, not straight to the timeline."""
    QTest.keyClick(QApplication.focusWidget() or page, key, modifiers)
    QApplication.processEvents()


def alt_drag(page, start, end, *, release=True):
    t = page.timeline
    QTest.mousePress(t, LEFT, ALT, start)
    for part in (.3, .6, 1):
        where = QPointF(start) + (QPointF(end) - QPointF(start)) * part
        QTest.mouseMove(t, where.toPoint())                     # without the button on some platforms, so it is sent again
        studio_move(t, where)
    if release:
        QTest.mouseRelease(t, LEFT, ALT, end)
    QApplication.processEvents()


def studio_move(widget, where):
    from PySide6.QtCore import QEvent
    from PySide6.QtGui import QMouseEvent
    QApplication.sendEvent(widget, QMouseEvent(QEvent.Type.MouseMove, where, QPointF(widget.mapToGlobal(where.toPoint())),
                                               Qt.MouseButton.NoButton, LEFT, ALT))


def new(page):
    return sorted((c for c in page.project.cues if c.id not in {"a", "b", "c", "d"}), key=lambda c: c.start_ms)


def test_copy_click_the_ruler_and_paste(bench):
    click(bench, 1500, "S1")
    press(bench, Qt.Key.Key_C)
    assert QApplication.clipboard().mimeData().hasFormat(MIME), bench.save_state.text()
    ruler(bench, 12_000)
    press(bench, Qt.Key.Key_V)
    (copy,) = new(bench)
    assert copy.text == "第一句" and copy.speaker_id == "S1" and abs(copy.start_ms - bench.timeline.playhead_ms) <= 1
    press(bench, Qt.Key.Key_Z)
    assert not new(bench)


def test_copy_type_a_time_press_enter_and_paste(bench):
    click(bench, 1500, "S1")
    press(bench, Qt.Key.Key_C)
    field = bench.timecode_input
    QTest.mouseClick(field, LEFT)
    QTest.keyClick(field, Qt.Key.Key_A, CTRL)
    QTest.keyClicks(field, "00:00:12.000")
    QTest.keyClick(field, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert bench.timeline.playhead_ms == 12_000
    press(bench, Qt.Key.Key_V)
    assert [c.start_ms for c in new(bench)] == [12_000], f"focus on {QApplication.focusWidget()!r}, time field {field.text()!r}"


def test_copy_jump_to_a_numbered_caption_and_paste(bench):
    click(bench, 1500, "S1")
    press(bench, Qt.Key.Key_C)
    box = bench.jump_spin
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "4")
    QTest.keyClick(box, Qt.Key.Key_Return)
    QApplication.processEvents()
    assert bench.timeline.playhead_ms == 9000
    press(bench, Qt.Key.Key_V)
    assert [c.start_ms for c in new(bench)] == [9000], f"focus on {QApplication.focusWidget()!r}"


def test_a_time_that_cannot_be_read_stays_open_for_typing(bench):
    field = bench.timecode_input
    before = bench.timeline.playhead_ms
    QTest.mouseClick(field, LEFT)
    QTest.keyClick(field, Qt.Key.Key_A, CTRL)
    QTest.keyClicks(field, "abc")
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert QApplication.focusWidget() is field and bench.timeline.playhead_ms == before


def test_a_jump_that_was_not_typed_leaves_the_focus_alone(bench):
    box = bench.jump_spin
    box.setFocus()
    QApplication.processEvents()
    held = QApplication.focusWidget()
    bench.timecode_input.setText("00:00:07.000")
    bench._go_to_timecode()
    assert bench.timeline.playhead_ms == 7000 and held is not None and QApplication.focusWidget() is held


def test_a_text_field_keeps_its_own_paste(bench):
    click(bench, 1500, "S1")
    press(bench, Qt.Key.Key_C)
    field = bench.timecode_input
    field.clear()
    field.setFocus()
    QApplication.processEvents()
    press(bench, Qt.Key.Key_V)
    assert field.text() == "第一句" and not new(bench)


def test_a_plain_string_makes_no_caption(bench):
    click(bench, 1500, "S1")
    QApplication.clipboard().setText("第一句")
    press(bench, Qt.Key.Key_V)
    assert not new(bench)


@pytest.mark.parametrize("more", [False, True], ids=["one", "scattered"])
def test_alt_drag_to_the_other_track_saves_and_opens_again(bench, tmp_path, more):
    click(bench, 1500, "S1")
    if more:
        click(bench, 5400, "S1", CTRL)
    alt_drag(bench, spot(bench, 1500, "S1"), spot(bench, 11_500, "S2"))
    copies = new(bench)
    assert [c.speaker_id for c in copies] == ["S2"] * (2 if more else 1), bench.save_state.text()
    if more:
        assert copies[1].start_ms - copies[0].start_ms == 4000
    saved = load_project(save_project(bench.project, tmp_path / "copied.2byteproj"))
    assert {c.id: c.speaker_id for c in saved.cues} == {c.id: c.speaker_id for c in bench.project.cues}
    bench.undo_stack.undo()
    assert not new(bench)
    bench.undo_stack.redo()
    assert [c.id for c in new(bench)] == [c.id for c in copies]


def test_escape_and_a_locked_track_make_nothing(bench):
    alt_drag(bench, spot(bench, 1500, "S1"), spot(bench, 11_500, "S2"), release=False)
    press(bench, Qt.Key.Key_Escape, NONE)
    QTest.mouseRelease(bench.timeline, LEFT, ALT, spot(bench, 11_500, "S2"))
    assert not new(bench)
    bench.timeline.locked_speakers = {"S2"}
    alt_drag(bench, spot(bench, 1500, "S1"), spot(bench, 11_500, "S2"))
    assert not new(bench) and bench.save_state.text()
