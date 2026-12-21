"""P1 Project Library layout: computed column count fills the viewport.

The grid derives columns from live width instead of hard breakpoints, so 16:9
desktops show another column when space exists.

2026-12-20: the library is a shelf (``hub_shelf``): one list paints the cards, the column count comes
from ``shelf_columns`` (a card is never narrower than ``CARD_TARGET``), 新建 / 导入 and 兔白 stand in the
left column and the chosen project's picture in the right one.
"""

import json
import shutil
import time
import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QToolButton, QWidget

import twobyteasr.projects.studio_project as studio_project
import twobyteasr.studio.studio_project_flow as studio_project_flow
import twobyteasr.studio.studio_ui as studio_ui
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio import hub_shelf
from twobyteasr.studio.studio_ui import SubtitleStudioPage


@pytest.fixture
def hub_project_dir(tmp_path):
    base = tmp_path.resolve()
    root = (base / "projects").resolve()
    assert root.parent == base
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)
        try:
            base.rmdir()
        except OSError:
            pass


# test_library_grid_metrics (ten widths against ``_library_grid_metrics``, the column arithmetic of the
# widget cards) went with those cards. The shelf's arithmetic, ``shelf_columns``, is checked in
# test_hub_shelf_20261220::test_columns_fill_the_width_with_cards_near_the_target_size, and on the live
# page by the next test.


def test_desktop_grid_fills_viewport_without_huge_right_gap(tmp_path, monkeypatch, hub_project_dir):
    app = QApplication.instance() or QApplication([])
    page = _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=12)
    try:
        columns_at = {}
        for window_width in (1280, 1600, 1920, 2560):
            _show_hub_at(page, app, window_width, 900)
            assert page.width() == window_width
            view = page.project_shelf
            columns, cell = view.columns(), view.gridSize().width()
            columns_at[window_width] = columns
            card_width = cell - hub_shelf.GAP
            assert hub_shelf.CARD_TARGET <= card_width < 2 * hub_shelf.CARD_TARGET + hub_shelf.GAP, (window_width, card_width)
            # The cards take the whole width of the shelf: nothing is left on the right but the rounding
            # (the old test allowed half a card of dead space) ...
            assert 0 <= view.shelf_width() - columns * cell < columns, (window_width, columns, cell)
            # ... the shelf takes its tray's, less the tray's edge and the scroll bar's gutter ...
            assert 0 <= page.shelf_tray.width() - view.shelf_width() <= hub_shelf.GAP + view.gutter() + 2, window_width
            # ... and the three trays take the page's.
            frame = page.studio_empty
            assert page.shelf_sidebar.x() <= 16 and frame.width() - page.shelf_detail.geometry().right() <= 17
            # The cards really stand in that many columns.
            first_row = [view.visualRect(view.shelf.index(place)) for place in range(columns)]
            assert len({rect.top() for rect in first_row}) == 1, (window_width, first_row)
            assert first_row[-1].right() < view.viewport().width()
            assert view.visualRect(view.shelf.index(columns)).top() > first_row[0].top()
        # A wider desktop shows more columns, not wider gaps.
        assert columns_at[1280] < columns_at[1600] < columns_at[1920] < columns_at[2560], columns_at
    finally:
        page.close_page()


def _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=3):
    settings = tmp_path / "settings.json"
    records = []
    for index in range(count):
        path = hub_project_dir / f"project-{index}.2byteproj"
        project = SubtitleProject(
            media=StudioMedia(path=str(hub_project_dir / f"offline-{index}.mp4")),
            cues=[StudioCue(id=str(index + 1), start_ms=0, end_ms=1000, text=f"字幕 {index}")],
        )
        save_project(project, path)
        records.append({
            "path": str(path.resolve()), "name": path.stem, "cue_count": 1,
            "source_media": project.media.path,
        })
    settings.write_text(json.dumps({"recent_projects": records}), encoding="utf-8")
    monkeypatch.setattr(studio_ui, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(studio_project_flow, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(studio_project, "studio_settings_path", lambda: settings)
    monkeypatch.setattr("twobyteasr.studio.studio_hub.project_library_root", lambda:hub_project_dir)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, "_generate_waveform", lambda *_a, **_k: None)
    page.show_project_hub()
    return page


def test_card_structure_fixed_size_and_thumbnail_ratio(tmp_path, monkeypatch, hub_project_dir):
    # Before the shelf a card was a widget built at a fixed size. Now the list gives every project the
    # same cell, and what a card holds follows from its width alone (``card_height``).
    app = QApplication.instance() or QApplication([])
    page = _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=3)
    try:
        for window_width in (1280, 1700):
            _show_hub_at(page, app, window_width, 900)
            view = page.project_shelf
            cell = view.gridSize()
            cells = [view.visualRect(view.shelf.index(row)) for row in range(view.shelf.rowCount())]
            assert len(cells) == 3 and {(rect.width(), rect.height()) for rect in cells} == {(cell.width(), cell.height())}
            card_width = cell.width() - hub_shelf.GAP
            card_height = hub_shelf.card_height(card_width)
            assert cell.height() == card_height + hub_shelf.LIP + hub_shelf.GAP, "card height must follow its width only"
            cover = view.cover_size()
            assert cover.width() == card_width - 2 * hub_shelf.PAD
            assert abs(cover.width() / cover.height() - 16 / 9) < 0.02
            # The picture is the larger part of a card, and the name, the source and the line of numbers
            # (21 + 18 + 22) have their room under it.
            assert cover.height() / card_height >= 0.53, (card_width, cover.height(), card_height)
            assert card_height - hub_shelf.PAD - cover.height() >= 21 + 18 + 22
            # The picture stands at the top of its own card.
            for row, rect in enumerate(cells):
                picture = view.cover_rect(view.shelf.path(row))
                local = QRect(view.viewport().mapFromGlobal(picture.topLeft()), picture.size())
                assert (picture.width(), picture.height()) == (cover.width(), cover.height()), (row, picture)
                assert rect.contains(local) and local.top() - rect.top() == hub_shelf.GAP // 2 + hub_shelf.PAD
    finally:
        page.close_page()


def test_cover_backfill_updates_matching_card(tmp_path, monkeypatch, hub_project_dir):
    """The backfill signal must find its card by path and swap the cover."""
    app = QApplication.instance() or QApplication([])
    page = _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=2)
    try:
        _show_hub_at(page, app, 1500, 900)
        view = page.project_shelf
        size, ratio = view.cover_size(), view.devicePixelRatioF()
        target, other = view.shelf.path(1), view.shelf.path(0)

        def picture(row):
            return view.shelf.cover(row, size, hub_shelf.COVER_RADIUS, ratio)
        assert picture(0) is None and picture(1) is None        # no project has a picture yet
        assert view.shelf.cover_request(target) is None
        from PySide6.QtGui import QPixmap

        source = QPixmap(420, 236)
        source.fill()
        fake_cover = tmp_path / "project-cover.jpg"
        source.save(str(fake_cover), "JPG")
        page._cover_backfill_ready(target, str(fake_cover))
        # Its card is painted again and asks for the picture by itself; the worker thread brings it.
        assert _until(lambda: view.shelf.cover_request(target) is not None)
        assert _until(lambda: picture(1) is not None), "the card did not get its picture after backfill"
        got = picture(1)
        assert not got.isNull() and got.deviceIndependentSize().toSize() == size
        assert view.shelf.record(1)["cover_path"] == str(fake_cover)
        # Only that project's card: the other one still has none.
        assert picture(0) is None and view.shelf.cover_request(other) is None
        assert not view.shelf.record(0).get("cover_path")
    finally:
        page.close_page()


def _until(condition, timeout=8.0):
    app = QApplication.instance()
    end = time.monotonic() + timeout
    while not condition() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)
    app.processEvents()
    return condition()


def _show_hub_at(page, app, width, height):
    page.resize(width, height)
    page.show()
    app.processEvents()
    page.show_project_hub()
    # The shelf lies in the page's own layout (no geometry to force); wait for the scan to answer.
    _until(lambda: not (getattr(page, "_hub_scan_pending", False) or getattr(page, "_hub_scan_again", False)))
    for _ in range(5):
        app.processEvents()


def test_header_actions_stay_visible_in_compact_window(tmp_path, monkeypatch, hub_project_dir):
    app = QApplication.instance() or QApplication([])
    page = _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=4)
    try:
        _show_hub_at(page, app, 1100, 760)
        new_button = page.project_new_button
        import_button = page.project_import_button
        # 2026-12-20: 新建 / 导入 stand in the left column, not over the scrolling cards: both inside the
        # library page, neither cut off nor covered.
        frame = page.studio_empty.rect()
        new_rect = QRect(new_button.mapTo(page.studio_empty, QPoint(0, 0)), new_button.size())
        import_rect = QRect(import_button.mapTo(page.studio_empty, QPoint(0, 0)), import_button.size())
        assert new_button.isVisible() and import_button.isVisible()
        assert frame.contains(new_rect), (frame, new_rect)
        assert frame.contains(import_rect), (frame, import_rect)
        assert not new_rect.intersects(import_rect)
        for button, rect in ((new_button, new_rect), (import_button, import_rect)):
            assert page.studio_empty.childAt(rect.center()) is button
        assert new_button.width() >= 132
        assert new_button.height() >= 30  # shared control_qss: 28px content + border
        # 兔白's own picture heads the column (``project_library_mascot`` went with the old header).
        heads = [label for label in page.project_library_header.findChildren(QLabel) if not label.pixmap().isNull()]
        assert len(heads) == 1
        mascot = heads[0]
        assert mascot.isVisible()
        # Her head, not the old square artwork: at least 56 tall as before, as wide as the picture is
        # (52 at this height), shown whole.
        assert mascot.height() >= 56
        drawn = mascot.pixmap().deviceIndependentSize()
        assert (mascot.width(), mascot.height()) == (round(drawn.width()), round(drawn.height()))
        assert mascot.width() >= 48
        assert frame.contains(QRect(mascot.mapTo(page.studio_empty, QPoint(0, 0)), mascot.size()))
    finally:
        page.close_page()


def test_hero_preview_is_16x9_and_larger_than_cards(tmp_path, monkeypatch, hub_project_dir):
    app = QApplication.instance() or QApplication([])
    page = _hub_with_projects(tmp_path, monkeypatch, hub_project_dir, count=3)
    try:
        _show_hub_at(page, app, 1280, 820)
        preview = page.resume_preview
        # 2026-12-20: the hero is the chosen project's card on the right. Its picture box is always
        # there; without a real cover it shows a film sign and no cover is claimed (before: the banner
        # hid its preview).
        assert not page._resume_has_cover, "no synthetic hero without a real cover"
        from PySide6.QtGui import QPixmap
        cover_image=QPixmap(640,360);cover_image.fill()
        page.resume_preview_image.set_cover(cover_image)
        page._resume_has_cover=True;page._resume_cover_aspect=16/9
        app.processEvents()
        assert preview.isVisible()
        ratio = preview.width() / max(1, preview.height())
        assert abs(ratio - 16 / 9) < 0.08, (preview.width(), preview.height(), ratio)
        assert page.project_shelf.shown()
        cover = page.project_shelf.cover_size()
        assert preview.height() >= round(cover.height() * 1.15), (preview.height(), cover.height())
        # A card has no button of its own any more: 继续编辑 under the hero's picture opens the project.
        open_button = page.resume_continue_button
        assert open_button.isVisible() and open_button.isEnabled()
        hero_right = page.resume_hero.mapTo(page.studio_empty, page.resume_hero.rect().bottomRight())
        viewport = page.studio_empty.rect()
        assert hero_right.x() <= viewport.right() + 2, (hero_right, viewport)
        assert hero_right.y() <= viewport.bottom() + page.resume_hero.height()
    finally:
        page.close_page()
