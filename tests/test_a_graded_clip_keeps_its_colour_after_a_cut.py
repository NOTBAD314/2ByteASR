"""調色會隨時間變化的片段剪開、剪掉一段或取精華之後，留下來的每一格顏色都要跟剪之前一樣；返回完整錄播也是。"""
import random

import numpy as np
import pytest

import subtitle_core  # noqa: F401  載入順序
from tests.test_clip_matte_project import page  # noqa: F401  (fixture)
from tests.test_frame_hold_20261216 import film, needs_ffmpeg  # noqa: F401  (fixture)
from twobyteasr.playback.color_grading_engine import at_time, grade_spec
from twobyteasr.projects.studio_project import (MediaAsset, StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack,
                                                load_project, save_project)
from twobyteasr.timeline.frame_hold import insert_hold
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_commands import (delete_video_segments_command, generate_edit_command, razor_video_command,
                                                      restore_full_sequence_command, ripple_trim_command)
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from twobyteasr.timeline.studio_media_pool import trim_video_clip

CURVES = {"exposure": [[1000, 0], [4000, 2], [6000, 2], [9000, -1]], "contrast": [[2500, .5], [2600, 0]]}


@pytest.fixture(autouse=True)
def application():
    from PySide6.QtWidgets import QApplication
    yield QApplication.instance() or QApplication([])


def recording(curves=None, source="a.mp4", duration=10_000):
    project = SubtitleProject(StudioMedia(str(source), duration_ms=duration, width=64, height=36), cues=[StudioCue("a", 0, 500, "字")])
    project.validate()
    project.render_settings["_cue_domain"] = "timeline"
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    project.media_pool[0].audio_metadata = {"has_audio": False}
    clip = project.video_tracks[0].clips[0]
    clip.effects["colorGradeV1"] = {"version": 1, "saturation": .25, "keyframes": {name: [list(key) for key in keys] for name, keys in (curves or CURVES).items()}}
    project.validate()
    return project


def shown(project, track=0):
    """錄影的每一刻（素材時間）現在用的調色；沒留下來的時刻不在裡面。"""
    found = {}
    for clip in project.video_tracks[track].clips:
        for time in range(clip.timeline_in_ms, clip.timeline_out_ms, 50):
            moment = clip.source_in_ms + (time - clip.timeline_in_ms) * clip.playback_rate
            found[moment] = at_time(grade_spec(clip.effects.get("colorGradeV1")), time - clip.timeline_in_ms)
    return found


def wanted(moment, curves=CURVES):
    return {"version": 1, "saturation": .25, **{name: float(np.interp(moment, *zip(*keys))) for name, keys in curves.items()}}


def right(project, curves=CURVES, track=0):
    looks = shown(project, track)
    assert looks
    for moment, grade in looks.items():
        assert grade == pytest.approx(wanted(moment, curves)), moment
    return looks


def split(project, at, track=0):
    lane = project.video_tracks[track]
    clip = next(clip for clip in lane.clips if clip.timeline_in_ms < at < clip.timeline_out_ms)
    return clip_edit_command(project, lane.id, "split", clip_id=clip.id, time_ms=at)


def highlight(*ranges):
    return [HighlightCandidate(id=str(number), title=f"精華 {number}", source_in_ms=start, source_out_ms=end, status="accepted") for number, (start, end) in enumerate(ranges)]


@pytest.mark.parametrize("points", [[3000], [1000], [500], [9500], [2550], [3000, 7000], [7000, 3000], [2000, 2550, 4000, 8000]])
def test_a_split_changes_no_picture(points):
    project = recording()
    before = shown(project)
    for at in points:
        split(project, at).redo()
    assert len(project.video_tracks[0].clips) == len(points) + 1
    assert right(project).keys() == before.keys()


@pytest.mark.parametrize("edit, pieces", [
    (lambda project: playhead_edit_command(project, "split", 3000), 2),
    (lambda project: playhead_edit_command(project, "ripple_start", 3000), 1),
    (lambda project: playhead_edit_command(project, "ripple_end", 7000), 1),
    (lambda project: ripple_ranges_command(project, [(2000, 3000), (5000, 7500)]), 3),
    (lambda project: generate_edit_command(project, highlight((2000, 3000), (5000, 8000))), 2),
    (lambda project: generate_edit_command(project, highlight((5000, 8000), (500, 3000))), 2)])
def test_every_way_of_cutting_keeps_the_colour_and_can_be_undone(tmp_path, edit, pieces):
    project = recording()
    before = project.to_dict()
    command = edit(project)
    for _ in range(2):
        command.redo()
        assert len(project.video_tracks[0].clips) == pieces
        right(project)
        command.undo()
        now = project.to_dict()
        assert all(now[part] == before[part] for part in ("video_tracks", "studio_state"))
    command.redo()
    right(load_project(save_project(project, tmp_path / "a.2byteproj")))


def test_a_freeze_holds_one_colour_and_the_rest_goes_on(film, tmp_path):  # noqa: F811
    curves = {"exposure": [[0, 0], [4000, 2]]}
    project = recording(curves, film, 6000)
    insert_hold(project, project.video_tracks[0].id, project.video_tracks[0].clips[0].id, 3000, hold_ms=1000, directory=tmp_path).redo()
    first, still, rest = project.video_tracks[0].clips
    assert still.effects["colorGradeV1"]["exposure"] == pytest.approx(1.5) and "keyframes" not in still.effects["colorGradeV1"]
    project.video_tracks[0].clips.remove(still)
    right(project, curves)


def test_a_clip_on_another_track_and_at_another_speed_is_cut_the_same_way():
    project = recording()
    clip = VideoClip("over", "more", 2000, 10_000, 1000, 5000, playback_rate=2.,
                     effects={"colorGradeV1": {"version": 1, "keyframes": {"exposure": [[0, 0], [4000, 2]]}}})
    project.media_pool.append(MediaAsset("more", "b.mp4", duration_ms=20_000, audio_metadata={"has_audio": False}))
    project.video_tracks.append(VideoTrack("V2", "上層", clips=[clip], z_index=1))
    project.validate()
    exposure = lambda: {moment: grade.get("exposure", 0) for moment, grade in shown(project, 1).items()}
    before = exposure()
    split(project, 2500, 1).redo()
    assert len(project.video_tracks[1].clips) == 2 and exposure() == pytest.approx(before)
    right(project)


@pytest.mark.parametrize("start, end", [(2500, 10_000), (1000, 7000), (8500, 9500)])
def test_a_trimmed_edge_changes_no_picture_and_comes_back_when_pulled_out_again(start, end):
    project = recording()
    lane = project.video_tracks[0]
    before = shown(project)
    trim = lambda a, b: clip_edit_command(project, lane.id, "trim", clip_id=project.video_tracks[0].clips[0].id, start=a, end=b).redo()
    trim(start, end)
    clip = project.video_tracks[0].clips[0]
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (start, end)
    right(project)
    trim(start - 500, end)
    right(project)
    trim(0, 10_000)
    assert right(project).keys() == before.keys() and "cut_grades" not in project.studio_state


def test_a_new_range_of_the_film_shows_every_picture_in_its_colour():
    project = recording()
    clip = project.video_tracks[0].clips[0]
    for start, end in ((2000, 9000), (4500, 9000), (1000, 5000), (0, 10_000)):
        trim_video_clip(project, project.video_tracks[0].id, clip.id, source_in_ms=start, source_out_ms=end)
        assert min(right(project)) == start


@pytest.mark.parametrize("edits", [
    [lambda project: razor_video_command(project, 3000)],
    [lambda project: razor_video_command(project, 7000), lambda project: razor_video_command(project, 2000)],
    [lambda project: ripple_trim_command(project, "start", 3000)],
    [lambda project: razor_video_command(project, 3000), lambda project: razor_video_command(project, 5000),
     lambda project: delete_video_segments_command(project, [sequence_of(project).segments[1].id])]])
def test_an_older_project_whose_captions_follow_the_recording_is_cut_the_same_way(edits):
    """字幕還跟著原始錄影走的舊工程，走的是另一條路。"""
    project = recording()
    del project.render_settings["_cue_domain"]
    before = project.to_dict()["video_tracks"]
    done = []
    for edit in edits:
        done.append(edit(project))
        done[-1].redo()
        right(project)
    for command in reversed(done):
        command.undo()
        right(project)
    assert project.to_dict()["video_tracks"] == before
    for command in done:
        command.redo()
    right(project)
    if (command := restore_full_sequence_command(project)) is not None:
        command.redo()
        right(project)


@pytest.mark.parametrize("edits", [
    [lambda project: split(project, 3000), lambda project: ripple_ranges_command(project, [(0, 3000)])],
    [lambda project: split(project, 7000), lambda project: ripple_ranges_command(project, [(5000, 7000)])],
    [lambda project: split(project, 6000), lambda project: split(project, 3000), lambda project: split(project, 8000),
     lambda project: ripple_ranges_command(project, [(0, 1000)])],
    [lambda project: playhead_edit_command(project, "ripple_start", 4500)],
    [lambda project: ripple_ranges_command(project, [(0, 2000)]), lambda project: ripple_ranges_command(project, [(1000, 3000)])],
    [lambda project: generate_edit_command(project, highlight((5000, 8000), (500, 3000)))],
    [lambda project: split(project, 2000), lambda project: generate_edit_command(project, highlight((5000, 8000)))],
    [lambda project: ripple_ranges_command(project, [(0, 2000)]), lambda project: generate_edit_command(project, highlight((2000, 5000), (6000, 8000)))]])
@pytest.mark.parametrize("reopened", [False, True])
def test_the_complete_recording_gets_its_whole_curve_back(tmp_path, edits, reopened):
    project = recording()
    before = shown(project)
    for edit in edits:
        edit(project).redo()
    if reopened:
        project = load_project(save_project(project, tmp_path / "a.2byteproj"))
    restore_full_sequence_command(project).redo()
    assert len(project.video_tracks[0].clips) == 1
    assert right(project).keys() == before.keys()
    assert project.video_tracks[0].clips[0].effects["colorGradeV1"]["keyframes"] == CURVES


def test_a_colour_changed_after_the_cut_is_what_counts():
    project = recording()
    playhead_edit_command(project, "ripple_start", 3000).redo()
    project.video_tracks[0].clips[0].effects["colorGradeV1"]["keyframes"] = {"exposure": [[0, 1], [2000, 3]]}
    split(project, 1000).redo()
    changed = {"exposure": [[3000, 1], [5000, 3]]}
    right(project, changed)
    restore_full_sequence_command(project).redo()
    right(project, changed)


def test_a_grade_that_does_not_move_and_one_nobody_can_read_are_left_alone():
    for grade in ({"version": 1, "exposure": .5}, {"version": 2, "keyframes": {"exposure": "?"}}, {"version": 1, "keyframes": {}}):
        project = recording()
        project.video_tracks[0].clips[0].effects["colorGradeV1"] = grade
        split(project, 3000).redo()
        assert [clip.effects["colorGradeV1"] for clip in project.video_tracks[0].clips] == [grade, grade]
        assert "cut_grades" not in project.studio_state


def test_moving_a_cut_to_the_real_change_of_shot_keeps_the_colour():
    """「镜头校对」把剪接點移兩格：兩邊的片段一段變短、一段變長。"""
    from twobyteasr.media.shot_detection import ScanResult, ShotEvent
    from twobyteasr.timeline.shot_review import build_review_command, project_events, snapshot_targets
    for real in (2920, 3080):
        project = recording()
        project.media_pool[0].offline = False
        split(project, 3000).redo()
        targets = snapshot_targets(project)
        events = project_events(targets, {targets[0].path: ScanResult((ShotEvent("cut", real, real + 40, 1, .8),), tuple(range(0, 10_001, 40)))})
        assert [event.action for event in events] == ["trim"]
        build_review_command(project, targets, events).redo()
        assert [clip.timeline_in_ms for clip in project.video_tracks[0].clips] == [0, real]
        right(project)


def test_a_matte_taken_into_a_nest_keeps_its_brightness(page):  # noqa: F811
    """遮罩由暗變亮，被遮的圖層晚一點才開始；兩個一起放進嵌套之後畫面不變。"""
    from tests.test_clip_matte_project import clips, cut, nest, painted
    project = page.project
    clips(page)[page.box][1].effects["colorGradeV1"] = {"version": 1, "keyframes": {"exposure": [[0, -5], [1000, 0]]}}
    lane, red = clips(page)[page.red]
    page.undo_stack.push(clip_edit_command(project, lane, "trim", clip_id=red.id, start=400, end=1000))
    cut(page, page.red, page.box, use="luma")
    inside = lambda ms: painted(project, ms)[70:140, 70:220].mean(axis=(0, 1))       # 遮罩方塊裡面，不含邊緣
    before = {ms: inside(ms) for ms in (440, 600, 800)}         # 嵌套自己每 40 毫秒一格，只在格上比
    assert before[800][0] - before[600][0] > 10 and before[600][0] - before[440][0] > 10, "遮罩真的由暗變亮"
    nest(page, [page.red])
    for ms, colour in before.items():
        assert inside(ms) == pytest.approx(colour, abs=.5), ms


@pytest.mark.parametrize("seed", range(12))
def test_a_long_row_of_cuts_keeps_every_colour(seed):
    dice = random.Random(seed)
    stamps = sorted(dice.sample(range(0, 10_000), 6))
    curves = {"exposure": [[stamp, round(dice.uniform(-2, 2), 2)] for stamp in stamps]}
    project = recording(curves)
    for _ in range(8):
        length = max(clip.timeline_out_ms for clip in project.video_tracks[0].clips)
        at = dice.randrange(200, length - 200)
        what = dice.choice(["split", "split", "ripple"])
        try:
            command = split(project, at) if what == "split" else ripple_ranges_command(project, [(at, min(length, at + dice.randrange(100, 900)))])
        except (StopIteration, ValueError):
            continue
        command.redo()
        right(project, curves)
    if (command := restore_full_sequence_command(project)) is not None:
        command.redo()
        right(project, curves)


@needs_ffmpeg
def test_the_exported_pictures_are_the_same_before_and_after_a_cut(film, tmp_path):  # noqa: F811
    from PySide6.QtGui import QImage
    from tests.test_freeze_frame_20261208 import FFMPEG
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.video_export import capture_video_graph
    project = recording({"exposure": [[0, 0], [4000, 2]]}, film, 6000)

    def brightness(name, at):
        folder = tmp_path / f"{name}{at}"
        folder.mkdir()
        save_project_frame(project, capture_video_graph(project), at, folder, "frame", subtitles=False, ffmpeg=str(FFMPEG))
        return QImage(str(next(folder.iterdir()))).pixelColor(30, 18).red()
    before = [brightness("before", at) for at in (1000, 2500, 3500)]
    assert before == sorted(set(before)), "曝光一路變亮"
    split(project, 2000).redo()
    assert [brightness("after", at) for at in (1000, 2500, 3500)] == before
