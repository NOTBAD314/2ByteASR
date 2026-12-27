"""使用者指定一條音軌去辨識或試聽：聽到的必須剛好是那一條。別條的獨奏、這一條的靜音、「要聽哪一條」的設定都不能改變結果；
剪輯本身（停用的片段、位置、音量、速度）照舊。聽錯音軌會把配樂或別人的聲音辨識成字幕。"""
import copy

import pytest

from tests.test_locks_hold_for_every_edit import app, linked_lane, project, second_track, song_lane  # noqa: F401  (fixture)
from twobyteasr.playback.audio_graph import audio_lane_ids, capture_lane_audio_graph
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, load_project, save_project, sync_linked_av_contract
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip


def heard(p, lane_id):
    return [(row["source_path"].replace("\\", "/").rsplit("/", 1)[-1], row["timeline_in_ms"], row["timeline_out_ms"], row["source_in_ms"], row["source_out_ms"],
             row["gain_db"], row["playback_rate"], row["stream_index"]) for row in capture_lane_audio_graph(p, lane_id)["segments"]]


def merged(rows):
    """同一段聲音被別的片段的邊界切成幾截，聽起來仍是一段。"""
    out = []
    for row in rows:
        if out and out[-1][0] == row[0] and out[-1][2] == row[1] and out[-1][4] == row[3] and out[-1][5:] == row[5:]:
            out[-1] = (*out[-1][:2], row[2], out[-1][3], row[4], *row[5:])
        else:
            out.append(row)
    return out


LANES = {
    "main": (lambda p: p.audio_tracks[0], [("main.mp4", 0, 60000, 0, 60000, 0., 1., 0)]),
    "second": (lambda p: linked_lane(p, second_track(p)), [("clip.mp4", 10000, 15000, 0, 5000, 0., 1., 0), ("clip.mp4", 20000, 25000, 0, 5000, 0., 1., 0)]),
    "song": (song_lane, [("song.wav", 12000, 20000, 0, 8000, 0., 1., 0)]),
}
LISTENING = {
    "as it is": lambda p, picked: None,
    "every lane muted": lambda p, picked: [setattr(track, "muted", True) for track in (*p.audio_tracks, *p.video_tracks)],
    "every other lane solo": lambda p, picked: [setattr(track, "soloed", track.id != picked) for track in (*p.audio_tracks, *p.video_tracks)],
    "solo kept in the project": lambda p, picked: p.studio_state.update(audio_solo_track_ids=[track.id for track in p.audio_tracks if track.id != picked]),
    "only the main one is played": lambda p, picked: p.studio_state.update(audio_master_mode="track", audio_master_track_id=p.video_tracks[0].id),
}


@pytest.mark.parametrize("listening", LISTENING)
@pytest.mark.parametrize("name", LANES)
def test_exactly_the_picked_lane_is_heard(project, name, listening):
    lane, expected = LANES[name]
    LISTENING[listening](project, lane(project).id)
    before = copy.deepcopy(project.to_dict())
    assert merged(heard(project, lane(project).id)) == expected
    assert project.to_dict() == before, "只是聽一下，不改工程"


def test_a_lane_that_was_switched_off_is_still_the_one_that_is_heard(project):
    lane = song_lane(project)
    lane.enabled = lane.clips[0].enabled = False
    lane.clips[0].gain_db = -4.
    assert merged(heard(project, lane.id)) == [("song.wav", 12000, 20000, 0, 8000, -4., 1., 0)]


def test_a_switched_off_picture_clip_stays_silent(project):
    second_track(project).clips[0].enabled = False
    sync_linked_av_contract(project)
    assert merged(heard(project, linked_lane(project, second_track(project)).id)) == [("clip.mp4", 20000, 25000, 0, 5000, 0., 1., 0)]


def test_the_sound_switch_of_a_clip_does_not_hide_what_is_picked(project):
    for clip in second_track(project).clips:
        clip.audio_enabled = False
    lane = linked_lane(project, second_track(project))
    assert lane.clips, "聲音還在軌道上，只是關掉"
    assert merged(heard(project, lane.id)) == LANES["second"][1]


def test_an_unknown_lane_is_refused(project):
    with pytest.raises(KeyError):
        capture_lane_audio_graph(project, "A99")


def test_a_second_language_in_the_same_file_is_heard_on_its_own(tmp_path):
    """一個檔案裡有兩條聲音（例如中文與日文）：選哪一條，就只有那一條。"""
    (tmp_path / "two.mkv").write_bytes(b"x")
    p = SubtitleProject(media=StudioMedia(str(tmp_path / "two.mkv"), duration_ms=30000, width=1920, height=1080))
    p.validate()
    asset = p.media_pool[0]
    asset.offline = False
    asset.audio_metadata.update(has_audio=True, streams=[{"ordinal": number, "index": number + 1, "codec": "aac", "channels": 2, "sample_rate": 48000} for number in (0, 1)])
    p.validate()
    first, other = p.audio_tracks[0], next(lane for lane in p.audio_tracks if lane.stream_ordinal == 1)
    for listening in LISTENING.values():
        for lane, stream in ((first, 0), (other, 1)):
            listening(p, lane.id)
            assert merged(heard(p, lane.id)) == [("two.mkv", 0, 30000, 0, 30000, 0., 1., stream)]
    p.video_tracks[0].clips[0].audio_enabled = False
    for lane, stream in ((first, 0), (other, 1)):
        assert merged(heard(p, lane.id)) == [("two.mkv", 0, 30000, 0, 30000, 0., 1., stream)]
    again = load_project(save_project(p, tmp_path / "p.2byteproj"))
    assert {lane for lane, _ in audio_lane_ids(again)} == {lane for lane, _ in audio_lane_ids(p)}
    assert merged(heard(again, other.id)) == [("two.mkv", 0, 30000, 0, 30000, 0., 1., 1)]
