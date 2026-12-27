"""重複使用的結果要和現在的內容一致：換了程式就不沿用舊畫面，鏡頭快取一筆不差，變速片段換素材後長度正確，
成品聲音規格不對要說出來，預覽裡的空檔一毫秒不多，兩個模型都同意的錯字從後往前改不會錯位。"""
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

import subtitle_core  # noqa: F401
from tests.test_accuracy_consensus import _segment
from tests.test_ai_cut import _project, media, sheet  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import needs_ffmpeg


@pytest.fixture(scope="module", autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def test_a_new_version_of_the_program_does_not_reuse_old_rendered_pieces(tmp_path, monkeypatch):
    from twobyteasr.exports import render_chunks
    for folder in ("playback", "timeline", "exports"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "draw.py").write_text("light = 1\n", "utf-8")
    monkeypatch.setattr(render_chunks, "__file__", str(tmp_path / "exports" / "render_chunks.py"))

    def name():
        render_chunks.engine.cache_clear()
        return render_chunks.engine()
    try:
        first = name()
        assert name() == first
        seen = {first}
        for folder in ("playback", "timeline", "exports"):
            (tmp_path / folder / "draw.py").write_text("light = 2\n", "utf-8")
            seen.add(name())
        assert len(seen) == 4
        (tmp_path / "timeline" / "draw.py").rename(tmp_path / "timeline" / "drawn.py")
        assert name() not in seen
    finally:
        render_chunks.engine.cache_clear()


# ---- 鏡頭快取 -----------------------------------------------------------------------------------

def test_a_kept_shot_list_is_exactly_the_one_that_was_found(tmp_path):
    from twobyteasr.media import shot_cache
    from twobyteasr.media.shot_detection import ScanResult, ShotEvent
    stamp = ("a.mp4", 10, 20, 1, 2, "abc")
    found = ScanResult((ShotEvent("cut", 100, 140, 1, .9), ShotEvent("fade", 900, 1300, 12, .4)), tuple(range(0, 4000, 40)), False, stamp)
    path = shot_cache.location(tmp_path, stamp, .5)
    path.parent.mkdir(parents=True)
    assert shot_cache.write(path, found, lambda: False)
    again = shot_cache.read(path, stamp)
    assert (again.events, again.pts_ms) == (found.events, found.pts_ms) and again.cache_hit


@pytest.mark.parametrize("pictures", [(), (0,), (40, 80, 120)])
def test_a_shot_list_that_does_not_cover_the_start_is_measured_again(tmp_path, pictures):
    from twobyteasr.media import shot_cache
    from twobyteasr.media.shot_detection import ScanResult
    stamp = ("a.mp4", 10, 20, 1, 2, "abc")
    path = shot_cache.location(tmp_path, stamp, .5)
    path.parent.mkdir(parents=True)
    shot_cache.write(path, ScanResult((), pictures, False, stamp), lambda: False)
    assert shot_cache.read(path, stamp) is None


# ---- 換素材 -------------------------------------------------------------------------------------

@pytest.mark.parametrize("rate, length, ends", [(2., 4000, 2000), (.5, 4000, 8000), (1., 4000, 4000), (2., 12_000, 4000)])
def test_a_shorter_file_shortens_a_clip_at_its_own_speed(tmp_path, rate, length, ends):
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track, relink_media_asset
    p = SubtitleProject(StudioMedia(str((tmp_path / "main.mp4").absolute()), duration_ms=60_000))
    p.validate()
    asset = add_media_asset(p, str(tmp_path / "b.mp4"), duration_ms=8000, video_metadata={"has_video": True}, audio_metadata={"has_audio": False})
    track = create_video_track(p, "畫中畫")
    clip = add_video_clip(p, track.id, asset.asset_id, timeline_in_ms=5000, source_in_ms=0, source_out_ms=8000, audio_enabled=False)
    clip.playback_rate, clip.timeline_out_ms = rate, 5000 + round(8000 / rate)
    later = add_video_clip(p, track.id, asset.asset_id, timeline_in_ms=40_000, source_in_ms=0, source_out_ms=1000, audio_enabled=False)
    relink_media_asset(p, asset.asset_id, tmp_path / "new.mp4", identity=dict(fingerprint="n", duration_ms=length, has_video=True, has_audio=False))
    assert (clip.timeline_in_ms, clip.timeline_out_ms, clip.source_out_ms) == (5000, 5000 + ends, min(length, 8000))
    assert (later.timeline_in_ms, later.timeline_out_ms, later.source_out_ms) == (40_000, 41_000, 1000)
    p.validate()


# ---- 匯出聲音 -----------------------------------------------------------------------------------

def test_a_broken_encoder_is_reported_for_every_format(tmp_path):
    from twobyteasr.exports.audio_delivery import FORMATS, format_capabilities
    broken = tmp_path / "ffmpeg"
    broken.write_text("這不是程式", "utf-8")
    rows = format_capabilities(broken)
    assert set(rows) == set(FORMATS)
    assert all(row["available"] is False and row["reason"] and row["label"] == FORMATS[name][0] for name, row in rows.items())


@needs_ffmpeg
@pytest.mark.parametrize("rate, channels, seconds, fault", [(44_100, 1, 1., None), (48_000, 1, 1., "采样率"), (44_100, 2, 1., "声道"), (44_100, 1, 2., "时长")])
def test_a_finished_sound_file_with_the_wrong_format_is_refused(tmp_path, rate, channels, seconds, fault):
    from twobyteasr.exports.audio_delivery import validate_audio_output
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.system.platform_media import ffmpeg_tool
    path = tmp_path / "sound.wav"
    with wave.open(str(path), "wb") as sound:
        sound.setnchannels(1), sound.setsampwidth(2), sound.setframerate(44_100)
        sound.writeframes(b"\1\0" * 44_100)
    job = RenderJob(str(path), "", str(path), RenderSettings(output_kind="audio", container="wav"), start_seconds=0, duration_seconds=seconds)
    if fault is None:
        assert validate_audio_output(ffmpeg_tool(), path, job, rate=rate, channels=channels)["streams"][0]["channels"] == 1
    else:
        with pytest.raises(RuntimeError, match=fault):
            validate_audio_output(ffmpeg_tool(), path, job, rate=rate, channels=channels)


# ---- 預覽 --------------------------------------------------------------------------------------

@pytest.mark.parametrize("gap", [400, 10_000, 25_000])
def test_an_empty_stretch_is_exactly_as_long_in_the_preview(tmp_path, gap):
    from twobyteasr.playback import project_edl
    from twobyteasr.playback.project_edl import CutRun, EditList
    film = str(tmp_path / "a.mp4")
    spec = EditList("V1", (CutRun(film, 0, 3000, None, 0.), CutRun("", 0, gap, None, 0.), CutRun(film, 3000, 4000, None, 0.)), 4000 + gap, None)
    rows = project_edl.prepare(spec, tmp_path).read_bytes().splitlines()[1:]
    spans = [tuple(float(value) for value in row.decode().rsplit(",", 2)[1:]) for row in rows]
    assert spans[0] == (0., 3.) and spans[-1] == (3., 1.)
    assert all(start == 0 and 0 < length <= 10 for start, length in spans[1:-1])
    assert sum(length for _, length in spans[1:-1]) == pytest.approx(gap / 1000)


def test_looking_for_a_marker_without_a_project_does_nothing():
    from twobyteasr.timeline.timeline_markers import jump_marker
    moved = []
    page = SimpleNamespace(project=None, timeline=SimpleNamespace(playhead_ms=0), _seek=moved.append, _show_studio_hint=moved.append)
    assert jump_marker(page, 1) is False and jump_marker(page, -1) is False and not moved


# ---- 讀回時間軸 ---------------------------------------------------------------------------------

@needs_ffmpeg
def test_a_picture_a_person_added_is_read_back_with_its_length(media, tmp_path):  # noqa: F811
    from twobyteasr.timeline import cut_compile as cc
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    project, _path = _project(media, tmp_path)
    raw = sheet(media)
    report = cc.compile_now(project, raw, generated_dir=tmp_path / "gen")
    picture = next(a for a in project.media_pool if a.canonical_source.endswith("kv.png"))
    add_video_clip(project, cc.track_named(project, "图片").id, picture.asset_id, timeline_in_ms=600, source_in_ms=0, source_out_ms=500, audio_enabled=False)
    back = cc.read_back(project, dict(raw, compiled=report.compiled))
    mine, = [layer for shot in back["shots"] for layer in shot.get("layers", ()) if layer.get("origin") == "manual"]
    assert (mine["at"], mine["dur"]) == (.6, .5)


# ---- 兩個模型都同意的錯字 --------------------------------------------------------------------------

@pytest.mark.parametrize("heard, both, fixed", [
    ("今天的晨会先讲两件事请然后再散会", "今天的晨会先讲两件事情然后再散会", "今天的晨会先讲两件事情然后再散会"),
    ("英角嘉年华做成了锤背的毛绒锤", "鹰角嘉年华做成了捶背的毛绒锤", "鹰角嘉年华做成了捶背的毛绒锤"),
])
def test_several_agreed_corrections_all_land_in_their_place(heard, both, fixed):
    from twobyteasr.subtitle_rules.correction_safety import apply_reference_consensus_corrections
    segment = _segment(1, heard, firered=both, qwen=both, end=5.)
    apply_reference_consensus_corrections([segment])
    assert segment.text == fixed
    spans = segment.caption_arbitration["accepted_spans"]
    assert [row["start"] for row in spans] == sorted(row["start"] for row in spans)
