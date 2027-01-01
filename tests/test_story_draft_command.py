"""Studio adoption uses the actual AV graph, caption receipts, undo stack and writer."""
from copy import deepcopy

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_highlight_cut_keeps_translations import recording, shown
from twobyteasr.projects.studio_project import AudioTrack, AudioClip, StudioMedia, SubtitleProject, load_project, save_project
from twobyteasr.timeline.story_solver import make_story_command, solve_story_plan, story_track_constraints
from twobyteasr.timeline.studio_edit_commands import generate_edit_command, restore_full_sequence_command
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of, timeline_duration_ms
from twobyteasr.timeline.studio_transitions import set_transition, transition_records, transition_windows, transition_gain


def _recording():
    project = recording()
    project.audio_tracks[0].clips[0].gain_db = -4.5
    sound = AudioClip('bystander', project.media_pool[0].asset_id, source_out_ms=1200, timeline_out_ms=1200)
    other = AudioTrack('A2', '独立声音', [sound], muted=True, z_index=1)
    project.audio_tracks.append(other)
    set_transition(project, 'audio', 'A2', left_clip_id=sound.id, edge='out', duration_ms=400)
    project.studio_state['audio_track_gain_db'] = {'A2': -6}
    other.locked = True
    return project


def _scenes(project, starts, offsets):
    clip = project.video_tracks[0].clips[0]
    cuts = []
    for i, a in enumerate(starts):
        left, right = offsets[i:i + 2]
        start = 4000 * i
        cuts.append(dict(event_id=f'e{i}', clip_id=clip.id, asset_id=clip.asset_id,
                         source_in_ms=a, source_out_ms=a + 4000, timeline_in_ms=start, timeline_out_ms=start + 4000,
                         fade_ms=40, audio_in_ms=a + left, audio_out_ms=a + 4000 + right,
                         audio_timeline_in_ms=start + left, audio_timeline_out_ms=start + 4000 + right))
    return dict(ok=True, duration_ms=4000 * len(cuts), cuts=cuts)


def _solution(project, offset=0):
    return _scenes(project, [43_000, 9_000], [0, offset, 0])


def _state(project):
    return deepcopy((project.video_tracks, project.audio_tracks, project.av_track_groups, sequence_of(project).to_dict(),
                     project.studio_state, project.cues, project.generation_metadata, project.render_settings))


def _check_adopted(project, offset):
    assert timeline_duration_ms(project) == 8000
    assert [(c.id, c.start_ms, c.end_ms) for c in project.cues] == [('c', 1000, 3000), ('a', 5000, 7000)]
    assert [row[2] for row in shown(project)] == ['across the cut', 'first line']
    video = project.video_tracks[0].clips
    audio = project.audio_tracks[0].clips
    assert [(v.source_in_ms, v.source_out_ms) for v in video] == [(43000, 47000), (9000, 13000)]
    assert [v.audio_enabled for v in video] == [not offset] * 2
    assert [a.linked_video_clip_id for a in audio] == (['', ''] if offset else [v.id for v in video])
    assert [(a.source_in_ms, a.source_out_ms, a.timeline_in_ms, a.timeline_out_ms, a.gain_db)
            for a in audio] == [(43000, 47000 + offset, 0, 4000 + offset, -4.5),
                                 (9000 + offset, 13000, 4000 + offset, 8000, -4.5)]
    for media, clips, fade in (('video', video, 40), ('audio', audio, 12)):
        windows = transition_windows(project, media)
        for clip in clips:
            window = windows[clip.id]
            assert (window['source_in_ms'], window['source_out_ms']) == (clip.source_in_ms, clip.source_out_ms)
            a, b = clip.timeline_in_ms, clip.timeline_out_ms
            assert [transition_gain(window['envelopes'], at) for at in (a, a + fade, b - fade, b)] == pytest.approx(
                [0, 1, 1, 0])


@pytest.mark.parametrize('offset', [0, -120, 120], ids=['straight', 'J', 'L'])
def test_adopt_editable_cut_and_restore_original_in_one_step(offset, tmp_path):
    project, stack = _recording(), QUndoStack()
    old = _state(project)
    command = make_story_command(project, _solution(project, offset))
    assert _state(project) == old
    stack.push(command)
    assert stack.count() == 1
    _check_adopted(project, offset)
    assert project.audio_tracks[1] == old[1][1]
    assert transition_records(project)[0] == old[4]['clip_transitions'][0]
    assert project.studio_state['audio_track_gain_db'] == old[4]['audio_track_gain_db']
    stack.undo()
    assert _state(project) == old
    stack.redo()
    _check_adopted(project, offset)
    _check_adopted(load_project(save_project(project, tmp_path / 'story.2byteproj')), offset)


@pytest.mark.parametrize('change', ['video', 'audio', 'speaker', 'translation', 'cue', 'tail', 'collision', 'muted'])
def test_locked_or_unmovable_media_and_subtitles_refuse_before_undo_stack(change):
    p = _recording()
    if change == 'video':
        p.video_tracks[0].locked = True
    elif change == 'audio':
        p.audio_tracks[0].locked = True
    elif change == 'speaker':
        p.studio_state['locked_speakers'] = ['S01']
    elif change == 'cue':
        p.studio_state['locked_cue_ids'] = ['b']
    elif change == 'translation':
        p.studio_state['subtitle_track_locks'] = ['translation']
    elif change == 'tail':
        p.audio_tracks[1].clips[0].timeline_out_ms = 12000
    elif change == 'collision':
        p.audio_tracks[0].clips.append(p.audio_tracks.pop().clips[0])
    else:
        p.audio_tracks[0].muted = True
    old = _state(p)
    info = story_track_constraints(p)
    assert info['blocked'] or info['min_duration_ms'] > 8000 or not info['can_split_audio']
    with pytest.raises(ValueError):
        make_story_command(p, _solution(p, 120))
    assert _state(p) == old


@pytest.mark.parametrize('key,value', [('source_out_ms', 61000), ('clip_id', 'fake'), ('asset_id', 'fake'),
                                      ('audio_out_ms', 49000), ('audio_timeline_in_ms', 1),
                                      ('timeline_in_ms', 30), ('fade_ms', -9)])
def test_stale_source_or_broken_clock_is_rejected(key, value):
    p = _recording()
    old = _state(p)
    solution = _solution(p, 120)
    solution['cuts'][0][key] = value
    with pytest.raises(ValueError):
        make_story_command(p, solution)
    assert _state(p) == old


@pytest.mark.parametrize('rust', [False, True])
def test_editor_history_save_and_checkout(tmp_path, monkeypatch, rust):
    from tests.writer_desk import Desk, needs_writer

    if rust:
        needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1' if rust else '0')
    desk = Desk(_recording().to_dict(), tmp_path / 'draft.2byteproj', rust=rust)
    try:
        before, origin = desk.meaning(), desk.head
        desk.push(lambda p: make_story_command(p, _solution(p, -120), page=desk.page))
        after, head = desk.meaning(), desk.head
        assert before != after
        if rust:
            assert desk.session and desk.session.head == head and desk.writer() == after
        desk.stack.undo()
        assert desk.meaning() == before
        desk.stack.redo()
        assert desk.meaning() == after
        desk.save()
        desk.reopen()
        assert desk.meaning() == after
        if rust:
            assert desk.writer() == after
        assert desk.stack.checkout(origin)
        assert desk.meaning() == before
        assert desk.stack.checkout(head)
        assert desk.meaning() == after
    finally:
        desk.close()


def test_multiple_streams_follow_primary_and_keep_voice_mix():
    from twobyteasr.projects.studio_project import sync_linked_av_contract
    p = _recording()
    p.media_pool[0].audio_metadata['streams'] = [
        dict(ordinal=i, index=i + 1, codec='aac', channels=2) for i in (0, 1)]
    sync_linked_av_contract(p)
    extra = next(t for t in p.audio_tracks if t.stream_ordinal == 1)
    extra.clips[0].gain_db = 5.25
    extra.clips[0].enabled = False
    assert extra.muted
    assert not story_track_constraints(p)['can_split_audio']
    with pytest.raises(ValueError):
        make_story_command(p, _solution(p, -100))
    old = _state(p)
    stack = QUndoStack()
    stack.push(make_story_command(p, _solution(p)))
    lane = next(t for t in p.audio_tracks if t.id == extra.id)
    assert lane.muted
    assert [(c.stream_index, c.gain_db, c.enabled, c.linked_video_clip_id)
            for c in lane.clips] == [(1, 5.25, False, v.id) for v in p.video_tracks[0].clips]
    assert len([t for t in transition_records(p) if t['track_id'] == lane.id]) == 4
    stack.undo()
    assert _state(p) == old
    next(t for t in p.audio_tracks if t.stream_ordinal == 1).locked = True
    with pytest.raises(ValueError):
        make_story_command(p, _solution(p))


def test_caption_that_fits_within_final_duration_stays_locked():
    p = _recording()
    p.cues[0].start_ms, p.cues[0].end_ms = 400, 1600
    p.studio_state['locked_cue_ids'] = ['a']
    before = deepcopy(p.cues[0])
    assert story_track_constraints(p)['min_duration_ms'] == 1600
    make_story_command(p, _solution(p)).redo()
    assert next(c for c in p.cues if c.id == before.id) == before


def test_straight_cut_preserves_voice_disabled_by_creator():
    p = _recording()
    p.audio_tracks[0].clips[0].enabled = False
    assert not story_track_constraints(p)['can_split_audio']
    make_story_command(p, _solution(p)).redo()
    assert len(p.audio_tracks[0].clips) == 2 and all(not c.enabled for c in p.audio_tracks[0].clips)


def test_mixed_split_edits_have_one_sound_per_clip_on_disk_and_undo(tmp_path, real_source):
    from twobyteasr.playback.audio_graph import capture_audio_graph

    source, _, _ = real_source
    p = SubtitleProject(media=StudioMedia(str(source), duration_ms=60_000))
    p.validate()
    stack = QUndoStack()
    old = _state(p)
    solution = _scenes(p, [0, 43000, 9000, 29000, 56000], [0, -120, 120, 0, 0, 0])
    stack.push(make_story_command(p, solution))
    adopted = _state(p)
    candidates = [HighlightCandidate('valid', '合法剪口', 1000, 7000, status='accepted')]
    for actual in (p, load_project(save_project(p, tmp_path / 'mixed.2byteproj'))):
        assert timeline_duration_ms(actual) == 20000
        video, sounds = actual.video_tracks[0].clips, actual.audio_tracks[0].clips
        assert [v.audio_enabled for v in video] == [False, False, False, True, True]
        assert [s.linked_video_clip_id for s in sounds] == ['', '', '', video[3].id, video[4].id]
        assert [(s.timeline_in_ms, s.timeline_out_ms, s.source_in_ms, s.source_out_ms) for s in sounds] == [
            (0, 3880, 0, 3880), (3880, 8120, 42880, 47120), (8120, 12000, 9120, 13000),
            (12000, 16000, 29000, 33000), (16000, 20000, 56000, 60000)]
        assert [c.id.startswith('story-split-') for c in sounds] == [True, True, True, False, False]
        heard = capture_audio_graph(actual)['segments']
        assert sorted((s['timeline_in_ms'], s['timeline_out_ms']) for s in heard) == [
            (s.timeline_in_ms, s.timeline_out_ms) for s in sounds]
        saved = _state(actual)
        with pytest.raises(ValueError, match='历史记录'):
            generate_edit_command(actual, candidates)
        with pytest.raises(ValueError, match='历史记录'):
            restore_full_sequence_command(actual)
        assert _state(actual) == saved
        assert story_track_constraints(actual)['blocked']
        with pytest.raises(ValueError):
            make_story_command(actual, solution)  # don't layer new linked audio over independent edits
    stack.undo()
    assert _state(p) == old
    assert generate_edit_command(p, candidates) is not None
    assert restore_full_sequence_command(p) is None
    stack.redo()
    assert _state(p) == adopted
    with pytest.raises(ValueError, match='历史记录'):
        restore_full_sequence_command(p)


@pytest.mark.parametrize('starts,offset', [([43000, 0], -120), ([56000, 9000], 120)])
def test_split_handles_may_not_extend_before_or_after_the_file(starts, offset):
    p = _recording()
    old = _state(p)
    with pytest.raises(ValueError):
        make_story_command(p, _scenes(p, starts, [0, offset, 0]))
    assert _state(p) == old


@pytest.fixture(scope='module')
def real_source(tmp_path_factory):
    from pathlib import Path
    import shutil
    import subprocess
    import wave

    import numpy as np

    bundled = Path(__file__).resolve().parents[1] / 'tools/ffmpeg/bin/ffmpeg.exe'
    ffmpeg = bundled if bundled.is_file() else shutil.which('ffmpeg')
    if not ffmpeg or not Path(ffmpeg).with_name('ffprobe' + Path(ffmpeg).suffix).is_file():
        pytest.skip('FFmpeg and FFprobe needed for sample-level audio verification')

    def run(*args):
        return subprocess.run([str(ffmpeg), '-nostdin', '-v', 'error', *map(str, args)],
                              capture_output=True, check=True, timeout=25,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout

    tmp_path = tmp_path_factory.mktemp('story')
    source = tmp_path / 'polarity.mkv'
    impulse = tmp_path / 'dc.wav'
    with wave.open(str(impulse), 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(np.repeat(np.array([20000, -20000], dtype='<i2'), 30 * 48000).tobytes())
    run('-f', 'lavfi', '-i', 'color=green:size=128x96:rate=5:d=60', '-i', impulse,
        '-c:v', 'ffv1', '-c:a', 'pcm_s16le', source)
    return source, ffmpeg, run


def test_real_pcm_edges_and_split_cut_timing(tmp_path, real_source):
    """A large DC discontinuity makes any click or duplicated sound visible in the exported samples."""
    import numpy as np
    from twobyteasr.exports.audio_delivery import run_audio_job
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.playback.audio_graph import capture_audio_graph
    from twobyteasr.projects.studio_project import StudioCue, StudioSpeaker
    from twobyteasr.studio.harness_dossier import build_dossier

    source, ffmpeg, run = real_source
    for style, offset in [('J', -120), ('cut', 0), ('L', 120)]:
        project = SubtitleProject(media=StudioMedia(str(source), duration_ms=60_000),
                                  speakers=[StudioSpeaker('s', '主播')],
                                  cues=[StudioCue('a', 10000, 12000, '先说结论', 's'),
                                        StudioCue('b', 44000, 46000, '为什么呢', 's')])
        project.validate()
        index = build_dossier(project, scenes=[9000, 13000, 43000, 47000])
        early, late = sorted(index.events, key=lambda event: event['start_ms'])
        beats = [dict(event_id=e['event_id'], role=role, why=e['quote'], cause='疑问', consequence='解释',
                      start_ms=a, end_ms=a + 4000, transition=transition)
                 for e, a, role, transition in [(late, 43000, '开场', 'cut'), (early, 9000, '解释', style)]]
        plan = dict(version=1, dossier_revision=index.revision, title='问答', target_ms=8000,
                    hook=late['event_id'], must_keep=[early['event_id']], beats=beats)
        solution = solve_story_plan(project, plan, dossier=index)
        assert solution['ok'], solution
        assert solution['cuts'][1]['transition'] == style
        make_story_command(project, solution).redo()
        graph = capture_audio_graph(project)
        assert [(s['timeline_in_ms'], s['timeline_out_ms']) for s in graph['segments']] == [
            (0, 4000 + offset), (4000 + offset, 8000)]
        job = RenderJob(str(source), '', str(tmp_path / f'{offset}.wav'),
                        settings=RenderSettings(output_kind='audio', container='wav', audio_bit_depth=24),
                        start_seconds=0, duration_seconds=8, audio_graph=graph)
        output = run_audio_job(ffmpeg, job)
        pcm = np.frombuffer(run('-i', output, '-ac', '1', '-ar', '48000', '-f', 'f32le', 'pipe:1'), dtype='<f4')
        assert len(pcm) == 8 * 48000
        seam = (4000 + offset) * 48
        assert pcm[seam - 1000] < -.5 and pcm[seam + 1000] > .5
        assert abs(pcm[seam]) < .001
        assert np.max(abs(np.diff(pcm[seam - 1000:seam + 1000]))) < .005


def test_restore_also_checks_picture_when_detached_audio_is_recropped():
    from twobyteasr.timeline.studio_clip_edit import split_audio_command
    p = _recording()
    make_story_command(p, _solution(p, 120)).redo()
    lane = p.audio_tracks[0]
    split_audio_command(p, lane.id, lane.clips[0].id, 2000).redo()
    # The split-off right side has a new generic id. Keep that side only.
    p.audio_tracks[0].clips[:] = [c for c in p.audio_tracks[0].clips if not c.id.startswith("story-split-")]
    assert len(p.audio_tracks[0].clips) == 1
    with pytest.raises(ValueError, match="历史记录"):
        restore_full_sequence_command(p)
