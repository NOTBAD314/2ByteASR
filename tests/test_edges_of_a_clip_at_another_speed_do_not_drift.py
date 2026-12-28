"""變速的片段：不管拉幾次邊緣、切幾刀，畫面和聲音都停在該在的地方，沒被拉的那一邊也不動。

時間都存成整數毫秒，變速後每次換算會有零頭。零頭要從片段的另一端量起，不能一次一次疊上去。
"""
import pytest
from PySide6.QtWidgets import QApplication

from tests.test_history_returns_to_every_step import content, workspace
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects import studio_project as sp
from twobyteasr.projects.studio_project import save_project
from twobyteasr.timeline import studio_clip_edit as edit

FILM = 3_600_000
SPEEDS = pytest.mark.parametrize("speed", [0.333, 0.5, 0.75, 0.9, 1.25, 1.5, 3.0])


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


def film(speed, *spans, source=1_000_000):
    """Clips of one long file at ``speed``, each with its sound."""
    clips, at = [], source
    for number, (start, end) in enumerate(spans):
        length = round((end - start) * speed)
        clips.append(sp.VideoClip(f"v{number}", "film", at, at + length, start, end, playback_rate=speed))
        at += length
    asset = sp.MediaAsset("film", "/lab/film.mp4", "film.mp4", "film", FILM, {"has_video": True, "width": 100, "height": 100},
                          {"has_audio": True, "streams": [{"index": 0, "codec_type": "audio"}]})
    project = sp.SubtitleProject(media=sp.StudioMedia("/lab/film.mp4", "film.mp4", FILM, "film", width=100, height=100), media_pool=[asset],
                                 video_tracks=[sp.VideoTrack("V1", "V1", clips)], cues=[sp.StudioCue("cue", 0, 900, "字幕")],
                                 render_settings={"_cue_domain": "timeline"})
    project.validate()
    return project


def times(clip):
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms


def pictures(project):
    return project.video_tracks[0].clips


def sounds(project):
    return sorted(project.audio_tracks[0].clips, key=lambda clip: clip.timeline_in_ms)


def together(project):
    """Every sound lies exactly under its picture."""
    assert [times(clip) for clip in sounds(project)] == [times(clip) for clip in pictures(project)]


def fits(clip, speed):
    return abs((clip.timeline_out_ms - clip.timeline_in_ms) * speed - (clip.source_out_ms - clip.source_in_ms)) <= max(1, speed)


def trim(project, stack, start=0, end=0, number=0):
    clip = pictures(project)[number]
    asked = clip.timeline_in_ms + start, clip.timeline_out_ms + end
    stack.push(edit.clip_edit_command(project, "V1", "trim", clip_id=clip.id, start=asked[0], end=asked[1]))
    assert times(pictures(project)[number])[:2] == asked
    together(project)


@SPEEDS
@pytest.mark.parametrize("start, end", [(-1, 0), (0, 1), (3, 0), (0, -3), (-7, 0), (0, 11)])
def test_many_small_pulls_land_where_one_pull_does(speed, start, end):
    many, once = film(speed, (10_000, 20_000)), film(speed, (10_000, 20_000))
    _page, stack = workspace(many)
    for _ in range(40):
        trim(many, stack, start, end)
    _page, stack = workspace(once)
    trim(once, stack, 40 * start, 40 * end)
    assert max(abs(a - b) for a, b in zip(times(pictures(many)[0]), times(pictures(once)[0]))) <= 1
    assert fits(pictures(many)[0], speed)


@SPEEDS
@pytest.mark.parametrize("start, end", [(-1, 1), (2, -5), (7, 9), (-6, -4)])
def test_both_edges_in_one_step_stay_within_a_millisecond(speed, start, end):
    project = film(speed, (10_000, 20_000))
    _page, stack = workspace(project)
    for _ in range(20):
        was = times(pictures(project)[0])
        trim(project, stack, start, end)
        now = times(pictures(project)[0])
        assert fits(pictures(project)[0], speed)
        assert abs(now[2] - was[2] - start * speed) <= max(1, speed) + .5 and abs(now[3] - was[3] - end * speed) <= max(1, speed) + .5


@SPEEDS
@pytest.mark.parametrize("edge", ["start", "end"])
def test_pulling_out_and_back_again_returns_the_same_picture(speed, edge):
    project = film(speed, (10_000, 20_000))
    _page, stack = workspace(project)
    before = times(pictures(project)[0])
    for step in [-1, 2, -3, 1, 5, -4] * 10 + [0]:
        trim(project, stack, **{edge: step})
    trim(project, stack, **{edge: {"start": 10_000, "end": 20_000}[edge] - times(pictures(project)[0])[edge == "end"]})
    assert max(abs(a - b) for a, b in zip(times(pictures(project)[0]), before)) <= 1


@SPEEDS
@pytest.mark.parametrize("action", ["ripple_start", "ripple_end"])
def test_ripple_cuts_leave_no_gap_and_no_overlap(speed, action):
    project = film(speed, (0, 10_000), (10_000, 12_000))
    _page, stack = workspace(project)
    for number in range(1, 21):
        first = pictures(project)[0]
        stack.push(edit.playhead_edit_command(project, action, 101 if action == "ripple_start" else first.timeline_out_ms - 101))
        first, second = pictures(project)
        assert first.timeline_out_ms == second.timeline_in_ms == 10_000 - 101 * number
        assert fits(first, speed) and fits(second, speed)
        together(project)


@SPEEDS
def test_a_clip_cut_into_many_pieces_plays_on_across_every_cut(speed):
    project = film(speed, (0, 10_000))
    _page, stack = workspace(project)
    before = content(project)
    for at in range(337, 10_000, 337):
        clip = next(one for one in pictures(project) if one.timeline_in_ms < at < one.timeline_out_ms)
        stack.push(edit.clip_edit_command(project, "V1", "split", clip_id=clip.id, time_ms=at))
    pieces = pictures(project)
    assert len(pieces) == 30 and all(fits(piece, speed) for piece in pieces)
    for left, right in zip(pieces, pieces[1:]):
        assert (left.timeline_out_ms, left.source_out_ms) == (right.timeline_in_ms, right.source_in_ms)
    for piece in pieces:
        assert abs(1_000_000 + piece.timeline_in_ms * speed - piece.source_in_ms) <= 2
    together(project)
    while stack.canUndo():
        stack.undo()
    assert content(project) == before


@pytest.mark.parametrize("start, end", [(700, 720), (930, 950), (880, 884), (894, 900)])
def test_a_very_fast_clip_pulled_past_its_own_end_takes_the_times_asked_for(start, end):
    project = film(8.0, (888, 894), source=3053)
    _page, stack = workspace(project)
    clip = pictures(project)[0]
    stack.push(edit.clip_edit_command(project, "V1", "trim", clip_id=clip.id, start=start, end=end))
    assert times(pictures(project)[0])[:2] == (start, end) and fits(pictures(project)[0], 8.0)
    together(project)


@SPEEDS
def test_every_step_can_be_undone_after_saving(speed, tmp_path):
    project = opened(save_project(film(speed, (10_000, 20_000), (20_000, 25_000)), tmp_path / "work.2byteproj"))
    _page, stack = workspace(project)
    seen = [content(project)]
    for start, end in [(-7, 0), (3, -5), (0, -1), (11, 0), (-2, -2)] * 3:
        trim(project, stack, start, end)
        seen.append(content(project))
    for was in reversed(seen[:-1]):
        stack.undo()
        assert content(project) == was
    for now in seen[1:]:
        stack.redo()
        assert content(project) == now


def test_a_clip_never_reaches_past_the_ends_of_its_file():
    project = film(0.333, (3000, 13_000), source=900)
    _page, stack = workspace(project)
    clip = pictures(project)[0]
    low, high = edit.trim_bounds(clip, FILM, project.media_pool[0])
    stack.push(edit.clip_edit_command(project, "V1", "trim", clip_id=clip.id, start=low, end=clip.timeline_out_ms))
    clip = pictures(project)[0]
    assert (clip.timeline_in_ms, clip.source_in_ms) == (low, clip.source_in_ms) and 0 <= clip.source_in_ms <= 1
    with pytest.raises(ValueError):
        edit.clip_edit_command(project, "V1", "trim", clip_id=clip.id, start=low - 4, end=clip.timeline_out_ms)


def test_at_normal_speed_the_edges_go_exactly_as_far_as_they_are_pulled():
    project = film(1.0, (10_000, 20_000))
    _page, stack = workspace(project)
    for start, end in [(-1, 0), (5, -3), (0, 9), (-400, 777), (33, -44)]:
        was = times(pictures(project)[0])
        trim(project, stack, start, end)
        assert times(pictures(project)[0])[2:] == (was[2] + start, was[3] + end)
