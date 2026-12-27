"""聲音量過或算好以後，只要會改變聽到的東西就得重來；聲音比畫面晚開始的檔案，要照它晚多少播放。"""
import copy
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest

from tests.test_track_solo_delete import app, project  # noqa: F401  (fixture)
from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
from twobyteasr.playback.project_loudness import baseline_identity
from twobyteasr.timeline.studio_media_pool import set_video_track_state


def video(project, key="V2"):
    return next(track for track in project.video_tracks if track.id == key)


def lane(project, key="AX"):
    return next(track for track in project.audio_tracks if track.id == key)


CHANGES = {
    "片段音量": lambda p: setattr(lane(p).clips[0], "gain_db", -6.0),
    "片段速度": lambda p: setattr(lane(p).clips[0], "playback_rate", 1.5),
    "從來源的別處開始": lambda p: setattr(lane(p).clips[0], "source_in_ms", 500),
    "在來源的別處結束": lambda p: setattr(lane(p).clips[0], "source_out_ms", 1500),
    "移到別的時間": lambda p: setattr(lane(p).clips[0], "timeline_in_ms", 300),
    "提早結束": lambda p: setattr(lane(p).clips[0], "timeline_out_ms", 1500),
    "換另一條音軌": lambda p: setattr(lane(p).clips[0], "stream_index", 1),
    "停用片段": lambda p: setattr(lane(p).clips[0], "enabled", False),
    "關掉影片的聲音": lambda p: setattr(video(p).clips[0], "audio_enabled", False),
    "軌道靜音": lambda p: set_video_track_state(p, "V2", muted=True),
    "只聽一軌": lambda p: setattr(lane(p), "soloed", True),
    "軌道音量": lambda p: p.studio_state.setdefault("audio_track_gain_db", {}).update(AX=-3.0),
    "音量關鍵幀": lambda p: p.studio_state.update(audio_keyframes={"AX": [{"at": 0, "db": -3.0}]}),
    "轉場": lambda p: p.studio_state.update(clip_transitions=[{"id": "t", "duration_ms": 300}]),
    "跟著哪條畫面": lambda p: p.studio_state.update(selected_video_track_id="V2"),
    "素材離線": lambda p: setattr(p.media_pool[-1], "offline", True),
    "素材換檔": lambda p: setattr(p.media_pool[-1], "canonical_source", "別的.mp4"),
    "素材的聲音資料": lambda p: p.media_pool[-1].audio_metadata.update(sample_rate=44100),
    "刪掉片段": lambda p: lane(p).clips.clear(),
    "輸出取樣率": lambda p: p.render_settings.update(audio_sample_rate=44100),
}
QUIET = {
    "整體音量": lambda p: p.studio_state.update(project_gain_db=-4.0),
    "播放頭": lambda p: p.studio_state.update(playhead_ms=1234),
    "字幕文字": lambda p: setattr(p.cues[0], "text", "改過的字"),
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_loudness_reading_expires_when_the_mix_changes(project, name):
    """響度是對整個混音量的：任何會改變聲音的改動之後，舊讀數不能再用；沒有改過的同一份工程則一直有效。"""
    untouched, before = copy.deepcopy(project), baseline_identity(project)
    CHANGES[name](project)
    assert baseline_identity(project) != before == baseline_identity(untouched)


@pytest.mark.parametrize("name", QUIET)
def test_a_loudness_reading_survives_what_nobody_hears(project, name):
    """整體音量是量完才乘上去的；移動播放頭、改字幕也不影響聲音。"""
    before = baseline_identity(project)
    QUIET[name](project)
    assert baseline_identity(project) == before


def start(project, **metadata):
    asset = next(asset for asset in project.media_pool if asset.asset_id == video(project).clips[0].asset_id)
    asset.audio_metadata = {"has_audio": True, **metadata}
    return {layer["track_id"]: layer["stream_start_ms"] for layer in preview_audio_layers(capture_audio_graph(project), 500)}["V2"]


def test_sound_that_begins_after_the_picture_is_played_that_much_later(project):
    """聲音比容器晚開始多少，就晚多少播；不到 1 毫秒的差距當成同時。"""
    stream = lambda ms, ordinal=0: {"ordinal": ordinal, "index": ordinal + 1, "start_ms": ms}
    assert start(project, streams=[stream(279)]) == 279
    assert start(project, streams=[stream(.4)]) == start(project, streams=[stream(-30)]) == start(project, streams=[stream(0)]) == 0
    assert start(project, streams=[stream(1)]) == 1
    for sound in project.audio_tracks:                                    # 第二條音軌用它自己的起點
        for clip in sound.clips:
            if clip.linked_video_clip_id == video(project).clips[0].id:
                clip.stream_index = 1
    assert start(project, streams=[stream(279), stream(35, 1)]) == 35


def test_a_file_measured_before_streams_were_listed_starts_its_sound_at_the_same_place(project):
    """舊工程只記了整個檔案與聲音各自的起點：相減就是聲音晚了多少，早開始的當成同時。"""
    assert start(project, start_time_ms=1679, source_start_ms=1400) == 279
    assert start(project, start_time_ms=279) == 279
    assert start(project, start_time_ms=1400, source_start_ms=1400) == start(project, start_time_ms=100, source_start_ms=1400) == 0
    assert start(project, start_time_ms="?", source_start_ms=None) == start(project) == 0
