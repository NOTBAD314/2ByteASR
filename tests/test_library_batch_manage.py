"""工程库批量选取/删除（2026-09-18）：管理模式、空工程快捷选择、批量删除语义。

2026-12-20：工程库改成书架（``hub_shelf``），卡片和列表行都由一个列表画出来，不再是可勾选的按钮。
这里改看书架自己的状态：``view.manage``（管理中）、``view.picked``（画出勾的那些工程）、
``view.shown()``（书架上有哪些工程），以及真实鼠标点在卡片上的结果。
"""

import json
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QToolButton
from PySide6.QtTest import QTest

def _built(page, timeout=8.0):
    """等后台扫描结束、事件处理完（书架不再分批建卡片）。"""
    end = time.monotonic() + timeout
    while time.monotonic() < end and (getattr(page, "_hub_scan_pending", False) or getattr(page, "_hub_scan_again", False)):
        QApplication.processEvents()
        QTest.qWait(5)
    for _ in range(5):
        QApplication.processEvents()


def _card(view, row):
    cell = view.visualRect(view.shelf.index(row))
    return QPoint(cell.center().x(), cell.top() + 30)


def _click(view, row):
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, _card(view, row))
    QApplication.processEvents()


def _double_click(view, row):
    """真实鼠标的双击：按下、松开、双击、松开（QTest.mouseDClick 只发双击那一个事件）。"""
    point = _card(view, row)
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QTest.mouseRelease(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QApplication.processEvents()


def _opened(page, monkeypatch):
    calls = []
    monkeypatch.setattr(page, "_open_recent_project_card", lambda target, *a, **k: calls.append(target), raising=False)
    return calls

import twobyteasr.projects.studio_project as studio_project
import twobyteasr.studio.studio_project_flow as studio_project_flow
import twobyteasr.studio.studio_ui as studio_ui
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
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


def _hub_page(tmp_path, monkeypatch, hub_project_dir, records_spec):
    """records_spec: list of dicts {name, cues, media} -> writes projects + settings."""
    settings = tmp_path / "settings.json"
    records = []
    for spec in records_spec:
        path = hub_project_dir / f"{spec['name']}.2byteproj"
        media_path = spec.get("media")
        project = SubtitleProject(
            media=StudioMedia(path=str(hub_project_dir / media_path)) if media_path else StudioMedia(path=""),
            cues=[
                StudioCue(id=str(index + 1), start_ms=0, end_ms=1000, text=f"字幕 {index}")
                for index in range(spec.get("cues", 0))
            ],
        )
        save_project(project, path)
        records.append({
            "path": str(path.resolve()),
            "name": spec["name"],
            "cue_count": spec.get("cues", 0),
            "source_media": spec.get("media", ""),
        })
    settings.write_text(json.dumps({"recent_projects": records}), encoding="utf-8")
    monkeypatch.setattr(studio_ui, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(studio_project_flow, "studio_settings_path", lambda: settings)
    monkeypatch.setattr(studio_project, "studio_settings_path", lambda: settings)
    import twobyteasr.studio.studio_hub as _hub_module
    monkeypatch.setattr(_hub_module, "studio_settings_path", lambda: settings)
    monkeypatch.setattr("twobyteasr.studio.studio_hub.project_library_root", lambda: hub_project_dir)
    QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    # 书架要有真实的大小，鼠标才点得到卡片（宽度够，右边显示所选工程：单击是选中，不是打开）
    page.resize(1500, 950)
    page.show()
    # 走真实扫描路径（含 enrich/_summary_loaded），等后台扫描给出结果
    page.show_project_hub()
    _built(page)
    assert len(page.project_shelf.shown()) == len(records_spec)
    assert all(record.get("_summary_loaded") for record in page._hub_display_records)
    return page, settings


def test_manage_mode_makes_cards_checkable_and_blocks_open(tmp_path, monkeypatch, hub_project_dir):
    page, _settings = _hub_page(tmp_path, monkeypatch, hub_project_dir, [
        {"name": "real", "cues": 2, "media": "offline.mp4"},
    ])
    try:
        app = QApplication.instance()
        view = page.project_shelf
        opened = _opened(page, monkeypatch)
        target = view.shelf.path(0)
        # 管理之前：点卡片不会勾选
        assert not view.manage
        _click(view, 0)
        assert not view.picked and not page._library_selected_paths
        assert page.project_manage_bar.isHidden()
        page._set_library_manage_mode(True)
        app.processEvents()
        _built(page)
        assert not page.project_manage_bar.isHidden()
        assert page.project_manage_button.text() == "完成"
        assert view.manage
        # 点击卡片 = 勾选，不触发打开工程
        _click(view, 0)
        assert view.picked == page._library_selected_paths == {target}
        assert "已选 1 项" in page.project_manage_count_label.text()
        assert page.project_delete_button.isEnabled()
        # 管理中从书架打不开工程：双击（勾两次，还是勾着）、回车都不行
        _double_click(view, 0)
        view.setFocus()
        QTest.keyClick(view, Qt.Key.Key_Return)
        app.processEvents()
        assert opened == []
        assert view.picked == page._library_selected_paths == {target}
        page._set_library_manage_mode(False)
        app.processEvents()
        _built(page)
        assert page.project_manage_bar.isHidden()
        assert page.project_manage_button.text() == "管理"
        assert not view.manage and not view.picked
        assert not page._library_selected_paths
        # 退出管理后双击又能打开
        _double_click(view, 0)
        assert opened == [target] and not page._library_selected_paths
    finally:
        page.close_page()


def test_select_empty_targets_only_empty_projects(tmp_path, monkeypatch, hub_project_dir):
    page, _settings = _hub_page(tmp_path, monkeypatch, hub_project_dir, [
        {"name": "empty-1", "cues": 0, "media": ""},
        {"name": "empty-2", "cues": 0, "media": "missing-media.flv"},
        {"name": "has-cues-no-media", "cues": 3, "media": ""},
    ])
    try:
        page._set_library_manage_mode(True)
        page._library_select_empty_projects()
        _built(page)
        selected_names = {
            Path(path).stem for path in page._library_selected_paths
        }
        assert selected_names == {"empty-1", "empty-2"}, selected_names
        # 有字幕的工程即使无媒体也不算空工程：书架上三个工程都在，画出勾的只有那两个
        view = page.project_shelf
        assert view.manage
        ticked = {Path(card["path"]).stem: card["path"] in view.picked for card in view.shown()}
        assert ticked == {"empty-1": True, "empty-2": True, "has-cues-no-media": False}, ticked
        assert "已选 2 项" in page.project_manage_count_label.text()
    finally:
        page.close_page()


def test_batch_delete_removes_files_and_recent_metadata(tmp_path, monkeypatch, hub_project_dir):
    page, settings = _hub_page(tmp_path, monkeypatch, hub_project_dir, [
        {"name": "junk-1", "cues": 0, "media": ""},
        {"name": "junk-2", "cues": 0, "media": ""},
        {"name": "keep", "cues": 4, "media": "keep.mp4"},
    ])
    try:
        page._set_library_manage_mode(True)
        page._library_select_empty_projects()
        _built(page)
        monkeypatch.setattr(
            QMessageBox, "exec",
            classmethod(lambda cls, *args, **kwargs: QMessageBox.StandardButton.Yes),
            raising=False,
        )
        from twobyteasr.studio import studio_hub as hub_module
        monkeypatch.setattr(
            hub_module, "studio_message_box",
            lambda *args, **kwargs: QMessageBox.StandardButton.Yes,
        )
        page._delete_selected_library_projects()
        page._hub_library_records = None  # 删除后走 recent 记录直读路径（真机由后台扫描刷新）
        app = QApplication.instance()
        app.processEvents()
        _built(page)
        remaining = sorted(path.name for path in hub_project_dir.glob("*.2byteproj"))
        assert remaining == ["keep.2byteproj"], remaining
        payload = json.loads(settings.read_text(encoding="utf-8"))
        recent_names = {Path(item["path"]).stem for item in payload["recent_projects"]}
        assert recent_names == {"keep"}, recent_names
        assert not page._library_selected_paths
        # 管理模式保持，列表已刷新且新卡可继续勾选
        view = page.project_shelf
        cards = view.shown()
        assert [Path(card["path"]).stem for card in cards] == ["keep"]
        assert view.manage and not view.picked
        assert "已选 0 项" in page.project_manage_count_label.text()
        _click(view, 0)
        assert view.picked == page._library_selected_paths == {cards[0]["path"]}
        assert "已选 1 项" in page.project_manage_count_label.text()
    finally:
        page.close_page()


def test_batch_delete_cancel_keeps_everything(tmp_path, monkeypatch, hub_project_dir):
    page, settings = _hub_page(tmp_path, monkeypatch, hub_project_dir, [
        {"name": "junk-1", "cues": 0, "media": ""},
    ])
    try:
        page._set_library_manage_mode(True)
        page._library_select_displayed(select_all=True)
        from twobyteasr.studio import studio_hub as hub_module
        monkeypatch.setattr(
            hub_module, "studio_message_box",
            lambda *args, **kwargs: QMessageBox.StandardButton.Cancel,
        )
        page._delete_selected_library_projects()
        assert Path(hub_project_dir / "junk-1.2byteproj").is_file()
        payload = json.loads(settings.read_text(encoding="utf-8"))
        assert payload["recent_projects"]
        assert page._library_selected_paths  # 取消不清空选择
    finally:
        page.close_page()


def test_list_view_rows_checkable_in_manage_mode(tmp_path, monkeypatch, hub_project_dir):
    page, _settings = _hub_page(tmp_path, monkeypatch, hub_project_dir, [
        {"name": "row-project", "cues": 1, "media": "a.mp4"},
    ])
    try:
        app = QApplication.instance()
        view = page.project_shelf
        opened = _opened(page, monkeypatch)
        page._set_project_library_view("list")
        _built(page)
        assert view.mode == "list" and len(view.shown()) == 1 and not view.manage
        _click(view, 0)                         # 管理之前：点一行不会勾选
        assert not view.picked and not page._library_selected_paths
        page._set_library_manage_mode(True)
        app.processEvents()
        _built(page)
        assert view.manage
        _click(view, 0)
        assert view.picked == page._library_selected_paths == {view.shelf.path(0)}
        assert "已选 1 项" in page.project_manage_count_label.text()
        assert opened == []
    finally:
        page._set_project_library_view("card", refresh=False)
        page.close_page()
