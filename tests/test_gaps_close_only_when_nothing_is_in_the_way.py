"""播放頭停在空隙時按 Q／W 只收掉空的那一段；有鎖定或關閉波紋同步的字幕、鎖定的音軌擋著就不做。整組移動時，鎖住的東西留在原位也不影響別人能移多遠。"""
import copy

import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import (
    AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, VideoClip, VideoTrack,
)
from twobyteasr.timeline.studio_caption_timeline import DISABLED_KEY
from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command

APP = QApplication.instance() or QApplication([])


def film(*cues):
    """畫面 0–4 秒與 10–14 秒，中間 6 秒是空的；配樂只在後面 12–14 秒。"""
    project = SubtitleProject(StudioMedia("D:/film.mkv", duration_ms=60_000), cues=[StudioCue(*cue) for cue in cues],
                              speakers=[StudioSpeaker("A", "甲"), StudioSpeaker("B", "乙")])
    project.validate()
    asset = project.media_pool[0].asset_id
    song = MediaAsset("song", "D:/song.wav", "song.wav", "song", 60_000, {"has_video": False}, {"has_audio": True})
    project.media_pool.append(song)
    project.video_tracks[0].clips.clear()
    project.video_tracks[0].locked = False
    sequence_of(project).video_track_locked = False
    project.render_settings["_cue_domain"] = "timeline"
    project.video_tracks.append(VideoTrack("V2", "画面", [VideoClip("one", asset, 0, 4000, 0, 4000, audio_enabled=False),
                                                       VideoClip("two", asset, 20_000, 24_000, 10_000, 14_000, audio_enabled=False)], z_index=1))
    project.audio_tracks.append(AudioTrack("music", "音乐", clips=[AudioClip("tune", "song", 5000, 7000, 12_000, 14_000)]))
    project.validate()
    return project


def picture(project):
    return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms)
            for track in project.video_tracks for clip in track.clips if track.id == "V2"]


def music(project):
    return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms) for track in project.audio_tracks if track.id == "music" for clip in track.clips]


def spoken(project):
    return [(cue.id, cue.start_ms, cue.end_ms) for cue in project.cues]


# ---------------------------------------------------------------- 空隙裡的 Q／W

@pytest.mark.parametrize("action, closed", [("ripple_start", 3000), ("ripple_end", 3000)])
def test_only_the_empty_part_on_that_side_goes(action, closed):
    """播放頭在 7 秒：Q 收掉 4–7 秒、W 收掉 7–10 秒，兩邊都是 3 秒，後面整串往前。"""
    project = film(("before", 1000, 2000, "前面", "A"), ("after", 11_000, 12_000, "后面", "A"))
    playhead_edit_command(project, action, 7000).redo()
    assert picture(project) == [(0, 4000, 0, 4000), (10_000 - closed, 14_000 - closed, 20_000, 24_000)]
    assert spoken(project) == [("before", 1000, 2000), ("after", 11_000 - closed, 12_000 - closed)]


@pytest.mark.parametrize("hold", ["locked", "no ripple"])
@pytest.mark.parametrize("cue, may", [((2000, 4000), True), ((2000, 4001), False), ((11_000, 12_000), False), ((1000, 2000), True)])
def test_a_caption_that_must_stay_holds_the_gap_open_only_when_it_would_move(hold, cue, may):
    """Q 從 4 秒收起：剛好在 4 秒結束的字幕不受影響，晚一毫秒結束就擋住。"""
    project = film(("held", *cue, "不动", "B"))
    if hold == "no ripple":
        project.studio_state[DISABLED_KEY] = ["B"]
    locked = ("B",) if hold == "locked" else ()
    before = copy.deepcopy(project.to_dict())
    if may:
        playhead_edit_command(project, "ripple_start", 7000, locked_speakers=locked).redo()
        assert picture(project)[1][0] == 7000 and spoken(project) == [("held", *cue)]
    else:
        with pytest.raises(ValueError):
            playhead_edit_command(project, "ripple_start", 7000, locked_speakers=locked)
        assert project.to_dict() == before


def test_a_free_caption_inside_the_gap_is_not_deleted():
    project = film(("alone", 5000, 6000, "只有声音", "A"))
    for action, may in (("ripple_start", False), ("ripple_end", True)):
        if may:
            playhead_edit_command(project, action, 7000).redo()
            assert spoken(project) == [("alone", 5000, 6000)] and picture(project)[1][0] == 7000
        else:
            with pytest.raises(ValueError):
                playhead_edit_command(project, action, 7000)
            assert spoken(project) == [("alone", 5000, 6000)] and picture(project)[1][0] == 10_000


@pytest.mark.parametrize("ends", [4000, 4600])
def test_a_locked_sound_before_the_gap_keeps_its_end(ends):
    """鎖定的配樂比畫面晚一點結束：空隙從配樂結束的地方算起，收掉後不會蓋到它。"""
    project = film()
    lane = next(track for track in project.audio_tracks if track.id == "music")
    lane.clips = [AudioClip("tune", "song", 0, ends, 0, ends)]
    lane.locked = True
    project.validate()
    playhead_edit_command(project, "ripple_start", 7000).redo()
    assert picture(project)[1][0] == 10_000 - (7000 - ends) and music(project) == [(0, ends, 0)]


@pytest.mark.parametrize("point", [9000, 9500, 10_000])
def test_the_music_counts_as_something_on_the_timeline(point):
    """配樂在 8–9.5 秒：播放頭在音樂裡就裁音樂，不會把空著的畫面收掉而切斷音樂；Q 也不會收過音樂的結尾。"""
    project = film()
    lane = next(track for track in project.audio_tracks if track.id == "music")
    lane.clips = [AudioClip("tune", "song", 0, 1500, 8000, 9500)]
    lane.locked = True
    project.validate()
    before = copy.deepcopy(project.to_dict())
    with pytest.raises(ValueError):
        playhead_edit_command(project, "ripple_start", point)
    assert project.to_dict() == before
    lane.locked = False
    if point == 9000:
        with pytest.raises(ValueError):
            playhead_edit_command(project, "ripple_end", 9500)
        playhead_edit_command(project, "ripple_end", 9800).redo()
        assert picture(project)[1][0] == 9800 and music(project) == [(8000, 9500, 0)]


# ---------------------------------------------------------------- 整組移動

def test_a_locked_caption_neither_moves_nor_limits_the_group():
    project = film(("early", 500, 1500, "最前", "B"), ("late", 11_000, 12_000, "后面", "A"))
    chosen = ClipSelection(video_ids={"two"}, audio_ids={"tune"}, cue_ids={"early", "late"})
    command = move_selection_command(project, chosen, -3000, locked_speakers={"B"})
    command.redo()
    assert spoken(project) == [("early", 500, 1500), ("late", 8000, 9000)]
    assert picture(project) == [(0, 4000, 0, 4000), (7000, 11_000, 20_000, 24_000)] and music(project) == [(9000, 11_000, 5000)]
    command.undo()
    assert spoken(project) == [("early", 500, 1500), ("late", 11_000, 12_000)] and music(project) == [(12_000, 14_000, 5000)]


def test_the_group_stops_when_its_first_piece_reaches_the_beginning():
    project = film(("early", 2500, 3500, "最前", "A"))
    project.video_tracks[-1].clips = [clip for clip in project.video_tracks[-1].clips if clip.id == "two"]
    move_selection_command(project, ClipSelection(video_ids={"two"}, audio_ids={"tune"}, cue_ids={"early"}), -9000).redo()
    assert spoken(project) == [("early", 0, 1000)] and picture(project)[0][:2] == (7500, 11_500) and music(project)[0][:2] == (9500, 11_500)


def test_a_locked_music_track_stays_when_the_group_moves():
    project = film(("late", 11_000, 12_000, "后面", "A"))
    next(track for track in project.audio_tracks if track.id == "music").locked = True
    chosen = ClipSelection(video_ids={"two"}, audio_ids={"tune"}, cue_ids={"late"})
    try:
        move_selection_command(project, chosen, 2000).redo()
    except ValueError:
        assert picture(project)[1][0] == 10_000
    else:
        assert picture(project)[1][0] == 12_000 and spoken(project) == [("late", 13_000, 14_000)]
    assert music(project) == [(12_000, 14_000, 5000)]


def test_nothing_that_may_move_is_refused():
    project = film(("early", 500, 1500, "最前", "B"))
    before = copy.deepcopy(project.to_dict())
    for chosen in (ClipSelection(cue_ids={"early"}), ClipSelection(video_ids={"gone"}, cue_ids={"early"})):
        with pytest.raises(ValueError):
            move_selection_command(project, chosen, 1000, locked_speakers={"B"})
    assert project.to_dict() == before
