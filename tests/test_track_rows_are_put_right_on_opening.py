"""工程檔裡的片段資料缺漏或互相矛盾（舊版本寫的、別的程式改過的）：打開後長度、速度與位置必須一致，最後一段也一樣；
編號重複或種類不對就不能打開，免得改到別的片段。"""
import json

import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.projects.studio_project import load_project, save_project


@pytest.fixture
def reopened(project, tmp_path):
    """把工程存檔、改動檔案裡的內容，再打開。"""
    def turn(change):
        path = save_project(project, tmp_path / "p.2byteproj")
        data = json.loads(path.read_text("utf-8"))
        change(data)
        path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")
        return load_project(path)
    return turn


def rows(data, project, track):
    kind = "audio_tracks" if track in project.audio_tracks else "video_tracks"
    return next(row for row in data[kind] if row["id"] == track.id)


@pytest.mark.parametrize("which", [0, -1])
@pytest.mark.parametrize("rate, length", [(1., 5000), (2., 2500), (.5, 10000), (0, 5000), (99, 625)])
def test_the_end_of_a_clip_follows_from_its_sound_and_speed(project, reopened, which, rate, length):
    track = second_track(project)

    def change(data):
        rows(data, project, track)["clips"][which].update(playback_rate=rate, timeline_out_ms=0)
    clip = second_track(reopened(change)).clips[which]
    assert (clip.timeline_in_ms, clip.timeline_out_ms - clip.timeline_in_ms) == ((10000, 20000)[which], length)
    assert (clip.source_in_ms, clip.source_out_ms) == (0, 5000) and .01 <= clip.playback_rate <= 8


@pytest.mark.parametrize("wrong, kept", [(1, True), (-1, True), (2, False), (-2, False), (400, False)])
def test_an_end_that_contradicts_the_picture_is_corrected(project, reopened, wrong, kept):
    """差 1 毫秒是取整，照原樣；差更多就以畫面的長度為準。"""
    def change(data):
        rows(data, project, second_track(project))["clips"][1]["timeline_out_ms"] = 25000 + wrong
    assert second_track(reopened(change)).clips[1].timeline_out_ms == 25000 + (wrong if kept else 0)


def test_a_sound_lane_written_by_hand_is_read_as_meant(project, reopened):
    lane = song_lane(project)

    def change(data):
        row = rows(data, project, lane)
        row.update(locked="false", muted=1, soloed=0, name="", kind=" Audio ", linked_video_track_id=" ")
        row["clips"].append({**row["clips"][0], "id": "earlier", "timeline_in_ms": -5, "timeline_out_ms": 0, "source_in_ms": -9, "source_out_ms": 4000})
    got = next(track for track in reopened(change).audio_tracks if track.id == lane.id)
    assert (got.locked, got.muted, got.soloed, got.name, got.kind, got.stream_ordinal) == (False, True, False, lane.id, "audio", -1)
    assert [(clip.id, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms) for clip in got.clips] == [
        ("earlier", 0, 4000, 0, 4000), (lane.clips[0].id, 12000, 20000, 0, 8000)]


@pytest.mark.parametrize("lane", [song_lane, second_track])
def test_two_clips_with_one_name_are_refused(project, reopened, lane):
    def change(data):
        clips = rows(data, project, lane(project))["clips"]
        clips.append({**clips[0], "timeline_in_ms": 40000, "timeline_out_ms": 40000 + clips[0]["timeline_out_ms"] - clips[0]["timeline_in_ms"]})
    with pytest.raises(ValueError, match="duplicate|重复"):
        reopened(change)


def test_a_lane_of_another_kind_is_refused(project, reopened):
    with pytest.raises(ValueError, match="kind"):
        reopened(lambda data: rows(data, project, song_lane(project)).update(kind="video"))
