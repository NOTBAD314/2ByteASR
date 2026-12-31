"""A made-up film whose every item carries known times, and where a viewer finds them on the timeline.

A mark is one moment of one item: a moment of a picture, of one of its sounds, of the music, the start of a spoken
word, a caption key, a karaoke unit. ``marks`` reads all of them back through the code that plays and exports."""
import copy
import json
import os
import re
from dataclasses import asdict

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import subtitle_core  # noqa: F401  the load order of the product: this first
from PySide6.QtWidgets import QApplication

from tests.test_caption_parents import pose
from twobyteasr.caption_style import caption_parents
from twobyteasr.caption_style.word_animation import build_word_animation
from twobyteasr.playback.audio_graph import capture_audio_graph
from twobyteasr.projects.studio_project import (AudioClip, AudioTrack, MediaAsset, StudioCue, StudioMedia, StudioSpeaker,
                                                SubtitleProject, VideoClip, VideoTrack)
from twobyteasr.rendering.ass_compiler import compile_ass
from twobyteasr.subtitle_rules import karaoke_timing
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command, track_curve
from twobyteasr.timeline.clip_time_mapper import source_to_project
from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
from twobyteasr.timeline.studio_clip_edit import clip_edit_command
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.video_keyframes import MOTION, sampled_transform

APP = QApplication.instance() or QApplication([])
LOCKED = 'S2'
WORDS = dict(words='子丑寅卯辰巳', carried='午未申酉戌亥', swapped='甲乙丙丁戊己', held='金木水火土日', late='春夏秋冬梅竹')


def heard(letters, start, speaker):
    """Six words with pauses that are never the same."""
    words, at = [], start + 100
    for place, letter in enumerate(letters):
        words.append(dict(text=letter, start_ms=at, end_ms=at + 200 + 10*place))
        at += 330 + 40*place
    return dict(start_ms=start, end_ms=at, text=letters, speaker_id=speaker, primary_source='moss', words=words)


def film(folder, captions_on='timeline', two_sounds=True):
    """60 s of film (V1, cut at 20 and 40 s); x and fast z over it on V2; V3 has room; V4 is locked with its sound; music."""
    for name in ('film.mp4', 'x.mkv', 'z.mkv', 'kept.mkv', 'music.mp3'):
        (folder/name).write_bytes(b'x')
    captions = dict(words=(10_500, 14_000, 'S0'), carried=(13_200, 15_900, 'S1'), swapped=(25_000, 28_000, 'S0'),
                    held=(12_000, 15_000, LOCKED), plain=(33_000, 36_000, 'S1'), late=(44_000, 47_000, 'S0'))
    evidence = {f'h:{key}': heard(WORDS[key], start, speaker) for key, (start, _end, speaker) in captions.items() if key != 'plain'}
    cues = [StudioCue(key, start, end, WORDS.get(key, '没有逐字时间'), speaker, effect_id='words' if key != 'plain' else 'none',
                      evidence_refs=[f'h:{key}'] if key != 'plain' else []) for key, (start, end, speaker) in captions.items()]
    for cue in cues:
        cue.transform = {'language_layers': {'original': {'keyframes': {
            'opacity': [[0, .1, 'linear'], [1000, 1., 'linear']], 'rotation': [[200, 0., 'linear'], [1400, 24., 'linear']]}}}}
    project = SubtitleProject(StudioMedia(str(folder/'film.mp4'), duration_ms=60_000, width=1920, height=1080), cues=cues, asr_evidence=evidence,
                              speakers=[StudioSpeaker(name, name) for name in ('S0', 'S1', LOCKED)])
    project.effects['words'] = {'word_highlight': {'type': 'word_reveal'}, 'entry': {'type': 'none'}, 'exit': {'type': 'none'}}
    project.validate()
    project.media_pool[0].audio_metadata['has_audio'] = True
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    for at in (20_000, 40_000):
        clip = next(clip for clip in project.video_tracks[0].clips if clip.timeline_in_ms < at < clip.timeline_out_ms)
        clip_edit_command(project, project.video_tracks[0].id, 'split', clip_id=clip.id, time_ms=at).redo()
    streams = [dict(index=number + 1, ordinal=number, codec='aac', channels=2) for number in range(1 + two_sounds)]
    for name, sound in (('x', streams), ('z', streams[:1]), ('kept', streams[:1])):
        project.media_pool.append(MediaAsset(name, str(folder/f'{name}.mkv'), name, name, 40_000, {'has_video': True, 'width': 1920, 'height': 1080},
                                             {'has_audio': True, 'streams': sound}))
    project.media_pool.append(MediaAsset('music', str(folder/'music.mp3'), 'music', 'music', 60_000, {'has_video': False}, {'has_audio': True}))
    walk = {MOTION: {'position_x': [[1000, .1, 'linear'], [7000, .9, 'linear']], 'rotation': [[2000, 0., 'linear'], [5000, 60., 'linear']]}}
    project.video_tracks += [
        VideoTrack('V2', 'V2', [VideoClip('x', 'x', 1000, 7000, 10_000, 16_000, effects=copy.deepcopy(walk)),
                                VideoClip('z', 'z', 1000, 13_000, 24_000, 30_000, playback_rate=2., effects=copy.deepcopy(walk))], z_index=1),
        VideoTrack('V3', 'V3', [], z_index=2),
        VideoTrack('V4', 'V4', [VideoClip('kept', 'kept', 1000, 7000, 12_000, 18_000, effects=copy.deepcopy(walk))], z_index=3)]
    project.audio_tracks.append(AudioTrack('A9', '音乐', [AudioClip('music', 'music', 2000, 42_000, 5000, 45_000, gain_db=-6.)]))
    project.validate()
    replace_curve_command(project, 'A9', 'manual', GainCurve((Keyframe(6000, 0.), Keyframe(30_000, -12.)))).redo()
    project.video_tracks[3].locked = True
    for lane in project.audio_tracks:
        lane.locked = any(clip.asset_id == 'kept' for clip in lane.clips)
        lane.muted = False                  # further sounds of a file start muted
    project.studio_state['locked_speakers'] = [LOCKED]
    if captions_on == 'timeline':
        ensure_independent_captions(project)
        caption_parents.bind_command(project, ('carried',), 'x', 15_000).redo()
        for cue in project.cues:
            if cue.id in ('words', 'held', 'late'):
                timing = karaoke_timing.realign(project, cue)
                cue.transform = {**cue.transform, karaoke_timing.KEY: timing}
        swapped = project.cues[[cue.id for cue in project.cues].index('swapped')]
        project.studio_state['term_word_overrides'] = {'swapped': dict(
            text=swapped.text, alignment_provenance='case_only', words=copy.deepcopy(evidence['h:swapped']['words']))}
    project.validate()
    return project


def view(project):
    """Reading the captions of a managed project itself would end its fast path."""
    return copy.copy(project)


def marks(project):
    """{item: {mark: (project time, what is seen there)}}"""
    seen = {}
    for track in project.video_tracks:
        for clip in track.clips:
            row = seen.setdefault('picture ' + clip.asset_id, {})
            for source in range(-(-clip.source_in_ms // 500) * 500, clip.source_out_ms, 500):
                look = sampled_transform({'position_x': .5, 'rotation': 0.}, clip.effects, source)
                row[source] = source_to_project(clip, source), round(look['position_x'], 6), round(look['rotation'], 6), track.id
    for part in capture_audio_graph(project)['segments']:
        row = seen.setdefault(f"sound {part['asset_id']} {part['stream_index']}", {})
        rate, length = part['playback_rate'], part['timeline_out_ms'] - part['timeline_in_ms']
        for source in range(-(-part['source_in_ms'] // 500) * 500, part['source_in_ms'] + round(length * rate), 500):
            row[source] = part['timeline_in_ms'] + round((source - part['source_in_ms']) / rate), part['gain_db']
    copied = view(project)
    for cue in copied.cues:
        row = seen.setdefault('caption ' + cue.id, {})
        row['start'], row['end'] = (cue.start_ms, cue.speaker_id), (cue.end_ms,)
        plan = build_word_animation(copied, cue)
        for span in plan.get('spans', ()):
            row['word ' + span['spoken']] = cue.start_ms + span['start_ms'], span['end_ms'] - span['start_ms']
        for at in range(0, cue.end_ms - cue.start_ms, 250):
            shown = pose(copied, cue.start_ms + at, cue.id)
            row[f'key {at}'] = cue.start_ms + at, *(round(float(shown[name]), 3) for name in ('opacity', 'rotation', 'position_x'))
        if timing := karaoke_timing.timing_of(cue):
            row['karaoke'] = cue.start_ms + timing['marks'][0], tuple(timing['marks']), karaoke_timing.status(cue)
    return seen


def exported(project):
    """{letter: when it appears in an exported subtitle file, to the hundredth of a second}"""
    shown = {}
    for line in compile_ass(view(project)).splitlines():
        if line.startswith('Dialogue:'):
            parts = line.split(',', 9)
            hours, minutes, seconds = parts[1].split(':')
            start = round((int(hours) * 3600 + int(minutes) * 60 + float(seconds)) * 1000)
            for at, letter in re.findall(r'\\t\((-?\d+),[^)]*\)\}(.)', parts[9]):
                shown.setdefault(letter, set()).add(start + int(at))
    return shown


def untouched(project):
    """Everything of the music and of what is locked, as it is stored. Only the place number of a track is left out:
    it becomes one less when an emptied track below goes away."""
    def row(track):
        return {key: value for key, value in asdict(track).items() if key != 'z_index'}

    copied = view(project)
    receipts = copied.studio_state.get('caption_timeline', {}).get('instances', {})
    locked_cues = [cue for cue in copied.cues if cue.speaker_id == LOCKED]
    return json.loads(json.dumps(dict(
        music=[row(lane) for lane in project.audio_tracks if lane.id == 'A9'], curve=track_curve(project, 'A9').rows(),
        locked=[row(track) for track in (*project.video_tracks, *project.audio_tracks) if track.locked],
        captions=[asdict(cue) for cue in locked_cues],
        words=[receipts.get(cue.id, {}).get('words') for cue in locked_cues]), default=str))


def document(project):
    value = copy.deepcopy(view(project).to_dict())
    value.pop('updated_at', None)
    return json.loads(json.dumps(value, default=str, sort_keys=True))


def linked_wrong(project):
    """Every linked sound lies exactly under its picture, on the lane of that picture's track."""
    groups = {group.id: group for group in project.av_track_groups if group.linked}
    owners = {clip.id: (track, clip) for track in project.video_tracks for clip in track.clips}
    wrong = []
    for lane in project.audio_tracks:
        for sound in lane.clips:
            if not sound.linked_video_clip_id:
                continue
            track, clip = owners.get(sound.linked_video_clip_id, (None, None))
            place = lambda item: (item.timeline_in_ms, item.timeline_out_ms, item.source_in_ms, item.source_out_ms, item.playback_rate)
            if clip is None or place(clip) != place(sound) or lane.linked_video_track_id != track.id:
                wrong.append((lane.id, sound.id, track and track.id, lane.linked_video_track_id))
            if lane.stream_ordinal < 0 and (sound.link_group_id not in groups or groups[sound.link_group_id].video_track_id != track.id):
                wrong.append((lane.id, sound.id, 'group', sound.link_group_id))
    return wrong
