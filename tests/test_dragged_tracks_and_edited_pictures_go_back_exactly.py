"""拖曳字幕軌、改片段畫面、時間軸上找附近的片段：只動該動的，鎖定的不動，找到的一個都不少，復原後一模一樣；每句實際聲音的起訖和可靠程度照量到的說。"""
import copy
import random
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401
from twobyteasr.projects.studio_project import MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.timeline.acoustic_span import acoustic_span, cache_key
from twobyteasr.timeline.clip_composition_edit import edited_clips
from twobyteasr.timeline.media_lane_index import LaneIndex, index_for
from twobyteasr.timeline.studio_caption_timeline import KEY
from twobyteasr.timeline.subtitle_track_drag import reorder_subtitle_track, reordered, shifted_speakers


# --- 字幕軌 -----------------------------------------------------------------

@pytest.mark.parametrize("source, target, order", [("a", "c", "bcad"), ("d", "a", "dabc"), ("b", "c", "acbd"), ("c", "b", "acbd"), ("a", "a", "abcd"), ("x", "a", "abcd"), ("a", "x", "abcd")])
def test_a_track_takes_the_place_it_is_dropped_on(source, target, order):
    assert "".join(reordered("abcd", source, target)) == order


@pytest.mark.parametrize("lines, origin, target, locked, moved", [
    (dict(one="a"), "a", "c", "", dict(one="c")), (dict(one="a", two="b"), "a", "b", "", dict(one="b", two="c")), (dict(one="c", two="d"), "d", "b", "", dict(one="a", two="b")),
    (dict(one="a", two="d"), "a", "b", "", {}), (dict(one="a", two="b"), "b", "a", "", {}),                                    # 有一句會跑出去：整批不動
    (dict(one="a", two="b"), "a", "b", "c", {}), (dict(one="a"), "a", "c", "b", dict(one="c")),                                # 落在鎖定的軌：不動；只是經過沒關係
    (dict(one="a"), "a", "a", "", {}), (dict(one="a"), "x", "b", "", {}), (dict(one="a"), "a", "x", "", {}), (dict(one="x"), "a", "b", "", {}), ({}, "a", "b", "", {})])
def test_selected_lines_move_together_or_not_at_all(lines, origin, target, locked, moved):
    assert shifted_speakers(lines, "abcd", origin, target, locked) == moved


class Page:
    """只有拖曳會碰到的部分：工程、復原清單、時間軸目前的軌順序。"""

    def __init__(self, project, shown):
        from PySide6.QtGui import QUndoStack
        self.project, self.undo_stack, self.redrawn = project, QUndoStack(), 0
        self.timeline = SimpleNamespace(speaker_ids=lambda: list((project.studio_state or {}).get("speaker_track_order") or shown), reindex_project=lambda: None, update=self.draw)

    def draw(self):
        self.redrawn += 1


@pytest.mark.parametrize("saved", [None, ["S1", "S0", "S2"]])
def test_dropping_a_track_is_one_step_that_can_be_taken_back(saved):
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=[StudioCue(f"c{index}", index * 1000, index * 1000 + 900, "字", speaker_id=f"S{index}") for index in range(3)])
    project.validate()
    if saved:
        project.studio_state["speaker_track_order"] = list(saved)
    page = Page(project, ["S0", "S1", "S2"])
    before = page.timeline.speaker_ids()
    assert not reorder_subtitle_track(page, "S0", "S0") and not reorder_subtitle_track(page, "S9", "S0") and page.undo_stack.count() == 0
    assert reorder_subtitle_track(page, "S2", before[0]) and page.timeline.speaker_ids() == ["S2", *before[:2]] and page.undo_stack.count() == 1 and page.redrawn
    page.undo_stack.undo()
    assert page.timeline.speaker_ids() == before
    page.undo_stack.redo()
    assert page.timeline.speaker_ids() == ["S2", *before[:2]]
    page.project = None
    assert reorder_subtitle_track(page, "S2", "S0") is False


# --- 時間軸上找片段 ---------------------------------------------------------

def clips(seed, count=40):
    pick, rows = random.Random(seed), []
    for index in range(count):
        start = pick.randrange(0, 20000)
        rows.append(SimpleNamespace(id=index, timeline_in_ms=start, timeline_out_ms=start + pick.choice([40, 500, 3000])))
    return rows


@pytest.mark.parametrize("seed", range(4))
def test_everything_in_view_is_found_in_its_own_order(seed):
    rows, pick = clips(seed), random.Random(seed + 50)
    lane = LaneIndex(rows)
    for _ in range(200):
        start = pick.randrange(-500, 23000)
        end = start + pick.choice([0, 1, 100, 4000])
        found = lane.window(start, end)
        assert [row.id for row in found] == sorted(row.id for row in found)
        wanted = {row.id for row in rows if row.timeline_in_ms <= end and row.timeline_out_ms >= start}
        assert wanted <= {row.id for row in found}


def test_a_small_window_of_a_long_track_does_not_draw_the_whole_track():
    rows = [SimpleNamespace(id=index, timeline_in_ms=index * 1000, timeline_out_ms=index * 1000 + 1000) for index in range(2000)]
    lane = LaneIndex(rows)
    assert {500, 501} <= {row.id for row in lane.window(500500, 501500)} and len(lane.window(500500, 501500)) <= 5
    assert [row.id for row in lane.window(0, 0)][:1] == [0] and rows[-1] in lane.window(1999999, 5000000)


@pytest.mark.parametrize("seed", range(4))
def test_the_edges_near_a_time_say_whose_and_which(seed):
    rows, pick = clips(seed), random.Random(seed + 90)
    lane = LaneIndex(rows)
    for _ in range(200):
        at, reach = pick.randrange(0, 23000), pick.choice([0, 10, 300])
        found = [(time, row.id, end) for time, row, end in lane.near(at, reach)]
        assert found == sorted((time, row.id, end) for row in rows for end, time in enumerate((row.timeline_in_ms, row.timeline_out_ms)) if abs(time - at) <= reach)


def film():
    asset = MediaAsset("m", canonical_source="沒有.mp4", duration_ms=60000, video_metadata={"has_video": True, "width": 100, "height": 100, "fps": 25}, audio_metadata={"has_audio": True})
    clip = lambda name, start: VideoClip(name, "m", start, start + 1000, start, start + 1000)
    project = SubtitleProject(media=StudioMedia("沒有.mp4", duration_ms=60000), cues=[], media_pool=[asset], video_tracks=[VideoTrack("V1", "畫面", clips=[clip("a", 0), clip("b", 1000)]), VideoTrack("V2", "上層", clips=[clip("c", 0)])])
    project.validate()
    return project


def test_the_index_follows_the_project():
    project = film()
    lower, upper = project.video_tracks
    first = index_for(project, lower)
    assert index_for(project, lower) is first and [row.id for row in index_for(project, upper).window(0, 60000)] == ["c"]
    command = edited_clips(project, ["b"], "移動", lambda working: setattr(working.video_tracks[0].clips[1].transform, "position_x", .3))
    command.redo()
    assert [row is lower.clips[index] for index, row in enumerate(index_for(project, lower).window(0, 60000))] == [True, True]


# --- 片段的畫面 -------------------------------------------------------------

def looks(project):
    return copy.deepcopy([(clip.id, clip.effects, vars(clip.transform)) for track in project.video_tracks for clip in track.clips])


def test_changing_one_picture_changes_only_what_was_changed_and_goes_back():
    project = film()
    first = project.video_tracks[0].clips[0]
    first.effects.update(brightness=.1, look="舊的", kept={"deep": [1]})
    before, others = looks(project), project.video_tracks[1].clips[0]

    def change(working):
        clip = working.video_tracks[0].clips[0]
        clip.effects["brightness"] = .4
        clip.effects["新的"] = {"值": 1}
        del clip.effects["look"]
        clip.transform.position_x = .25
    command = edited_clips(project, ["a"], "調整畫面", change)
    assert looks(project) == before and command.text() == "調整畫面"                                             # 還沒按下去
    command.redo()
    now = project.video_tracks[0].clips[0]
    assert (now.effects["brightness"], now.effects["新的"], "look" in now.effects, now.effects["kept"], now.transform.position_x) == (.4, {"值": 1}, False, {"deep": [1]}, .25)
    assert project.video_tracks[1].clips[0] is others and looks(project)[1:] == before[1:]
    after = looks(project)
    now.effects["別人後來改的"] = 7
    command.undo()
    assert looks(project)[0][1] == {**before[0][1], "別人後來改的": 7} and looks(project)[0][2] == before[0][2]             # 復原只退回自己改的那幾項
    command.redo()
    assert looks(project)[0][1] == {**after[0][1], "別人後來改的": 7}


def test_nothing_changed_makes_no_step_and_locked_or_missing_is_refused():
    project = film()
    assert edited_clips(project, ["a"], "x", lambda working: None) is None
    assert edited_clips(project, ["a"], "x", lambda working: setattr(working.video_tracks[0].clips[0].transform, "position_x", project.video_tracks[0].clips[0].transform.position_x)) is None
    with pytest.raises(KeyError):
        edited_clips(project, ["a", "沒有"], "x", lambda working: None)
    before = looks(project)
    project.video_tracks[0].locked = True
    with pytest.raises(ValueError, match="锁定"):
        edited_clips(project, ["a"], "x", lambda working: setattr(working.video_tracks[0].clips[0].transform, "position_x", .7))
    assert looks(project) == before and edited_clips(project, ["c"], "x", lambda working: setattr(working.video_tracks[1].clips[0].transform, "position_x", .7)) is not None


# --- 實際的聲音 -------------------------------------------------------------

def spoken(grades):
    cue = StudioCue("a", 900, 3000, "今天我们去", evidence_refs=["seg"])
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=[cue], asr_evidence={"seg": {"words": [dict(text=word, start_ms=start, end_ms=end) for word, start, end in (("今天", 1100, 1500), ("我们", 1500, 1900), ("去", 2100, 2600))]}})
    project.validate()
    project.studio_state = {**(project.studio_state or {}), KEY: {"version": 1, "instances": {"a": {"text": cue.text, "boundaries": grades}}}}
    return project, project.cues[0]


@pytest.mark.parametrize("first, last, expected, confirmed", [
    (dict(grade="independent"), dict(grade="independent"), ("independent", "independent"), True), (dict(grade="independent"), dict(grade="unreliable"), ("independent", "unreliable"), False),
    (dict(grade="unreliable", reason="unmeasured_start"), dict(grade="independent"), ("unmeasured", "independent"), False), (None, dict(grade=""), ("ungraded", "ungraded"), False)])
def test_the_sound_of_a_line_is_told_apart_from_how_long_it_is_shown(first, last, expected, confirmed):
    project, cue = spoken([dict(row, pos=at) for at, row in ((0, first), (5, last)) if row])
    span = acoustic_span(project, cue)
    assert (span.start_ms, span.end_ms) == (1100, 2600) and (span.start_grade, span.end_grade) == expected and span.confirmed is confirmed
    cue.text = "完全不同的話"
    assert acoustic_span(project, cue) is None


def test_a_remembered_sound_is_measured_again_after_any_change():
    project, cue = spoken([dict(pos=0, grade="independent")])
    keys = {cache_key(project, cue)}
    for name, value in (("end_ms", 3100), ("start_ms", 800), ("text", "今天我们去吧")):
        setattr(cue, name, value)
        keys.add(cache_key(project, cue))
    project.studio_state[KEY]["instances"]["a"] = {"text": cue.text, "boundaries": [dict(pos=0, grade="independent"), dict(pos=6, grade="unreliable")]}
    keys.add(cache_key(project, cue))
    assert len(keys) == 5
