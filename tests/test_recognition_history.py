from __future__ import annotations

import json
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from twobyteasr.recognition_history import (  # noqa: E402
    RecognitionHistoryPage,
    RecognitionHistoryDetail,
    load_recognition_records,
    parse_recognition_report,
    redact_report_payload,
)


def _app():
    return QApplication.instance() or QApplication([])


def _report_payload():
    return {
        "schema_version": 1,
        "status": "success",
        "started_at": "2026-08-14T10:00:00+08:00",
        "finished_at": "2026-08-14T10:00:42+08:00",
        "media": {"name": "我的世界_01.mp4", "path": "D:/media/我的世界_01.mp4"},
        "settings": {
            "models": {
                "primary_asr_backend": "moss",
                "firered_asr_backend": "local",
                "qwen_asr_backend": "local",
                "group_model": "deepseek-v4-pro",
                "group_base_url": "https://api.deepseek.com",
            },
            "switches": {"use_ai_grouping": True},
            "content_profile": {
                "enabled_glossary_ids": ["minecraft", "creator-a", "common"],
                "domain_terms": True,
            },
        },
        "cache": {"hits": ["audio"], "writes": ["final"]},
        "stages": [
            {"index": 1, "label": "MOSS 全局转写", "status": "completed", "elapsed_seconds": 24.2},
            {"index": 2, "label": "FireRed 时间轴", "status": "completed", "elapsed_seconds": 8.1},
        ],
        "events": [],
        "review_items": [],
        "result": {
            "elapsed_seconds": 42.6,
            "cue_count": 128,
            "outputs": {"srt": "D:/media/我的世界_01.srt"},
        },
    }


def test_history_reads_existing_report_summary(tmp_path):
    path = tmp_path / "我的世界_01_字幕任务报告.json"
    path.write_text(json.dumps(_report_payload(), ensure_ascii=False), encoding="utf-8")
    record = parse_recognition_report(path)
    assert record.media_name == "我的世界_01.mp4"
    assert record.elapsed_seconds == 42.6
    assert (record.primary_model, record.timeline_model, record.review_model) == (
        "MOSS",
        "FireRed",
        "Qwen3-ASR",
    )
    assert record.ai_model == "deepseek-v4-pro"
    assert record.glossary_count == 3
    assert record.status_label == "完成"
    assert not record.has_anomaly


def test_success_with_review_and_info_remains_completed(tmp_path):
    payload = _report_payload()
    payload["review_items"] = [
        *(
            {"severity": "review", "category": "多模型争议", "message": f"复核 {index}"}
            for index in range(8)
        ),
        *(
            {"severity": "info", "category": "Qwen骨架缺口", "message": f"信息 {index}"}
            for index in range(4)
        ),
    ]
    payload["review_severity_counts"] = {
        "error": 0,
        "warning": 0,
        "review": 8,
        "info": 4,
        "debug": 0,
    }
    path = tmp_path / "排球卡车2_字幕任务报告.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    record = parse_recognition_report(path)

    assert record.status_label == "完成"
    assert record.review_count == 8
    assert record.anomaly_count == 0
    assert not record.has_anomaly
    assert record.problems == ()


def test_warning_severity_drives_history_anomaly_semantics(tmp_path):
    payload = _report_payload()
    payload["review_items"] = [
        {"severity": "warning", "category": "校对回退", "message": "一批校对回退"},
        {"severity": "review", "category": "多模型争议", "message": "可人工复核"},
    ]
    path = tmp_path / "warning_字幕任务报告.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    record = parse_recognition_report(path)

    assert record.status_label == "警告"
    assert record.anomaly_count == 1
    assert record.review_count == 1
    assert record.has_anomaly


def test_history_redacts_nested_credentials_and_secret_values():
    redacted = redact_report_payload(
        {
            "api_key": "sk-super-secret-1234567890",
            "headers": {"Authorization": "Bearer abcdefghijklmnop"},
            "safe": {"token_count": 42, "url": "https://example.com"},
            "message": "request used sk-hidden-value-1234567890",
        }
    )
    rendered = json.dumps(redacted, ensure_ascii=False)
    assert "super-secret" not in rendered
    assert "abcdefghijklmnop" not in rendered
    assert "hidden-value" not in rendered
    assert redacted["safe"]["token_count"] == 42
    assert redacted["safe"]["url"] == "https://example.com"


def test_history_page_uses_exact_management_navigation(tmp_path):
    _app()
    path = tmp_path / "sample_字幕任务报告.json"
    path.write_text(json.dumps(_report_payload(), ensure_ascii=False), encoding="utf-8")
    page = RecognitionHistoryPage(tmp_path)
    assert len(page.records) == 1
    from twobyteasr.ui_navigation import WorkspaceNavigation

    navigation = page.findChild(WorkspaceNavigation)
    assert [button.text() for button in navigation.buttons.values()] == [
        "返回字幕识别",
        "模型工坊",
        "术语库",
        "识别记录",
    ]
    assert "设置" not in [button.text() for button in navigation.buttons.values()]
    page.deleteLater()


def test_history_loader_skips_bad_json_without_hiding_good_records(tmp_path):
    (tmp_path / "good_字幕任务报告.json").write_text(
        json.dumps(_report_payload(), ensure_ascii=False), encoding="utf-8"
    )
    (tmp_path / "bad_字幕任务报告.json").write_text("{bad", encoding="utf-8")
    records, errors = load_recognition_records(tmp_path)
    assert len(records) == 1
    assert len(errors) == 1


def test_history_loader_reuses_cached_summary_until_file_signature_changes(
    tmp_path, monkeypatch
):
    path = tmp_path / "sample_字幕任务报告.json"
    path.write_text(json.dumps(_report_payload(), ensure_ascii=False), encoding="utf-8")
    cache = {}

    from twobyteasr import recognition_history

    original = recognition_history.parse_recognition_report
    parsed_paths = []

    def counted_parse(report_path):
        parsed_paths.append(Path(report_path))
        return original(report_path)

    monkeypatch.setattr(recognition_history, "parse_recognition_report", counted_parse)
    first, _ = load_recognition_records(tmp_path, cache=cache)
    second, _ = load_recognition_records(tmp_path, cache=cache)

    assert len(parsed_paths) == 1
    assert second[0] is first[0]

    changed = _report_payload()
    changed["media"]["name"] = "我的世界_02_changed.mp4"
    path.write_text(json.dumps(changed, ensure_ascii=False), encoding="utf-8")
    third, _ = load_recognition_records(tmp_path, cache=cache)

    assert len(parsed_paths) == 2
    assert third[0].media_name == "我的世界_02_changed.mp4"


def test_history_page_reuses_existing_cards_and_only_adds_changed_report(tmp_path):
    _app()
    first_path = tmp_path / "first_字幕任务报告.json"
    first_path.write_text(
        json.dumps(_report_payload(), ensure_ascii=False),
        encoding="utf-8",
    )
    page = RecognitionHistoryPage(tmp_path)
    first_card = page._cards[0]

    page.refresh()
    assert page._cards == [first_card]

    second_payload = _report_payload()
    second_payload["finished_at"] = "2026-08-15T10:00:42+08:00"
    second_payload["media"]["name"] = "新增记录.mp4"
    (tmp_path / "second_字幕任务报告.json").write_text(
        json.dumps(second_payload, ensure_ascii=False),
        encoding="utf-8",
    )
    page.refresh()

    assert len(page._cards) == 2
    assert first_card in page._cards
    assert {record.media_name for record in page.records} == {
        "我的世界_01.mp4",
        "新增记录.mp4",
    }
    page.deleteLater()


def test_history_detail_uses_product_summary_and_developer_json_view(tmp_path):
    app = _app()
    payload = _report_payload()
    payload["settings"]["models"]["qwen_asr_model"] = "Qwen/Qwen3-ASR-1.7B"
    payload["settings"]["models"]["polish_provider"] = "custom"
    payload["settings"]["models"]["polish_base_url"] = "https://api.deepseek.com"
    payload["settings"]["switches"]["dialogue_coverage_mode"] = "all_dialogue"
    payload["result"]["outputs"].update({
        "txt": "D:/private/result.txt",
        "speaker_outputs": [["S01", "D:/private/s1.srt", 60], ["S02", "D:/private/s2.srt", 68]],
    })
    payload["review_items"] = [
        {"severity": "review", "category": "多模型争议", "cue_id": index, "text": f"片段 {index}"}
        for index in range(8)
    ]
    path = tmp_path / "detail_字幕任务报告.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    detail = RecognitionHistoryDetail(parse_recognition_report(path))
    detail.resize(820, 900)
    detail.show()
    app.processEvents()

    labels = "\n".join(label.text() for label in detail.findChildren(QLabel))
    assert "MOSS-Transcribe-Diarize" in labels
    assert "FireRedASR2-AED" in labels
    assert "Qwen3-ASR 1.7B" in labels
    assert "DeepSeek · deepseek-v4-pro" in labels
    assert "多模型争议\n8 条" in labels
    assert "分轨 SRT · 2" in labels
    assert "D:/private" not in labels
    assert detail.stage_table.cellWidget(0, 1).findChild(QLabel).text() == "完成"

    detail.raw_button.click()
    app.processEvents()
    assert detail.raw_view.isVisible()
    assert detail.copy_button.isVisible()
    assert detail.raw_view.lineWrapMode() == detail.raw_view.LineWrapMode.NoWrap
    detail.copy_button.click()
    assert QApplication.clipboard().text() == detail.raw_text
    detail.raw_button.click()
    assert detail.raw_view.isHidden()
    detail.close()
    detail.deleteLater()


def test_history_stage_table_fits_eleven_rows_without_nested_scroll(tmp_path):
    app = _app()
    payload = _report_payload()
    payload["stages"] = [
        {
            "index": index + 1,
            "label": f"阶段 {index + 1}",
            "status": "completed",
            "elapsed_seconds": index + 0.5,
        }
        for index in range(11)
    ]
    path = tmp_path / "eleven_stages_字幕任务报告.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    detail = RecognitionHistoryDetail(parse_recognition_report(path))
    detail.resize(820, 900)
    detail.show()
    app.processEvents()

    table = detail.stage_table
    required_height = (
        table.horizontalHeader().height()
        + sum(table.rowHeight(row) for row in range(table.rowCount()))
        + table.frameWidth() * 2
    )
    assert table.rowCount() == 11
    assert table.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    assert table.height() >= required_height
    assert not table.verticalScrollBar().isVisible()
    detail.close()
    detail.deleteLater()
