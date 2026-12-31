"""Product route for the project shelf and Studio media pool."""
import os
import time
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import project_library_root, save_project
from twobyteasr.studio.studio_ui import SubtitleStudioPage
from tests.test_recording_find import QUERY, movie, project


def until(condition, seconds=15):
    end = time.monotonic()+seconds
    while not condition():
        QTest.qWait(20)
        assert time.monotonic() < end, "Studio did not finish"


def fixtures(root):
    projects = []
    for label in ("中文", "日本語"):
        folder = root / label
        folder.mkdir(parents=True)
        p = project(movie(folder/"同名.mkv"))
        p.media.width, p.media.height = 128, 72
        p.validate()
        projects.append(save_project(p, folder/"同名.2byteproj"))
    return projects


def test_workbench_entry():
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        assert hasattr(page.media_pool_panel, "find_recordings")
        assert hasattr(page, "library_find_recordings")
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_library_records_and_failures(tmp_path):
    from twobyteasr.studio.recording_find_library import LibrarySources
    from twobyteasr.studio.recording_find import Index
    from twobyteasr.timeline.cut_ai import footage_dir
    import json
    from twobyteasr.media.footage_index import _key
    paths = fixtures(tmp_path)
    source = paths[1].with_suffix(".mkv")
    folder = footage_dir(paths[1])/"同名"
    folder.mkdir(parents=True)
    manifest = folder/"index.json"
    data = dict(path=str(source), step_ms=2000, index_key=_key(source, 2000, True, 1000),
                text=[dict(from_ms=1800, to_ms=2400, text="出口 EXIT")])
    manifest.write_text(json.dumps(data))
    loader = LibrarySources(paths)
    index = Index()
    assert index.refresh(loader(lambda: False)) == 2, loader.warnings
    assert len(index.search(QUERY).hits) == 2
    original, = index.search("OCR：出口").hits
    assert Path(original.recording.path) == source
    manifest.write_text(json.dumps(dict(data, text=[{"from_ms": "invalid"}])))
    index.refresh(loader(lambda: False))
    assert loader.warnings and not index.search("OCR：出口").hits
    assert len(index.search(QUERY).hits) == 2
    data["index_key"] = "stale"
    manifest.write_text(json.dumps(data))
    assert not index.valid(original)
    index.refresh(loader(lambda: False))
    assert loader.warnings and not index.search("OCR：出口").hits
    assert len(index.search(QUERY).hits) == 2
    source.rename(source.with_suffix(".offline"))
    assert len(index.search(QUERY).hits) == 1
    index.refresh(loader(lambda: False))
    assert "离线" in str(loader.warnings)
    paths[1].write_bytes(b"damaged")
    index.refresh(loader(lambda: False))
    assert loader.warnings and len(index.search(QUERY).hits) == 1


def route(page, paths, capture=lambda *_: None, headed=False, query=QUERY):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    until(lambda: len(page._hub_library_records or []) >= 2)
    page.project_search.setText(query)
    def press(button):
        if headed:
            until(button.isVisible)
            assert button.isEnabled(), button.objectName()
            QTest.mouseClick(button, Qt.LeftButton)
        else:
            button.click()
    capture("shelf", page)
    press(page.library_find_recordings)
    hub = page._recording_search
    assert hub.panel.query.text() == query
    assert hub.scope.count() >= 2
    labels = [hub.scope.item(i).text().split("|")[0] for i in range(hub.scope.count())]
    assert all(any(path.parent.name in label for label in labels) for path in paths)
    capture("library", hub)
    hub.close()
    page.project_search.clear()
    page._open_recent_project_card(str(paths[0]))
    until(lambda: page.project is not None and page.project_path == paths[0])
    page._toggle_drawer(page.media_pool_tab_index)
    panel = page.media_pool_panel
    panel.search.setText(query)
    if headed:
        until(panel.find_recordings.isVisible)
        capture("workspace", page)
    press(panel.find_recordings)
    window = page._recording_search
    find = window.panel
    assert find.query.text() == query
    for i in range(window.scope.count()):
        item = window.scope.item(i)
        if Path(item.data(Qt.UserRole)) in paths:
            item.setCheckState(Qt.Checked)
    press(window.use)
    press(find.stop)
    until(lambda: find.future is None)
    assert not find.ready
    press(window.use)
    until(lambda: find.future is None)
    assert len(find.hits) == 2, (find.status.text(), window.message.text())
    until(lambda: all(not find.rows.item(i).icon().isNull() for i in range(2)))
    capture("results", window)
    second = paths[1].with_suffix(".mkv")
    i = next(i for i, h in enumerate(find.hits) if Path(h.recording.path) == second)
    hit = find.hits[i]
    assert (hit.start, hit.end) == (1200, 4700)
    if headed:
        other = find.rows.item(1-i)
        QTest.mouseClick(find.rows.viewport(), Qt.LeftButton, pos=find.rows.visualItemRect(other).center())
        until(lambda: window.preview is not None)
        capture("initial", window.preview)
        previous = window.preview
        QTest.mouseClick(find.rows.viewport(), Qt.LeftButton, pos=find.rows.visualItemRect(find.rows.item(i)).center())
        until(lambda: window.preview is not previous)
        until(lambda: window.preview is not None)
        capture("locate", window.preview)
        window.preview.close()
        assert window.preview is None
        QTest.qWait(150)
        press(find.play)
        until(lambda: window.preview is not None and window.preview.isVisible())
        capture("play", window.preview)
        window.preview.close()
    else:
        find.rows.setCurrentRow(i)
        # Close before the deferred mpv load. Neither close nor stale delivery
        # may retain a deleted native window across a second open.
        for _ in range(2):
            window.inspect(hit, False)
            assert window.preview.search_hit == hit
            window.preview.close()
            assert window.preview is None
            QTest.qWait(40)
            assert page._highlight_source_view is None
    press(find.add)
    until(lambda: find.future is None)
    candidates = sequence_of(page.project).clip_candidates
    assert len(candidates) == 1, find.status.text()
    assert candidates[0].clip_range == (1200, 4700)
    assert Path(candidates[0].source_path) == second and candidates[0].status == "accepted"
    press(find.add)
    until(lambda: find.future is None)
    assert len(sequence_of(page.project).clip_candidates) == 1
    capture("added", window)
    page.undo_stack.undo()
    assert not sequence_of(page.project).clip_candidates
    page.undo_stack.redo()
    assert len(sequence_of(page.project).clip_candidates) == 1
    if os.getenv("TWOBYTE_UNIFIED_STUDIO") == "1" and not headed:
        from twobyteasr.projects.unified_document import attached
        from twobyteasr.studio.recording_find_library import _saved_project
        assert attached(page.project) is not None
        page.save()
        until(lambda: "已保存" in page.save_state.text() or "失败" in page.save_state.text())
        assert "已保存" in page.save_state.text(), page.save_state.toolTip()
        stored, = sequence_of(_saved_project(page.project_path)).clip_candidates
        assert (stored.status, stored.clip_range, Path(stored.source_path)) == ("accepted", (1200, 4700), second)
    window.close()


def test_studio_flow():
    app = QApplication.instance() or QApplication([])
    paths = fixtures(project_library_root()/"find-21")
    page = SubtitleStudioPage()
    try:
        page.resize(1520, 900)
        page.show()
        page.show_project_hub()
        page._request_library_scan()
        route(page, paths)
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_retained_sources_keep_their_own_evidence(tmp_path):
    from twobyteasr.studio.recording_find_library import LibrarySources
    from twobyteasr.studio.recording_find import Index
    from twobyteasr.timeline.cut_ai import footage_dir
    from twobyteasr.timeline.studio_media_pool import add_media_asset, create_video_track, add_video_clip
    from twobyteasr.media.danmaku_binding import bind_manual
    from twobyteasr.media.footage_index import _key
    import json
    a = movie(tmp_path/"first.mkv")
    b = movie(tmp_path/"second.mkv")
    p = project(a)
    p.validate()
    asset = add_media_asset(p, b, duration_ms=10000, video_metadata={"has_video": True})
    track = create_video_track(p)
    add_video_clip(p, track.id, asset.asset_id, timeline_in_ms=0, audio_enabled=False)
    p.studio_state["highlight_source_path"] = a
    xml = tmp_path/"first.xml"
    xml.write_text('<i><d p="1.5,1">守住出口</d></i>', encoding="utf8")
    bind_manual(p, str(xml))
    p.studio_state["highlight_analysis"] = {"danmaku_offset_ms": 800}
    path = save_project(p, tmp_path/"雙機位.2byteproj")
    before = path.read_bytes()
    folder = footage_dir(path)/"second"
    folder.mkdir(parents=True)
    data = dict(path=b, step_ms=2000, index_key=_key(b, 2000, True, 1000),
                text=[dict(from_ms=2200, to_ms=2500, text="Exit")])
    (folder/"index.json").write_text(json.dumps(data))
    loader = LibrarySources([path])
    index = Index()
    assert index.refresh(loader(lambda: False)) == 2, loader.warnings
    chat, = index.search("彈幕：守住出口").hits
    assert chat.evidence[0].start == 2300 and Path(chat.recording.path) == Path(a)
    ocr, = index.search("OCR：exit").hits
    assert Path(ocr.recording.path) == Path(b)
    assert not index.search("彈幕：守住出口 + OCR：exit").hits
    assert len(index.search(QUERY).hits) == 1
    assert path.read_bytes() == before
    xml.write_text("<i/>", encoding="utf8")
    assert not index.valid(chat)
    assert index.valid(ocr)


def test_first_preview_waits_for_this_controller(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    from twobyteasr.studio.highlight_workflow import open_source_preview
    from twobyteasr.studio.recording_find import Index, from_project
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    clip = movie(tmp_path/"delayed.mkv")
    index = Index()
    index.refresh([from_project("test", "delayed", project(clip))])
    hit, = index.search(QUERY).hits
    calls = []
    def delayed(self, *args, **kwargs):
        self._startup_state = "MEDIA_OPENING"
    monkeypatch.setattr(MpvCanvas, "load", delayed)
    monkeypatch.setattr(MpvCanvas, "set_paused", lambda self, value: calls.append(("paused", value)))
    def request(play):
        open_source_preview(page, hit.candidate(), hit.start, hit.end, play=play, search_hit=hit)
        w = page._highlight_source_view
        QTest.qWait(70)
        return w
    first = request(True)
    assert not calls
    first.close()
    # Hiding the first viewer must explicitly pause it. It must not start it.
    assert calls == [("paused", True)]
    calls.clear()
    second = request(True)
    assert not calls
    second.canvas.controller = SimpleNamespace(post_set_audio_enabled=lambda v: calls.append(("sound", v)))
    try:
        QTest.qWait(70)
        assert not calls
        second.canvas._startup_state = "READY"
        QTest.qWait(150)
        assert calls == [("sound", True), ("paused", False)]
        monkeypatch.setattr(second.canvas, "seek", lambda seconds: calls.append(("seek", seconds)))
        def pause(value):
            second.canvas._paused = value
            calls.append(("paused", value))
        monkeypatch.setattr(second.canvas, "set_paused", pause)
        second.canvas._paused = False
        second.canvas.position_changed.emit(4.8)
        QTest.qWait(40)
        assert calls[-2:] == [("paused", True), ("seek", 4.7)]
    finally:
        second.canvas.controller = None
        second.close()
        page.close()
        app.processEvents()
