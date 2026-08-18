import os
import threading

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QScrollArea, QSplitter, QToolButton

import twobyteasr.studio_ui as studio_ui
from twobyteasr.studio_project import (
    StudioCue,
    StudioMedia,
    SubtitleProject,
    load_project,
    save_autosave,
    save_project,
)
from twobyteasr.studio_ui import (
    CueTableModel,
    MpvCanvas,
    SubtitlePositionOverlay,
    SubtitleStudioPage,
    WaveformTimeline,
    media_relink_warning,
)


def _app():
    return QApplication.instance() or QApplication([])


def _path(tmp_path):
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=120_000),
        cues=[
            StudioCue("a", 0, 1200, "第一句", speaker_id="S01", original_text="第一句"),
            StudioCue("b", 1500, 3000, "第二句", speaker_id="S02", original_text="第二句"),
        ],
    )
    return save_project(project, tmp_path / "studio.2byteproj")


def test_large_timeline_indexes_only_viewport_cues_and_maps_rows_directly():
    _app()
    project = SubtitleProject(
        media=StudioMedia(path="D:/synthetic.mp4", duration_ms=18_000_000),
        cues=[
            StudioCue(
                f"cue-{index}",
                index * 1_800,
                index * 1_800 + 1_300,
                f"字幕 {index}",
                speaker_id=f"S{index % 4:02d}",
            )
            for index in range(10_000)
        ],
    )
    timeline = WaveformTimeline()
    timeline.set_project(project)
    timeline.set_visible_window(9_000_000, 60_000)
    visible = timeline.visible_cues()

    assert 30 <= len(visible) <= 35
    assert all(cue.end_ms > 9_000_000 and cue.start_ms < 9_060_000 for cue in visible)

    model = CueTableModel(project)
    assert model.row_for_cue_id("cue-9999") == 9999
    changed_columns = []
    model.dataChanged.connect(
        lambda top_left, bottom_right, *_roles: changed_columns.append(
            (top_left.column(), bottom_right.column())
        )
    )
    project.cues[-1].text = "局部刷新"
    model.refresh_cue("cue-9999", (3, 4))
    assert model.data(model.index(9999, 3)) == "局部刷新"
    assert changed_columns == [(3, 3), (4, 4)]
    timeline.deleteLater()


def test_long_project_open_keeps_timeline_viewport_bounded(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / "video.mp4"), duration_ms=18_000_000),
        cues=[
            StudioCue(f"cue-{index}", index * 1_800, index * 1_800 + 1_300, f"字幕 {index}")
            for index in range(10_000)
        ],
    )
    path = save_project(project, tmp_path / "long.2byteproj")
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)

    assert page.timeline.visible_duration_ms == 60_000
    assert len(page.timeline.visible_cues()) <= 35
    page.close_page()
    page.deleteLater()


def test_stale_background_results_return_to_debounce(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    page._ass_generation = 4
    page._ass_worker_running = True
    page._autosave_generation = 7
    page._autosave_worker_running = True
    monkeypatch.setattr(
        page,
        "_start_ass_worker",
        lambda *_args: (_ for _ in ()).throw(AssertionError("stale ASS restarted immediately")),
    )
    monkeypatch.setattr(
        page,
        "_start_autosave_worker",
        lambda *_args: (_ for _ in ()).throw(AssertionError("stale autosave restarted immediately")),
    )

    page._ass_ready(3, str(tmp_path / "stale.ass"))
    page._autosave_ready(6)

    assert page._preview_timer.isActive()
    assert page._autosave_timer.isActive()
    page._preview_timer.stop()
    page._autosave_timer.stop()
    page.deleteLater()


def test_open_project_recovers_newer_autosave_and_save_commits_it(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    path = _path(tmp_path)
    autosaved = load_project(path)
    autosaved.cues[0].text = "强退前修改"
    save_autosave(autosaved, path)

    page = SubtitleStudioPage()
    monkeypatch.setattr(page, "_recovery_choice", lambda _candidate: "recover")
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)

    assert page.project.cues[0].text == "强退前修改"
    assert page._recovered_autosave_pending is True
    assert "自动保存" in page.save_state.text() and "恢复" in page.save_state.text()
    page.save()
    assert page._recovered_autosave_pending is False
    assert load_project(path).cues[0].text == "强退前修改"
    page.close_page()
    page.deleteLater()


def test_formal_save_waits_for_running_autosave(tmp_path, monkeypatch):
    _app()
    page = SubtitleStudioPage()
    page.project = SubtitleProject(
        media=StudioMedia(str(tmp_path / "video.mp4")),
        cues=[StudioCue("cue-1", 0, 1000, "最新文本")],
    )
    page.project_path = tmp_path / "ordered.2byteproj"
    autosave_started = threading.Event()
    release_autosave = threading.Event()
    write_order = []
    real_save_project = studio_ui.save_project

    def blocking_autosave(_project, _path):
        autosave_started.set()
        assert release_autosave.wait(2)
        write_order.append("autosave")

    def tracked_formal_save(project, path):
        write_order.append("formal")
        return real_save_project(project, path)

    monkeypatch.setattr(studio_ui, "save_autosave", blocking_autosave)
    monkeypatch.setattr(studio_ui, "save_project", tracked_formal_save)
    page._start_autosave_worker(1)
    assert autosave_started.wait(2)
    page._autosave_timer.start()
    threading.Timer(0.05, release_autosave.set).start()

    page.save()

    assert write_order == ["autosave", "formal"]
    assert not page._autosave_timer.isActive()
    assert load_project(page.project_path).cues[0].text == "最新文本"
    page.close_page()
    page.deleteLater()


def test_relink_mismatch_requires_explicit_confirmation(tmp_path, monkeypatch):
    _app()
    page = SubtitleStudioPage()
    original = tmp_path / "missing.mp4"
    candidate = tmp_path / "different.mp4"
    candidate.write_bytes(b"candidate")
    page.project = SubtitleProject(
        media=StudioMedia(str(original), duration_ms=120_000, fingerprint="expected")
    )
    monkeypatch.setattr(
        studio_ui.QFileDialog,
        "getOpenFileName",
        lambda *_args, **_kwargs: (str(candidate), ""),
    )
    monkeypatch.setattr(
        studio_ui,
        "probe_media_identity",
        lambda _path: {"duration_ms": 30_000, "fingerprint": "different"},
    )
    monkeypatch.setattr(
        studio_ui,
        "studio_message_box",
        lambda *_args, **_kwargs: QMessageBox.StandardButton.Cancel,
    )

    page._relink_media()
    assert page.project.media.path == str(original)
    warning = media_relink_warning(
        page.project.media, {"duration_ms": 30_000, "fingerprint": "different"}
    )
    assert "时长不一致" in warning and "指纹不一致" in warning
    page.deleteLater()


def test_studio_page_load_edit_undo_and_drawers(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.resize(1366, 768)
    page.show()
    page.open_project(_path(tmp_path))
    app.processEvents()

    assert page.project is not None
    assert page.selected_cue_id == "a"
    assert page.cue_model.rowCount() == 2
    assert page.cue_text.toPlainText() == "第一句"

    page.cue_text.setPlainText("人工修正")
    app.processEvents()
    assert page.project.cues[0].text == "人工修正"
    assert page.undo_stack.canUndo()
    page.undo_stack.undo()
    assert page.project.cues[0].text == "第一句"

    assert page.context_drawer.isVisible()
    page.context_drawer.setCurrentIndex(2)
    page._collapse_context_panel()
    assert not page.context_panel.isVisible()
    assert page.context_expand_button.isVisible()
    page._toggle_drawer(0)
    assert page.context_panel.isVisible()
    assert page.context_drawer.currentIndex() == 0
    page.context_drawer.setCurrentIndex(2)
    page._collapse_context_panel()
    page._show_context_panel()
    assert page.context_drawer.currentIndex() == 2
    page._toggle_cue_list()
    assert not page.cue_table.isVisible()
    page.close_page()
    page.deleteLater()


def test_editor_defaults_to_text_first_and_keeps_metadata_reachable(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.show()
    page.open_project(_path(tmp_path))
    app.processEvents()

    assert page.cue_text.isVisibleTo(page)
    assert page.ai_optimize_button.isVisibleTo(page)
    assert not page.speaker.isVisibleTo(page)
    assert not page.start_ms.isVisibleTo(page)
    assert not page.duration_ms.isVisibleTo(page)
    assert not page.mono_button.isVisibleTo(page)

    page._show_current_cue_settings()
    assert page.speaker.isVisibleTo(page)
    assert page.start_ms.isVisibleTo(page)
    assert page.duration_ms.isVisibleTo(page)

    page._set_bilingual_mode(True)
    assert page.project.studio_state["bilingual_mode"] is True
    assert page.bilingual_display_action.isChecked()
    assert page.translation_text.isVisibleTo(page)
    page.close_page()
    page.deleteLater()


def test_studio_layout_keeps_video_editor_and_waveform_visible_at_768p(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.resize(1180, 650)
    page.show()
    page.open_project(_path(tmp_path))
    app.processEvents()

    sizes = page.workspace_splitter.sizes()
    assert len(sizes) == 2
    assert sizes[0] >= 220
    assert sizes[1] >= 210
    assert page.timeline.minimumHeight() <= 200
    assert page.timeline.minimumHeight() >= 160
    assert page.cue_list_panel.isVisible()
    assert page.context_panel.isVisible()
    assert page.cue_table.model().rowCount() == 2
    assert page.cue_table.indexWidget(page.cue_model.index(0, 4)) is None
    page.close_page()
    page.deleteLater()


def test_p202_context_tabs_timeline_tools_and_splitters(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.resize(1600, 900)
    page.show()
    page.open_project(_path(tmp_path))
    app.processEvents()

    assert page.context_drawer.count() == 3
    assert [page.context_drawer.tabText(index) for index in range(3)] == [
        "AI 助手", "检查", "样式"
    ]
    assert not page.context_drawer.tabBar().usesScrollButtons()
    for index in range(3):
        area = page.context_drawer.widget(index)
        assert isinstance(area, QScrollArea)
        assert area.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff

    splitters = (page.workspace_splitter, page.upper_splitter, page.center_splitter)
    assert all(isinstance(splitter, QSplitter) for splitter in splitters)
    assert all(not splitter.childrenCollapsible() for splitter in splitters)
    assert all(splitter.handleWidth() >= 5 for splitter in splitters)

    tooltips = {
        button.toolTip() for button in page.findChildren(QToolButton) if button.toolTip()
    }
    assert "拆分当前字幕 (Ctrl+Shift+S)" in tooltips
    assert "与下一条合并 (Ctrl+Shift+M)" in tooltips
    assert "删除当前字幕 (Delete)" in tooltips

    page.context_drawer.setCurrentIndex(2)
    page._collapse_context_panel()
    page.workspace_splitter.setSizes([510, 330])
    page.upper_splitter.setSizes([410, 760, 390])
    page.center_splitter.setSizes([430, 170])
    page._capture_studio_state()
    layout = page.project.studio_state["layout"]
    assert layout["context_collapsed"] is True
    assert layout["context_tab"] == 2
    assert len(layout["workspace_sizes"]) == 2
    assert len(layout["upper_sizes"]) == 3
    assert len(layout["center_sizes"]) == 2
    page.close_page()
    page.deleteLater()


def test_p20_cue_list_filters_bilingual_mode_and_speaker_tracks(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.project.generation_metadata["translations"] = {"a": "First line"}
    page._set_bilingual_mode(True)
    page.select_cue("a")
    app.processEvents()

    assert not page.translation_text.isHidden()
    assert page.translation_text.toPlainText() == "First line"
    assert page.timeline.bilingual
    assert page.timeline.speaker_ids() == ["S01", "S02"]
    page._set_cue_filter("pending")
    assert page.cue_model.rowCount() == 2
    page.cue_search.setText("第二")
    assert page.cue_model.rowCount() == 1
    page.close_page()
    page.deleteLater()


def test_style_scope_applies_to_speaker_and_undoes_atomically(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.project.cues.append(
        StudioCue("c", 3200, 4000, "第三句", speaker_id="S01", original_text="第三句")
    )
    page.style_scope.setCurrentIndex(page.style_scope.findData("speaker"))
    page.style_preset.setCurrentIndex(page.style_preset.findData("game"))
    page.effect_preset.setCurrentText("Fade")
    page._apply_style()
    app.processEvents()
    assert [(cue.style_id, cue.effect_id) for cue in page.project.cues] == [
        ("game", "fade"),
        ("default", "none"),
        ("game", "fade"),
    ]
    page.undo_stack.undo()
    assert all(cue.style_id == "default" and cue.effect_id == "none" for cue in page.project.cues)
    page.close_page()
    page.deleteLater()


def test_style_inspector_updates_project_style_and_undoes(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.select_cue("a")

    page._updating_style_ui = True
    try:
        page.style_font.setEditText("Arial")
        page.style_font_size.setValue(61.0)
        page.style_spacing.setValue(2)
        page.style_bold.setChecked(True)
        page.style_italic.setChecked(True)
        page.style_underline.setChecked(True)
        page.style_alignment.setCurrentIndex(page.style_alignment.findData(8))
        page.style_position_x.setValue(640)
        page.style_position_y.setValue(96)
        page.style_margin_l.setValue(22)
        page.style_margin_r.setValue(24)
        page.style_margin_v.setValue(36)
        page.style_fill_color.setText("#F0E0D0")
        page.style_outline_color.setText("#102030")
        page.style_outline_width.setValue(4.5)
        page.style_shadow.setValue(2.0)
        page.style_background.setChecked(True)
        page.style_back_color.setText("#403020")
    finally:
        page._updating_style_ui = False

    page._apply_style()
    app.processEvents()
    style = next(item for item in page.project.styles if item.id == "default")
    assert (
        style.font_family,
        style.font_size,
        style.spacing,
        style.bold,
        style.italic,
        style.underline,
        style.alignment,
        style.position_x,
        style.position_y,
        style.margin_l,
        style.margin_r,
        style.margin_v,
        style.primary_color,
        style.outline_color,
        style.outline_width,
        style.shadow,
        style.border_style,
        style.back_color,
    ) == (
            "Arial", 61.0, 2.0, True, True, True, 8, 640, 96, 22, 24, 36,
        "#F0E0D0", "#102030", 4.5, 2.0, 3, "#403020",
    )
    page.undo_stack.undo()
    restored = next(item for item in page.project.styles if item.id == "default")
    assert restored.font_family == "Microsoft YaHei UI"
    assert restored.border_style == 1
    assert page.project.cues[0].style_id == "default"
    page.close_page()
    page.deleteLater()


def test_style_position_and_common_color_survive_save_and_compile(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    path = _path(tmp_path)
    page.open_project(path)
    page.select_cue("a")

    page._updating_style_ui = True
    page.style_position_x.setValue(730)
    page.style_position_y.setValue(880)
    page._updating_style_ui = False
    page._set_style_color(page.style_fill_color, "#F2A65A")
    app.processEvents()
    page.save()

    loaded = load_project(path)
    style = next(item for item in loaded.styles if item.id == "default")
    assert (style.position_x, style.position_y, style.primary_color) == (730, 880, "#F2A65A")
    from twobyteasr.ass_compiler import compile_ass
    assert r"{\pos(730,880)}" in compile_ass(loaded)
    page.close_page()
    page.deleteLater()


def test_timeline_inline_editor_has_readable_minimum_width():
    _app()
    project = SubtitleProject(
        media=StudioMedia(path="D:/short.mp4", duration_ms=10_000),
        cues=[StudioCue("short", 1000, 1100, "很短的字幕")],
    )
    timeline = WaveformTimeline()
    timeline.resize(900, 300)
    timeline.set_project(project)
    timeline._open_inline_editor(project.cues[0], False, project.cues[0].text)
    assert timeline._inline_editor is not None
    assert timeline._inline_editor.width() >= 280
    timeline._cancel_inline_edit()
    timeline.deleteLater()


def test_video_position_overlay_commits_one_style_change(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.position_edit_button.setChecked(True)
    before = page.undo_stack.count()

    page._position_overlay_moved(960, 972)
    assert (page.style_position_x.value(), page.style_position_y.value()) == (960, 972)
    assert page.undo_stack.count() == before
    page._position_overlay_committed(960, 972)

    style = next(item for item in page.project.styles if item.id == "default")
    assert (style.position_x, style.position_y) == (960, 972)
    assert page.undo_stack.count() == before + 1
    page.close_page()
    page.deleteLater()


def test_video_position_overlay_maps_and_snaps_video_coordinates():
    _app()
    from PySide6.QtCore import QPoint

    overlay = SubtitlePositionOverlay()
    overlay.resize(960, 540)
    overlay.set_video_position(100, 100, 1920, 1080)
    assert overlay._video_point(QPoint(486, 486)) == (960, 972)
    overlay.deleteLater()


def test_project_restores_and_captures_studio_navigation_state(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    path = _path(tmp_path)
    project = SubtitleProject.from_dict(
        __import__("json").loads(path.read_text(encoding="utf-8"))
    )
    project.studio_state = {
        "last_selected_cue": "b",
        "playhead_ms": 2500,
        "zoom": 2.0,
        "scroll_ms": 1000,
        "layout": {
            "upper_sizes": [390, 720, 390],
            "workspace_sizes": [520, 280],
            "center_sizes": [360, 160],
            "context_collapsed": True,
            "context_tab": 3,
        },
    }
    save_project(project, path)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_restore_playhead", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)
    app.processEvents()
    assert page.selected_cue_id == "b"
    assert page.timeline.playhead_ms == 2500
    assert page.timeline.visible_duration_ms == 60_000
    assert page.timeline.visible_start_ms == 1000
    assert page.context_drawer.currentIndex() == 2
    assert not page.context_panel.isVisible()
    page._show_context_panel()
    assert page.context_drawer.currentIndex() == 2
    page.timeline.set_playhead(2800)
    page.timeline.visible_start_ms = 1500
    page._capture_studio_state()
    assert page.project.studio_state["playhead_ms"] == 2800
    assert page.project.studio_state["scroll_ms"] == 1500
    page.close_page()
    page.deleteLater()


def test_recent_projects_store_structured_metadata_and_read_legacy_paths(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    path = _path(tmp_path)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)

    records = page.recent_project_records()
    assert records[0]["path"] == str(path.resolve())
    assert records[0]["source_media"].endswith("video.mp4")
    assert records[0]["cue_count"] == 2
    assert records[0]["status"] == "已保存"
    assert page.most_recent_project() == str(path.resolve())
    page.close_page()
    page.deleteLater()


def test_p203_trim_razor_follow_and_shortcut_registry(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))

    page.timeline.set_playhead(400)
    page._trim_to_playhead("start")
    assert page.project.cues[0].start_ms == 400
    page.timeline.set_playhead(1000)
    page._trim_to_playhead("end")
    assert page.project.cues[0].end_ms == 1000
    page.undo_stack.undo()
    assert page.project.cues[0].end_ms == 1200

    page._set_timeline_tool("razor")
    assert page.timeline.tool_mode == "razor"
    page._split_at("a", 800)
    assert len(page.project.cues) == 3
    page.undo_stack.undo()
    assert len(page.project.cues) == 2

    page.select_cue("a")
    page._position_changed(1.7)
    assert page.selected_cue_id == "b"
    assert set(page._shortcut_values) == set(__import__("twobyteasr.studio_ui", fromlist=["STUDIO_COMMANDS"]).STUDIO_COMMANDS)
    app.processEvents()
    page.close_page()
    page.deleteLater()


def test_p204_window_shortcuts_cross_non_editing_focus_and_preserve_text_space(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.resize(1366, 768)
    page.show()
    page.activateWindow()
    QApplication.setActiveWindow(page)
    app.processEvents()

    dispatched = []
    page._command_callbacks["play_pause"] = lambda: dispatched.append("space")
    for widget in (page.video, page.timeline, page.cue_table, page.context_drawer.tabBar()):
        widget.setFocus(Qt.FocusReason.OtherFocusReason)
        QTest.keyClick(widget, Qt.Key.Key_Space)
        QTest.qWait(90)
    assert dispatched == ["space"] * 4

    page.cue_text.setPlainText("")
    page.cue_text.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(page.cue_text, Qt.Key.Key_Space)
    assert page.cue_text.toPlainText() == " "
    assert dispatched == ["space"] * 4

    page.close_page()
    page.deleteLater()


def test_p204_shortcut_rebind_is_immediate(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    page.resize(900, 700)
    page.show()
    page.activateWindow()
    QApplication.setActiveWindow(page)
    app.processEvents()

    page._shortcut_values["play_pause"] = "P"
    page._install_shortcuts()
    dispatched = []
    page._command_callbacks["play_pause"] = lambda: dispatched.append("play")
    page.timeline.setFocus(Qt.FocusReason.OtherFocusReason)
    QTest.keyClick(page.timeline, Qt.Key.Key_Space)
    QTest.keyClick(page.timeline, Qt.Key.Key_P)
    assert dispatched == ["play"]

    page.close_page()
    page.deleteLater()


def test_p204_shortcut_rebind_persists_across_studio_instances(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    first = SubtitleStudioPage()
    first._shortcut_values["play_pause"] = "P"
    first._save_shortcut_values()
    first.close_page()
    first.deleteLater()

    reopened = SubtitleStudioPage()
    assert reopened._shortcut_values["play_pause"] == "P"
    assert reopened._shortcut_lookup["P"] == "play_pause"
    reopened.close_page()
    reopened.deleteLater()


def test_p204_delete_selects_valid_fallback_and_undo_restores_cue(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.select_cue("a")

    page._delete_current()
    assert [cue.id for cue in page.project.cues] == ["b"]
    assert page.selected_cue_id == "b"
    page.undo_stack.undo()
    assert [cue.id for cue in page.project.cues] == ["a", "b"]
    assert page.selected_cue_id == "b"

    page.close_page()
    page.deleteLater()


def test_p205_timeline_scroll_follow_and_inline_edit_undo(tmp_path, monkeypatch):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.resize(1600, 900)
    page.show()
    page.open_project(_path(tmp_path))
    page.timeline.set_visible_window(5_000, 10_000)
    app.processEvents()

    scrollbar = page.timeline.horizontal_scrollbar
    assert scrollbar.isVisible()
    assert scrollbar.maximum() == 110_000
    assert scrollbar.pageStep() == 10_000
    assert page.timeline.reveal_playhead(13_000) is True
    assert page.timeline.visible_start_ms > 5_000
    unchanged = page.timeline.visible_start_ms
    assert page.timeline.reveal_playhead(page.timeline.visible_start_ms + 4_000) is False
    assert page.timeline.visible_start_ms == unchanged

    cue = page.project.cues[0]
    page.timeline._open_inline_editor(cue, False, cue.text)
    assert page.timeline._inline_editor is not None
    page.timeline._inline_editor.setText("时间轴直接修改")
    page.timeline._commit_inline_edit()
    assert cue.text == "时间轴直接修改"
    assert page.cue_text.toPlainText() == "时间轴直接修改"
    page.undo_stack.undo()
    assert cue.text == "第一句"
    page.close_page()
    page.deleteLater()


def test_p205_workspace_and_editor_field_visibility_persist(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page._set_major_panel_visible("cue_list", False)
    page._set_major_panel_visible("editor", False)
    page._set_editor_field_visible("start", False)
    page._capture_studio_state()

    layout = page.project.studio_state["layout"]
    assert layout["cue_list_visible"] is False
    assert layout["editor_visible"] is False
    assert layout["editor_fields"]["start"] is False
    assert not page.cue_list_panel.isVisible()
    assert not page.cue_editor.isVisible()
    page.close_page()
    page.deleteLater()


def test_p205_l_shuttle_steps_and_k_resets(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()

    class Controller:
        running = True

        def __init__(self):
            self.speeds = []
            self.paused = []

        def set_speed(self, value):
            self.speeds.append(value)

        def set_paused(self, value):
            self.paused.append(value)

    controller = Controller()
    page.video.controller = controller
    for _ in range(4):
        page._shuttle(1)
    assert controller.speeds == [1.0, 2.0, 4.0, 8.0]
    page._shuttle(0)
    page._shuttle(1)
    assert controller.speeds[-1] == 1.0
    assert float(page.speed_box.currentData()) == 1.0
    page.video.controller = None
    page.close_page()
    page.deleteLater()


def test_p213_ruler_click_seeks_but_drag_pans():
    app = _app()
    timeline = WaveformTimeline()
    timeline.resize(1000, 300)
    timeline.set_project(
        SubtitleProject(
            media=StudioMedia(path="D:/synthetic.mp4", duration_ms=120_000),
            cues=[],
        )
    )
    timeline.set_visible_window(20_000, 30_000)
    timeline.show()
    app.processEvents()
    seeks = []
    timeline.seek_requested.connect(seeks.append)
    click = QPoint(620, 15)
    QTest.mouseClick(timeline, Qt.MouseButton.LeftButton, pos=click)
    assert len(seeks) == 1
    assert 20.0 < seeks[0] < 50.0

    before = timeline.visible_start_ms
    QTest.mousePress(timeline, Qt.MouseButton.LeftButton, pos=QPoint(700, 15))
    QTest.mouseMove(timeline, QPoint(580, 15), delay=10)
    QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=QPoint(580, 15))
    assert timeline.visible_start_ms != before
    assert len(seeks) == 1
    timeline.deleteLater()


def test_p213_style_defaults_to_all_and_color_entry_has_no_menu(monkeypatch):
    _app()
    page = SubtitleStudioPage()
    assert page.style_scope.currentData() == "all"
    assert not page.style_anchor_buttons
    swatch = page.style_fill_swatch.findChild(QToolButton)
    assert swatch is not None and swatch.menu() is None
    opened = []
    monkeypatch.setattr(page, "_open_style_color_dialog", lambda editor: opened.append(editor))
    swatch.click()
    assert opened == [page.style_fill_color]
    page.close_page()
    page.deleteLater()


def test_p213_pause_resets_speed_and_speed_ui(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()

    class Controller:
        running = True

        def __init__(self):
            self.speed = 1.0
            self.paused = False

        def set_speed(self, value):
            self.speed = float(value)

        def set_paused(self, value):
            self.paused = bool(value)

        def get_property(self, name, default=None):
            return {"pause": self.paused, "speed": self.speed}.get(name, default)

    controller = Controller()
    page.video.controller = controller
    page._set_speed(4.0)
    page._toggle_playback()
    assert controller.paused
    assert controller.speed == 1.0
    assert float(page.speed_box.currentData()) == 1.0
    page.video.controller = None
    page.close_page()
    page.deleteLater()


def test_p213_effect_duration_is_persisted_in_real_effect_data(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(_path(tmp_path))
    page.style_scope.setCurrentIndex(page.style_scope.findData("current"))
    page.effect_preset.setCurrentIndex(page.effect_preset.findData("fade"))
    page.effect_duration.setValue(420)
    page._commit_style_now()
    assert page.project.effects["fade"]["entry"]["duration"] == 420
    assert page.project.effects["fade"]["exit"]["duration"] == 420
    assert page.project.cues[0].effect_id == "fade"
    page.close_page()
    page.deleteLater()


def test_p212_playback_clock_clamps_at_duration_and_marks_eof():
    _app()
    canvas = MpvCanvas()
    canvas._duration = 18.0
    canvas._set_interpolation_base(17.999, paused=False, rate=8.0)
    canvas._clock = type(
        "Clock",
        (),
        {"elapsed": lambda self: 250, "restart": lambda self: None},
    )()

    assert canvas.visual_position() == 18.0
    canvas._visual_tick()
    assert canvas.at_eof
    assert canvas._paused
    assert canvas._base_time == 18.0
    canvas.deleteLater()


def test_p212_speed_change_reanchors_from_mpv_and_uses_fast_sync():
    _app()

    class Controller:
        running = True

        def __init__(self):
            self.speed = 1.0

        def get_property(self, name, default=None):
            return {"time-pos": 7.25, "speed": self.speed}.get(name, default)

        def set_speed(self, value):
            self.speed = float(value)

    canvas = MpvCanvas()
    canvas.controller = Controller()
    canvas.set_speed(8.0)

    assert canvas._base_time == 7.25
    assert canvas._playback_rate == 8.0
    assert canvas._sync_timer.interval() == 50
    canvas.controller = None
    canvas.deleteLater()


def test_p212_space_at_eof_seeks_zero_and_replays(monkeypatch):
    _app()
    page = SubtitleStudioPage()

    class Controller:
        running = True

    page.video.controller = Controller()
    page.video._duration = 18.0
    page.video._eof_reached = True
    calls = []
    monkeypatch.setattr(page.video, "seek", lambda value, accurate=True: calls.append(("seek", value, accurate)))
    monkeypatch.setattr(page.video, "set_paused", lambda value: calls.append(("pause", value)))

    page._toggle_playback()

    assert calls == [("seek", 0.0, True), ("pause", False)]
    page.video.controller = None
    page.close_page()
    page.deleteLater()


def test_p212_ruler_and_middle_drag_pan_without_seeking():
    _app()
    timeline = WaveformTimeline()
    timeline.resize(1000, 300)
    timeline.set_project(
        SubtitleProject(media=StudioMedia(path="D:/video.mp4", duration_ms=120_000))
    )
    timeline.set_visible_window(30_000, 20_000)
    timeline.show()
    seeks = []
    timeline.seek_requested.connect(seeks.append)

    QTest.mousePress(timeline, Qt.MouseButton.LeftButton, pos=QPoint(700, 12))
    QTest.mouseMove(timeline, QPoint(600, 12))
    QTest.mouseRelease(timeline, Qt.MouseButton.LeftButton, pos=QPoint(600, 12))
    after_ruler = timeline.visible_start_ms
    assert after_ruler > 30_000

    QTest.mousePress(timeline, Qt.MouseButton.MiddleButton, pos=QPoint(700, 100))
    QTest.mouseMove(timeline, QPoint(780, 100))
    QTest.mouseRelease(timeline, Qt.MouseButton.MiddleButton, pos=QPoint(780, 100))
    assert timeline.visible_start_ms < after_ruler
    assert seeks == []
    timeline.deleteLater()
