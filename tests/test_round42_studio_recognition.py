"""四十二轮守护：Studio 识别五项——方案/词库/后台化/API 卡死/MAI 探测 404。

背景（用户实录）：
- 在线 API 识别"一直卡住"= _start_run 预检 QMessageBox 盖在识别弹窗下的隐形模态卡死，
  且异步 singleShot 启动让调用方拿不到失败结果；
- 词库勾选后摘要永远"未选择词库"= item flags 缺 ItemIsSelectable，activated 永不发射
  （offscreen 探针实证：视图自动勾选但 activated=[]）；
- MAI 测试连接 404 = models_url 拿完整转写端点拼 /v1/models；
- 识别转后台：dispatch 关弹窗，状态进左侧字幕列表芯片。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from twobyteasr.llm_config import models_url
from twobyteasr.studio_project import StudioCue, StudioMedia
from twobyteasr.studio_ui import SubtitleStudioPage


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


def _page(monkeypatch, tmp_path) -> SubtitleStudioPage:
    app = _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    page = SubtitleStudioPage()
    page._create_blank_studio()
    page.project.media = StudioMedia(
        path=str(tmp_path / "fixture.mp4"), duration_ms=60_000, width=1920, height=1080,
    )
    page.project.cues = [StudioCue("cue-old", 0, 4_000, "旧正式字幕", style_id="default")]
    page._media_ingest_state = "READY"
    page._empty_playback_state = False
    return page


def _open_sheet(page, tmp_path) -> dict:
    media = tmp_path / "recognition.flv"
    media.write_bytes(b"fixture")
    page.project.media.path = str(media)
    page.project.glossary_ids = ["洛克王国世界", "全局记忆"]
    page.project_path = tmp_path / "recognition.2byteproj"
    page._open_recognition_sheet()
    return page._recognition_controls


# ---------------------------------------------------------------- models_url


@pytest.mark.parametrize(
    ("base", "expected"),
    [
        # 用户实录的 404：完整转写端点被直接拼 /v1/models。
        (
            "https://openrouter.ai/api/v1/audio/transcriptions",
            "https://openrouter.ai/api/v1/models",
        ),
        ("https://api.groq.com/openai/v1/audio/transcriptions", "https://api.groq.com/openai/v1/models"),
        ("https://api.openai.com/v1/audio/transcriptions", "https://api.openai.com/v1/models"),
        # dashscope filetrans 工作台域名（奇异 /transcription 单数后缀）。
        (
            "https://llm-v4zdjopess7u3ohb.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/transcription",
            "https://llm-v4zdjopess7u3ohb.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/v1/models",
        ),
        # 原有行为不回归：挂载点直接 +/models，裸域名 +/v1/models。
        ("https://api.deepseek.com/v1", "https://api.deepseek.com/v1/models"),
        ("https://api.deepseek.com", "https://api.deepseek.com/v1/models"),
        ("https://xx/gemini/openai", "https://xx/gemini/openai/models"),
        ("https://api.example.com/v1/chat/completions", "https://api.example.com/v1/models"),
    ],
)
def test_models_url_strips_endpoint_suffixes(base, expected):
    assert models_url(base) == expected


# ---------------------------------------------------------------- 词库勾选


def test_recognition_glossary_click_updates_summary(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    controls = _open_sheet(page, tmp_path)
    combo = controls["glossaries"]
    model = combo.model()
    combo.showPopup()
    view = combo.view()
    rect = view.visualRect(model.index(0, 0))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    _app().processEvents()
    assert model.item(0).checkState() == Qt.CheckState.Checked
    summary = next(
        (
            label
            for label in page._recognition_sheet.findChildren(QLabel)
            if label.text().startswith(("已选", "未选择词库"))
        ),
        None,
    )
    assert summary is not None and summary.text().startswith("已选 1 个词库"), summary.text()
    # 再次点击=取消勾选，摘要回落。
    combo.showPopup()
    rect = view.visualRect(model.index(0, 0))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, rect.center())
    _app().processEvents()
    assert model.item(0).checkState() == Qt.CheckState.Unchecked
    assert summary.text() == "未选择词库"
    page.close_page()


# ---------------------------------------------------------------- 方案与模型


def test_recognition_plan_options_match_home_and_apply_api(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    controls = _open_sheet(page, tmp_path)
    plan = controls["plan"]
    keys = {plan.itemData(i) for i in range(plan.count())}
    assert {"quality", "speed", "low_memory", "transcribe_only", "api", "custom", "home"} <= keys
    # API 转写方案：api/off/api（三十三轮语义）。
    plan.setCurrentIndex(plan.findData("api"))
    _app().processEvents()
    assert controls["primary"].currentData() == "api"
    assert controls["timeline"].currentData() == "off"
    assert controls["review"].currentData() == "api"
    page.close_page()


def test_recognition_sheet_has_role_picker_buttons(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QPushButton

    page = _page(monkeypatch, tmp_path)
    _open_sheet(page, tmp_path)
    advanced = page._recognition_controls["advanced"]
    buttons = [b for b in advanced.findChildren(QPushButton) if b.text() == "选择…"]
    assert len(buttons) == 3
    page.close_page()


# ---------------------------------------------------------------- 后台化


def test_recognition_dispatch_closes_sheet_and_starts_chip(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    controls = _open_sheet(page, tmp_path)
    emitted = []
    page.recognition_requested.connect(
        lambda action, media, project: emitted.append((action, media, project))
    )
    # 快速分析：无需确认替换。
    controls["start"].click()
    _app().processEvents()
    assert emitted and emitted[0][0] == "start_analysis"
    # 状态进左侧字幕列表芯片：可见、运行中、取消按钮可见。
    assert page._recognition_running is True
    assert page.recognition_chip.isVisibleTo(page.recognition_chip.parentWidget())
    assert page.recognition_chip_label.text().startswith("识别中")
    assert page.recognition_cancel_button.isVisibleTo(page.recognition_chip)
    options = page.recognition_request_options()
    assert options["purpose"] == "analysis"
    assert options["enabled_glossary_ids"] == []
    # 分析用途不记录替换基线。
    assert page._recognition_replace_baseline_ids is None
    page.close_page()


def test_recognition_fail_shows_reason_on_chip(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    _open_sheet(page, tmp_path)
    page._recognition_running = True
    page.fail_recognition_runtime("API Key 未配置")
    assert page._recognition_running is False
    assert page.recognition_chip_label.text() == "识别未完成 · API Key 未配置"
    assert not page.recognition_cancel_button.isVisibleTo(page.recognition_chip)
    page.close_page()


# ---------------------------------------------------------------- 完成语义


def test_final_cue_delta_replaces_baseline_for_final_purpose(monkeypatch, tmp_path):
    page = _page(monkeypatch, tmp_path)
    media = tmp_path / "recognition.flv"
    media.write_bytes(b"fixture")
    page.project.media.path = str(media)
    page.project_path = tmp_path / "recognition.2byteproj"
    page._open_recognition_sheet()
    # 模拟 dispatch(start_final) 的基线记录：旧正式字幕整组让位。
    page._recognition_replace_baseline_ids = {cue.id for cue in page.project.cues}
    payload = {
        "source_path": str(media),
        "manifest_key": "k",
        "state": "final",
        "replacement_mapping": {},
        "cues": [
            {"id": "new-1", "start_ms": 0, "end_ms": 2_000, "text": "识别结果一", "speaker_id": "S00"},
            {"id": "new-2", "start_ms": 2_100, "end_ms": 4_000, "text": "识别结果二", "speaker_id": "S00"},
        ],
    }
    page.apply_recognition_cue_delta(payload)
    cue_ids = [cue.id for cue in page.project.cues]
    assert cue_ids == ["new-1", "new-2"]
    # 基线一次性消费：后续 final delta 不再移除新内容。
    assert page._recognition_replace_baseline_ids is None
    page.close_page()


# ---------------------------------------------------------------- P4：启动失败落芯片


def test_studio_recognition_start_failure_lands_on_chip(monkeypatch, tmp_path):
    """_start_run 早退（如 API 缺 Key）→ 原因必须落到字幕列表芯片，而不是
    留下一张计时器还在走的死弹窗（用户实录"在线API识别一直卡住"）。"""
    _app()
    import subtitle_core as legacy
    from twobyteasr.ui import MainWindow

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    media = tmp_path / "m.flv"
    media.write_bytes(b"x")
    project_path = tmp_path / "p.2byteproj"
    project_path.write_text("{}", encoding="utf-8")
    win = MainWindow([], legacy, object(), None)
    try:
        win.studio_page._create_blank_studio()
        win.studio_page.project.media.path = str(media)
        win.studio_page.project_path = project_path
        monkeypatch.setattr(win.studio_page, "save", lambda: None)
        monkeypatch.setattr(
            win.studio_page,
            "recognition_request_options",
            lambda: {
                "recognition_plan": "api",
                "models": {"primary": "api", "timeline": "off", "review": "api"},
                "enabled_glossary_ids": [],
                "replace_policy": "replace_cues",
            },
        )

        def _fake_start_run():
            # 模拟 _start_run 的早退：占用后释放，原因留在 _run_block_reason。
            win._run_in_progress = True
            win._run_block_reason = "识别后端未保存：请填写 ASR API Key"
            win._run_in_progress = False

        monkeypatch.setattr(win, "_start_run", _fake_start_run)
        win._handle_studio_recognition_request("start_final", str(media), str(project_path))
        _app().processEvents()
        assert win._studio_recognition_context is not None
        # 主页方案下拉应已切到 API 转写（Studio 选项接管主页状态）。
        assert win.recognition_mode_combo.currentData() == "api"
        assert win.primary_asr_backend.currentData() == "api"
        assert (
            win.studio_page.recognition_chip_label.text()
            == "识别未完成 · 识别后端未保存：请填写 ASR API Key"
        )
        assert win.studio_page._recognition_running is False
    finally:
        win.deleteLater()
        _app().processEvents()

