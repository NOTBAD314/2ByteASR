"""存檔後重新打開，工程的每一個欄位都要還在（歷史問題：工程儲存落掉欄位）。

走使用者會遇到的三條路：手動儲存、自動存檔（當機後復原）、程式直接儲存。
欄位清單取自資料類別本身：以後新增欄位而沒有存下來，這裡會直接失敗。
"""
import dataclasses
import json

import pytest

from tests.test_studio_manual_save import app, page as _light_page  # noqa: F401  (fixtures)
from twobyteasr.projects.studio_project import (
    AudioClip, AudioTrack, AVTrackGroup, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject,
    SubtitleStyle, VideoClip, VideoTrack, VideoTransform, load_project, save_autosave_revision, save_project,
    save_project_revision,
)
from twobyteasr.projects.studio_save import capture_manual_save

# 每次存檔都會改寫，或由載入端決定的欄位。
WRITTEN_BY_THE_SAVE = {"updated_at", "schema_version"}


def full_project():
    return SubtitleProject(
        media=StudioMedia("movie.mp4", "正片", 9000, "print-1", 1280, 720),
        media_pool=[MediaAsset("asset-1", "movie.mp4", "正片", "print-1", 9000, {"width": 1280, "height": 720},
                               {"streams": 2}, "proxy-7", True, "relinked")],
        video_tracks=[VideoTrack("V1", "主畫面", [VideoClip(
            "clip-1", "asset-1", 500, 4500, 1000, 5000, 1.0, False, False,
            VideoTransform(0.4, 0.6, 1.2, 0.9, 12.0, 0.8, 0.3, 0.7, "cover"), effects={"crop": {"left": 0.1}})],
            False, True, True, True, 3)],
        audio_tracks=[AudioTrack("A1", "人聲", [AudioClip(
            "sound-1", "asset-1", 500, 4500, 1000, 5000, 1, "clip-1", "link-1", False, 1.0, -4.5)],
            False, True, True, True, 2, "V1", stream_ordinal=1)],
        av_track_groups=[AVTrackGroup("group-1", "V1", "A1", False)],
        cues=[StudioCue("cue-1", 1100, 2300, "第一句", "guest", "loud", "base-2", "fade", "原本的第一句", ["e1", "e2"],
                        r"{\an8}第一句", {"style": {"font_size": 61.0}}, 4, {"position_x": 333.0})],
        speakers=[StudioSpeaker("guest", "來賓", "loud", "#FF8800", True, True, "#00FF88", "Arial", True)],
        styles=[SubtitleStyle("default", "Default"), SubtitleStyle(
            "loud", "大聲", "Arial", 71.0, "#112233", "#445566", 5.0, "#778899", 2.0, 3.0, True, True, True, "#0A0B0C", 3,
            1.5, 8, 11, 12, 13, 210, 220, 110.0, 120.0, "Black", 900, "fonts/a.ttf", 1, "Impact")],
        effects={"fade": {"name": "淡入", "entry": {"type": "fade"}}},
        style_recipes={"loud": {"name": "配方"}},
        generation_metadata={"language": "zh", "translations": {"cue-1": "First"}},
        asr_evidence={"e1": {"text": "第一"}, "e2": {"text": "句"}},
        glossary_ids=["glossary-1"],
        edit_history=[{"operation": "split", "cue": "cue-1"}],
        render_settings={"play_res_x": 1280, "play_res_y": 720},
        report_path="report.json",
        original_outputs={"srt": "movie.srt"},
        studio_state={"playhead_ms": 1234, "locked_speakers": ["guest"], "subtitle_track_visibility": {"guest": False}},
        edit_sequence={
            "version": 1, "video_track_locked": True, "source_path": "movie.mp4", "source_duration_ms": 9000,
            "segments": [{"id": "clip-1", "source_path": "movie.mp4", "source_in_ms": 500, "source_out_ms": 4500,
                          "timeline_in_ms": 1000, "timeline_out_ms": 5000}],
            "markers": [{"id": "marker-1", "time_ms": 2500, "label": "重點"}], "in_point_ms": 700, "out_point_ms": 4200,
            "selected_segment_id": "clip-1", "danmaku_path": "chat.xml"},
        project_id="project-77",
        created_at="2026-01-02T03:04:05+00:00",
    )


def plain(value):
    if dataclasses.is_dataclass(value):
        return {field.name: plain(getattr(value, field.name)) for field in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def lost(expected, actual, where=""):
    """存檔後不見或變了的地方；允許載入端多補預設值。"""
    if isinstance(expected, dict) and isinstance(actual, dict):
        return [row for key, item in expected.items() for row in lost(item, actual.get(key, "(missing)"), f"{where}.{key}")]
    if isinstance(expected, list) and isinstance(actual, list) and len(expected) == len(actual):
        return [row for index, item in enumerate(expected) for row in lost(item, actual[index], f"{where}[{index}]")]
    return [] if expected == actual else [f"{where}: {expected!r} -> {actual!r}"]


def project_fields(project):
    return {field.name: plain(getattr(project, field.name)) for field in dataclasses.fields(SubtitleProject)
            if field.name not in WRITTEN_BY_THE_SAVE}


def by_hand(page, folder):
    page._capture_studio_state()
    return save_project_revision(capture_manual_save(page, page.project, 0), folder / "saved.2byteproj")[0]


def autosave(page, folder):
    page._capture_studio_state()
    revision = page._revision_store.refresh_persistence(0)
    path, _ = save_autosave_revision(revision, folder / "saved.2byteproj", base=folder / "recovery")
    content = json.loads(path.read_text("utf-8"))
    payload = content.get("project", content)
    copy = folder / "recovered.2byteproj"
    copy.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")
    return copy


def directly(page, folder):
    return save_project(page.project, folder / "saved.2byteproj")


ROUTES = pytest.mark.parametrize("route", [by_hand, autosave, directly])


@pytest.fixture
def page(_light_page, monkeypatch):
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    project = full_project()
    project.validate()
    _light_page.session.project = project
    _light_page._revision_store = StudioRevisionStore(project)
    monkeypatch.setattr(_light_page, "_capture_studio_state", lambda: None)
    return _light_page


def test_the_sample_project_uses_every_field():
    """範例裡每個欄位都不是預設值，否則漏存了也看不出來。"""
    project = full_project()
    samples = [project, project.media, project.media_pool[0], project.video_tracks[0], project.video_tracks[0].clips[0],
               project.video_tracks[0].clips[0].transform, project.audio_tracks[0], project.audio_tracks[0].clips[0],
               project.av_track_groups[0], project.cues[0], project.speakers[0], project.styles[1]]
    same = {"SubtitleProject.schema_version", "SubtitleProject.updated_at", "VideoTrack.kind", "AudioTrack.kind",
            "VideoClip.playback_rate", "AudioClip.playback_rate"}
    unused = set()
    for item in samples:
        for field in dataclasses.fields(item):
            if field.default is not dataclasses.MISSING:
                default = field.default
            elif field.default_factory is not dataclasses.MISSING:
                default = field.default_factory()
            else:
                continue
            if getattr(item, field.name) == default:
                unused.add(f"{type(item).__name__}.{field.name}")
    assert unused <= same, sorted(unused - same)


@ROUTES
def test_everything_comes_back(page, tmp_path, route):
    expected = project_fields(page.project)
    assert lost(expected, project_fields(load_project(route(page, tmp_path)))) == []


CHANGES = {
    "av_track_groups": lambda p: setattr(p.av_track_groups[0], "linked", True),
    "speakers": lambda p: setattr(p.speakers[0], "color", "#0011AA"),
    "styles": lambda p: setattr(p.styles[1], "font_size", 88.0),
    "effects": lambda p: p.effects.update(extra={"name": "新效果"}),
    "style_recipes": lambda p: p.style_recipes.update(second=dict(p.style_recipes["loud"])),
    "cues": lambda p: setattr(p.cues[0], "text", "改過的字"),
}


@pytest.mark.parametrize("field", CHANGES)
def test_a_change_after_the_first_save_is_in_the_second(page, tmp_path, field):
    """第一次存檔後的快取不可以讓第二次存檔寫出舊內容。"""
    by_hand(page, tmp_path)
    before = project_fields(page.project)[field]
    CHANGES[field](page.project)
    expected = project_fields(page.project)
    assert expected[field] != before
    assert lost(expected, project_fields(load_project(by_hand(page, tmp_path)))) == []
