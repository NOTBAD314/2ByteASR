"""Project library as a shelf (2026-12-20).

User: 「現在往下滑時會一直抽搐和閃爍」「現在工程庫的空白空間有點太多了」, and picked draft 二「書架」.
Measured before: cards were widgets built while the wheel was gliding (~45 ms a row) and the scroll range
grew eight times on the way down. Now the cards are painted by one list view: nothing is built per
project, the range is final when the library opens, a click chooses and a double click opens.
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import twobyteasr.projects.studio_project as studio_project
import twobyteasr.studio.studio_hub as studio_hub
import twobyteasr.studio.studio_media_flow as studio_media_flow
import twobyteasr.studio.studio_project_flow as studio_project_flow
import twobyteasr.studio.studio_ui as studio_ui
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio import hub_shelf
from twobyteasr.studio.hub_shelf import (group_key, material_name, shelf_columns, shelf_matches, shelf_summary)
from twobyteasr.studio.studio_ui import SubtitleStudioPage

TOTAL = 48
EMPTY = 6           # projects without media and without captions
STAR = 20           # hourly pieces of one recording
PENGUIN = 10


# ---------------------------------------------------------------- what a source file is about

@pytest.mark.parametrize("source, name", [
    ("D:/rec/2026-12-19 22-50-04 蓝色星原剧情！.flv", "蓝色星原剧情"),
    ("D:/rec/2026-12-19 23-50-05 蓝色星原剧情！.flv", "蓝色星原剧情"),
    ("录制-企鹅带带北极熊-2026_12_18.mp4", "企鹅带带北极熊"),
    ("妮夏抽卡 (3).mp4", "妮夏抽卡"),
    ("法索前段 02.mp4", "法索前段"),
    ("", ""),
])
def test_material_name_drops_what_the_recorder_added(source, name):
    assert material_name(source) == name


def test_pieces_of_one_recording_share_a_group():
    first = {"source_media": "D:/a/2026-12-19 22-50-04 蓝色星原剧情！.flv"}
    second = {"source_media": "E:/b/2026-12-19 23-50-05 蓝色星原剧情！.flv"}
    assert group_key(first) == group_key(second) == "group:蓝色星原剧情"
    assert group_key({"source_media": ""}) == "none"


def _records():
    now = datetime(2026, 12, 20, 12, 0).astimezone()
    old = (now - timedelta(days=30)).isoformat()
    new = (now - timedelta(hours=2)).isoformat()
    records = []
    for index in range(5):
        records.append({"path": f"s{index}", "source_media": f"2026-12-19 1{index}-50-00 蓝色星原剧情！.flv",
                        "cue_count": 10, "last_opened": new, "_summary_loaded": True})
    for index in range(3):
        records.append({"path": f"p{index}", "source_media": f"妮夏抽卡 ({index + 1}).mp4", "cue_count": 0,
                        "last_opened": old, "_summary_loaded": True})
    records.append({"path": "one", "source_media": "白银之城.mp4", "cue_count": 4, "last_opened": old,
                    "_summary_loaded": True})
    records.append({"path": "bare", "source_media": "", "cue_count": 0, "last_opened": old, "_summary_loaded": True})
    records.append({"path": "unread", "source_media": "", "cue_count": 0, "last_opened": old})
    return now, records


def test_summary_counts_filters_and_names_groups_of_two_or_more():
    now, records = _records()
    summary = shelf_summary(records, {}, now)
    assert (summary["all"], summary["recent"], summary["cues"]) == (11, 5, 6)
    assert summary["groups"] == [("group:蓝色星原剧情", "蓝色星原剧情", 5), ("group:妮夏抽卡", "妮夏抽卡", 3)]
    assert summary["other"] == 1 and summary["none"] == 2
    # Empty is judged from what is known: an unread record is not called empty.
    assert summary["empty"] == 1


def test_summary_keeps_only_the_most_common_groups_and_counts_the_rest_as_other():
    now, records = _records()
    summary = shelf_summary(records, {}, now, top=1)
    assert [key for key, _name, _count in summary["groups"]] == ["group:蓝色星原剧情"]
    assert summary["other"] == 4
    named = frozenset(key for key, _name, _count in summary["groups"])
    assert sum(shelf_matches(record, "other", named=named) for record in records) == 4


def test_a_source_reported_gone_makes_a_captionless_project_empty():
    now, records = _records()
    presence = {"p0": ("", False), "p1": ("", True)}
    assert shelf_summary(records, presence, now)["empty"] == 2
    assert shelf_matches(records[5], "empty", presence=presence)
    assert not shelf_matches(records[6], "empty", presence=presence)


def test_every_filter_matches_what_its_count_says():
    now, records = _records()
    summary = shelf_summary(records, {}, now)
    named = frozenset(key for key, _name, _count in summary["groups"])
    for key in ("all", "recent", "cues", "empty", "none", "other"):
        assert sum(shelf_matches(record, key, presence={}, now=now, named=named) for record in records) == summary[key]
    for key, _name, count in summary["groups"]:
        assert sum(shelf_matches(record, key) for record in records) == count


def test_columns_fill_the_width_with_cards_near_the_target_size():
    for width in (228, 700, 1212, 1586, 2400):
        columns, cell = shelf_columns(width)
        assert columns * cell <= max(width, hub_shelf.CARD_TARGET + hub_shelf.GAP)
        assert width - columns * cell < columns                       # nothing left but the rounding
        assert cell >= hub_shelf.CARD_TARGET + hub_shelf.GAP
        assert columns == 1 or cell < 2 * (hub_shelf.CARD_TARGET + hub_shelf.GAP)


# ---------------------------------------------------------------- the page

@pytest.fixture
def shelf_library(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    root = base / "projects"
    media = base / "media"
    root.mkdir()
    media.mkdir()
    settings = base / "settings.json"
    for index in range(TOTAL):
        if index < EMPTY:
            project = SubtitleProject(media=StudioMedia(path=""), cues=[])
        else:
            if index < EMPTY + STAR:
                source = media / f"2026-12-19 {index:02d}-50-00 蓝色星原剧情！.flv"
            elif index < EMPTY + STAR + PENGUIN:
                source = media / f"录制-企鹅带带北极熊-2026_12_{index:02d}.mp4"
            else:
                source = media / f"单独的素材 {chr(0x4e00 + index)}.mp4"
            source.write_bytes(b"\0" * 64)
            project = SubtitleProject(
                media=StudioMedia(path=str(source), duration_ms=600_000, width=1920, height=1080),
                cues=[StudioCue(id=str(i + 1), start_ms=i * 2000, end_ms=i * 2000 + 1500, text=f"字幕 {i + 1}")
                      for i in range(3 + index % 5)])
        save_project(project, root / f"project-{index:02d}.2byteproj")
    settings.write_text(json.dumps({"recent_projects": [], "studio_preferences": {"auto_cover": False}}),
                        encoding="utf-8")
    for module in (studio_hub, studio_project, studio_ui, studio_project_flow):
        monkeypatch.setattr(module, "studio_settings_path", lambda *a: settings)
    for module in (studio_hub, studio_media_flow):
        monkeypatch.setattr(module, "project_library_root", lambda *a: root)
    QApplication.instance() or QApplication([])
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _spin(turns=5):
    app = QApplication.instance()
    for _ in range(turns):
        app.processEvents()


def _settle(page, timeout=15.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and (
            getattr(page, "_hub_scan_pending", False) or getattr(page, "_hub_scan_again", False)
            ):
        _spin(1)
        time.sleep(0.005)
    _spin()


def _open_library(width=1700, height=900):
    page = SubtitleStudioPage()
    page.resize(width, height)
    page.show()
    page.show_project_hub()
    _settle(page)
    assert len(page._hub_display_records) == TOTAL
    return page


def _close(page):
    page._close_requested = True
    page.close()
    page.deleteLater()
    _spin()


def _card(view, row):
    cell = view.visualRect(view.shelf.index(row))
    return QPoint(cell.center().x(), cell.top() + 60)


def _opened(page, monkeypatch):
    calls = []
    monkeypatch.setattr(page, "_open_recent_project_card",
                        lambda target, *a, **k: calls.append(target), raising=False)
    return calls


def test_the_shelf_is_whole_when_the_library_opens(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        bar = view.verticalScrollBar()
        # Every project has its place from the start: the range is final, and nothing is built per project.
        assert view.shelf.rowCount() == TOTAL
        rows = -(-TOTAL // view.columns())
        assert bar.maximum() >= rows * view.gridSize().height() - view.viewport().height()
        assert view.viewport().findChildren(QWidget) == []
        assert page.project_library_scroll is view
    finally:
        _close(page)


def test_scrolling_to_the_end_builds_nothing_and_keeps_the_range(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        bar = view.verticalScrollBar()
        ranges = []
        bar.rangeChanged.connect(lambda low, high: ranges.append(high))
        before = len(page.studio_empty.findChildren(QWidget))
        for value in range(0, bar.maximum() + 1, 90):
            bar.setValue(value)
            _spin(2)
        bar.setValue(bar.maximum())
        _spin()
        assert ranges == []
        assert len(page.studio_empty.findChildren(QWidget)) == before
        assert view.indexAt(QPoint(40, view.viewport().height() - 40)).isValid() or view.columns() > 1
    finally:
        _close(page)


def test_one_wheel_notch_moves_a_fixed_distance_not_a_row(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        # Qt makes one step one item in an item view; a row of cards a notch would jump.
        assert view.verticalScrollBar().singleStep() == hub_shelf.WHEEL_STEP < view.gridSize().height() // 2
        assert view.verticalScrollMode() == view.ScrollMode.ScrollPerPixel
    finally:
        _close(page)


def test_a_click_chooses_and_a_double_click_opens(shelf_library, monkeypatch):
    page = _open_library()
    try:
        view = page.project_shelf
        calls = _opened(page, monkeypatch)
        first = view.shelf.path(0)
        assert page.shelf_detail.target == first            # the most recent one shows until the user picks
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 2))
        _spin()
        assert calls == []
        assert view.choice() == page.shelf_detail.target == view.shelf.path(2)
        QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 3))
        _spin()
        assert calls == [view.shelf.path(3)]
        calls.clear()
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_Return)
        assert calls == [view.choice()]
        calls.clear()
        page.shelf_detail.continue_button.click()
        assert calls == [page.shelf_detail.target]
    finally:
        _close(page)


def test_the_users_pick_survives_a_refresh(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 4))
        _spin()
        picked = view.choice()
        page._hub_render_signature = None
        page._refresh_studio_empty_state(rescan=False)
        _spin()
        assert view.choice() == page.shelf_detail.target == picked
    finally:
        _close(page)


def test_material_groups_filter_the_shelf_and_the_details_list_the_siblings(shelf_library):
    page = _open_library()
    try:
        view, side = page.project_shelf, page.shelf_sidebar
        assert side.material_keys[:2] == ["group:蓝色星原剧情", "group:企鹅带带北极熊"]
        assert side.rows["group:蓝色星原剧情"].count == STAR
        assert side.rows["empty"].count == EMPTY and side.rows["all"].count == TOTAL
        side.rows["group:蓝色星原剧情"].click()
        _spin()
        assert view.shelf.rowCount() == STAR
        assert all(group_key(record) == "group:蓝色星原剧情" for record in page._hub_display_records)
        # The details name the other projects cut from the same recording.
        assert page.shelf_detail.same_count.text() == str(STAR - 1)
        side.rows["all"].click()
        _spin()
        assert view.shelf.rowCount() == TOTAL
    finally:
        _close(page)


def test_search_narrows_the_shelf_and_says_when_nothing_is_found(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        page.project_search.setText("企鹅")
        _spin()
        assert view.shelf.rowCount() == PENGUIN
        page.project_search.setText("没有这个名字")
        _spin()
        assert view.shelf.rowCount() == 0
        assert not page.project_library_empty.isHidden() and view.isHidden()
        page.project_search.clear()
        _spin()
        assert view.shelf.rowCount() == TOTAL and not view.isHidden()
    finally:
        _close(page)


def test_in_manage_a_click_ticks_and_never_opens(shelf_library, monkeypatch):
    page = _open_library()
    try:
        view = page.project_shelf
        calls = _opened(page, monkeypatch)
        page.project_manage_button.click()
        _spin()
        assert page._library_selection_mode and not page.project_manage_bar.isHidden()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 1))
        QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 2))
        _spin()
        assert calls == []
        assert view.shelf.path(1) in page._library_selected_paths
        assert view.picked == page._library_selected_paths
        page._library_select_displayed(select_all=True)
        assert len(page._library_selected_paths) == TOTAL == len(view.picked)
        page.project_manage_button.click()
        _spin()
        assert not page._library_selection_mode and page.project_manage_bar.isHidden() and not view.manage
    finally:
        _close(page)


def test_the_note_picks_out_the_empty_projects(shelf_library):
    page = _open_library()
    try:
        side = page.shelf_sidebar
        assert not side.note.isHidden()
        side.note_button.click()
        _spin()
        assert page._shelf_filter == "empty" and page._library_selection_mode
        assert page.project_shelf.shelf.rowCount() == EMPTY == len(page._library_selected_paths)
        assert not page.project_delete_button.isHidden() and page.project_delete_button.isEnabled()
    finally:
        _close(page)


def test_a_narrow_window_drops_the_details_and_a_click_opens(shelf_library, monkeypatch):
    page = _open_library(1100, 700)
    try:
        view = page.project_shelf
        calls = _opened(page, monkeypatch)
        assert page.shelf_detail.isHidden() and view.click_opens
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 1))
        _spin()
        assert calls == [view.shelf.path(1)]
        page.resize(1700, 900)
        _spin()
        assert not page.shelf_detail.isHidden() and not view.click_opens
        # Nothing in the left column overlaps when the window is short.
        page.resize(1100, 520)
        _spin()
        shown = [w for w in (side_widget for side_widget in page.shelf_sidebar.findChildren(QWidget))
                 if w.parentWidget() is page.shelf_sidebar and not w.isHidden()]
        boxes = sorted((w.geometry() for w in shown), key=lambda box: box.top())
        assert all(a.bottom() < b.top() for a, b in zip(boxes, boxes[1:]))
        assert not page.shelf_sidebar.settings_button.isHidden()
    finally:
        _close(page)


def test_list_view_shows_the_same_projects_one_to_a_row(shelf_library):
    page = _open_library()
    try:
        view = page.project_shelf
        cards = view.columns()
        page.project_list_view_button.click()
        _spin()
        assert view.mode == "list" and view.columns() == 1 < cards
        assert view.gridSize().height() == hub_shelf.ROW_HEIGHT + hub_shelf.ROW_GAP
        assert view.shelf.rowCount() == TOTAL
        page.project_card_view_button.click()
        _spin()
        assert view.mode == "card" and view.columns() == cards
    finally:
        _close(page)


def test_a_name_or_picture_arriving_repaints_one_card_not_the_shelf(shelf_library):
    """Measured on 300 projects: each arrival used to lay the list out again and repaint the whole view,
    36 ms in the middle of a wheel glide (74 stops on the way down)."""
    from PySide6.QtCore import QEvent, QObject

    page = _open_library()
    try:
        view = page.project_shelf
        view.viewport().repaint()
        _spin(10)
        painted, told = [], []

        class Watch(QObject):
            def eventFilter(self, _watched, event):
                if event.type() == QEvent.Type.Paint:
                    painted.append(event.rect())
                return False

        watch = Watch()
        view.viewport().installEventFilter(watch)
        view.shelf.dataChanged.connect(lambda *a: told.append(a))
        view.shelf.set_name(view.shelf.path(1), "改过的名字")
        _spin(10)
        assert told == []                                   # a list view answers dataChanged with a new layout
        grid = view.gridSize()
        assert painted and all(r.width() <= grid.width() and r.height() <= grid.height() for r in painted)
        assert view.shown()[1]["name"] == "改过的名字"
        # A card that is not on screen costs no repaint at all.
        painted.clear()
        view.shelf.set_name(view.shelf.path(TOTAL - 1), "看不见的那个")
        _spin(10)
        assert painted == []
        view.viewport().removeEventFilter(watch)
    finally:
        _close(page)


def test_a_repaint_reuses_the_cards_already_drawn(shelf_library, monkeypatch):
    drawn = []
    original = hub_shelf.ShelfCard._card
    monkeypatch.setattr(hub_shelf.ShelfCard, "_card",
                        lambda self, *a, **k: (drawn.append(1), original(self, *a, **k))[1])
    page = _open_library()
    try:
        view = page.project_shelf
        view.viewport().repaint()
        assert drawn                                         # the visible cards were drawn once
        drawn.clear()
        view.viewport().repaint()
        assert drawn == []                                   # and painting them again is a copy
        view.shelf.set_name(view.shelf.path(0), "新名字")
        view.viewport().repaint()
        assert len(drawn) == 1                               # only the one that changed
        drawn.clear()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, 3))
        _spin()
        view.viewport().repaint()
        assert 1 <= len(drawn) <= 3                          # the newly chosen card, the one left, a hovered one
        # The kept cards are bounded: three screens of them.
        bar = view.verticalScrollBar()
        for value in range(0, bar.maximum() + 1, 200):
            bar.setValue(value)
            view.viewport().repaint()
        cards = view.itemDelegate()
        assert len(cards._drawn) <= cards._kept(view.visualRect(view.shelf.index(0)), view.devicePixelRatioF())
    finally:
        _close(page)
