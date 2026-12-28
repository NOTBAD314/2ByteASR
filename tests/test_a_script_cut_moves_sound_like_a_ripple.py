"""A script cut takes the same time out of music, separated voices and their volume curves as a ripple delete does."""
import copy
import random

import pytest

from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.audio_keyframes import KEY as CURVES, GainCurve, Keyframe, replace_curve_command
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of, store_sequence
from twobyteasr.timeline.studio_transitions import set_transition, transition_effect, transition_windows


def film():
    """A minute of film with music under it, and a separated voice that stands in for its sound from 5 to 50 s."""
    project = SubtitleProject(StudioMedia('D:/film.mp4', duration_ms=60_000), cues=[StudioCue('late', 50_000, 52_000, '后面')])
    project.validate()
    project.render_settings['_cue_domain'] = 'timeline'
    project.video_tracks[0].locked = False
    sequence = sequence_of(project)
    sequence.video_track_locked = False
    store_sequence(project, sequence)
    project.media_pool += [MediaAsset(name, f'D:/{name}.wav', name, name, 60_000, {'has_video': False}, {'has_audio': True})
                           for name in ('song', 'voice')]
    project.audio_tracks += [AudioTrack('music', '音乐', [AudioClip('tune', 'song', 0, 40_000, 2000, 42_000)]),
                             AudioTrack('stem', '人声', [AudioClip('words', 'voice', 0, 60_000, 0, 60_000)])]
    project.studio_state['audio_stem_replacements'] = [dict(source='A1', lanes=['stem'], start=5000, end=50_000)]
    project.validate()
    set_transition(project, 'audio', 'music', 'tune', '', 'out', 600)
    replace_curve_command(project, 'music', 'manual', GainCurve((Keyframe(2000, 0.), Keyframe(42_000, -40.)))).redo()
    return project


def heard(project, step=100):
    """``{time: [(track, file, moment, volume)]}``"""
    result = {}
    for lane in project.audio_tracks:
        curve = GainCurve.from_rows(project.studio_state.get(CURVES, {}).get(lane.id, {}).get('manual', []))
        for clip in lane.clips:
            for time in range(-(-clip.timeline_in_ms//step)*step, clip.timeline_out_ms, step):
                result.setdefault(time, []).append((lane.id, clip.asset_id, clip.source_in_ms + time - clip.timeline_in_ms,
                                                    round(curve.at(time), 1)))
    return {time: sorted(rows) for time, rows in result.items()}


def ranges(seed):
    points = sorted(random.Random(seed).sample(range(1, 550), 2*random.Random(seed).randrange(1, 6)))
    return [(100*a, 100*b) for a, b in zip(points[::2], points[1::2])]


def everything(project):
    return {key: value for key, value in copy.deepcopy(project.to_dict()).items() if key != 'updated_at'}


@pytest.mark.parametrize('cuts', [[(10_000, 14_000)], [(0, 3000), (8000, 9000), (41_000, 45_000)], *map(ranges, range(20))], ids=str)
def test_every_moment_that_stays_sounds_as_before(cuts):
    project = film()
    before, document = heard(project), everything(project)
    command = rough_cut_apply_command(project, cuts)
    command.redo()
    kept = [time for time in range(0, 60_000, 100) if not any(a <= time < b for a, b in cuts)]
    assert heard(project) == {100*place: before[time] for place, time in enumerate(kept)}
    after = everything(project)
    command.undo()
    assert everything(project) == document
    command.redo()
    assert everything(project) == after


def fades(project):
    """Where a sound is fading: ``{time: how much of it is left}``."""
    windows, found = transition_windows(project, 'audio'), {}
    for lane in project.audio_tracks:
        for clip in lane.clips:
            envelopes = windows.get((lane.id, clip.id), {}).get('envelopes') or []
            found.update({(lane.id, time): left for time in range(clip.timeline_in_ms, clip.timeline_out_ms, 100)
                          if (left := round(transition_effect(envelopes, time)['opacity'], 3)) < 1})
    return found


@pytest.mark.parametrize('cuts', [[(10_000, 14_000)], [(5000, 7000), (20_000, 26_000)], [(3000, 3500), (30_000, 41_000)]], ids=str)
def test_the_music_fades_out_at_its_end_and_the_voice_keeps_its_range(cuts):
    script, ripple = film(), film()
    before, gone = fades(script), sum(b - a for a, b in cuts)
    assert before and min(time for _lane, time in before) >= 41_400
    rough_cut_apply_command(script, cuts).redo()
    ripple_ranges_command(ripple, cuts, include_independent_audio=True).redo()
    assert fades(script) == fades(ripple) == {(lane, time - gone): left for (lane, time), left in before.items()}
    assert (script.studio_state['audio_stem_replacements'] == ripple.studio_state['audio_stem_replacements']
            == [dict(source='A1', lanes=['stem'], start=5000 - sum(b - a for a, b in cuts if b <= 5000), end=50_000 - gone)])
