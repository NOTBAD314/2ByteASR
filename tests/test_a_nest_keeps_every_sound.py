"""A file can hold several sounds, for example the game and the microphone. Putting its clip into a nest keeps them all.

They stay on the main timeline, heard as before, and follow the picture of the nest from then on."""
import subprocess
from types import SimpleNamespace

import numpy as np
import pytest

from tests.test_freeze_frame_20261208 import FFMPEG, needs_ffmpeg
from tests.test_the_sound_of_a_nest_follows_its_picture import WAYS, everything, nested, silent
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject,
                                                VideoClip, VideoTrack, load_project, save_project)
from twobyteasr.timeline import nested_sequences as nests
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_clip_edit import clip_edit_command, playhead_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_media_pool import can_detach_clip_audio, set_video_clip_audio_enabled
from twobyteasr.timeline.studio_selection import ClipSelection, move_selection_command
from twobyteasr.timeline.studio_transitions import KEY as TRANSITIONS, set_transition


def file_with(sounds, name='x', path=''):
    streams = [dict(index=number + 1, ordinal=number, codec='aac', channels=2) for number in range(sounds)]
    return MediaAsset(name, path or f'D:/{name}.mkv', name, name, 40_000, {'has_video': True}, {'has_audio': True, 'streams': streams})


def film(sounds=3, *others, heard=True, path=''):
    """A minute of film with x over it from 10 to 16 s. ``others``: (clip id, start) of further clips of x on that track."""
    project = SubtitleProject(StudioMedia('D:/film.mp4', duration_ms=60_000), cues=[StudioCue('late', 50_000, 52_000, '后面')])
    project.validate()
    project.render_settings['_cue_domain'] = 'timeline'
    project.video_tracks[0].locked = False
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    store_sequence(project, sequence)
    project.media_pool.append(file_with(sounds, path=path))
    clips = [VideoClip('cx', 'x', 1000, 7000, 10_000, 16_000),
             *(VideoClip(name, 'x', 8000, 12_000, start, start + 4000) for name, start in others)]
    project.video_tracks.append(VideoTrack('V2', 'V2', clips, z_index=1))
    project.validate()
    for lane in lanes(project):
        lane.muted = not heard and lane.stream_ordinal >= 0
    return project


def lanes(project, name='x'):
    return [lane for lane in project.audio_tracks if any(clip.asset_id == name for clip in lane.clips)]


def rows(project):
    """What there is of x: which of its sounds, when, from where, how loud, on a lane that can be heard."""
    return sorted((clip.stream_index, clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.gain_db, lane.muted)
                  for lane in lanes(project) for clip in lane.clips if clip.asset_id == 'x')


def heard(project):
    """The parts of x that go into the film, with everything that makes them loud or quiet."""
    return sorted((part['stream_index'], part['timeline_in_ms'], part['timeline_out_ms'], part['source_in_ms'], part['gain_db'],
                   part['audio_envelopes']) for part in capture_audio_graph(project)['segments'] if part['asset_id'] == 'x')


def alike(project):
    """All sounds of the file lie at the same places."""
    places = {}
    for stream, *place, _gain, _muted in rows(project):
        places.setdefault(stream, []).append(place)
    return len({str(value) for value in places.values()}) == 1 and len(places)


@pytest.mark.parametrize('sounds', [1, 2, 3])
@pytest.mark.parametrize('audible', [True, False])
def test_every_sound_stays_where_it_was(sounds, audible, tmp_path):
    project = film(sounds, heard=audible)
    for number, lane in enumerate(lanes(project)):
        lane.clips[0].gain_db = -2. * number
    before, there, played = everything(project), rows(project), heard(project)
    assert len(there) == sounds and len(played) == (sounds if audible else 1)
    command, info = nests.nest_command(project, ['cx'], render=lambda *_: dict(digest='d', path='D:/n.mkv', width=64, height=36, fps=25.))
    command.redo()
    after = everything(project)
    assert rows(project) == there and heard(project) == played
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after
    again = load_project(save_project(project, tmp_path/'film.2byteproj'))
    assert rows(again) == there and heard(again) == played


@pytest.mark.parametrize('others', [(), (('stays', 45_000),)])
@pytest.mark.parametrize('way', WAYS)
def test_every_sound_goes_where_the_nest_goes(way, others, tmp_path):
    project = nested(film(3, *others), ['cx'])
    before, places = everything(project), rows(project)
    command = WAYS[way](project)
    command.redo()
    assert silent(project) == [] and alike(project) == 3 and rows(project) != places
    after = everything(project)
    command.undo()
    assert everything(project) == before
    command.redo()
    assert everything(project) == after
    again = load_project(save_project(project, tmp_path/'film.2byteproj'))
    assert rows(again) == rows(project) and silent(again) == []


def test_each_half_of_a_nest_cut_in_two_keeps_all_its_sounds():
    project = nested(film(), ['cx'])
    playhead_edit_command(project, 'split', 13_000).redo()
    right = next(clip for track in project.video_tracks for clip in track.clips if clip.timeline_in_ms == 13_000 and track.id == 'V2')
    clip_edit_command(project, 'V2', 'move', clip_id=right.id, start=30_000).redo()
    assert silent(project) == [] and [row[:4] for row in rows(project)] == [
        row for stream in range(3) for row in ((stream, 10_000, 13_000, 1000), (stream, 30_000, 33_000, 4000))]


def test_fades_and_volume_curves_stay():
    for others in ((), (('stays', 30_000),)):
        project = film(3, *others)
        for lane in lanes(project):
            first = lane.clips[0].id
            set_transition(project, 'audio', lane.id, right_clip_id=first, edge='in', duration_ms=700)
            set_transition(project, 'audio', lane.id, left_clip_id=first, edge='out', duration_ms=900)
            replace_curve_command(project, lane.id, 'manual', GainCurve((Keyframe(11_000, 0.), Keyframe(15_000, -12.)))).redo()
            project.studio_state.setdefault('audio_track_gain_db', {})[lane.id] = -3.
        fades = lambda: sorted((row['edge'], row['start_ms'], row['end_ms'], stream_of(project, row))
                               for row in project.studio_state[TRANSITIONS])
        before, played = fades(), heard(project)
        assert len(before) == 6 and all(row[4] == -3. and row[5] for row in played)
        nested(project, ['cx'])
        assert fades() == before and heard(project) == played


def stream_of(project, row):
    """Which sound a fade is on, looked up on the lane that the fade names."""
    lane = next(lane for lane in project.audio_tracks if lane.id == row['track_id'])
    return next(clip.stream_index for clip in lane.clips if clip.id in (row['left_clip_id'], row['right_clip_id']))


@pytest.mark.parametrize('others', [(), (('stays', 30_000),), (('stays', 30_000), ('before', 2000))])
def test_a_separated_voice_is_still_heard_instead_of_its_sound(others):
    project = film(2, *others)
    lane = lanes(project)[1]
    if len(others) == 2:
        nested(project, ['before'])                                     # there is a lane now that could be shared
    project.media_pool.append(MediaAsset('voice', 'D:/voice.wav', 'v', 'v', 6000, {'has_video': False}, {'has_audio': True}))
    project.audio_tracks.append(AudioTrack('A9', '人声', [AudioClip('v', 'voice', 0, 6000, 10_000, 16_000)]))
    project.studio_state['audio_stem_replacements'] = [dict(source=lane.id, lanes=['A9'], start=10_000, end=16_000)]
    project.validate()
    playing = lambda: sorted((part['asset_id'], part['stream_index'], part['timeline_in_ms'], part['timeline_out_ms'])
                             for part in capture_audio_graph(project)['segments'] if part['asset_id'] in ('x', 'voice'))
    before = playing()
    assert ('voice', 0, 10_000, 16_000) in before and ('x', 1, 10_000, 16_000) not in before
    nested(project, ['cx'])
    assert playing() == before


def test_the_sound_of_the_other_clips_stays_with_them():
    project = film(3, ('stays', 30_000))
    nested(project, ['cx'])
    clip_edit_command(project, 'V2', 'move', clip_id='stays', start=40_000).redo()
    assert [row[:4] for row in rows(project)] == [
        row for stream in range(3) for row in ((stream, 10_000, 16_000, 1000), (stream, 40_000, 44_000, 8000))]


def test_a_crossing_into_a_clip_that_stays_becomes_two_fades():
    project = film(2, ('next', 16_000))
    lane = lanes(project)[1]
    left, right = lane.clips
    set_transition(project, 'audio', lane.id, left_clip_id=left.id, right_clip_id=right.id, duration_ms=800)
    nested(project, ['cx'])
    fades = project.studio_state[TRANSITIONS]
    assert sorted((row['edge'], row['start_ms'], row['end_ms'], stream_of(project, row)) for row in fades) == [
        ('in', 16_000, 16_400, 1), ('out', 15_600, 16_000, 1)]
    assert len({row['track_id'] for row in fades}) == 2


def test_clips_nested_one_after_the_other_share_their_lanes():
    project = film(3, ('second', 20_000), ('third', 30_000), ('stays', 40_000))
    for name in ('cx', 'second', 'third'):
        nested(project, [name])
    assert silent(project) == [] and alike(project) == 3
    assert len(lanes(project)) == 5              # the lane of the track, and two for each further sound


def test_a_lane_that_sounds_different_is_not_shared():
    project = film(2, ('second', 20_000), ('stays', 40_000))
    nested(project, ['cx'])
    played = heard(project)
    next(lane for lane in lanes(project) if lane.stream_ordinal >= 0).muted = True
    nested(project, ['second'])
    assert heard(project) == [row for row in played if row[0] == 0 or row[1] == 10_000]


def with_the_first_nested():
    """x three times on one track, the first of them in a nest: its further sound is on a lane of its own now."""
    project = nested(film(2, ('second', 20_000), ('stays', 40_000)), ['cx'])
    lane, = [lane for lane in lanes(project) if [clip.stream_index for clip in lane.clips] == [1]]
    return project, lane


def test_a_lane_is_not_shared_where_it_is_taken():
    project, lane = with_the_first_nested()
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=26_000).redo()
    move_selection_command(project, ClipSelection(audio_ids={lane.clips[0].id}), -7000).redo()        # now under the second one
    there = rows(project)
    nested(project, ['second'])
    assert rows(project) == there
    for lane in lanes(project):
        times = sorted((clip.timeline_in_ms, clip.timeline_out_ms) for clip in lane.clips)
        assert all(end <= start for (_, end), (start, _) in zip(times, times[1:]))


def test_a_locked_lane_is_not_shared():
    project, lane = with_the_first_nested()
    lane.locked = True
    nested(project, ['second'])
    assert [clip.timeline_in_ms for clip in lane_named(project, lane.id).clips] == [10_000] and alike(project) == 2


def test_a_lane_with_something_else_is_not_shared():
    project = film(2, ('stays', 30_000))
    project.media_pool.append(MediaAsset('m', 'D:/m.mp3', 'm', 'm', 60_000, {'has_video': False}, {'has_audio': True}))
    project.audio_tracks.append(AudioTrack('A9', '音乐', [AudioClip('music', 'm', 0, 3000, 40_000, 43_000)]))
    project.validate()
    nested(project, ['cx'])
    assert [clip.id for lane in lanes(project, 'm') for clip in lane.clips] == ['music'] and alike(project) == 2


def test_the_lane_of_another_track_is_not_shared():
    """The sound on it goes silent with that track, so it is not one that sounds the same."""
    project = film(2, ('stays', 30_000))
    project.video_tracks.append(VideoTrack('V3', 'V3', [VideoClip('other', 'x', 0, 4000, 40_000, 44_000)], z_index=2))
    project.validate()
    lane = next(lane for lane in lanes(project) if lane.stream_ordinal < 0 and lane.linked_video_track_id == 'V3')
    lane.clips[0].stream_index = 1
    project.validate()
    nested(project, ['other'])
    assert [clip.linked_video_clip_id for clip in lane_named(project, lane.id).clips] == ['']
    nested(project, ['cx'])
    assert [clip.timeline_in_ms for clip in lane_named(project, lane.id).clips] == [40_000]


def lane_named(project, lane_id):
    return next(lane for lane in project.audio_tracks if lane.id == lane_id)


def test_the_new_lane_is_named_and_soloed_like_the_old_one():
    for name in ('', '麦克风'):
        project = film(2, ('stays', 30_000))
        lane = lanes(project)[1]
        lane.name = name or lane.id
        project.studio_state['audio_solo_track_ids'] = [lane.id]
        played = heard(project)
        assert [row[0] for row in played] == [1, 1]
        nested(project, ['cx'])
        new, = [other for other in lanes(project) if [clip.stream_index for clip in other.clips] == [1] and other.stream_ordinal < 0]
        assert heard(project) == played and new.name == (name or new.id) and new.id != lane.id


SILENCE = dict(
    sound_switched_off=lambda p: set_video_clip_audio_enabled(p, 'V2', 'cx', False),
    clip_switched_off=lambda p: setattr(p.video_tracks[1].clips[0], 'enabled', False),
    track_switched_off=lambda p: setattr(p.video_tracks[1], 'enabled', False))


@pytest.mark.parametrize('way', SILENCE)
def test_what_was_silent_stays_silent(way):
    project = film()
    SILENCE[way](project)
    project.validate()
    there = rows(project)
    assert heard(project) == [] and len(there) == 3
    nested(project, ['cx'])
    assert heard(project) == [] and rows(project) == there


def test_a_further_sound_whose_first_sound_was_deleted_stays():
    from twobyteasr.timeline.studio_track_delete import DeleteTrackCommand
    project = film(2)
    DeleteTrackCommand(project, 'audio', lanes(project)[0].id).redo()
    there, played = rows(project), heard(project)
    assert [row[0] for row in there] == [row[0] for row in played] == [1]
    nested(project, ['cx'])
    assert rows(project) == there and heard(project) == played


def test_a_locked_lane_with_other_sound_says_no():
    project = film(3, ('stays', 30_000))
    lane = lanes(project)[2]
    lane.locked = True
    before = everything(project)
    with pytest.raises(ValueError, match=f'{lane.name} 已锁定'):
        nested(project, ['cx'])
    assert everything(project) == before and lane.name in nests.refusal(project, ['cx'])
    lane.locked = False
    assert nests.refusal(project, ['cx']) == ''


def test_a_matte_with_several_sounds_goes_in_with_them():
    """The layer is cut out by a clip with several sounds, which goes into the nest without being chosen."""
    from twobyteasr.timeline import clip_matte
    for locked in (False, True):
        project = film(3, ('stays', 30_000))
        project.media_pool.append(file_with(1, 'y'))
        project.video_tracks.append(VideoTrack('V3', 'V3', [VideoClip('cy', 'y', 0, 6000, 10_000, 16_000)], z_index=2))
        clip_matte.put(project, 'cy', 'cx')
        project.validate()
        there, before = rows(project), everything(project)
        lanes(project)[2].locked = locked
        if locked:
            with pytest.raises(ValueError, match='已锁定'):
                nested(project, ['cy'])
            lanes(project)[2].locked = False
            assert everything(project) == before
        else:
            nested(project, ['cy'])
            assert [clip.id for clip in project.video_tracks[1].clips] == ['stays'] and rows(project) == there


def test_the_nest_opened_by_itself_has_no_second_copy_of_the_sound():
    project = nested(film(), ['cx'])
    inner = nests.subproject(project, nests.nest_id(next(clip.effects for track in project.video_tracks for clip in track.clips
                                                         if clip.id == project.nest)))
    assert [clip.id for track in inner.video_tracks for clip in track.clips] == ['cx'] and lanes(inner) == []


def test_a_locked_lane_with_nothing_else_keeps_its_sound_and_its_lock():
    project = film()
    for lane in lanes(project):
        lane.locked = True
    there, played = rows(project), heard(project)
    nested(project, ['cx'])
    assert rows(project) == there and heard(project) == played and all(lane.locked for lane in lanes(project))


def test_the_same_file_put_on_the_track_again_has_all_its_sounds():
    project = nested(film(), ['cx'])
    track = next(track for track in project.video_tracks if track.id == 'V2')
    track.clips.append(VideoClip('again', 'x', 0, 5000, 30_000, 35_000))
    project.validate()
    assert alike(project) == 3 and [row[1] for row in rows(project)] == [10_000, 30_000] * 3


def test_two_files_of_different_kinds_on_one_track():
    project = film(2)
    project.media_pool.append(file_with(1, 'y'))
    project.video_tracks[1].clips.append(VideoClip('cy', 'y', 0, 4000, 20_000, 24_000))
    project.validate()
    there = heard(project)
    nested(project, ['cx', 'cy'])
    assert heard(project) == there and [clip.stream_index for lane in lanes(project, 'y') for clip in lane.clips if clip.asset_id == 'y'] == [0]
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=30_000).redo()
    assert silent(project) == [] and alike(project) == 2


def test_taking_the_sound_off_by_hand_is_refused_as_before():
    assert '多音轨' in can_detach_clip_audio(film(), 'V2', 'cx')


@needs_ffmpeg
def test_the_film_sounds_the_same(tmp_path):
    """A real file with a low, a middle and a high tone. Its nest sounds the same, and moved by 7 s it does so 7 s later."""
    from twobyteasr.exports.audio_export import compile_audio_mix
    source = tmp_path/'tones.mkv'
    tones = [part for tone in (300, 1000, 3000) for part in ('-f', 'lavfi', '-i', f'sine=frequency={tone}:duration=9')]
    subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=black:s=64x36:r=10:d=9', *tones, '-map', '0:v',
                    '-map', '1:a', '-map', '2:a', '-map', '3:a', '-c:v', 'libx264', '-c:a', 'pcm_s16le', str(source)], check=True)

    def mix(project):
        layers = [part for part in capture_audio_graph(project)['segments'] if part['asset_id'] == 'x']
        job = SimpleNamespace(start_seconds=0., duration_seconds=25.)
        inputs, filters, label = compile_audio_mix(str(FFMPEG), job, layers, input_offset=0, audio_only=True, audio_verified=True)
        raw = subprocess.run([str(FFMPEG), '-v', 'error', *inputs, '-filter_complex', ';'.join(filters), '-map', label if label.startswith('[')
                              else f'[{label}]', '-f', 's16le', '-ac', '1', '-ar', '8000', '-'], check=True, capture_output=True).stdout
        return np.frombuffer(raw, dtype='<i2').astype(float)

    def tones_at(sound, second):
        part = sound[int(second * 8000):int(second * 8000) + 4000]
        spectrum = np.abs(np.fft.rfft(part * np.hanning(len(part))))
        return [tone for tone in (300, 1000, 3000) if len(part) and spectrum[tone // 2 - 2:tone // 2 + 3].max() > 1e4]

    project = film(path=str(source))
    before = mix(project)
    assert tones_at(before, 12) == [300, 1000, 3000] and tones_at(before, 8) == tones_at(before, 18) == []
    nested(project, ['cx'])
    after = mix(project)
    assert len(after) == len(before) and np.abs(after - before).max() <= 1
    clip_edit_command(project, 'V2', 'move', clip_id=project.nest, start=17_000).redo()
    moved = mix(project)
    assert np.abs(moved[17*8000:23*8000] - before[10*8000:16*8000]).max() <= 1 and tones_at(moved, 12) == []
