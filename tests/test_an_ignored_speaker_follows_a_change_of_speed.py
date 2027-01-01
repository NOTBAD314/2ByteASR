"""忽略某位說話人之後改了影片的速度：收起來的字幕回來時，要和從來沒收起來過一樣。

速度只有 2.0 有，公開主線的剪輯記錄沒有這一種。舊的 2.0 日常不記剪輯，只記「忽略當時影片怎麼排」，那種工程也要回得來。
"""
import copy
from fractions import Fraction

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_a_speaker_set_aside_comes_back_in_place import OWN, film, give, rows
from tests.test_captions_set_aside_follow_the_film import EDITS, changed, named, snapshot
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline import clip_speed
from twobyteasr.timeline.clip_speed import clip_speed_command, clip_timing_command
from twobyteasr.timeline.continuous_clock import ContinuousClock
from twobyteasr.timeline.retime_clock import ClipClock
from twobyteasr.timeline.set_aside_captions import FILM, KEY as NOTED
from twobyteasr.timeline.studio_edit_commands import generate_edit_command
from twobyteasr.timeline.studio_edit_sequence import caption_projection_sequence

APP = QApplication.instance() or QApplication([])


def main_clip(project, number=0):
    track = project.video_tracks[0]
    return track.id, track.clips[number].id


def faster(project, rate=1.5, number=0):
    return clip_speed_command(project, *main_clip(project, number), rate)


def timed(project, **how):
    return clip_timing_command(project, [main_clip(project)], **how)


CHANGES = {
    "faster": [faster], "slower": [lambda p: faster(p, .5)], "twice": [faster, lambda p: faster(p, 2.)],
    "then cut": [faster, EDITS["trim"]], "after a cut": [EDITS["two cuts"], lambda p: faster(p, 1.3, 1)],
    "one part": [EDITS["two cuts"], lambda p: faster(p, .7, 0)], "in the panel": [lambda p: timed(p, rate=1.25)],
}


@pytest.mark.parametrize("steps", CHANGES.values(), ids=CHANGES)
def test_whoever_was_ignored_comes_back_at_the_new_speed(tmp_path, steps):
    straight, project = film(), film()
    give(project, ("PASSER", "ignore"))
    for step in steps:
        step(straight).redo()
        command = step(project)
        before = snapshot(project)
        command.redo()
        after = snapshot(project)
        command.undo()
        assert not changed(before, project)
        command.redo()
        assert not changed(after, project)
    project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    give(project, ("PASSER", OWN))
    assert named(project) == named(straight)
    assert NOTED not in project.studio_state


def test_captions_that_stay_where_they_are_are_not_noted():
    """「字幕不跟著變速」：畫面上的字幕沒有動，收起來的也不動。"""
    project = film()
    before = [row for row in rows(project) if row[4] == "PASSER"]
    give(project, ("PASSER", "ignore"))
    timed(project, rate=1.5, follow_captions=False, ripple=True).redo()
    assert NOTED not in project.studio_state
    give(project, ("PASSER", OWN))
    assert [row for row in rows(project) if row[4] == "PASSER"] == before


@pytest.mark.parametrize("shape", ["linear", "smooth"])
def test_a_speed_that_changes_along_the_way_is_noted_closely_enough(shape):
    """片內連續變速：記下來的折線和原本的曲線，每個字都差不到兩毫秒。"""
    clock = ContinuousClock(60_000, 1, 4, shape)
    moved = clip_speed.Moved(0, 60_000, clock.duration, ClipClock(Fraction(1)), clock)
    straight, project = film(), film()
    clip_speed._captions(straight, moved, ())
    clip_speed._note(project, {"PASSER"}, moved, ())
    edit, = project.studio_state[NOTED]["edits"]
    assert len(edit["points"]) < 500
    clip_speed.captions_that_were_away(project, edit["points"], edit["until"])
    for (*_, ours), (*_, theirs) in zip(rows(straight), rows(project)):
        assert ours and all(a[0] == b[0] and abs(a[1] - b[1]) < 2 and abs(a[2] - b[2]) < 2 for a, b in zip(ours, theirs))


def test_marks_that_no_longer_fit_do_not_keep_a_speaker_away():
    """手動排得很密的逐字標記，加速之後擠不下：人照樣回來，只是那一句改用量到的字時間。"""
    project = film()
    cue = next(cue for cue in project.cues if cue.id == "pass2")
    length, step = cue.end_ms - cue.start_ms, karaoke_timing.MIN_UNIT_MS
    cue.transform = {**cue.transform, karaoke_timing.KEY: karaoke_timing.make_timing(
        cue.text, length, "char", karaoke_timing.split_units(cue.text), [0, step, 2 * step, 3 * step, 4 * step, length], "manual")}
    assert karaoke_timing.status(cue) == "ok"
    give(project, ("PASSER", "ignore"))
    faster(project, 4.).redo()
    give(project, ("PASSER", OWN))
    assert {"pass1", "pass2", "pass3"} <= {row[0] for row in rows(project)}


# ---------------------------------------------------------------- 舊的 2.0 日常留下的工程

@pytest.mark.parametrize("order", [("two cuts",), ("trim", "two cuts"), ("one caption gone",), ("highlight",)], ids=", ".join)
def test_people_ignored_by_an_older_daily_still_come_back(tmp_path, order):
    straight, project = film(), film()
    arrangement = [[part.source_path or "D:/rec.flv", part.source_in_ms, part.source_out_ms, part.timeline_in_ms, part.timeline_out_ms]
                   for part in caption_projection_sequence(project).segments]
    give(project, ("PASSER", "ignore"))
    for name in order:
        EDITS[name](straight).redo()
        EDITS[name](project).redo()
    project.studio_state.pop(NOTED)                                         # 舊版不記剪輯，只記當時的排列
    project.generation_metadata["speaker_recovery"][FILM] = {"PASSER": arrangement}
    project = load_project(save_project(project, tmp_path / "old.2byteproj"))
    EDITS["through a caption"](straight).redo()                             # 新版接著剪：兩種記錄同時在
    EDITS["through a caption"](project).redo()
    before = snapshot(project)
    command = give(project, ("PASSER", OWN))
    after = snapshot(project)
    assert [row[:6] for row in named(project)] == [row[:6] for row in named(straight)]
    assert NOTED not in project.studio_state and FILM not in project.generation_metadata["speaker_recovery"]
    command.undo()
    assert not changed(before, project)
    command.redo()
    assert not changed(after, project)
