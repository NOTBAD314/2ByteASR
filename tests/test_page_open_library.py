"""Studio project library: one rebuild per real change (2026-10-12).

2026-12-20: the library is a shelf (``hub_shelf``): one list paints every project, so there are no
cards to keep or rebuild. "One rebuild per real change" now reads: the shelf's list of projects is
replaced (``_library_build_generation`` goes up) only when the projects or their order change.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

import twobyteasr.studio.studio_hub as studio_hub
import twobyteasr.studio.studio_media_flow as studio_media_flow
import twobyteasr.projects.studio_project as studio_project
import twobyteasr.studio.studio_project_flow as studio_project_flow
import twobyteasr.studio.studio_ui as studio_ui
from twobyteasr.studio.studio_hub import _library_display_signature
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage


@pytest.fixture
def library(tmp_path, monkeypatch):
    base = tmp_path.resolve()
    root = base / "projects"
    root.mkdir()
    settings = base / "settings.json"
    recent = []
    for index in range(6):
        path = root / f"project-{index}.2byteproj"
        media = base / f"media-{index}.mp4"
        if index % 2 == 0:
            media.write_bytes(b"0")
        project = SubtitleProject(media=StudioMedia(path=str(media)),
                                  cues=[StudioCue(id=str(n + 1), start_ms=0, end_ms=900, text=f"字幕{n}")
                                        for n in range(index + 1)])
        save_project(project, path)
        if index < 3:
            recent.append({"path": str(path.resolve()), "name": path.stem, "cue_count": index + 1,
                           "source_media": str(media)})
    settings.write_text(json.dumps({"recent_projects": recent,
                                    "studio_preferences": {"auto_cover": False}}), encoding="utf-8")
    for module in (studio_hub, studio_project, studio_ui, studio_project_flow):
        monkeypatch.setattr(module, "studio_settings_path", lambda *a: settings)
    for module in (studio_hub, studio_media_flow):
        monkeypatch.setattr(module, "project_library_root", lambda *a: root)
    QApplication.instance() or QApplication([])
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _wait_scan(page, timeout=8.0):
    app = QApplication.instance()
    end = time.monotonic() + timeout
    while (getattr(page, "_hub_scan_pending", False) or getattr(page, "_hub_scan_again", False)) \
            and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def _until(condition, timeout=8.0):
    """Run the event loop until ``condition()`` holds; what it returned last."""
    app = QApplication.instance()
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    return condition()


def _card(view, row):
    """A point on the card of the shelf's ``row`` (viewport coordinates), in either view."""
    cell = view.visualRect(view.shelf.index(row))
    return QPoint(cell.center().x(), cell.top() + 30)


def _click(view, row):
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, row))
    QApplication.instance().processEvents()


def _page_with_index(library):
    # A previous session's scan wrote the persisted summary index.
    seed = SubtitleStudioPage()
    seed._project_library_records()
    seed.close_page()
    assert studio_project.library_index_path().is_file()
    page = SubtitleStudioPage()
    page.resize(1500, 950)
    page.show()
    return page


def test_signature_ignores_bookkeeping_but_sees_real_changes():
    base = [{"path": "C:/p/a.2byteproj", "name": "a", "cue_count": 3, "source_media": "D:/a.mp4"}]
    noisy = [dict(base[0], _summary_loaded=True, _needs_metadata_repair=False, status="可打开")]
    assert _library_display_signature(base) == _library_display_signature(noisy)
    assert _library_display_signature(base) != _library_display_signature([dict(base[0], cue_count=4)])
    assert _library_display_signature(base) != _library_display_signature(base + base)


def test_date_refresh_keeps_the_shelf_and_one_changed_summary_shows_in_place(library):
    # Before the shelf: a refresh that changed only dates kept every card widget, and one changed
    # summary rebuilt that card alone. Now: neither replaces the shelf's list (the user's pick and place
    # stay), and the changed project is painted again with its new numbers.
    page=_page_with_index(library)
    try:
        page.show_project_hub();_wait_scan(page)
        view=page.project_shelf
        records=[dict(row) for row in page._hub_library_records]
        changed=records[0]['path']
        _click(view,view.shelf.row_of(changed))                 # the user's own pick
        assert view.choice()==changed==page.shelf_detail.target
        generation=page._library_build_generation
        resets,painted=[],[]
        view.shelf.modelReset.connect(lambda:resets.append(1))
        view.shelf.card_changed.connect(painted.append)         # a row to paint again, -1 for all of them
        order=[card['path'] for card in view.shown()]
        for row in records:row['modified']='2030-01-01T00:00:00'
        page._hub_library_records=records;page._rebuild_project_library();_wait_scan(page)
        assert resets==[] and page._library_build_generation==generation
        assert [card['path'] for card in view.shown()]==order and view.choice()==changed
        del painted[:]
        records[0]['cue_count']+=1
        page._rebuild_project_library();_wait_scan(page)
        assert resets==[] and page._library_build_generation==generation
        assert [card['path'] for card in view.shown()]==order and view.choice()==changed
        row=view.shelf.row_of(changed)
        assert view.shelf.record(row)['cue_count']==records[0]['cue_count']
        assert any(place in (-1,row) for place in painted)       # its card is painted again
        assert page.resume_meta.text().startswith(f"{records[0]['cue_count']} 条字幕")
    finally:page.close_page()


def test_first_entry_from_index_is_not_rebuilt_by_the_unchanged_scan(library):
    page = _page_with_index(library)
    try:
        page.show_project_hub()
        app = QApplication.instance()
        app.processEvents()
        view = page.project_shelf
        generation = page._library_build_generation
        assert view.shelf.rowCount() == 6       # the first paint, from the index
        _wait_scan(page)
        assert page._library_build_generation == generation  # scan result == first paint
        # Statuses arrived in place: offline media and ready projects.
        assert _until(lambda: all(card["key"] != "checking" for card in view.shown()))
        texts = {card["status"] for card in view.shown()}
        assert "正在检查…" not in texts and {"可继续", "素材离线"} <= texts
        assert page._library_build_generation == generation
        # Re-entry with nothing changed: no rebuild either.
        page.show_project_hub()
        _wait_scan(page)
        assert page._library_build_generation == generation
    finally:
        page.close_page()


def test_switching_to_the_list_shows_the_same_projects_and_builds_nothing(library):
    # Before the shelf: only the visible view (cards or rows) was built, the other one on the switch.
    # Now one list paints both: the switch replaces nothing and builds no widget.
    page = _page_with_index(library)
    try:
        page.show_project_hub()
        _wait_scan(page)
        view = page.project_shelf
        cards = [card["path"] for card in view.shown()]
        assert len(cards) == 6 and view.mode == "card"
        _click(view, 3)
        picked = view.choice()
        generation = page._library_build_generation
        page._set_project_library_view("list")
        _wait_scan(page)
        assert view.mode == "list" and view.columns() == 1
        assert [card["path"] for card in view.shown()] == cards
        assert page._library_build_generation == generation and view.choice() == picked
        assert view.viewport().findChildren(QWidget) == []
        assert page.project_list_view_button.isChecked() and not page.project_card_view_button.isChecked()
    finally:
        page._set_project_library_view("card", refresh=False)
        page.close_page()


def test_scan_result_while_library_hidden_is_rendered_only_when_shown(library):
    page = _page_with_index(library)
    try:
        page.show_project_hub()
        _wait_scan(page)
        view = page.project_shelf
        generation = page._library_build_generation
        page.hide()
        records = list(page._hub_library_records)
        records.append({"path": str(library / "late.2byteproj"), "name": "late", "cue_count": 1,
                        "source_media": "", "last_opened": ""})
        page._library_scan_ready(records, getattr(page, "_hub_scan_generation", 0))
        assert page._hub_rebuild_pending and page._library_build_generation == generation
        assert not any(card["name"].startswith("late") for card in view.shown())
        page.show()
        page._refresh_studio_empty_state(rescan=False)
        assert page._library_build_generation == generation + 1
        _wait_scan(page)
        assert any(card["name"].startswith("late") for card in view.shown())
    finally:
        page.close_page()


def test_status_is_unknown_until_checked_and_never_probes_drives_on_gui(library, monkeypatch):
    page = SubtitleStudioPage()
    try:
        record = {"path": str(library / "project-1.2byteproj"), "source_media": "H:/sleeping/drive.mp4"}

        def no_disk(*_args, **_kwargs):
            raise AssertionError("GUI thread touched the file system")
        monkeypatch.setattr(Path, "is_file", no_disk)
        assert page._project_status(record)[1] == "checking"
        page._library_presence = {record["path"]: (True, False)}
        assert page._project_status(record)[1] == "offline"
        page._library_presence = {record["path"]: (False, None)}
        assert page._project_status(record)[1] == "missing"
    finally:
        monkeypatch.undo()
        page.close_page()


def test_cover_cache_is_bounded_by_bytes_not_thrashed_by_two_views(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        monkeypatch.setattr(studio_hub, "_COVER_CACHE_BYTES", 3 * 400 * 400 * 4)
        cover = tmp_path / "cover.png"
        cover.write_bytes(b"x")
        page._library_cover_labels = {}
        page._library_cover_queued = set()
        for width in range(10):
            image = QImage(400, 400, QImage.Format.Format_ARGB32)
            image.fill(0)
            stamp=cover.stat()
            image.setText('source_stamp',f'{stamp.st_mtime_ns}:{stamp.st_size}')
            page._on_library_cover_ready(str(cover), 400 + width, 400, image)
        assert len(page._library_cover_images) == 3
        assert page._library_cover_bytes <= studio_hub._COVER_CACHE_BYTES
    finally:
        page.close_page()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_projects_beyond_the_first_screen_are_there_when_scrolled_to(library):
    # Before the shelf: the first page built 10 cards and scrolling built the rest. Now every project has
    # its place as soon as the library opens and nothing is built on the way down (more of that in
    # test_hub_shelf_20261220). What is still done only for the projects near the screen is asking the
    # cover worker for their pictures: the rest are asked for when they are scrolled to.
    for index in range(6, 40):
        save_project(SubtitleProject(media=StudioMedia(path=""), cues=[]), library / f"extra-{index}.2byteproj")
    page = SubtitleStudioPage()
    page.resize(1100, 700)
    page.show()
    try:
        page.show_project_hub()
        _wait_scan(page)
        app = QApplication.instance()
        for _ in range(20):
            app.processEvents()
        view = page.project_library_scroll
        total = len(page._hub_display_records)
        assert total == 40 == view.shelf.rowCount() == len(view.shown())
        bar = view.verticalScrollBar()
        last = view.shelf.index(total - 1)
        screen = view.viewport().rect()
        full = bar.maximum()
        assert full > 0 and not screen.intersects(view.visualRect(last))    # it is beyond the first screen
        # Every project gets a picture, as a library with covers has.
        image = QImage(64, 36, QImage.Format.Format_RGB32)
        image.fill(0xff336699)
        cover = library / "cover.png"
        assert image.save(str(cover))
        page._hub_library_records = [dict(row, cover_path=str(cover)) for row in page._hub_library_records]
        page._rebuild_project_library()
        for _ in range(20):
            app.processEvents()

        def asked():
            return {card["path"] for card in view.shown() if view.shelf.cover_request(card["path"]) is not None}
        on_screen = {view.shelf.path(row) for row in range(total)
                     if screen.intersects(view.visualRect(view.shelf.index(row)))}
        first = asked()
        assert on_screen and on_screen <= first
        assert len(first) < total and view.shelf.path(total - 1) not in first
        ranges = []
        bar.rangeChanged.connect(lambda low, high: ranges.append(high))
        bar.setValue(full)
        for _ in range(10):
            app.processEvents()
        assert ranges == [] and bar.maximum() == full
        assert screen.intersects(view.visualRect(last)) and view.visualRect(last).bottom() <= screen.bottom()
        assert view.shelf.path(total - 1) in asked()
        assert view.viewport().findChildren(QWidget) == []
    finally:
        page.close_page()
