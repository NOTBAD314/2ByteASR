"""從素材與工程本身讀出來的事實：長度、影格率、編碼器能不能用、句子說到哪裡、數字有沒有被切開。"""
import copy
import json
import math
import os
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication

import subtitle_core as core
from tests.test_a_copied_caption_is_complete_and_separate import by_id, source, words
from twobyteasr.exports.studio_render import RenderSettings, probe_encoder_detail
from twobyteasr.exports.video_export import _video_frame_clock
from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoTrack
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.projects.timing_journal import TimingJournal, journal_path
from twobyteasr.subtitle_rules.number_fidelity import cuts_inside_numbers
from twobyteasr.system.platform_media import ffmpeg_tool
from twobyteasr.timeline.studio_commands import set_cues_timing_offset_command
from twobyteasr.timeline.studio_media_pool import insert_video_track
from twobyteasr.timeline.studio_timing import READING_TAIL_MS, recommend_cue_alignment

FFMPEG = str(ffmpeg_tool()) if ffmpeg_tool().is_file() else shutil.which("ffmpeg")
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="沒有 ffmpeg")


@pytest.fixture(scope="module", autouse=True)
def app():
    return QApplication.instance() or QApplication([])


@needs_ffmpeg
def test_an_encoder_is_offered_only_when_it_really_encodes():
    settings = RenderSettings(width=320, height=180, fps=30)
    works, missing = (probe_encoder_detail(FFMPEG, name, settings=settings, include_driver=False) for name in ("libx264", "沒有這種編碼器"))
    assert works["functional"] is True and works["returncode"] == 0
    assert missing["functional"] is False and missing["returncode"] != 0 and missing["stderr"]
    assert 0 < works["elapsed_ms"] < 60_000


def job(path, *, fps=None, graph_fps=0, length=2000, start=None, duration=None):
    return SimpleNamespace(media_path=str(path), settings=SimpleNamespace(fps=fps), video_graph={"fps": graph_fps, "duration_ms": length},
                           start_seconds=start, duration_seconds=duration)


@pytest.mark.parametrize("start, duration, frames", [(None, None, 60), (0.5, None, 45), (0.5, 1.0, 30), (1.0, 1.0001, 30), (1.0, 1.001, 31), (5.0, None, 1)])
def test_an_export_has_exactly_the_pictures_its_length_needs(start, duration, frames):
    """2 秒、每秒 30 格：沒有指定長度就到結尾；多出半毫秒以內還算同一格（使用者定的規則），再多就要多一格；至少一格。"""
    fps, begin, seconds, count = _video_frame_clock(Path("ffmpeg"), job("影片.mp4", graph_fps=30, start=start, duration=duration))
    assert (fps, begin, count) == (30, start or 0, frames) and count == max(1, math.ceil((seconds - 0.0005) * 30))


def test_the_chosen_rate_wins_over_the_rate_of_an_animated_picture(tmp_path):
    from PIL import Image
    path = tmp_path / "動圖.gif"
    pictures = [Image.new("RGB", (16, 16), (shade, 0, 0)) for shade in (0, 80, 160, 240)]
    pictures[0].save(path, save_all=True, append_images=pictures[1:], duration=100, loop=0)
    assert _video_frame_clock(Path("ffmpeg"), job(path, fps=24))[0] == 24
    own = _video_frame_clock(Path("ffmpeg"), job(path, graph_fps=1))[0]
    assert own >= 10, "沒有指定時用動圖自己的速度，每秒 10 張不能只剩 1 張"


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 0, 1), (1, 2, 0)])
def test_a_number_cut_in_two_is_found_whatever_order_the_lines_are_kept_in(order):
    heard = [core.SpeechSegment(segment_id=1, start=0.0, end=6.0, text="一共是12345元然后走", confidence=.9, words=[], speaker="S01")]
    lines = [core.SubtitleCue(cue_id=1, start=0.0, end=2.0, text="一共是123", speaker="S01"),
             core.SubtitleCue(cue_id=2, start=2.0, end=4.0, text="45元", speaker="S01"),
             core.SubtitleCue(cue_id=3, start=4.0, end=6.0, text="然后走", speaker="S01")]
    (start, end, cut), = cuts_inside_numbers(heard, [lines[at] for at in order])
    assert "一共是12345元然后走"[start:end].startswith("12345") and cut == 6
    whole = [lines[0], lines[2]]
    whole[0] = core.SubtitleCue(cue_id=1, start=0.0, end=4.0, text="一共是12345元", speaker="S01")
    assert cuts_inside_numbers(heard, whole) == []


def test_a_line_follows_the_sound_it_was_measured_on():
    p = source()
    cue = by_id(p, "c5")
    heard = [(a + cue.start_ms, b + cue.start_ms) for _, a, b in words(p, cue)]
    cue.start_ms, cue.end_ms = heard[0][0] - 700, heard[-1][1] + 900
    advice = recommend_cue_alignment(p, cue)
    assert (advice.recommended_start, advice.recommended_end) == (heard[0][0], heard[-1][1] + READING_TAIL_MS)
    before = copy.deepcopy(cue)
    assert recommend_cue_alignment(p, cue, min_duration_ms=60_000) is None, "聲音比要求的最短時間還短，就不建議改"
    assert cue == before


def test_a_new_track_goes_above_the_main_picture_and_below_nothing():
    tracks = []
    insert_video_track(tracks, VideoTrack("V1", "主画面"), 0, "V1")
    insert_video_track(tracks, VideoTrack("V2", "上層"), 0, "V1")
    insert_video_track(tracks, VideoTrack("V3", "最上層"), 99, "V1")
    insert_video_track(tracks, VideoTrack("V4", "中間"), 2, "V1")
    assert [(track.id, track.z_index) for track in tracks] == [("V1", 0), ("V2", 1), ("V4", 2), ("V3", 3)]


def test_an_unreadable_asset_is_refused_and_the_project_stays_as_it_was():
    p = SubtitleProject(StudioMedia("影片.mp4", duration_ms=5000))
    p.validate()
    kept, bad = [asset.asset_id for asset in p.media_pool], MediaAsset("", "素材.mp4")
    with pytest.raises((ValueError, TypeError)):
        with state_for(p).transaction(p, action_id="add", dirty=DirtyDomain.ASSET_CATALOG | DirtyDomain.AUTOSAVE):
            p.media_pool.append(bad)
    assert [asset.asset_id for asset in p.media_pool] == kept


def test_closing_the_record_of_changes_twice_does_not_make_the_user_wait(tmp_path):
    p, where = source(), tmp_path / "work.2byteproj"
    journal = TimingJournal(p, lambda: where)
    state_for(p).subscribe(journal.consume)
    start = by_id(p, "c5").start_ms
    set_cues_timing_offset_command(p, ["c5"], 120).redo()
    journal.close()
    row, = [json.loads(line) for line in journal_path(where).read_bytes().splitlines()]
    assert row["cue"] == "c5" and row["before"][0] == start and row["after"][0] == start + 120
    began = time.perf_counter()
    journal.flush()
    journal.close()
    assert time.perf_counter() - began < 1.0
