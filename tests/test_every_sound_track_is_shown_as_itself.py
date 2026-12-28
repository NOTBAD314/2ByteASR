"""一個檔案有好幾條音軌時：每一列的波形、名稱與辨識用的音訊，都要是它自己的那一條，而且畫在它真正開始的時間。"""
from pathlib import Path

import pytest

from twobyteasr.media.audio_streams import probe_audio_streams
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject,
                                                hydrate_media_contract)
from twobyteasr.timeline import audio_stream_lanes as lanes


def found(*tracks, container_ms=0.0):
    """像 ffprobe 看到的檔案：第一條是畫面，中間夾一條字幕，所以音軌的「第幾條」與「檔案裡的編號」不同。"""
    rows = [dict(index=0, codec_type="video", codec_name="h264"), dict(index=1, codec_type="subtitle", codec_name="srt")]
    rows += [dict(index=2 + n, codec_type="audio", codec_name=one.get("codec", "aac"), channels=2, start_time=one.get("start", "0"),
                  disposition=dict(default=int(n == 0)), tags=dict(title=one["name"], language="jpn")) for n, one in enumerate(tracks)]
    return probe_audio_streams(rows, container_ms)


def opened(path, *tracks, **identity):
    path.write_bytes(b"x")
    project = SubtitleProject(media=StudioMedia(path=str(path)))
    hydrate_media_contract(project, dict(source_path=str(path), duration_ms=10_000, has_video=True, has_audio=True, width=64,
                                         height=36, fingerprint="fp-" + path.stem, audio_streams=list(found(*tracks)), **identity),
                           source_path=str(path))
    project.validate()
    return project


@pytest.fixture
def three(tmp_path):
    return opened(tmp_path / "game.mkv", dict(name="遊戲"), dict(name="麥克風", start="3.0"), dict(name="隊友", start="0.25"),
                  audio_start_ms=40.0)


@pytest.mark.parametrize("path", ["C:/影片/a.mp4", "/home/a|b.mp4", "/x/clip|a.mkv", "/x/a|abc", "/x/no suffix", "/x/a|a7.mkv"])
def test_a_waveform_job_remembers_its_file_and_track(path):
    for track in (0, 1, 2, 11):
        assert lanes.split_waveform_job(lanes.waveform_job(path, track)) == (path, track)


def test_the_picture_track_is_drawn_first_and_every_other_track_once(three):
    asset = three.media_pool[0].asset_id
    assert lanes.waveform_streams_for(three, asset) == ([0], [1, 2])
    assert lanes.waveform_streams_for(three, "another file") == ([0], [])
    assert [type(n) for n in sum(lanes.waveform_streams_for(three, asset), [])] == [int] * 3
    three.audio_tracks[0].clips[0].stream_index = 2  # 主音軌改放隊友的聲音
    assert lanes.waveform_streams_for(three, asset) == ([2], [1]), "已經當主音軌畫的不必再畫一次"
    three.audio_tracks.append(AudioTrack("A9", "另一列", clips=[AudioClip("x", asset, 0, 500, 0, 500, stream_index=1)]))
    assert lanes.waveform_streams_for(three, asset) == ([2, 1], [])


def test_each_waveform_starts_where_its_own_sound_starts(three):
    path = three.media_pool[0].canonical_source
    first = lanes.stream_time_mapping(three, path)
    assert (first["audio_start_ms"], first["sample_timeline_origin_ms"]) == (40, 40)
    for track, later in ((1, 3000), (2, 250)):
        moved = lanes.stream_time_mapping(three, path, track)
        assert (moved["audio_start_ms"], moved["sample_timeline_origin_ms"]) == (40 + later, 40 + later)
        assert {k: v for k, v in moved.items() if k not in ("audio_start_ms", "sample_timeline_origin_ms")} == \
               {k: v for k, v in first.items() if k not in ("audio_start_ms", "sample_timeline_origin_ms")}
    assert lanes.stream_time_mapping(three, path) == first == three.studio_state["media_time_mapping"], "算別的音軌不能改到工程"
    assert lanes.stream_time_mapping(three, path, 7) == first and lanes.stream_time_mapping(three, "/other.mp4", 1) == first
    assert lanes.stream_time_mapping(None, path, 1) is None


def test_a_track_that_starts_before_the_first_one_is_drawn_earlier(tmp_path):
    project = opened(tmp_path / "late.mkv", dict(name="一", start="2.0"), dict(name="二", start="0.5"), audio_start_ms=2000.0)
    path = project.media_pool[0].canonical_source
    moved = lanes.stream_time_mapping(project, path, 1)
    assert (moved["audio_start_ms"], moved["sample_timeline_origin_ms"]) == (500, 500)


def test_the_first_track_keeps_a_separate_sample_origin(tmp_path):
    project = opened(tmp_path / "origin.mkv", dict(name="一"), dict(name="二", start="1.0"), audio_start_ms=20.0, sample_timeline_origin_ms=70.0)
    moved = lanes.stream_time_mapping(project, project.media_pool[0].canonical_source, 1)
    assert (moved["audio_start_ms"], moved["sample_timeline_origin_ms"]) == (1020, 1070)


def test_the_picker_describes_every_track_the_way_recognition_needs_it(three):
    three.audio_tracks[2].muted = True
    three.audio_tracks[1].muted = False
    rows = lanes.recognizable_lanes(three)
    path = three.media_pool[0].canonical_source
    assert [(r["lane_id"], r["ordinal"], r["stream_index"], r["follower"], r["muted"], r["record"]["title"]) for r in rows] == [
        ("A1", 0, 2, False, False, "遊戲"), ("A2", 1, 3, True, False, "麥克風"), ("A3", 2, 4, True, True, "隊友")]
    assert {(r["source_path"], r["source_name"], tuple(r["source_names"]), r["fingerprint"], r["asset_id"], r["problem"]) for r in rows} == {
        (path, "game.mkv", ("game.mkv",), "fp-game", three.media_pool[0].asset_id, "")}
    assert [r["route_id"] for r in rows] == ["V1", "A2", "A3"], "主音軌的靜音與獨奏掛在畫面軌上"
    assert len({lanes.source_key(r) for r in rows}) == 3
    rows[0]["record"]["title"] = "改掉"
    assert lanes.recognizable_lanes(three)[0]["record"]["title"] == "遊戲"
    assert str(lanes.lane_label(three, three.audio_tracks[1])).startswith("音轨 2｜麥克風")


def test_the_picker_says_why_a_track_cannot_be_used(tmp_path):
    project = opened(tmp_path / "a.mkv", dict(name="一"), dict(name="二", codec=""))
    assert [bool(r["problem"]) for r in lanes.recognizable_lanes(project)] == [False, True]
    assert "解码" in lanes.recognizable_lanes(project)[1]["problem"]
    (tmp_path / "a.mkv").unlink()
    first, second = lanes.recognizable_lanes(project)
    assert "找不到" in first["problem"] and "解码" in second["problem"]
    (tmp_path / "a.mkv").write_bytes(b"x")
    assert not lanes.recognizable_lanes(project)[0]["problem"]
    project.media_pool[0].offline = True
    assert "找不到" in lanes.recognizable_lanes(project)[0]["problem"]


def test_tracks_without_anything_to_hear_are_left_out_but_the_rest_stay(three, tmp_path):
    three.media_pool.append(MediaAsset("silent", str(tmp_path / "picture.mp4"), duration_ms=900, audio_metadata=dict(has_audio=False)))
    three.audio_tracks.insert(0, AudioTrack("empty", "空的"))
    three.audio_tracks.insert(1, AudioTrack("mute", "無聲影片", clips=[AudioClip("m", "silent", 0, 900, 0, 900)]))
    three.audio_tracks.insert(2, AudioTrack("lost", "素材不見", clips=[AudioClip("l", "gone", 0, 900, 0, 900)]))
    assert [r["lane_id"] for r in lanes.recognizable_lanes(three)] == ["A1", "A2", "A3"]


def test_a_track_with_several_files_is_named_after_what_plays_first(three, tmp_path):
    for name in ("late.wav", "early.wav"):
        (tmp_path / name).write_bytes(b"x")
        three.media_pool.append(MediaAsset(name, str(tmp_path / name), duration_ms=5000, audio_metadata=dict(has_audio=True)))
    track = AudioTrack("M", "音樂", clips=[AudioClip("1", "late.wav", 0, 900, 5000, 5900), AudioClip("2", "early.wav", 0, 900, 100, 1000),
                                         AudioClip("3", "late.wav", 900, 1800, 6000, 6900), AudioClip("4", "early.wav", 0, 900, 7000, 7900, stream_index=1)])
    three.audio_tracks.append(track)
    assert [(asset.asset_id, stream) for asset, stream in lanes.lane_sources(three, track)] == [("early.wav", 0), ("late.wav", 0), ("early.wav", 1)]
    row = lanes.recognizable_lanes(three)[-1]
    assert (row["source_name"], row["source_names"], row["stream_index"], row["record"]) == ("early.wav", ["early.wav", "late.wav"], -1, None)
    assert Path(row["source_path"]).name == "early.wav"


def test_only_files_that_are_used_count_as_multi_track(three, tmp_path):
    assert lanes.has_multitrack_source(three)
    single = opened(tmp_path / "one.mkv", dict(name="一"))
    assert not lanes.has_multitrack_source(single)
    single.media_pool.append(three.media_pool[0])
    assert not lanes.has_multitrack_source(single), "只放在素材庫、沒放到時間軸上的不算"
