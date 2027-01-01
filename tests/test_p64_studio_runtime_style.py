from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QPushButton

from twobyteasr.providers.ai_providers import AntigravityCLIProvider
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.design.color_picker import ColorPickerWidget
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.acceptance.p64_runtime_audit import parse_matrix_sizes
from twobyteasr.projects.studio_project import (
    StudioMedia,
    SubtitleProject,
    SubtitleStyle,
    create_studio_outputs,
    load_project,
    save_project,
)
from twobyteasr.studio.studio_ui import FillEditorDialog, SubtitleStudioPage
from twobyteasr.caption_style.style_presets import StylePresetStore
from twobyteasr.caption_style.style_recipe import ASSRecipe, StyleRecipeValidationError
from twobyteasr.design.theme_manager import apply_application_theme
from twobyteasr.app.ui import AI_SERVICE_SPECS, EndpointEditor, ProviderConnectionTester
from twobyteasr.design.ui_theme import THEMES


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_required_services_protocols_and_endpoint_theme_contract():
    app = _app()
    required = {
        "deepseek", "openai", "gemini", "antigravity",
        "grok_account", "xai", "custom",
    }
    assert required <= set(AI_SERVICE_SPECS)
    editor = EndpointEditor("AI 服务", "#5B8E63", "polish", {"models": {}})
    assert {editor.service.itemData(i) for i in range(editor.service.count())} >= required
    assert [editor.protocol.itemData(i) for i in range(editor.protocol.count())] == [
        "auto", "responses", "anthropic_messages", "gemini_native",
        "chat_completions", "openai_compatible_chat",
    ]
    # A theme preview must not change the metrics of unrelated panel tests.
    sheet_before, palette_before, font_before = app.styleSheet(), app.palette(), app.font()
    from twobyteasr.design.theme_manager import theme_key
    key_before = theme_key()
    window_sheet = getattr(app, "_theme_window_qss", "")
    applied_key = getattr(app, "_applied_theme_key", None)
    style = app.style().objectName()
    fusion = getattr(app, "_theme_fusion_installed", False)
    try:
        sheets = []
        for key, theme in THEMES.items():
            apply_application_theme(app=app, key=key)
            editor.refresh_theme_palette()
            sheet = editor.styleSheet()
            sheets.append(sheet)
            assert theme.surface in sheet
            assert theme.surface_input in sheet
            assert theme.text in sheet
        assert len(set(sheets)) == len(THEMES)
    finally:
        apply_application_theme(app, key_before)
        # The window polish filter applies this stylesheet to future roots.
        app._theme_window_qss = window_sheet
        app._applied_theme_key = applied_key
        if style and app.style().objectName() != style:
            app.setStyle(style)
        app._theme_fusion_installed = fusion
        app.setStyleSheet(sheet_before)
        app.setPalette(palette_before)
        app.setFont(font_before)
        editor.deleteLater()


def test_cli_detection_merges_models_and_preserves_explicit_selection(monkeypatch):
    _app()
    editor = EndpointEditor("AI 服务", "#5B8E63", "polish", {"models": {}})
    editor.service.setCurrentIndex(editor.service.findData("antigravity"))
    editor.model.setCurrentText("gemini-3.7-flash")
    editor._tester = SimpleNamespace(models=("gemini-2.5-pro", "gemini-2.5-flash"))

    editor._detect_finished(True, "OAuth Session 可用")

    assert [editor.model.itemText(i) for i in range(editor.model.count())] == [
        "gemini-3.7-flash", "gemini-2.5-pro", "gemini-2.5-flash",
    ]
    assert editor.model.currentText() == "gemini-3.7-flash"

    editor.model.setCurrentText("gemini-2.5-flash")
    editor._detect_finished(True, "OAuth Session 可用")
    assert editor.model.currentText() == "gemini-2.5-flash"

    editor._tester = SimpleNamespace(models=())
    editor._detect_finished(False, "CLI 已安装，尚未登录")
    assert editor.model.currentText() == "gemini-2.5-flash"
    editor.deleteLater()


def test_provider_connection_tester_retains_validated_models(monkeypatch):
    status = SimpleNamespace(
        available=True,
        authenticated=True,
        message="OAuth Session 可用",
        models=("model-a-2", "model-b-3"),
    )
    provider = SimpleNamespace(validate=lambda **_kwargs: status)
    monkeypatch.setattr("twobyteasr.providers.endpoint_editor_ui.provider_for_stage", lambda *_args: provider)
    tester = ProviderConnectionTester({"models": {}}, "polish")

    tester.run()

    assert tester.models == status.models


def test_antigravity_model_parser_accepts_tab_separated_display_names():
    output = """Fetching available models...
gemini-3.7-flash-high\tGemini 3.7 Flash (High)
claude-sonnet-4-6\tClaude Sonnet 4.6 (Thinking)
gpt-oss-120b-medium\tGPT-OSS 120B (Medium)
"""

    assert AntigravityCLIProvider._parse_models(output) == (
        "gemini-3.7-flash-high",
        "claude-sonnet-4-6",
        "gpt-oss-120b-medium",
    )


def test_color_picker_square_and_gradient_controls_above_picker():
    app = _app()
    picker = ColorPickerWidget()
    assert picker.sv_square.hasHeightForWidth()
    assert picker.sv_square.heightForWidth(360) == 360
    assert picker.sv_square.minimumWidth() == picker.sv_square.minimumHeight() == 300
    picker.set_color(QColor("#34A853"))
    assert picker.color().name().upper() == "#34A853"

    dialog = FillEditorDialog({
        "type": "linear-gradient",
        "stops": [
            {"position": 0.0, "color": "#FFFFE45E"},
            {"position": 1.0, "color": "#FF20D9FF"},
        ],
        "angle": 30,
    })
    dialog.show()
    app.processEvents()
    # 2026-11-03 plan B: preview + gradient card on the left, picker on the right.
    card = dialog._gradient_card
    assert card.mapTo(dialog, card.rect().topRight()).x() < dialog.picker.mapTo(dialog, dialog.picker.rect().topLeft()).x()
    assert dialog.preview.mapTo(dialog, dialog.preview.rect().bottomLeft()).y() < card.mapTo(dialog, card.rect().topLeft()).y()
    assert dialog.width() >= 720 and dialog.height() >= 560
    dialog.close()
    picker.deleteLater()


def test_clip_assistant_is_compact_and_candidate_actions_are_buttons():
    app = _app()
    panel = HighlightAssistantPanel()
    assert not panel.config_body.isHidden()
    assert panel.active_stage() == "settings"
    panel.resize(340, 302)
    panel.reload_candidates([
        HighlightCandidate(
            "p64", "弹幕爆点", 10_000, 40_000, 0.91,
            reason="弹幕密度上升并形成明确回应",
        )
    ])
    panel.show()
    app.processEvents()
    assert panel.active_stage() == "candidates"
    card = panel.results.itemWidget(panel.results.item(0))
    # 2026-10-24 (clip evidence ADR, Codex): 预览片段 is the primary action, 加入待生成 adds to the
    # list, 查看前后内容 opens the context; 忽略 moved into the 更多操作 menu.
    buttons = {button.text() or button.accessibleName(): button for button in card.findChildren(QPushButton)}
    assert {"预览片段", "加入待生成", "查看前后内容"} <= set(buttons)
    assert buttons["预览片段"].objectName() == "studioPrimary"
    # 查看前后内容 sits in the collapsed details: only the buttons on the card face are laid out.
    shown = [button for button in buttons.values() if button.isVisibleTo(card)]
    assert buttons["预览片段"] in shown and buttons["加入待生成"] in shown
    assert all(button.cursor().shape() == Qt.CursorShape.PointingHandCursor for button in shown)
    assert all(card.rect().contains(button.geometry()) for button in shown)
    assert panel.results.horizontalScrollBar().maximum() == 0
    assert panel.results.height() / panel.height() >= 0.55
    assert panel.bin.isHidden()
    assert panel.generate_row_host.isHidden()
    panel.close()


def test_candidate_add_updates_runtime_without_stale_analysis_result(monkeypatch, tmp_path):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    page._create_blank_studio()
    candidate = HighlightCandidate(
        "candidate-runtime", "实机候选", 1_000, 31_000, 0.88,
        reason="验证加入剪辑的正式 Runtime mutation",
    )
    sequence = sequence_of(page.project)
    sequence.clip_candidates = [candidate]
    store_sequence(page.project, sequence)
    page.highlight_panel.set_project_status(page.project, "")

    page._set_candidate_status(candidate.id, "accepted")
    app.processEvents()

    updated = sequence_of(page.project)
    assert updated.clip_candidates[0].status == "accepted"
    assert page.highlight_panel.bin.count() == 1
    page.close_page()


def test_formal_runtime_matrix_parser_is_bounded_and_deduplicated():
    assert parse_matrix_sizes("1366x768, 1600x900, 1366x768") == [
        (1366, 768), (1600, 900),
    ]
    assert parse_matrix_sizes("bad,100x100,2560x1440") == [(2560, 1440)]


def test_ass_recipe_rejects_raw_code_and_compiles_safe_override():
    recipe = ASSRecipe.from_value({
        "enabled": True,
        "tags": [
            {"name": "bord", "value": 4},
            {"name": "c", "value": "#FFE45E"},
            {"name": "fad", "values": [120, 160]},
        ],
    })
    compiled = recipe.to_override()
    assert "\\bord4" in compiled and "\\fad(120,160)" in compiled
    with pytest.raises(StyleRecipeValidationError):
        ASSRecipe.from_value({"enabled": True, "tags": [{"name": "raw", "value": "{\\p1}"}]})

    project = SubtitleProject(media=StudioMedia(path="fixture.mp4", duration_ms=1000))
    project.style_recipes["safe"] = {
        "name": "safe", "engine": "native", "ass": recipe.to_dict(),
    }
    project.cues = []
    assert "[Events]" in compile_ass(project)


def test_style_library_persists_ai_recipe_favorite_and_delete(tmp_path):
    store = StylePresetStore(tmp_path)
    style = SubtitleStyle("ai-paper", "AI · 手写纸片", font_family="KaiTi", outline_width=4)
    recipe = {
        "name": "手写纸片", "engine": "native",
        "colors": {"fill": "#FFF6E8"},
        "ass": {"enabled": True, "tags": [{"name": "bord", "value": 4}]},
    }
    store.upsert(style, recipe, source="ai")
    assert store.load_recipes()[style.id]["ass"]["enabled"] is True
    assert store.load_metadata()[style.id]["source"] == "ai"
    store.set_favorite(style.id, True)
    assert store.load_metadata()[style.id]["favorite"] is True
    store.delete(style.id)
    assert style.id not in store.load_user()


def test_zero_cue_studio_has_recognition_and_import_actions(monkeypatch, tmp_path):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    try:
        page._create_blank_studio()
        page._refresh_cue_list_summary()
        app.processEvents()
        assert not page.cue_zero_state.isHidden()
        assert page.cue_table.isHidden()
        assert page.cue_recognize_button.text() == "识别字幕"
        assert page.cue_import_subtitles_button.text() == "导入字幕或歌词"
        assert page.cue_import_subtitles_button.isEnabled()
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_formal_size_cue_table_and_tool_tabs_do_not_overflow(monkeypatch, tmp_path):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    try:
        from twobyteasr.projects.studio_project import StudioCue
        project = SubtitleProject(media=StudioMedia(path="", duration_ms=5000),
                                  cues=[StudioCue("layout", 0, 1200, "一条可见的字幕")])
        page.open_project(save_project(project, tmp_path / "layout.2byteproj"))
        page.resize(1400, 850)
        page.show()
        app.processEvents()
        assert page.cue_table.isVisible() and page.cue_model.rowCount() == 1
        page.upper_splitter.setSizes([280, 800, 320])
        app.processEvents()
        page._update_cue_table_layout()
        app.processEvents()
        assert page.video_empty_note.text().startswith("支持 MP4 / FLV")
        assert all(
            page.video_drop_zone.rect().contains(widget.geometry())
            for widget in (
                page.video_empty_icon,
                page.video_empty_label,
                page.video_empty_import,
                page.video_empty_note,
            )
        )
        assert page.cue_table.horizontalScrollBar().maximum() == 0
        assert page.cue_table.viewport().width() < 370
        assert page.cue_table.isColumnHidden(4)
        # The drawer now hides its Qt tab bar; the separate selector paints the controls.
        assert page.context_drawer.tabBar().isHidden()
        tabs = page.context_tools
        shown = [tabs.buttons[i] for i in tabs.visible_order()] + [tabs.manage_button]
        assert tabs.isVisible() and len(shown) > 1
        assert all(b.isVisible() and tabs.rect().contains(b.geometry()) for b in shown)
        for index, button in enumerate(shown):
            assert all(not button.geometry().intersects(other.geometry()) for other in shown[index + 1:])
        # CountChip.text() is the full accessible name. The painted words and
        # the separately measured count must both fit at the row's selected level.
        from PySide6.QtGui import QFontMetrics
        for chip in page.cue_filter_buttons.values():
            head, count, edge = chip.shown(chip.level)
            assert head and chip.width() >= chip.need(chip.level)
            if chip.parts()[1] not in ('0', '--'):
                assert count == chip.parts()[1]
            pill = QFontMetrics(chip._count_font(chip.font())).horizontalAdvance(count) + 18 if count else 0
            assert chip.width() - edge - pill > chip.fontMetrics().horizontalAdvance(head)
        button = page.review_entry_button
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 16
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def test_transform_overlay_is_single_non_native_child(monkeypatch, tmp_path):
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    interaction = page.position_overlay
    assert interaction._top_level_canvas is False
    assert not interaction.testAttribute(Qt.WidgetAttribute.WA_NativeWindow)
    assert not interaction.isWindow()
    assert not hasattr(page, "position_visual_overlay")
    page.close_page()
    app.processEvents()


def test_recognition_output_updates_the_same_project_without_losing_style(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    media = tmp_path / "source.flv"
    media.write_bytes(b"fixture")
    target = tmp_path / "project" / "same.2byteproj"
    original = SubtitleProject(media=StudioMedia(path=str(media), duration_ms=60_000))
    original.styles.append(SubtitleStyle("custom", "Custom", font_family="KaiTi"))
    original.studio_state["tool_tab"] = 2
    original_id = original.project_id
    save_project(original, target)
    txt = tmp_path / "result.txt"
    srt = tmp_path / "result.srt"
    txt.write_text("识别结果", encoding="utf-8")
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\n识别结果\n", encoding="utf-8")
    cue = SimpleNamespace(
        cue_id="recognized-1", start=0.0, end=1.0, text="识别结果", speaker="S00",
    )
    result = create_studio_outputs(
        media, [cue], txt_path=str(txt), srt_path=str(srt),
        target_project_path=str(target),
    )
    loaded = load_project(target)
    assert result["project"] == str(target.resolve())
    assert loaded.project_id == original_id
    assert loaded.cues[0].text == "识别结果"
    assert any(style.id == "custom" for style in loaded.styles)
    assert loaded.studio_state["tool_tab"] == 2
