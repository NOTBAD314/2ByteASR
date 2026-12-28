"""聲音比畫面晚開始的檔案、改過速度的片段、好幾條聲音的檔案：每一段在時間軸上的長度與位置都要對。用真的 ffmpeg（Linux 也會跑）。"""
import copy
import os
import random
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from twobyteasr.media.media_service import MediaService
from twobyteasr.playback.waveform_cache import WaveformCache, generate_waveform_cache
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, ProjectValidationError, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
                                                hydrate_media_contract, load_project, save_project, stream_lane_tracks)
from twobyteasr.timeline.media_time import MediaTimeMapping
from twobyteasr.timeline.studio_edit_sequence import EditSequence, TimelineMarker, VideoSegment, timeline_to_source_range

BUNDLED = Path(__file__).resolve().parents[1] / "tools/ffmpeg/bin"
TOOLS = [str(BUNDLED / f"{name}.exe") if os.name == "nt" and (BUNDLED / f"{name}.exe").is_file() else shutil.which(name) for name in ("ffmpeg", "ffprobe")]


@pytest.mark.skipif(not all(TOOLS), reason="需要 ffmpeg")
@pytest.mark.parametrize("kind", ["mp4", "mov", "mkv", "ts", "flv"])
def test_sound_that_starts_late_is_shown_where_it_is_heard(tmp_path, kind):
    """聲音在畫面開始後 0.7 秒才開始，再過 1 秒有一聲：應該在 1.7 秒，不是 1.0 秒。"""
    path = tmp_path / f"遲到.{kind}"
    subprocess.run([TOOLS[0], "-v", "error", "-f", "lavfi", "-i", "testsrc=s=64x36:r=25:d=4", "-itsoffset", "0.7",
                    "-f", "lavfi", "-i", "aevalsrc='if(between(t,1,1.2),0.8*sin(2*PI*500*t),0)':s=44100:d=3", "-map", "0:v", "-map", "1:a",
                    "-c:v", "flv" if kind == "flv" else "mpeg4", "-pix_fmt", "yuv420p", "-c:a", "pcm_s16le" if kind == "mkv" else "aac", "-ar", "44100", str(path)], check=True)
    found = MediaService(ffmpeg_path=TOOLS[0], ffprobe_path=TOOLS[1], cache_root=tmp_path / "media").metadata(path).to_dict()
    project = SubtitleProject(media=StudioMedia(str(path)))
    project.validate()
    hydrate_media_contract(project, found)
    kept = load_project(save_project(project, tmp_path / "a.2byteproj")).studio_state["media_time_mapping"]
    late = kept["audio_start_ms"] - kept["video_start_ms"]
    assert 670 <= late <= 701 and kept["duration_ms"] == found["duration_ms"] == 4000 and kept["sample_rate"] == 44100
    mapping = MediaTimeMapping.from_metadata(kept)
    assert mapping.source_to_stream_pts_ms(1700, "video") == 1700 + found["video_start_ms"] and mapping.source_to_stream_pts_ms(1700, "audio") == 1700 + found["audio_start_ms"]
    assert mapping.video_timebase == found["video_timebase"] != "" and mapping.audio_timebase == found["audio_timebase"] != ""
    cache = WaveformCache(generate_waveform_cache(path, TOOLS[0], cache_root=tmp_path / "wave", time_mapping=kept))
    level, pairs = cache.read_window(0, 4000, 4000)
    loud = np.flatnonzero(pairs[:, 1] > .2)
    begin, end = (cache.window_first_ms(level, 0) + index * level.milliseconds_per_frame for index in (loud[0], loud[-1] + 1))
    assert abs(begin - 1700) <= 17 and abs(end - 1900) <= 17


@pytest.mark.parametrize("rate", [.25, .5, 1., 1.1, 1.5, 2., 3.3, 8.])
@pytest.mark.parametrize("kind", [VideoClip, AudioClip])
def test_a_clip_is_as_long_as_its_sound_at_its_speed(kind, rate):
    pick = random.Random(int(rate * 100))
    for _ in range(200):
        start, length, at = pick.randrange(0, 50_000), pick.randrange(10, 60_000), pick.randrange(0, 90_000)
        right = round(length / rate)
        clip = kind("c", "a", start, start + length, at, 0, playback_rate=rate)
        clip.validate()
        assert (clip.timeline_in_ms, clip.timeline_out_ms) == (at, at + right), "沒寫結尾：自己算"
        for off in (-1, 1):
            clip = kind("c", "a", start, start + length, at, at + right + off, playback_rate=rate)
            clip.validate()
            kept = abs((right + off) * rate - length) <= max(1., rate)
            assert clip.timeline_out_ms == at + right + (off if kept else 0)
        for wrong in (at + right * 2 + 50, at + 1, max(at, 1)):
            if abs((wrong - at) * rate - length) > max(1., rate):
                clip = kind("c", "a", start, start + length, at, wrong, playback_rate=rate)
                clip.validate()
                assert clip.timeline_out_ms == at + right, "和素材長度差太多的結尾不可信"


@pytest.mark.parametrize("make", [lambda clips: VideoTrack("V1", "", [VideoClip(*row) for row in clips]), lambda clips: AudioTrack("A1", "", [AudioClip(*row) for row in clips])])
def test_clips_are_kept_in_time_order_and_never_twice(make):
    track = make([("b", "a", 0, 500, 1000, 1500), ("a", "a", 0, 500, 0, 500), ("d", "a", 0, 500, 3000, 3500), ("c", "a", 0, 500, 2000, 2500)])
    track.muted, track.soloed, track.enabled, track.z_index = 1, 0, 1, "3"
    track.validate()
    assert [clip.id for clip in track.clips] == ["a", "b", "c", "d"] and track.name == track.id
    assert (track.muted, track.soloed, track.enabled, track.z_index) == (True, False, True, 3) and type(track.muted) is type(track.soloed) is type(track.enabled) is bool
    with pytest.raises(ProjectValidationError):
        make([("a", "a", 0, 500, 0, 500), ("b", "a", 0, 500, 900, 1400), ("a", "a", 0, 500, 2000, 2500)]).validate()
    with pytest.raises(ProjectValidationError):
        make([("", "a", 0, 500, 0, 500)]).validate()


def test_a_lane_that_follows_a_video_belongs_to_that_video():
    project = SubtitleProject(media=StudioMedia(""))
    project.audio_tracks = [AudioTrack("A1", "", linked_video_track_id="V1"), AudioTrack("A2", "", linked_video_track_id="V1", stream_ordinal=0),
                            AudioTrack("A3", "", linked_video_track_id="V2", stream_ordinal=2), AudioTrack("A4", "", stream_ordinal=1)]
    for track in project.audio_tracks:
        track.validate()
    assert [t.stream_ordinal for t in project.audio_tracks] == [-1, 0, 2, -1], "沒有影片可跟的不算"
    lanes = lambda video="": [t.id for t in stream_lane_tracks(project, video)]
    assert lanes() == ["A2", "A3"] and lanes("V1") == ["A2"] and lanes("V2") == ["A3"] and lanes("V3") == []


def part(name, start, end, at, path):
    return VideoSegment(id=name, source_path=path, source_in_ms=start, source_out_ms=end, timeline_in_ms=at, timeline_out_ms=at + end - start)


def test_the_edit_list_keeps_places_marks_and_chosen_part(tmp_path):
    sequence = EditSequence(source_path="影片.mp4", source_duration_ms=9000, video_track_locked=False, in_point_ms=0, out_point_ms=2500.0, selected_segment_id="b", danmaku_path="彈幕.xml",
                            segments=[part("b", 5000, 6000, 4000, "影片.mp4"), part("a", 1000, 2000, 0, ""), part("c", 0, 500, 2000, "別的.mp4")],
                            markers=[TimelineMarker("m", 1234, "這裡", "cut")], segment_lineage={"b": ["old"]})
    sequence.validate()
    assert [(s.id, s.timeline_in_ms, s.timeline_out_ms, s.source_path) for s in sequence.segments] == [("a", 0, 1000, "影片.mp4"), ("c", 2000, 2500, "別的.mp4"), ("b", 4000, 5000, "影片.mp4")], "空隙不能自己關起來"
    again = EditSequence.from_dict(copy.deepcopy(sequence.to_dict()))
    assert again == sequence and (again.in_point_ms, again.out_point_ms, again.video_track_locked, again.danmaku_path) == (0, 2500, False, "彈幕.xml")
    assert EditSequence.from_dict({}).video_track_locked is True


@pytest.mark.parametrize("seed", range(10))
def test_part_of_the_timeline_names_the_parts_of_the_film_it_shows(seed):
    pick, segments, at = random.Random(seed), [], 0
    for number in range(6):
        at += pick.choice([0, 0, 700])
        start, length = pick.randrange(0, 50_000), pick.randrange(100, 3000)
        segments.append(part(f"s{number}", start, start + length, at, "a"))
        at += length
    sequence = EditSequence(source_path="a", source_duration_ms=60_000, segments=segments)
    shown = {segment.timeline_in_ms + i: segment.source_in_ms + i for segment in segments for i in range(segment.source_out_ms - segment.source_in_ms)}
    for _ in range(30):
        start = pick.randrange(-500, at + 500)
        end = start + pick.randrange(-100, 5000)
        found = [ms for a, b in timeline_to_source_range(sequence, start, end) for ms in range(a, b)]
        assert found == [shown[ms] for ms in range(max(0, start), max(start, end)) if ms in shown]
