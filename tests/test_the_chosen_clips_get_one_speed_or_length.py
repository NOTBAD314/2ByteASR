"""多選的片段一次改倍速或時長：字幕跟不跟、後面動不動、鎖住的軌，還有舊版只認到 8 倍。

該在哪裡，用有理數從片段自己算（``in_step``），或和一段一段改的結果比。
"""
import copy
import random
from fractions import Fraction

import pytest

from tests.test_a_clip_at_another_speed_keeps_everything_in_step import (LINES, LONG, clips, do, everything, film, in_step, lyrics,
                                                                         now, seen, words)
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, VideoClip, VideoTrack, load_project, save_project
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command, track_curve
from twobyteasr.timeline.clip_speed import set_speed_command
from twobyteasr.timeline.clip_speed_batch import (EACH, SPEED, TOTAL, NoRoom, TooFastForOlderVersions, plan, shared_out, speed_command,
                                                  speeds_now, stays_behind, too_fast_for_older_versions)
from twobyteasr.timeline.studio_caption_timeline import DISABLED_KEY
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, sequence_of

CUTS = [2333, 3_600_200, 10_800_333]            # 第一刀、第三刀在兩個字之間，第二刀切在一個字中間


def cut_film(managed=None, cuts=CUTS):
    project = film(managed)
    for moment in cuts:
        do(project, playhead_edit_command, "split", moment)
    return project, [clip.id for clip in project.video_tracks[0].clips]


def change(project, ids, mode, value, **choices):
    command = speed_command(project, plan(project, ids, mode, value, **choices))
    command.redo()
    return command


def captions(project):
    return {cue.id: (cue.start_ms, cue.end_ms) for cue in copy.copy(project).cues}


# ---------------------------------------------------------------- 多選

@pytest.mark.parametrize("speed", ["1/3", "3/2", "8"])
@pytest.mark.parametrize("managed", [False, True], ids=["plain", "from file"])
def test_several_at_once_is_one_after_another_and_one_undo_step(speed, managed, tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    one, ids = cut_film(tmp_path / "a" if managed else None)
    each, other = cut_film(tmp_path / "b" if managed else None)
    before = everything(one)
    made = plan(one, [ids[2], ids[0]], SPEED, speed)
    command = speed_command(one, made)
    assert everything(one) == before                                    # 算好、做好指令都還沒動到工程
    command.redo()
    for number in (0, 2):
        do(each, set_speed_command, other[number], speed)
    assert clips(one) == clips(each) and words(one) == words(each) and captions(one) == captions(each)
    in_step(one)
    after = everything(one)
    command.undo()
    assert everything(one) == before
    command.redo()
    assert everything(one) == after
    assert made.delta == clips(one)[-1][3] - LONG == made.moves_on


@pytest.mark.parametrize("locked", [[], ["S01"]], ids=["free", "one locked"])
def test_everything_that_is_kept_for_the_captions_is_as_after_one_clip_at_a_time(locked):
    """多選時離得遠的字幕先放一邊、最後一次搬：每句留下的一切都要和一段一段改時一樣。"""
    one, ids = cut_film(cuts=[1_500, 2_333, 3_600_200, 3_601_500, 10_800_333])
    one.studio_state["locked_speakers"] = locked
    each = copy.deepcopy(one)
    for speed, chosen in (("7/3", ids), ("1/2", ids[1:4]), ("3/2", [ids[0], ids[5]]), ("1", ids)):
        change(one, chosen, SPEED, speed)
        for clip_id in chosen:
            do(each, set_speed_command, clip_id, speed)
        assert seen(one) == seen(each)


@pytest.mark.parametrize("seed", range(6))
def test_all_of_them_last_together_exactly_as_long_as_asked(seed):
    random.seed(seed)
    project, ids = cut_film()
    chosen = random.sample(ids, random.randint(1, 4))
    whole = sum(clip.source_out_ms - clip.source_in_ms for clip in project.video_tracks[0].clips if clip.id in chosen)
    for total in (random.randint(whole // 7, whole), random.randint(whole, whole * 3), whole // 8 + 4):
        change(project, chosen, TOTAL, total)
        found = [clip for clip in project.video_tracks[0].clips if clip.id in chosen]
        assert sum(clip.timeline_out_ms - clip.timeline_in_ms for clip in found) == total
        assert max(clip.playback_rate for clip in found) <= 8
        in_step(project)
    change(project, chosen, SPEED, 1)
    assert clips(project) == clips(cut_film()[0]) and words(project) == words(cut_film()[0])


def test_each_of_them_gets_the_same_length():
    project, ids = cut_film()
    change(project, ids[1:3], EACH, 1_000_000)
    assert [stop - start for _a, _b, start, stop in clips(project)][1:3] == [1_000_000, 1_000_000]
    in_step(project)


@pytest.mark.parametrize("films, total", [([1001, 3, 1, 7], 130), ([9, 9, 9], 3), ([12, 12, 12], 7), ([4000, 1], 501), ([5, 7], 40)])
def test_very_short_clips_share_a_length_and_none_is_over_the_limit(films, total):
    lengths = shared_out(films, total)
    assert sum(lengths) == total and all(length >= max(1, round(Fraction(film, 8))) for film, length in zip(films, lengths))


def test_nothing_to_change_says_so():
    project, ids = cut_film()
    for made in (plan(project, ids, SPEED, 1), plan(project, ids, TOTAL, LONG), plan(project, ids[:1], EACH, CUTS[0])):
        assert made.changes == () and made.delta == 0
        with pytest.raises(ValueError, match="没有改变"):
            speed_command(project, made)


# ---------------------------------------------------------------- 後面不動

def rest(project, *, skip):
    """除了這些片段和裡面的字，其他一切。"""
    return [row for number, row in enumerate(clips(project)) if number not in skip]


@pytest.mark.parametrize("chosen", [[0], [1], [2], [0, 1, 2, 3]], ids=str)
@pytest.mark.parametrize("speed", ["3/2", "7/3", "8"])
def test_without_ripple_a_faster_clip_leaves_a_gap_and_the_rest_stays(chosen, speed):
    project, ids = cut_film()
    before, starts = everything(project), [row[2] for row in clips(project)]
    others, spoken = rest(project, skip=chosen), words(project)
    command = change(project, [ids[number] for number in chosen], SPEED, speed, ripple=False)
    assert rest(project, skip=chosen) == others and [row[2] for row in clips(project)] == starts
    in_step(project)
    for n, (_speaker, edges) in enumerate(LINES):
        for k, (a, b) in enumerate(zip(edges, edges[1:])):
            where = next(number for number, row in enumerate(clips(project)) if row[0] <= a < row[1])
            if where not in chosen and b <= clips(project)[where][1]:
                key = f"{chr(0x7530 + n)}{chr(0x5c71 + k)}"
                assert words(project)[key] == spoken[key]
    after = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


@pytest.mark.parametrize("speed", ["2", "8"])
def test_a_gap_can_be_filled_again_and_everything_is_where_it_was(speed):
    project, ids = cut_film()
    before, spoken = clips(project), words(project)
    change(project, ids, SPEED, speed, ripple=False)
    assert clips(project) != before
    change(project, ids, SPEED, 1, ripple=False)
    assert clips(project) == before and words(project) == spoken


def test_without_room_a_slower_clip_is_refused_and_says_how_much_is_missing():
    project, ids = cut_film()
    before = everything(project)
    with pytest.raises(NoRoom) as said:
        plan(project, [ids[1]], SPEED, "1/2", ripple=False)
    assert (said.value.room_ms, said.value.need_ms) == (0, CUTS[1] - CUTS[0])
    change(project, [ids[1]], SPEED, 4, ripple=False)
    with pytest.raises(NoRoom) as said:
        plan(project, [ids[1]], SPEED, "1/2", ripple=False)
    assert said.value.room_ms > 0
    change(project, [ids[1]], SPEED, 1, ripple=False)
    assert seen(project)["cues"] == before["cues"]
    change(project, [ids[3]], SPEED, "1/2", ripple=False)               # 後面沒有片段，多長都放得下
    in_step(project)


def test_a_caption_that_waits_in_the_gap_is_not_run_over():
    project, ids = cut_film(cuts=[1_000_000, 1_100_000])
    change(project, [ids[1]], SPEED, 4, ripple=False)
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    SetCueFieldsCommand(project, "c0", {"start_ms": 1_030_000, "end_ms": 1_031_000}, "移到空位").redo()
    SetCueFieldsCommand(project, "c3", {"start_ms": 1_007_000, "end_ms": 1_024_900}, "移到片段裡").redo()
    before = everything(project)
    with pytest.raises(ValueError, match="空位里已经有字幕"):
        change(project, [ids[1]], SPEED, 1, ripple=False)
    assert everything(project) == before


def test_marks_chapters_music_and_volume_after_the_clip_stay_and_those_in_it_go_along():
    from twobyteasr.playback.chapter_progress_bar import KEY as CHAPTERS
    project, ids = cut_film()
    a, b = CUTS[0], CUTS[1]
    middle, sequence = a + 600_000, sequence_of(project)
    sequence.markers = [TimelineMarker("in", middle, "裡面"), TimelineMarker("edge", b, "下一段開頭"), TimelineMarker("out", b + 5_000, "後面")]
    sequence.in_point_ms, sequence.out_point_ms = b, b + 9_000
    project.studio_state[CHAPTERS] = dict(enabled=True, chapters=[
        dict(id="1", start_ms=0, end_ms=middle, title="一"), dict(id="2", start_ms=middle, end_ms=b, title="二"),
        dict(id="3", start_ms=b, end_ms=b + 9_000, title="三")])
    lane = next(track.id for track in project.audio_tracks if any(clip.linked_video_clip_id == ids[1] for clip in track.clips))
    curve = GainCurve((Keyframe(a, 0., "linear"), Keyframe(b + 60_000, -12., "smooth"), Keyframe(b + 90_000, 3., "hold")))
    do(project, lambda p: replace_curve_command(p, lane, "manual", curve))
    change(project, [ids[1]], SPEED, 2, ripple=False)
    end = a + (b - a + 1) // 2
    assert {mark.id: mark.time_ms for mark in sequence_of(project).markers} == {"in": a + 300_000, "edge": b, "out": b + 5_000}
    assert (sequence_of(project).in_point_ms, sequence_of(project).out_point_ms) == (b, b + 9_000)
    assert [(row["start_ms"], row["end_ms"]) for row in project.studio_state[CHAPTERS]["chapters"]] == [
        (0, a + 300_000), (a + 300_000, b), (b, b + 9_000)]
    assert next((clip.timeline_in_ms, clip.timeline_out_ms) for clip in project.audio_tracks[-1].clips) == (500, 600_500)
    after = track_curve(project, lane)
    for moment in (a, a + 100_000, middle, b - 1):                      # 片段裡：同一刻錄影同樣大聲
        assert abs(after.at(a + (moment - a) / 2) - curve.at(moment)) < .01
    for moment in range(b, b + 100_000, 7_000):                         # 後面：原來的地方原來的大小
        assert abs(after.at(moment) - curve.at(moment)) < .06
    assert end < b


def test_karaoke_and_lyrics_over_the_end_of_the_clip_keep_their_words():
    """一句唱到下一段去：片段裡的字變快，後面的字留在原來的時刻，K 軸仍然算數。"""
    project, ids = cut_film()
    cue = next(cue for cue in project.cues if cue.id == "c3")
    marks = [0, 333, 984]
    cue.transform = {**(cue.transform or {}), karaoke_timing.KEY: dict(
        version=karaoke_timing.VERSION, text=cue.text, split="char", spans=[[0, 2], [2, 4]], marks=marks, duration_ms=984)}
    assert karaoke_timing.status(cue) == "ok"
    change(project, [ids[1]], SPEED, 2, ripple=False)
    cue = next(cue for cue in project.cues if cue.id == "c3")
    assert karaoke_timing.status(cue) == "ok"
    sung = [cue.start_ms + mark for mark in karaoke_timing.timing_of(cue)["marks"]]
    assert abs(sung[0] - now(project, 3_600_017)) <= 1 and sung[1:] == [3_600_350, 3_601_001]


# ---------------------------------------------------------------- 字幕不跟

@pytest.mark.parametrize("ripple", [True, False])
def test_captions_can_be_left_where_they_are(ripple):
    project, ids = cut_film()
    other, same = cut_film()
    before, spoken = captions(project), words(project)
    command = change(project, [ids[0], ids[2]], SPEED, 2, ripple=ripple, captions=False)
    change(other, [same[0], same[2]], SPEED, 2, ripple=ripple)
    assert captions(project) == before and words(project) == spoken and clips(project) == clips(other)
    assert command.skipped_caption_speakers == frozenset()              # 自己選的，不用再說「部分字幕軌保持原位」


# ---------------------------------------------------------------- 舊版只認到 8 倍

def test_faster_than_older_versions_know_is_refused_and_changes_nothing():
    project, ids = cut_film()
    before, whole = everything(project), LONG
    for mode, value in ((SPEED, "8.01"), (SPEED, 100), (TOTAL, whole // 8 - 5), (EACH, 20)):
        with pytest.raises(TooFastForOlderVersions, match="8 倍") as said:
            plan(project, ids, mode, value)
        assert said.value.least_ms >= whole // 8 - 5 or mode == EACH
    assert everything(project) == before
    made = plan(project, ids, SPEED, 8)
    assert plan(project, ids, TOTAL, made.after).after == made.after    # 說出來的最短時長真的做得到
    change(project, ids, SPEED, 8)
    assert not too_fast_for_older_versions([*project.video_tracks, *project.audio_tracks])


def test_a_sound_that_would_become_too_fast_is_refused_too():
    """片段只到 4 倍，巢狀外面那段本來就 3 倍的聲音會變成 12 倍。"""
    from twobyteasr.timeline import clip_speed_batch, nest_sound
    project, ids = cut_film(cuts=[60_000])
    project.audio_tracks.append(AudioTrack("X", "X", [AudioClip("own", "music", 0, 30_000, 0, 10_000, playback_rate=3.)]))
    project.validate()
    before, real = everything(project), nest_sound.going_with
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(nest_sound, "going_with", lambda p, found: {"own"} if ids[0] in found else real(p, found))
        with pytest.raises(TooFastForOlderVersions):
            speed_command(project, plan(project, [ids[0]], SPEED, 4))
        speed_command(project, plan(project, [ids[0]], SPEED, 2))
    assert everything(project) == before
    assert clip_speed_batch.OLD_SPEED_LIMIT == 8


def test_a_clip_that_is_already_faster_does_not_block_the_others_and_can_be_slowed():
    project, ids = cut_film()
    do(project, set_speed_command, ids[3], 20)
    assert list(too_fast_for_older_versions(project.video_tracks).values()) == [20.]
    change(project, [ids[0]], SPEED, 2)
    assert speeds_now(project, ids) == [1., 2., 20.]
    change(project, [ids[3]], SPEED, 8)
    assert not too_fast_for_older_versions(project.video_tracks)


# ---------------------------------------------------------------- 鎖住的軌

def test_clips_on_a_locked_track_are_left_out_and_locked_tracks_are_named():
    project, ids = cut_film()
    asset = project.video_tracks[0].clips[0].asset_id
    project.video_tracks.append(VideoTrack("V2", "疊加", [VideoClip("top", asset, 0, 4_000, 5_000, 9_000, audio_enabled=False)]))
    project.validate()
    top = next(track for track in project.video_tracks if any(clip.id == "top" for clip in track.clips))
    top.locked = True
    next(track for track in project.audio_tracks if any(clip.id == "song" for clip in track.clips)).locked = True
    project.studio_state["locked_speakers"] = ["S01"]
    project.studio_state[DISABLED_KEY] = []
    made = plan(project, [ids[0], "top"], SPEED, 2)
    assert made.left_out == ("top",) and made.chosen == 1
    assert stays_behind(project, made) == ["疊加", "BGM", "乙"]
    assert stays_behind(project, plan(project, [ids[0]], SPEED, 2, ripple=False)) == ["BGM", "乙"]       # 只有和片段重疊的
    assert stays_behind(project, plan(project, [ids[0]], SPEED, 2, captions=False)) == ["疊加", "BGM"]
    before = captions(project)
    command = change(project, [ids[0], "top"], SPEED, 2)
    assert command.skipped_caption_speakers == {"S01"}
    assert next(clip for clip in top.clips) == next(clip for track in project.video_tracks for clip in track.clips if clip.id == "top")
    assert all(captions(project)[key] == before[key] for key in ("c2", "c4"))
    with pytest.raises(ValueError, match="锁定"):
        plan(project, ["top"], SPEED, 2)
    with pytest.raises(ValueError, match="先在时间轴上选中"):
        plan(project, [], SPEED, 2)


def test_a_locked_sound_of_the_clip_says_which_track_to_unlock():
    project, ids = cut_film()
    lane = next(track for track in project.audio_tracks if any(clip.linked_video_clip_id == ids[0] for clip in track.clips))
    lane.locked = True
    with pytest.raises(ValueError, match="关联音轨"):
        plan(project, [ids[0]], SPEED, 2)


def test_a_clip_on_another_track_never_moves_the_ones_after_it():
    project, ids = cut_film()
    asset = project.video_tracks[0].clips[0].asset_id
    project.video_tracks.append(VideoTrack("V2", "V2", [VideoClip("top", asset, 0, 4_000, 5_000, 9_000, audio_enabled=False),
                                                        VideoClip("next", asset, 0, 4_000, 10_000, 14_000, audio_enabled=False)]))
    project.validate()
    main = clips(project)
    made = plan(project, ["top"], SPEED, 2)
    assert (made.delta, made.moves_on) == (-2_000, 0)
    change(project, ["top"], SPEED, 2)
    lane = next(track for track in project.video_tracks if any(clip.id == "top" for clip in track.clips))
    assert [(clip.timeline_in_ms, clip.timeline_out_ms) for clip in lane.clips] == [(5_000, 7_000), (10_000, 14_000)]
    assert clips(project) == main
    with pytest.raises(NoRoom) as said:
        plan(project, ["top"], SPEED, "1/2")
    assert (said.value.room_ms, said.value.need_ms) == (3_000, 6_000)


# ---------------------------------------------------------------- 存檔重開、再剪、撤銷

@pytest.mark.parametrize("ripple", [True, False])
@pytest.mark.parametrize("seed", range(3))
def test_saved_reopened_cut_and_taken_back(seed, ripple, tmp_path):
    random.seed(seed)
    project, ids = cut_film(tmp_path)
    done, states = [], [everything(project)]
    for number in range(8):
        found = [clip.id for clip in project.video_tracks[0].clips]
        if number % 3 == 1:
            row = random.choice([row for row in clips(project) if row[3] - row[2] > 2_000])
            done.append(do(project, playhead_edit_command, "split", random.randint(row[2] + 500, row[3] - 500)))
        else:
            chosen = random.sample(found, random.randint(1, min(3, len(found))))
            try:
                done.append(change(project, chosen, SPEED, random.choice(["1/2", "4/3", "2", "8", "1"]), ripple=ripple))
            except ValueError as said:
                assert "没有改变" in str(said) or not ripple
        if len(states) <= len(done):
            states.append(everything(project))
        in_step(project)
    again = load_project(save_project(project, tmp_path / "again.2byteproj"))
    assert clips(again) == clips(project) and words(again) == words(project)
    change(again, [again.video_tracks[0].clips[0].id], EACH, 1_000, ripple=ripple)
    in_step(again)
    for command, state in zip(reversed(done), reversed(states[:-1])):
        command.undo()
        assert everything(project) == state
