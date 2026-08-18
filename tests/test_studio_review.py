import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from twobyteasr.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
from twobyteasr.studio_review import analyze_review_risks
from twobyteasr.studio_ui import SubtitleStudioPage


def _app():
    return QApplication.instance() or QApplication([])


def test_review_risk_combines_timing_readability_confidence_and_disagreement():
    project = SubtitleProject(
        media=StudioMedia(path="D:/review.mp4", duration_ms=10_000),
        cues=[
            StudioCue("high", 0, 300, "这是一条在极短时间里根本读不完的字幕", evidence_refs=["e:1"]),
            StudioCue("safe", 2000, 4000, "正常字幕", evidence_refs=["e:2"]),
        ],
        asr_evidence={
            "e:1": {"moss_text": "天平", "qwen_asr_text": "甜品", "confidence": 0.31},
            "e:2": {"moss_text": "正常字幕", "qwen_asr_text": "正常字幕", "confidence": 0.97},
        },
    )

    risks = analyze_review_risks(project)

    assert risks["high"].level == "high"
    assert "多模型文本不一致" in risks["high"].reasons
    assert any(reason.startswith("低置信度") for reason in risks["high"].reasons)
    assert risks["safe"].level == "confident"


def test_priority_review_confirmation_advances_and_persists_state(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / "review.mp4"), duration_ms=10_000),
        cues=[
            StudioCue("a", 0, 250, "第一条非常快的字幕"),
            StudioCue("b", 1000, 1250, "第二条非常快的字幕"),
            StudioCue("c", 3000, 5000, "正常"),
        ],
    )
    path = save_project(project, tmp_path / "review.2byteproj")
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)
    page._activate_filter("priority")

    assert page.cue_model.rowCount() == 2
    assert page.cue_model.data(page.cue_model.index(0, 4)) == "高风险"
    page.select_cue("a")
    page._confirm_current_review()

    assert page.project.studio_state["cue_statuses"]["a"] == "done"
    assert "a" in page.project.studio_state["review_confirmations"]
    assert page.cue_model.rowCount() == 1
    assert page.selected_cue_id == "b"
    page.close_page()
    page.deleteLater()


def test_priority_review_orders_highest_score_first(tmp_path, monkeypatch):
    _app()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    project = SubtitleProject(
        media=StudioMedia(path=str(tmp_path / "review.mp4"), duration_ms=10_000),
        cues=[
            StudioCue("suggested", 0, 500, "普通偏快字幕"),
            StudioCue("high", 1200, 1300, "这是一条极短且完全读不完的高风险字幕"),
        ],
    )
    path = save_project(project, tmp_path / "review-order.2byteproj")
    page = SubtitleStudioPage()
    monkeypatch.setattr(page.video, "load", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(page, "_generate_waveform", lambda *_args, **_kwargs: None)
    page.open_project(path)
    page._activate_filter("priority")

    assert page.cue_model.cue_at(0).id == "high"
    page.select_cue("high")
    assert page.review_risk_label.text().startswith("高风险")
    page.close_page()
    page.deleteLater()
