"""Timeline markers go with the picture they point at when Q, W, a ripple delete or a closed gap moves it."""
import random

import pytest

from tests.test_a_cut_moves_everything_in_a_large_project import film as large_film
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, VideoClip, VideoTrack, load_project, save_project
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import TimelineMarker, runtime_of, sequence_of, store_sequence


def film(*markers, end=60_000, locked=False, upper=False):
    """A minute of film up to ``end`` with two captions; ``upper`` puts a small picture over it from 10 to 40 s."""
    project = SubtitleProject(StudioMedia('D:/film.mp4', duration_ms=end), cues=[StudioCue('early', 2000, 4000, '前面'),
                                                                               StudioCue('late', 20_000, 22_000, '后面')])
    project.validate()
    project.render_settings['_cue_domain'] = 'timeline'
    main = project.video_tracks[0]
    if upper:
        project.video_tracks.append(VideoTrack('up', 'up', [VideoClip('small', main.clips[0].asset_id, 0, 30_000, 10_000, 40_000,
                                                                      audio_enabled=False)], z_index=1))
    main.locked = locked
    return put(project, *markers, locked=locked)


def put(project, *markers, locked=False):
    sequence = sequence_of(project)
    sequence.video_track_locked = locked
    sequence.markers = [TimelineMarker(f'at {time}', time, '标记') for time in markers]
    store_sequence(project, sequence)
    return project


def notes(project):
    return [(marker.id, marker.time_ms) for marker in sequence_of(project).markers]


def times(project):
    return [time for _name, time in notes(project)]


@pytest.mark.parametrize('cut', [lambda project: ripple_ranges_command(project, [(8000, 10_000)]),
                                 lambda project: rough_cut_apply_command(project, [(8000, 10_000)])], ids=['ripple delete', 'script cut'])
def test_a_marker_inside_the_part_that_goes_ends_up_at_the_cut(cut):
    project = film(7999, 8000, 8001, 9999, 10_000, 10_001)
    before = notes(project)
    command = cut(project)
    command.redo()
    assert times(project) == [7999, 8000, 8000, 8000, 8000, 8001]
    command.undo()
    assert notes(project) == before
    command.redo()
    assert times(project) == [7999, 8000, 8000, 8000, 8000, 8001]


def test_every_way_to_cut_moves_markers_alike():
    for seed in range(60):
        rng = random.Random(seed)
        edges = sorted(rng.sample(range(100, 44_000), 2*rng.randrange(1, 5)))
        ranges = list(zip(edges[::2], edges[1::2]))
        marks = sorted(rng.sample(range(45_000), 12))
        at_once, by_script, one_by_one = (film(*marks) for _ in range(3))
        ripple_ranges_command(at_once, ranges).redo()
        rough_cut_apply_command(by_script, ranges).redo()
        for piece in reversed(ranges):
            ripple_ranges_command(one_by_one, [piece]).redo()
        kept = [time-sum(max(0, min(time, end)-start) for start, end in ranges) for time in marks]
        assert times(at_once) == times(by_script) == times(one_by_one) == kept, seed


def test_trimming_the_beginning_at_the_playhead(tmp_path):
    project = film(20_000)
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert next(cue for cue in project.cues if cue.id == 'late').start_ms == 15_000
    assert times(project) == [15_000]
    project.media.path = ''
    assert notes(load_project(save_project(project, tmp_path/'cut.2byteproj'))) == [('at 20000', 15_000)]


def test_trimming_the_end_at_the_playhead():
    project = film(5000, 20_000)
    playhead_edit_command(project, 'split', 12_000).redo()
    playhead_edit_command(project, 'ripple_end', 7000).redo()
    assert times(project) == [5000, 15_000]


def test_closing_a_gap_brings_the_markers_along():
    project = film(5000, 20_000, 30_000)
    project.cues = []
    playhead_edit_command(project, 'split', 12_000).redo()
    main = project.video_tracks[0]
    later = main.clips[-1]
    clip_edit_command(project, main.id, 'move', clip_id=later.id, start=15_000).redo()
    assert times(project) == [5000, 20_000, 30_000]                      # moving a clip on its own is no ripple
    clip_edit_command(project, main.id, 'gap', start=12_000, end=15_000).redo()
    assert times(project) == [5000, 17_000, 27_000]


def test_markers_stay_with_a_locked_main_picture():
    project = film(5000, 20_000, 50_000, locked=True, upper=True)
    playhead_edit_command(project, 'ripple_start', 15_000, target_track_id='up').redo()
    assert project.video_tracks[1].clips[0].timeline_out_ms == 35_000
    assert times(project) == [5000, 20_000, 50_000]


def test_markers_go_along_after_the_end_of_a_locked_main_picture():
    project = film(5000, 20_000, end=9000, locked=True, upper=True)
    playhead_edit_command(project, 'ripple_start', 15_000, target_track_id='up').redo()
    assert project.video_tracks[1].clips[0].timeline_out_ms == 35_000
    assert times(project) == [5000, 15_000]


@pytest.mark.parametrize('managed', [True, False], ids=['large', 'ordinary'])
def test_a_large_project_moves_them_too(tmp_path, managed):
    project = put(opened(large_film(tmp_path), managed), 5000, 9500, 20_000)
    before = notes(project)
    assert [mark.time_ms for mark in runtime_of(project).visible_markers(19_000, 21_000)] == [20_000]
    command = ripple_ranges_command(project, [(9000, 12_000)])
    assert hasattr(command, 'caption_roots') is managed                 # the path a large project takes
    command.redo()
    assert times(project) == [5000, 9000, 17_000]
    assert [mark.time_ms for mark in runtime_of(project).visible_markers(16_000, 21_000)] == [17_000]     # what the timeline draws
    command.undo()
    assert notes(project) == before
    assert [mark.time_ms for mark in runtime_of(project).visible_markers(16_000, 21_000)] == [20_000]
