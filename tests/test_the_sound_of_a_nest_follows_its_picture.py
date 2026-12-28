"""Clips put into a nest leave their sound outside. A cut or a move takes that sound along with the picture.

The check does not ask the product which sound belongs where: wherever a nest shows a moment of a file, the sound of
that very moment has to play at the same time."""
import copy
import random
from fractions import Fraction

import pytest

from tests.test_a_cut_moves_everything_in_a_large_project import film as large_film
from tests.test_a_cut_moves_everything_in_a_large_project import whole
from tests.test_freeze_frame_20261208 import FFMPEG, needs_ffmpeg, run_hidden_subprocess
from tests.test_managed_recognition_project_20261207 import opened
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack, load_project, save_project)
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.audio_keyframes import KEY as CURVES, GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_clip_edit import (clip_edit_command, playhead_edit_command, preview_clip_edit,
                                                  reassign_clips_command, ripple_ranges_command, split_audio_command)
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_selection import ClipSelection, delete_selection_command, move_selection_command


def drawn(_project, _record):
    return dict(digest='d', path='D:/nest.mkv', width=640, height=360, fps=25.)


def add(project, *rows):
    """``rows``: (track, clip id, file, source start, timeline start, length)."""
    for name in {row[2] for row in rows}:
        project.media_pool.append(MediaAsset(name, f'D:/{name}.mp4', name, name, 40_000, {'has_video': True}, {'has_audio': True}))
    for track, clip, name, source, start, length in rows:
        project.video_tracks.append(VideoTrack(track, track, [VideoClip(clip, name, source, source + length, start, start + length)],
                                               z_index=len(project.video_tracks)))
    project.validate()


def film(speed=None):
    """A minute of film. Over it, x from 10 to 16 s and y from 14 to 20 s, put into a nest."""
    project = SubtitleProject(StudioMedia('D:/film.mp4', duration_ms=60_000), cues=[StudioCue('late', 50_000, 52_000, '后面')])
    project.validate()
    project.render_settings['_cue_domain'] = 'timeline'
    project.video_tracks[0].locked = False
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    store_sequence(project, sequence)
    add(project, ('V2', 'cx', 'x', 1000, 10_000, 6000), ('V3', 'cy', 'y', 500, 14_000, 6000))
    if speed:
        clip = project.video_tracks[1].clips[0]
        clip.playback_rate, clip.source_out_ms = speed, clip.source_in_ms + round(6000 * speed)
        project.validate()
    return nested(project, ['cx', 'cy'])


def nested(project, ids):
    command, info = nests.nest_command(project, ids, render=drawn)
    command.redo()
    project.nest = info['clip_id']
    return project


def everything(project):
    return {key: value for key, value in copy.deepcopy(project.to_dict()).items() if key != 'updated_at'}


def lane_of(project, clip_id):
    return next(track.id for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def shown(project, clip, time):
    """``(file, moment)`` of every picture this nest clip shows at ``time``."""
    if not clip.timeline_in_ms <= time < clip.timeline_out_ms:
        return
    inside = clip.source_in_ms + (time - clip.timeline_in_ms) * Fraction(str(clip.playback_rate))
    for track in nests.tracks_from(nests.record_of(project, nests.nest_id(clip.effects))['video_tracks']):
        for inner in track.clips:
            if nests.nest_id(inner.effects):
                yield from shown(project, inner, inside)
            elif inner.timeline_in_ms <= inside < inner.timeline_out_ms:
                yield inner.asset_id, inner.source_in_ms + (inside - inner.timeline_in_ms) * Fraction(str(inner.playback_rate))


def silent(project, step=250):
    """Times at which a nest shows something whose sound does not play with it."""
    result = []
    for track in project.video_tracks:
        for clip in track.clips:
            if not nests.nest_id(clip.effects):
                continue
            for time in range(clip.timeline_in_ms + 20, clip.timeline_out_ms - 20, step):
                playing = [(sound.asset_id, sound.source_in_ms + (time - sound.timeline_in_ms) * Fraction(str(sound.playback_rate)))
                           for lane in project.audio_tracks for sound in lane.clips if sound.timeline_in_ms <= time < sound.timeline_out_ms]
                result += [(time, name) for name, moment in shown(project, clip, time)
                           if not any(name == other and abs(moment - at) < 8 for other, at in playing)]
    return result


def sounds(project, name='xy'):
    return sorted((sound.asset_id, sound.timeline_in_ms, sound.timeline_out_ms, sound.source_in_ms)
                  for lane in project.audio_tracks for sound in lane.clips if sound.asset_id in name)


def sound(project, name):
    return next(sound for lane in project.audio_tracks for sound in lane.clips if sound.asset_id == name)


def lane_clips(project, lane_id):
    return next(lane.clips for lane in project.audio_tracks if lane.id == lane_id)


def select(project, name):
    return ClipSelection(audio_ids={sound(project, name).id})


WAYS = dict(
    q_before=lambda p: playhead_edit_command(p, 'ripple_start', 5000),
    q_inside=lambda p: playhead_edit_command(p, 'ripple_start', 15_000, target_track_id='V2'),
    w_inside=lambda p: playhead_edit_command(p, 'ripple_end', 13_000, target_track_id='V2'),
    ripple_delete=lambda p: ripple_ranges_command(p, [(12_000, 15_000)]),
    ripple_delete_with_all_sound=lambda p: ripple_ranges_command(p, [(12_000, 15_000)], include_independent_audio=True),
    pauses=lambda p: ripple_ranges_command(p, [(2000, 3000), (11_000, 11_700), (14_500, 15_000), (17_000, 21_000), (30_000, 31_000)]),
    script_cut=lambda p: rough_cut_apply_command(p, [(2000, 3000), (11_000, 11_700), (14_500, 15_000)]),
    move_later=lambda p: clip_edit_command(p, 'V2', 'move', clip_id=p.nest, start=31_000),
    move_earlier=lambda p: clip_edit_command(p, 'V2', 'move', clip_id=p.nest, start=0),
    move_to_a_new_track=lambda p: reassign_clips_command(p, 'V2', '', [p.nest], start=25_000, new_track_index=2),
    move_as_a_group=lambda p: move_selection_command(p, ClipSelection(video_ids={p.nest}), 7000),
    move_with_its_sound_chosen=lambda p: move_selection_command(
        p, ClipSelection(video_ids={p.nest}, audio_ids={sound(p, 'x').id}), 7000),
)


@pytest.mark.parametrize('way', WAYS)
def test_the_sound_goes_along(way, tmp_path):
    project = film()
    assert silent(project) == []
    before, places = everything(project), sounds(project)
    command = WAYS[way](project)
    command.redo()
    after = everything(project)
    assert silent(project) == [] and sounds(project) != places
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after
    again = load_project(save_project(project, tmp_path/'film.2byteproj'))
    assert silent(again) == [] and sounds(again) == sounds(project)


def test_a_cut_takes_exactly_its_time_out_of_the_sound():
    project = film()
    ripple_ranges_command(project, [(12_000, 15_000)]).redo()
    assert sounds(project) == [('x', 10_000, 12_000, 1000), ('x', 12_000, 13_000, 6000), ('y', 12_000, 17_000, 1500)]


def test_cutting_a_nest_away_takes_its_sound_with_it():
    project = film()
    ripple_ranges_command(project, [(10_000, 20_000)]).redo()
    assert sounds(project) == []


@pytest.mark.parametrize('speed', [1.5, .8])
def test_a_picture_of_another_speed(speed):
    project = film(speed)
    assert silent(project) == []
    for command in (lambda: ripple_ranges_command(project, [(3000, 4100), (12_000, 13_333)]),
                    lambda: playhead_edit_command(project, 'split', 12_345),
                    lambda: clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=1234)):
        command().redo()
        assert silent(project) == []


def test_a_sound_the_user_gave_another_speed_is_on_its_own():
    project = film(2.0)
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=0).redo()
    slow = sound(project, 'x')
    slow.playback_rate, slow.source_in_ms, slow.source_out_ms = 1.0, 1000, 7000            # both begin with the same moment
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=9000).redo()
    assert sounds(project) == [('x', 0, 6000, 1000), ('y', 13_000, 19_000, 500)]


def test_a_nest_in_a_nest():
    project = film()
    add(project, ('V4', 'cz', 'z', 0, 11_000, 8000))
    nested(project, [project.nest, 'cz'])
    assert silent(project) == []
    clip_edit_command(project, lane_of(project, project.nest), 'move', clip_id=project.nest, start=30_000).redo()
    assert silent(project) == [] and sorted(row[1] for row in sounds(project, 'xyz')) == [30_000, 31_000, 34_000]
    ripple_ranges_command(project, [(3000, 4000), (32_000, 35_000)]).redo()
    assert silent(project) == [] and sorted(row[1] for row in sounds(project, 'xyz')) == [29_000, 30_000, 31_000, 31_000, 31_000]


@pytest.mark.parametrize('key', ['one', 'all'])
def test_each_half_of_a_nest_cut_in_two_keeps_its_own_sound(key):
    project = film()
    before = everything(project)
    command = (clip_edit_command(project, 'V2', 'split', clip_id=project.nest, time_ms=15_000) if key == 'one' else
               playhead_edit_command(project, 'split', 15_000))
    command.redo()
    assert sounds(project) == [('x', 10_000, 15_000, 1000), ('x', 15_000, 16_000, 6000),
                               ('y', 14_000, 15_000, 500), ('y', 15_000, 20_000, 1500)]
    right = next(clip for track in project.video_tracks for clip in track.clips if clip.timeline_in_ms == 15_000 and track.id == 'V2')
    move = clip_edit_command(project, 'V2', 'move', clip_id=right.id, start=30_000)
    move.redo()
    assert silent(project) == [] and [row[1] for row in sounds(project)] == [10_000, 30_000, 14_000, 30_000]
    move.undo()
    command.undo()
    assert everything(project) == before


def test_half_a_nest_does_not_take_a_sound_that_belongs_to_both_halves():
    """As in a project cut by an older version, which left the sound whole."""
    project = film()
    for lane in project.audio_tracks:
        lane.locked = lane.id == 'A2'
    playhead_edit_command(project, 'split', 11_000, target_track_id='V2').redo()
    for lane in project.audio_tracks:
        lane.locked = False
    right = next(clip for track in project.video_tracks for clip in track.clips if clip.timeline_in_ms == 11_000 and track.id == 'V2')
    clip_edit_command(project, 'V2', 'move', clip_id=right.id, start=30_000).redo()
    assert [row for row in sounds(project) if row[0] == 'x'] == [('x', 10_000, 16_000, 1000)]


def test_what_the_user_did_to_the_sound():
    project = film()
    move_selection_command(project, select(project, 'x'), 500).redo()                 # put somewhere else: on its own
    lane = next(lane for lane in project.audio_tracks if any(row.asset_id == 'y' for row in lane.clips))
    longer = lane.clips[0]
    longer.timeline_out_ms, longer.source_out_ms = 21_000, 7500                       # goes on after the picture: still its sound
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=30_000).redo()
    assert sounds(project) == [('x', 10_500, 16_500, 1000), ('y', 34_000, 41_000, 500)]
    split_audio_command(project, lane.id, longer.id, 36_000).redo()
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert sounds(project) == [('x', 10_500, 16_500, 1000), ('y', 29_000, 31_000, 500), ('y', 31_000, 36_000, 2500)]


def test_a_locked_sound_track_stays_and_does_not_hold_the_picture():
    project = film()
    next(lane for lane in project.audio_tracks if lane.id == 'A2').locked = True
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert sounds(project) == [('x', 10_000, 16_000, 1000), ('y', 9000, 15_000, 500)]
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=20_000).redo()
    assert sounds(project) == [('x', 10_000, 16_000, 1000), ('y', 24_000, 30_000, 500)]


def with_music(project):
    """Music on a track of its own, on the track of the nest's sound, and the sound of the whole of x."""
    project.media_pool.append(MediaAsset('m', 'D:/m.mp3', 'm', 'm', 60_000, {'has_video': False}, {'has_audio': True}))
    project.audio_tracks.append(AudioTrack('A9', '音乐', [AudioClip('music', 'm', 0, 40_000, 0, 40_000)]))
    next(lane for lane in project.audio_tracks if lane.id == 'A2').clips.append(AudioClip('jingle', 'm', 0, 3000, 25_000, 28_000))
    project.audio_tracks.append(AudioTrack('A8', '整段', [AudioClip('all of x', 'x', 0, 40_000, 9000, 49_000)]))
    project.validate()
    return project


@pytest.mark.parametrize('way', ['q_before', 'q_inside', 'pauses', 'move_later', 'move_as_a_group'])
def test_other_sound_stays_where_it_is(way):
    project = with_music(film())
    others = ('music', 'jingle', 'all of x')
    where = lambda: {row.id: (row.timeline_in_ms, row.timeline_out_ms, row.source_in_ms)
                     for lane in project.audio_tracks for row in lane.clips if row.id in others}
    before = where()
    WAYS[way](project).redo()
    assert where() == before and silent(project) == []


def test_deleting_or_trimming_a_nest_leaves_its_sound():
    for edit in (lambda p: delete_selection_command(p, ClipSelection(video_ids={p.nest})),
                 lambda p: clip_edit_command(p, 'V2', 'trim', clip_id=p.nest, start=12_000, end=18_000)):
        project = film()
        before = sounds(project)
        edit(project).redo()
        assert sounds(project) == before


def test_a_trimmed_nest_still_takes_all_its_sound_along():
    project = film()
    clip_edit_command(project, 'V2', 'trim', clip_id=project.nest, start=17_000, end=20_000).redo()
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=27_000).redo()
    assert sounds(project) == [('x', 20_000, 26_000, 1000), ('y', 24_000, 30_000, 500)]


MOVES_TO_THE_START = dict(
    clip=lambda p: clip_edit_command(p, 'V2', 'move', clip_id=p.nest, start=0),
    group=lambda p: move_selection_command(p, ClipSelection(video_ids={p.nest}), -17_000),
    track=lambda p: reassign_clips_command(p, 'V2', '', [p.nest], start=0, new_track_index=2))


@pytest.mark.parametrize('way', MOVES_TO_THE_START)
def test_sound_from_before_the_picture_is_cut_at_the_start_of_the_timeline(way):
    project = film()
    clip_edit_command(project, 'V2', 'trim', clip_id=project.nest, start=17_000, end=20_000).redo()
    MOVES_TO_THE_START[way](project).redo()
    assert sounds(project) == [('x', 10_000, 16_000, 1000), ('y', 0, 3000, 3500)] and silent(project) == []


def test_picture_alone_moves_alone():
    project = film()
    before = sounds(project)
    move_selection_command(project, ClipSelection(video_ids={project.nest}, alone=True), 5000).redo()
    assert sounds(project) == before


def test_a_nest_on_a_locked_track_keeps_its_sound_when_other_clips_move():
    project = film()
    add(project, ('V4', 'cz', 'z', 0, 30_000, 4000))
    next(track for track in project.video_tracks if track.id == 'V2').locked = True
    before = sounds(project)
    move_selection_command(project, ClipSelection(video_ids={project.nest, 'cz'}), 5000).redo()
    assert next(track for track in project.video_tracks if track.id == 'V4').clips[0].timeline_in_ms == 35_000
    assert sounds(project) == before and silent(project) == []


def test_the_volume_curve_goes_with_a_track_that_moves():
    project = film()
    lane = next(lane for lane in project.audio_tracks if lane.id == 'A3')
    lane.linked_video_track_id = ''                                     # a track of its own, with nothing else on it
    project.av_track_groups = [group for group in project.av_track_groups if group.audio_track_id != 'A3']
    replace_curve_command(project, 'A3', 'manual', GainCurve((Keyframe(14_000, 0.), Keyframe(20_000, -12.)))).redo()
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert [round(row[0]) for row in project.studio_state[CURVES]['A3']['manual']] == [9000, 15_000]


def test_the_volume_curve_stays_with_other_sound_on_the_track():
    project = with_music(film())
    lane = next(lane for lane in project.audio_tracks if any(row.id == 'jingle' for row in lane.clips))
    lane.linked_video_track_id = ''
    project.av_track_groups = [group for group in project.av_track_groups if group.audio_track_id != lane.id]
    replace_curve_command(project, lane.id, 'manual', GainCurve((Keyframe(14_000, 0.), Keyframe(26_000, -12.)))).redo()
    playhead_edit_command(project, 'ripple_start', 5000).redo()
    assert silent(project) == [] and next(row for row in lane_clips(project, lane.id) if row.id == 'jingle').timeline_in_ms == 25_000
    assert [round(row[0]) for row in project.studio_state[CURVES][lane.id]['manual']] == [14_000, 26_000]


@needs_ffmpeg
def test_a_frame_hold_opens_the_sound_with_the_picture(tmp_path):
    from twobyteasr.timeline.frame_hold import insert_hold
    path = tmp_path/'film.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=0x808080:s=64x36:r=10:d=6', '-c:v', 'ffv1',
                           str(path)], purpose='nest hold fixture', check=True, timeout=20)
    project = SubtitleProject(StudioMedia(str(path), duration_ms=6000, width=64, height=36))
    project.validate()
    project.media_pool[0].offline = False
    add(project, ('V2', 'cx', 'x', 700, 1000, 3000))
    nested(project, ['cx'])
    before, main = everything(project), project.video_tracks[0]
    command = insert_hold(project, main.id, main.clips[0].id, 2000, hold_ms=1500)
    command.redo()
    assert sounds(project) == [('x', 1000, 2000, 700), ('x', 3500, 5500, 1700)] and silent(project) == []
    command.undo()
    assert everything(project) == before


def test_dragging_shows_the_sound_under_the_pointer():
    project = film()
    drag = dict(track_id='V2', clip_id=project.nest, mode='move', origin_in=10_000, preview_in=12_000)
    _videos, audios, _groups, _sequence = preview_clip_edit(project, drag)
    assert sorted((row.asset_id, row.timeline_in_ms) for lane in audios for row in lane.clips if row.asset_id in 'xy') == [
        ('x', 12_000), ('y', 16_000)]
    assert sounds(project) == [('x', 10_000, 16_000, 1000), ('y', 14_000, 20_000, 500)]


def test_nothing_new_is_written_into_the_project():
    """An older version reads the same file, and a nest it made is treated like one made now."""
    project = film()
    clip = next(clip for track in project.video_tracks for clip in track.clips if clip.id == project.nest)
    assert clip.effects['nestedSequence'] == {'id': nests.nest_id(clip.effects)}
    assert set(clip.effects) - {'nestedSequence'} == set(project.video_tracks[0].clips[0].effects)
    assert set(nests.record_of(project, nests.nest_id(clip.effects))) == {
        'version', 'id', 'name', 'duration_ms', 'video_tracks', 'clip_transitions', 'render'}
    assert all(not row.linked_video_clip_id and not row.link_group_id for lane in project.audio_tracks for row in lane.clips
               if row.asset_id in 'xy')


def test_any_row_of_edits_keeps_picture_and_sound_together():
    for seed in range(40):
        rng = random.Random(seed)
        project = film(rng.choice([None, None, 1.25, 2.0]))
        for step in range(8):
            hosts = [(track.id, clip) for track in project.video_tracks for clip in track.clips if nests.nest_id(clip.effects)]
            if not hosts:
                break
            track, clip = rng.choice(hosts)
            kind = rng.choice(['cut', 'cuts', 'split', 'move', 'group'])
            if kind in ('cut', 'cuts'):
                points = sorted(rng.sample(range(0, 40_000), 2 if kind == 'cut' else 6))
                command = ripple_ranges_command(project, [(a, min(b, a + 2500)) for a, b in zip(points[::2], points[1::2])])
            elif kind == 'split':
                if clip.timeline_out_ms - clip.timeline_in_ms < 200:
                    continue
                command = clip_edit_command(project, track, 'split', clip_id=clip.id,
                                            time_ms=rng.randrange(clip.timeline_in_ms + 50, clip.timeline_out_ms - 50))
            elif kind == 'move':
                command = clip_edit_command(project, track, 'move', clip_id=clip.id, start=60_000 + 20_000 * step)
            else:
                ids = {clip.id for _track, clip in rng.sample(hosts, rng.randrange(1, len(hosts) + 1))}
                command = move_selection_command(project, ClipSelection(video_ids=ids), 300_000 + 20_000 * step)
            before = everything(project)
            command.redo()
            after = everything(project)
            assert silent(project, 130) == [], (seed, step, kind)
            command.undo()
            assert everything(project) == before, (seed, step, kind)
            command.redo()
            assert everything(project) == after, (seed, step, kind)


def test_a_large_project(tmp_path):
    project = load_project(large_film(tmp_path))
    add(project, ('N1', 'cx', 'x', 1000, 40_000, 6000), ('N2', 'cy', 'y', 500, 44_000, 6000))
    nested(project, ['cx', 'cy'])
    live = opened(save_project(project, tmp_path/'nest.2byteproj'))
    lane = next(track.id for track in live.video_tracks for clip in track.clips if nests.nest_id(clip.effects))
    assert silent(live) == [] and sounds(live) == [('x', 40_000, 46_000, 1000), ('y', 44_000, 50_000, 500)]
    for command in (lambda: ripple_ranges_command(live, [(30_000, 32_000), (43_000, 45_000)]),
                    lambda: playhead_edit_command(live, 'split', 40_500),
                    lambda: playhead_edit_command(live, 'ripple_start', 42_000, target_track_id=lane)):
        before, step = whole(live), command()
        step.redo()
        assert silent(live) == []
        after = whole(live)
        step.undo()
        assert whole(live) == before
        step.redo()
        assert whole(live) == after
