"""The chapters of the progress bar go with the film when Q, W, a ripple delete or a closed gap moves it. A chapter that
is cut away whole goes, and comes back with undo."""
import copy
import random

import numpy as np
import pytest

from tests.test_a_cut_moves_everything_in_a_large_project import film as large_film
from tests.test_a_cut_moves_everything_in_a_large_project import whole
from tests.test_chapter_bar import array, frame, setting
from tests.test_chapter_wizard import _open, _page
from tests.test_freeze_frame_20261208 import FFMPEG, needs_ffmpeg, run_hidden_subprocess
from tests.test_managed_recognition_project_20261207 import opened
from tests.test_markers_move_with_the_cut import film, times
from twobyteasr.playback import chapter_progress_bar as bar
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command, ripple_ranges_command


def with_chapters(project, *edges, titles='ABCDEFGHIJKLM'):
    """Chapters from each edge to the next one."""
    project.studio_state[bar.KEY] = setting(chapters=[
        dict(id=title, start_ms=start, end_ms=end, title=title, color='#123456', summary=f'about {title}')
        for title, start, end in zip(titles, edges, edges[1:])])
    return project


def chapters(project):
    return [(row['title'], row['start_ms'], row['end_ms']) for row in bar.of_project(project)['chapters']]


def everything(project):
    return {key: value for key, value in copy.deepcopy(project.to_dict()).items() if key != 'updated_at'}


CUTS = {'ripple delete': lambda project, *ranges: ripple_ranges_command(project, ranges),
        'script cut': lambda project, *ranges: rough_cut_apply_command(project, ranges)}


@pytest.mark.parametrize('cut', CUTS)
@pytest.mark.parametrize('ranges, left', [
    ([(3000, 5000)], [('A', 0, 8000), ('B', 8000, 18_000), ('C', 18_000, 58_000)]),                 # inside the first
    ([(8000, 12_000)], [('A', 0, 8000), ('B', 8000, 16_000), ('C', 16_000, 56_000)]),               # over a boundary
    ([(10_000, 20_000)], [('A', 0, 10_000), ('C', 10_000, 50_000)]),                                # exactly one chapter
    ([(9000, 21_000)], [('A', 0, 9000), ('C', 9000, 48_000)]),
    ([(1000, 2000), (12_000, 13_000), (50_000, 60_000)], [('A', 0, 9000), ('B', 9000, 18_000), ('C', 18_000, 48_000)])], ids=str)
def test_what_is_left_of_each_chapter(cut, ranges, left):
    project = with_chapters(film(), 0, 10_000, 20_000, 60_000)
    before, look = everything(project), {**project.studio_state[bar.KEY], 'chapters': 0}
    command = CUTS[cut](project, *ranges)
    command.redo()
    after = everything(project)
    assert chapters(project) == left == [(row['title'], row['start_ms'], row['end_ms'])
                                         for row in project.studio_state[bar.KEY]['chapters']]       # as it is written, too
    assert {**project.studio_state[bar.KEY], 'chapters': 0} == look
    assert all((row['id'], row['color'], row['summary']) == (row['title'], '#123456', f'about {row["title"]}')
               for row in project.studio_state[bar.KEY]['chapters'])
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after


def test_every_moment_that_stays_is_in_the_chapter_it_was_in():
    for seed in range(40):
        rng = random.Random(seed)
        inner = sorted(rng.sample(range(100, 44_900), 5))
        points = sorted(rng.sample(range(100, 44_900), 2*rng.randrange(1, 5)))
        ranges = list(zip(points[::2], points[1::2]))
        at_once, by_script, one_by_one = (with_chapters(film(*inner, end=45_000), 0, *inner, 45_000) for _ in range(3))
        before = chapters(at_once)
        ripple_ranges_command(at_once, ranges).redo()
        rough_cut_apply_command(by_script, ranges).redo()
        for piece in reversed(ranges):
            ripple_ranges_command(one_by_one, [piece]).redo()
        after = chapters(at_once)
        assert after == chapters(by_script) == chapters(one_by_one), seed
        assert {start for _title, start, _end in after} <= {0, *times(at_once)}                     # still where the markers are
        place = 0
        for time in range(45_000):
            if not any(a <= time < b for a, b in ranges):
                if not time % 50:
                    playing = lambda rows, at: next(title for title, start, end in rows if start <= at < end)
                    assert playing(after, place) == playing(before, time), (seed, time)
                place += 1
        assert after[-1][2] == place, seed


def test_the_ends_of_a_clip_at_the_playhead(tmp_path):
    project = with_chapters(film(), 0, 10_000, 20_000, 60_000)
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert chapters(project) == [('A', 0, 5000), ('B', 5000, 15_000), ('C', 15_000, 55_000)]
    playhead_edit_command(project, 'split', 12_000).redo()
    playhead_edit_command(project, 'ripple_end', 3000).redo()
    assert chapters(project) == [('A', 0, 3000), ('B', 3000, 6000), ('C', 6000, 46_000)]
    project.media.path = ''
    again = load_project(save_project(project, tmp_path/'cut.2byteproj'))
    assert again.studio_state[bar.KEY] == project.studio_state[bar.KEY]


def test_closing_a_gap():
    project = with_chapters(film(), 0, 15_000, 63_000)
    project.cues = []
    playhead_edit_command(project, 'split', 12_000).redo()
    main = project.video_tracks[0]
    clip_edit_command(project, main.id, 'move', clip_id=main.clips[-1].id, start=15_000).redo()
    assert chapters(project) == [('A', 0, 15_000), ('B', 15_000, 63_000)]                   # moving a clip on its own is no ripple
    clip_edit_command(project, main.id, 'gap', start=12_000, end=15_000).redo()
    assert chapters(project) == [('A', 0, 12_000), ('B', 12_000, 60_000)]


def test_chapters_stay_with_a_locked_main_picture():
    project = with_chapters(film(locked=True, upper=True), 0, 20_000, 60_000)
    playhead_edit_command(project, 'ripple_start', 15_000, target_track_id='up').redo()
    assert project.video_tracks[1].clips[0].timeline_out_ms == 35_000
    assert chapters(project) == [('A', 0, 20_000), ('B', 20_000, 60_000)]


def test_a_project_without_a_bar_gets_none_and_odd_rows_do_no_harm():
    project = film()
    ripple_ranges_command(project, [(3000, 5000)]).redo()
    assert bar.KEY not in project.studio_state
    for odd in (None, 'x', {'chapters': None}, {'enabled': True}, {'chapters': [{'start_ms': 'a'}, 'x', {'start_ms': 0, 'end_ms': 9000}]}):
        project = film()
        project.studio_state[bar.KEY] = odd
        ripple_ranges_command(project, [(3000, 5000)]).redo()
        assert [(start, end) for _title, start, end in chapters(project)] == ([(0, 7000)] if odd and 'enabled' not in odd and
                                                                             odd != 'x' and odd['chapters'] else [])


def test_a_project_from_before_there_were_tracks():
    project = with_chapters(film(20_000), 0, 10_000, 20_000, 60_000)
    project.video_tracks, project.audio_tracks, project.av_track_groups = [], [], []
    before = copy.deepcopy(project.studio_state)
    command = rough_cut_apply_command(project, [(3000, 5000), (10_000, 20_000)])
    command.redo()
    assert chapters(project) == [('A', 0, 8000), ('C', 8000, 48_000)] and times(project) == [8000]
    command.undo()
    assert project.studio_state[bar.KEY] == before[bar.KEY]


@pytest.mark.parametrize('managed', [True, False], ids=['large', 'ordinary'])
def test_a_large_project(tmp_path, managed):
    project = with_chapters(opened(large_film(tmp_path), managed), 0, 9500, 11_000, 60_000)       # set after opening
    before, command = whole(project), ripple_ranges_command(project, [(9000, 12_000)])
    assert hasattr(command, 'caption_roots') is managed                                            # the path a large project takes
    command.redo()
    after = whole(project)
    assert chapters(project) == [('A', 0, 9000), ('C', 9000, 57_000)]
    command.undo()
    assert whole(project) == before
    command.redo()
    assert whole(project) == after


@pytest.fixture
def clip(tmp_path):
    """Six seconds, 10 pictures a second, every picture its own grey."""
    path = tmp_path/'film.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i',
                           "nullsrc=s=320x180:r=10:d=6,geq=lum='16+N*3':cb=128:cr=128", '-c:v', 'ffv1', str(path)],
                          purpose='chapter fixture', check=True, timeout=30)
    project = SubtitleProject(StudioMedia(str(path), duration_ms=6000, width=320, height=180))
    project.validate()
    project.media_pool[0].offline = False
    return with_chapters(project, 0, 2000, 4000, 6000)


@needs_ffmpeg
def test_a_frame_hold_makes_its_chapter_longer(clip):
    from twobyteasr.timeline.frame_hold import insert_hold
    before = copy.deepcopy(clip.studio_state[bar.KEY])
    main = clip.video_tracks[0]
    command = insert_hold(clip, main.id, main.clips[0].id, 2500, hold_ms=1500)
    command.redo()
    assert chapters(clip) == [('A', 0, 2000), ('B', 2000, 5500), ('C', 5500, 7500)]
    command.undo()
    assert clip.studio_state[bar.KEY] == before


@needs_ffmpeg
def test_the_exported_film_shows_the_right_chapter(clip, tmp_path):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.rendering.ass_compiler import compile_ass
    ripple_ranges_command(clip, [(1000, 2500)]).redo()
    ass, output, pictures = tmp_path/'empty.ass', tmp_path/'out.mkv', tmp_path/'%02d.png'
    ass.write_text(compile_ass(clip), encoding='utf-8-sig')
    run_render_job(FFMPEG, RenderJob(clip.media.path, str(ass), str(output), RenderSettings(
        container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=10, quality=0, pixel_format='yuv444p'),
        start_seconds=0., duration_seconds=4.5, video_graph=capture_video_graph(clip)))
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-i', str(output), str(pictures)], purpose='chapter pixels', check=True, timeout=30)
    from PySide6.QtGui import QImage
    seen = sorted(tmp_path.glob('[0-9][0-9].png'))
    assert len(seen) == 45
    by_hand = setting(chapters=[dict(id=title, start_ms=start, end_ms=end, title=title, color='#123456')
                                for title, start, end in (('A', 0, 1000), ('B', 1000, 2500), ('C', 2500, 4500))])
    for index, path in enumerate(seen):
        film_ms = 100*index if index < 10 else 100*index + 1500                  # what the picture shows
        grey = round((3*(film_ms//100))*255/219)
        expected = frame(320, 180, f'#{grey:02x}{grey:02x}{grey:02x}')
        bar.paint_on(expected, by_hand, 100*index)
        assert np.percentile(np.abs(array(QImage(str(path))) - array(expected)), 99) <= 4, index


def test_the_wizard_follows_a_cut_and_its_cancel_does_not_undo_it():
    page = _page()
    page.project.studio_state[bar.KEY] = bar.normalized(dict(enabled=True, chapters=[
        dict(id='a', start_ms=0, end_ms=2000, title='A'), dict(id='b', start_ms=2000, end_ms=6000, title='B')]))
    page.project.validate()
    wizard = _open(page)
    try:
        wizard.go(2)
        shown = lambda: [(row['start_ms'], row['end_ms']) for row in wizard.place.strip.chapters]
        assert shown() == [(0, 2000), (2000, 6000)]
        page.undo_stack.push(ripple_ranges_command(page.project, [(1000, 1500)]))
        assert shown() == [(0, 1500), (1500, 5500)] and page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert shown() == [(0, 2000), (2000, 6000)]
        page.undo_stack.redo()
        page.chapter_bar.update('位置', position='top')                          # something done in the wizard after the cut
        wizard.cancel()
        assert chapters(page.project) == [('A', 0, 1500), ('B', 1500, 5500)]
        assert page.project.studio_state[bar.KEY]['position'] == 'bottom'
    finally:
        wizard.close()
        page.deleteLater()
