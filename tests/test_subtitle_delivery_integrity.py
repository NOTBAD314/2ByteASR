"""Verify the files a user can actually import, including individual row identity."""
import json

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.caption_style.bilingual_layout import project_display_cues
from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
from twobyteasr.exports.recognition_subtitles import export_recognition_subtitles
from twobyteasr.exports.subtitle_formats_extra import parse_jianying
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
from twobyteasr.projects.subtitle_import import read_subtitles


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def dialogue(mode="original"):
    project = SubtitleProject(
        media=StudioMedia("Interview [2] #1 & '音'.mp4", duration_ms=6000, width=1280, height=720),
        speakers=[StudioSpeaker("S00", "嘉賓"), StudioSpeaker("S01", "來賓")],
        cues=[StudioCue("one", 100, 1300, "Hello", speaker_id="S00"),
              StudioCue("two", 1500, 2500, "Goodbye", speaker_id="S01"),
              StudioCue("three", 2600, 3500, "Untranslated", speaker_id="S00")],
        generation_metadata={"language": {"code": "en"}, "translations": {"one": "你好", "two": "再見"}},
        studio_state={"bilingual": {"mode": mode, "order": "translation_first"}})
    project.validate()
    return project


def test_home_translation_fallback_imports_as_the_original_language(tmp_path):
    project = dialogue("translation")
    displayed = [c.text for c in project_display_cues(project)]
    saved = save_project(project, tmp_path / "訪談.2byteproj")
    outputs = export_recognition_subtitles(saved, {"home_export_format": "both"})
    files = {a.format: a.path for a in outputs}
    assert files["txt"].read_text("utf8").splitlines() == displayed
    rows = read_subtitles(files["srt"]).rows
    assert [r.text for r in rows] == displayed == ["你好", "再見", "Untranslated"]
    assert [(r.speaker, r.role) for r in rows] == [
        ("S00", "translation"), ("S01", "translation"), ("S00", "original")]
    assert rows[2].language == "en" and rows[0].language.startswith("zh")


@pytest.mark.parametrize("hidden,expected", [
    ("translation", ("Hello", "original", "en")),
    ("S00", ("你好", "translation", "zh")),
])
def test_bilingual_export_labels_only_the_actually_visible_layer(tmp_path, hidden, expected):
    project = dialogue("bilingual")
    project.studio_state["subtitle_track_visibility"] = {hidden: False}
    artifact, = export_subtitle_artifacts(project, tmp_path, "雙語", SubtitleExportOptions())
    first = read_subtitles(artifact.path).rows[0]
    assert (first.text, first.role, first.language.split("-")[0]) == expected


def test_jianying_namesakes_stay_on_distinct_tracks_like_labeled_txt(tmp_path):
    project = dialogue()
    project.speakers[1].name = project.speakers[0].name
    options = SubtitleExportOptions(frozenset({"jianying", "txt"}), label_combined_txt=True)
    files = {a.format: a.path for a in export_subtitle_artifacts(project, tmp_path, "同名", options)}
    labels = [line.split("：", 1)[0] for line in files["txt"].read_text("utf8").splitlines()]
    assert labels[0] != labels[1]
    rows = sorted(parse_jianying(files["jianying"].read_text("utf8")), key=lambda row: row.start_ms)
    assert [row.text for row in rows] == [c.text for c in project.cues]
    assert [row.track for row in rows] == labels


def test_jianying_overlap_lane_cannot_reuse_another_speakers_name(tmp_path):
    project = dialogue()
    project.speakers[1].name = "嘉賓 2"
    project.cues[2].start_ms = 900
    options = SubtitleExportOptions(frozenset({"jianying"}))
    artifact, = export_subtitle_artifacts(project, tmp_path, "重疊", options)
    tracks = json.loads(artifact.path.read_text("utf8"))["tracks"]
    assert len({t["name"] for t in tracks}) == len(tracks) == 3
    assert {t["name"] for t in tracks} >= {"嘉賓", "嘉賓 2"}


def test_long_but_legal_names_can_stage_both_subtitle_files(tmp_path):
    # Longest final component, including .srt.2byte.json, still fits 255.
    stem = "A" * 239
    options = SubtitleExportOptions(frozenset({"srt", "txt"}))
    outputs = export_subtitle_artifacts(dialogue(), tmp_path, stem, options)
    assert {a.path.name for a in outputs} == {stem + ".srt", stem + ".txt"}
    assert [row.text for row in read_subtitles(tmp_path / (stem + ".srt")).rows] == [
        "Hello", "Goodbye", "Untranslated"]


def test_no_visible_cues_have_no_phantom_txt_row(tmp_path):
    project = dialogue()
    for cue in project.cues:
        cue.transform["hidden"] = True
    assert project.visible_cues() == []
    options = SubtitleExportOptions(frozenset({"srt", "txt"}))
    outputs = export_subtitle_artifacts(project, tmp_path, "空", options)
    assert len(outputs) == 2
    assert all(a.cue_count == 0 and a.path.read_bytes() == b"" for a in outputs)
