import json
import os
from pathlib import Path

import pytest

from twobyteasr.ass_compiler import compile_ass, compile_txt
from twobyteasr.models import SubtitleCue
from twobyteasr.studio_project import (
    PROJECT_SCHEMA_VERSION,
    ProjectValidationError,
    StudioCue,
    StudioMedia,
    SubtitleProject,
    autosave_path,
    load_project,
    project_archive_path,
    project_backup_path,
    project_from_runtime_cues,
    recoverable_autosave,
    save_autosave,
    save_project,
    studio_data_root,
    waveform_cache_root,
    create_studio_outputs,
)


def _project() -> SubtitleProject:
    return SubtitleProject(
        media=StudioMedia(path="D:/video/game.mp4", duration_ms=12_000),
        cues=[
            StudioCue(
                id="cue-2",
                start_ms=2300,
                end_ms=4100,
                text="第二句",
                speaker_id="S02",
                original_text="第二句原稿",
                evidence_refs=["primary:2", "review:2"],
            ),
            StudioCue(
                id="cue-1",
                start_ms=100,
                end_ms=2200,
                text="第一句",
                speaker_id="S01",
                original_text="第一句原稿",
                evidence_refs=["primary:1"],
            ),
        ],
        asr_evidence={"primary:1": {"model": "moss", "text": "第一句原稿"}},
        glossary_ids=["game-main"],
        report_path="D:/video/game_字幕任务报告.json",
        original_outputs={"srt": "D:/video/game_剪映文稿.srt"},
    )


def test_project_round_trip_preserves_source_of_truth_fields(tmp_path):
    project = _project()
    path = save_project(project, tmp_path / "game")

    assert path.suffix == ".2byteproj"
    loaded = load_project(path)
    assert loaded.schema_version == PROJECT_SCHEMA_VERSION
    assert loaded.cues[0].original_text == "第二句原稿"
    assert loaded.cues[0].evidence_refs == ["primary:2", "review:2"]
    assert loaded.original_outputs["srt"].endswith("_剪映文稿.srt")
    assert loaded.report_path.endswith("_字幕任务报告.json")


def test_save_keeps_previous_valid_project_as_backup(tmp_path):
    project = _project()
    path = save_project(project, tmp_path / "game.2byteproj")
    first_payload = json.loads(path.read_text(encoding="utf-8"))
    project.cues[0].text = "人工修改"

    save_project(project, path)

    backup_payload = json.loads(project_backup_path(path).read_text(encoding="utf-8"))
    assert backup_payload == first_payload
    assert load_project(path).cues[0].text == "人工修改"


def test_autosave_and_waveform_paths_are_isolated_from_stable_settings(tmp_path):
    project = _project()
    project_path = save_project(project, tmp_path / "project" / "game.2byteproj")
    autosaved = save_autosave(project, project_path, base=tmp_path / "local")

    expected_root = tmp_path / "local" / "2ByteASR" / "SubtitleStudioPreview"
    assert studio_data_root(tmp_path / "local") == expected_root
    assert autosaved == autosave_path(project, project_path, base=tmp_path / "local")
    assert waveform_cache_root(tmp_path / "local") == expected_root / "waveform-cache"
    assert "2byteasr_settings.json" not in str(autosaved)


def test_newer_autosave_is_reported_for_crash_recovery(tmp_path):
    project = _project()
    project_path = save_project(project, tmp_path / "game.2byteproj")
    autosaved = save_autosave(project, project_path, base=tmp_path / "local")
    newer = project_path.stat().st_mtime_ns + 2_000_000_000
    os.utime(autosaved, ns=(newer, newer))

    assert recoverable_autosave(project_path, base=tmp_path / "local") == autosaved


def test_invalid_cue_timing_and_unknown_schema_fail_closed():
    project = _project()
    project.cues[0].end_ms = project.cues[0].start_ms
    with pytest.raises(ProjectValidationError, match="invalid timing"):
        project.to_dict()

    payload = _project().to_dict()
    payload["schema_version"] = 999
    with pytest.raises(ProjectValidationError, match="unsupported"):
        SubtitleProject.from_dict(payload)


def test_runtime_conversion_preserves_original_asr_text_and_output_paths(tmp_path):
    media = tmp_path / "input.mp4"
    project = project_from_runtime_cues(
        media,
        [SubtitleCue(7, 1.25, 2.75, "原始识别", speaker="S03")],
        original_outputs={"srt": str(tmp_path / "input.srt")},
    )

    assert project.cues[0].id == "7"
    assert (project.cues[0].start_ms, project.cues[0].end_ms) == (1250, 2750)
    assert project.cues[0].original_text == "原始识别"
    assert project.speakers[0].id == "S03"


def test_ass_compiler_is_deterministic_sorted_and_escapes_override_injection():
    project = _project()
    project.cues[0].text = "文本{\\pos(1,1)}\n下一行"

    first = compile_ass(project)
    second = compile_ass(project)

    assert first == second
    assert first.index("第一句") < first.index("文本")
    assert "｛\\\\pos(1,1)｝\\N下一行" in first
    assert "PlayResX: 1920" in first
    assert "Style: default,Microsoft YaHei UI,52" in first
    assert compile_txt(project) == "第一句\n文本{\\pos(1,1)} 下一行\n"


def test_ass_compiler_emits_real_style_inspector_fields():
    project = _project()
    style = project.styles[0]
    style.font_family = "Arial"
    style.font_size = 64
    style.primary_color = "#80F0E0D0"
    style.outline_color = "#102030"
    style.back_color = "#60403020"
    style.outline_width = 4.5
    style.shadow = 2.5
    style.bold = True
    style.italic = True
    style.underline = True
    style.spacing = 1.5
    style.border_style = 3
    style.alignment = 8
    style.margin_l = 24
    style.margin_r = 26
    style.margin_v = 38

    ass = compile_ass(project)

    assert (
        "Style: default,Arial,64,&H80D0E0F0,&H80D0E0F0,&H00302010,"
        "&H60203040,-1,-1,-1,0,100,100,1.5,0,3,4.5,2.5,8,24,26,38,1"
    ) in ass


def test_style_position_round_trip_emits_ass_override(tmp_path):
    project = _project()
    project.styles[0].position_x = 731
    project.styles[0].position_y = 882

    loaded = load_project(save_project(project, tmp_path / "positioned.2byteproj"))
    assert (loaded.styles[0].position_x, loaded.styles[0].position_y) == (731, 882)
    assert r"{\pos(731,882)}" in compile_ass(loaded)


def test_create_studio_outputs_keeps_original_asr_files_and_links_evidence(tmp_path):
    media = tmp_path / "game.mp4"
    media.write_bytes(b"media")
    txt = tmp_path / "game_剪映文稿.txt"
    srt = tmp_path / "game_剪映文稿.srt"
    txt.write_text("original txt", encoding="utf-8")
    srt.write_text("original srt", encoding="utf-8")

    class Segment:
        segment_id = 9
        start = 0.0
        end = 2.0
        text = "primary"
        speaker = "S01"
        primary_source = "moss"
        moss_text = "primary"
        firered_text = "review"
        firered_llm_text = ""
        qwen_asr_text = "qwen"
        alternate_text = ""

    outputs = create_studio_outputs(
        media,
        [SubtitleCue(1, 0.2, 1.8, "成片字幕", speaker="S01")],
        txt_path=str(txt),
        srt_path=str(srt),
        report_path=str(tmp_path / "report.json"),
        segments=[Segment()],
    )

    project = load_project(outputs["project"])
    assert txt.read_text(encoding="utf-8") == "original txt"
    assert srt.read_text(encoding="utf-8") == "original srt"
    project_path = Path(outputs["project"])
    assert project_path.parent.name == "game"
    assert project_path.parent.parent.name == "2ByteASR Projects"
    assert all(
        (project_path.parent / name).is_dir()
        for name in ("source", "autosave", "cache", "preview", "backup", "exports")
    )
    assert "ass" not in outputs
    assert not srt.with_suffix(".ass").exists()
    assert project.cues[0].evidence_refs == ["segment:9"]
    assert project.asr_evidence["segment:9"]["qwen_asr_text"] == "qwen"


def test_archive_project_backup_stays_inside_backup_directory(tmp_path):
    project = _project()
    project_path = project_archive_path(tmp_path / "game.srt", tmp_path / "game.mp4")
    save_project(project, project_path)
    project.cues[0].text = "第二版"
    save_project(project, project_path)

    assert project_backup_path(project_path).parent == project_path.parent / "backup"
    assert load_project(project_backup_path(project_path)).cues[0].text == "第二句"
