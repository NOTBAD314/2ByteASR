"""MCP sound tools: effects and music at measured levels, shouted lines brought down (2026-12-22).

What was placed is checked on the mix the film export makes, read again with the same ruler.
"""
import asyncio
import subprocess
import wave
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.local_mcp.mcp_bridge import BridgeError
from twobyteasr.media import sound_levels
from twobyteasr.playback.audio_engine import studio_ffmpeg_path
from twobyteasr.timeline import edit_ledger
from twobyteasr.timeline.audio_keyframes import track_curve

from .studio_layers import planted, opened

RATE = 48_000
FFMPEG = str(studio_ffmpeg_path())
LINE_MS, STEP_MS = 1000, 1500               # each line is a second long, half a second of pause after it


def tone(seconds, db, hz=1000.):
    return 10 ** (db / 20) * np.sin(2 * np.pi * hz * np.arange(round(seconds * RATE)) / RATE)


def write(path, sound):
    both = sound if sound.ndim == 2 else np.stack((sound, sound), axis=1)
    pcm = np.round(np.clip(both, -1, 1) * 32767).astype('<i2')
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, RATE, 0, 'NONE', 'not compressed'))
        stream.writeframes(pcm.tobytes())
    return path


@pytest.fixture
def film(tmp_path, monkeypatch):
    """``film(levels)`` opens a saved project whose recording says one line per level, with the tools on it."""
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QApplication

    from twobyteasr.local_mcp import mcp_common as common
    from twobyteasr.local_mcp.mcp_bridge import McpBridge
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    from .test_w2e_object_mask_and_tracking import await_gui
    monkeypatch.setattr(common, 'settings_root', lambda: tmp_path / 'settings')
    monkeypatch.setenv('TWOBYTEASR_EDITOR_TOOLS_DIR', str(tmp_path / 'editor-tools'))
    QApplication.instance() or QApplication([])
    closing = []

    def start(levels, *, cues=True, tail_s=0., wrapped=None):
        spoken = np.concatenate([np.concatenate((tone(1., level) if np.isfinite(level) else np.zeros(RATE),
                                                 np.zeros(RATE // 2))) for level in levels] + [np.zeros(round(tail_s * RATE))])
        length = round(len(spoken) / RATE * 1000)
        source = write(tmp_path / 'recording.wav', spoken)
        source = wrapped(source, len(spoken) / RATE) if wrapped else source
        project = SubtitleProject(media=StudioMedia(str(source), source.name, length), cues=[
            StudioCue(f'c{number}', index * STEP_MS, index * STEP_MS + LINE_MS, f'第{number}句台词')
            for index, number in enumerate(range(1, len(levels) + 1))] if cues else [])
        project.validate()
        path = save_project(project, tmp_path / 'film.2byteproj')
        context = opened(path, monkeypatch)
        page = context.__enter__()
        # the page reads the recording's own data after opening; a job would find the project changed under it
        await_gui(lambda: page.project.media_pool[0].fingerprint, seconds=20)
        window = QObject()
        window.studio_page = page
        bridge = McpBridge(window)
        bridge.settings = dict(common.DEFAULTS, enabled=True, allow_edits=True)
        bridge._page()                                   # follows the undo stack from now on
        closing.append((context, bridge))

        def call(method, **params):
            return bridge._production_call(method, dict(params, project_id=page.project.project_id,
                                                        revision=bridge.revision))

        def job(method, **params):
            """Run a job to its end and give its result, or raise what stopped it."""
            asked = call(method, **params)
            found = lambda: bridge._production_call('get_job', {'job_id': asked['job_id']})
            await_gui(lambda: found()['status'] not in ('running', 'cancelling'), found, seconds=60)
            done = found()
            if done['status'] != 'completed':
                raise BridgeError(done['error']['code'], done['error']['message'])
            return done['result']
        return SimpleNamespace(page=page, project=page.project, bridge=bridge, call=call, job=job, folder=tmp_path)
    yield start
    for context, bridge in closing:
        if getattr(bridge, '_production', None) is not None:
            bridge._production.stop('test')
        context.__exit__(None, None, None)


def heard(project, *, only=None):
    """The film's sound as the export mixes it (``only``: just these tracks), as a WAV."""
    from twobyteasr.exports.audio_export import compile_audio_mix
    from twobyteasr.playback.audio_graph import capture_audio_graph
    from twobyteasr.timeline.studio_edit_sequence import timeline_duration_ms
    segments = [row for row in capture_audio_graph(project)['segments'] if only is None or row['audio_track_id'] in only]
    job = SimpleNamespace(start_seconds=0., duration_seconds=timeline_duration_ms(project) / 1000)
    inputs, filters, label = compile_audio_mix(FFMPEG, job, segments, input_offset=0, audio_only=True, audio_verified=True)
    out = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *inputs, '-filter_complex', ';'.join(filters), '-map', label,
                          '-f', 'f32le', '-ac', '2', '-ar', str(RATE), 'pipe:1'], capture_output=True, timeout=60)
    assert out.returncode == 0, out.stderr.decode(errors='replace')
    return np.frombuffer(out.stdout, '<f4').reshape(-1, 2)


def level(folder, pcm, start_s, end_s):
    """The ruler on a stretch of the mix."""
    path = folder / 'mix.wav'
    write(path, pcm[round(start_s * RATE):round(end_s * RATE)])
    return sound_levels.loudest(path, ffmpeg=FFMPEG)


def changed(before, after):
    """What differs between two saved forms of the project, leaving out the time of the last change and the
    Studio's own undo history."""
    state = lambda saved: {f'studio_state/{name}': value for name, value in saved['studio_state'].items()}
    first, second = ({**saved, **state(saved), 'studio_state': None, 'updated_at': None} for saved in (before, after))
    return sorted(name for name in first.keys() | second.keys() if first.get(name) != second.get(name)
                  and name != 'studio_state/editor_branch_journal_v1')


def sounds(project, name):
    return [clip for track in project.audio_tracks if track.name == name or track.name.startswith(name + ' ')
            for clip in track.clips]


def lanes(project, name):
    return {track.id for track in project.audio_tracks if track.name == name or track.name.startswith(name + ' ')}


def test_the_tools_are_declared():
    from twobyteasr.local_mcp.mcp_stdio import build_server
    from twobyteasr.local_mcp.production import OPERATIONS
    tools = {tool.name: tool for tool in asyncio.run(build_server().list_tools())}
    assert {'list_sounds', 'add_sounds', 'lower_loud_lines'} <= set(tools) & OPERATIONS
    assert tools['list_sounds'].annotations.read_only_hint and not tools['add_sounds'].annotations.read_only_hint
    assert {'project_id', 'revision', 'sounds', 'why', 'asked'} == set(tools['add_sounds'].input_schema['properties'])


def test_sounds_of_different_files_end_up_alike(film):
    """Three files 20 dB apart: in the mix they are within 1.5 dB, all well under the lines; one undo step."""
    at = film([-20, -20, -20, -20])
    files = [write(at.folder / f'{name}.wav', tone(.3, db, hz)) for name, db, hz in
             (('叮', -5, 2000), ('咚', -25, 300), ('刷', -15, 900))]
    count, before = at.page.undo_stack.count(), at.project.to_dict()
    done = at.job('add_sounds', why='出金要有分量', sounds=[
        {'file': str(files[0]), 'at_s': 1.05, 'moment': '出金那一下'}, {'file': str(files[1]), 'at_s': 2.55, 'offset_db': 1.},
        {'file': str(files[2]), 'at_s': 4.05, 'why': '换页'}])
    mix = heard(at.project, only=lanes(at.project, '音效'))
    levels = [level(at.folder, mix, start, start + .4)[0] for start in (1.05, 2.55, 4.05)]
    assert max(levels) - min(levels) <= 1.5 and max(levels) <= -20 - 2.5
    assert levels == pytest.approx([-24, -23, -24], abs=.5)
    assert done['speech_db'] == pytest.approx(-20, abs=.3) and done['lines_measured'] == 4 and '游戏声' in done['note']
    assert [row['file'] for row in done['sounds']] == [str(path.resolve()) for path in files]
    assert [row['at_s'] for row in done['sounds']] == [1.05, 2.55, 4.05]
    for row, path in zip(done['sounds'], files):
        assert row['measured_db'] == pytest.approx(sound_levels.loudest(path, ffmpeg=FFMPEG)[0], abs=.1)
        assert row['gain_db'] == pytest.approx(row['target_db'] - row['measured_db'], abs=.11)
    # one undo step, one row of the list for each sound
    assert at.page.undo_stack.count() == count + 1
    rows = edit_ledger.rows(at.project)
    assert [row['what'] for row in rows] == ['出金那一下：叮', '音效：咚', '音效：刷'] and [row['why'] for row in rows] == ['出金要有分量', '出金要有分量', '换页']
    assert [row['id'] for row in rows] == [row['edit_id'] for row in done['sounds']]
    at.page.undo_stack.undo()
    assert changed(before, at.project.to_dict()) == []


def test_sounds_at_the_same_time_go_side_by_side(film):
    at = film([-20, -20])
    at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.}, {'sound': 'whoosh', 'at_s': 1.1}])
    tracks = {track.name: [clip.timeline_in_ms for clip in track.clips] for track in at.project.audio_tracks
              if track.name.startswith('音效')}
    assert tracks == {'音效': [1000], '音效 2': [1100]}
    # the files travel with the project, and the pool shows a name a person can read
    names = {asset.display_name: asset.canonical_source for asset in at.project.media_pool}
    assert {'重击', '呼啸'} <= set(names) and 'generated-media' in names['重击']


def test_a_peak_lands_on_the_moment(film):
    at = film([-20, -20, -20])
    done = at.job('add_sounds', sounds=[{'sound': 'riser', 'at_s': 2.8, 'land': 'peak'}])
    mix = heard(at.project, only=lanes(at.project, '音效'))
    power = np.convolve((mix ** 2).sum(axis=1), np.ones(RATE // 100) / (RATE // 100), 'same')
    assert np.argmax(power) / RATE == pytest.approx(2.8, abs=.02)
    assert done['sounds'][0]['start_s'] < 2.8 and done['sounds'][0]['at_s'] == 2.8
    # too close to the beginning: its head is left out, the peak stays where it was asked
    at.job('add_sounds', sounds=[{'sound': 'riser', 'at_s': .5, 'land': 'peak'}])
    clip = min(sounds(at.project, '音效'), key=lambda item: item.timeline_in_ms)
    assert clip.timeline_in_ms == 0 and clip.source_in_ms > 300
    assert np.argmax(heard(at.project, only=lanes(at.project, '音效'))[:RATE, 0] ** 2) / RATE == pytest.approx(.5, abs=.06)


@pytest.mark.parametrize('silent', [True, False])
def test_no_speech_uses_a_fixed_level_and_says_so(film, silent):
    """Captions over a silent recording, or no captions at all."""
    at = film([-np.inf, -np.inf] if silent else [-12, -12], cues=silent)
    done = at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.1}, {'sound': 'card', 'at_s': 2.6}])
    assert done['speech_db'] is None and '没有听得到的台词' in done['note'] and '-20' in done['note']
    mix = heard(at.project, only=lanes(at.project, '音效'))
    assert [level(at.folder, mix, start, start + .4)[0] for start in (1.1, 2.6)] == pytest.approx([-20, -20], abs=.5)


def test_music_is_one_level_from_end_to_end(film):
    at = film([-20, -20, -20, -20])
    song = write(at.folder / '配乐.wav', np.concatenate([tone(1., db, 500) for db in (-6, -9, -6, -9) * 5]))
    done = at.job('add_sounds', sounds=[{'file': str(song), 'at_s': .5, 'role': 'music', 'end_s': 5.}])
    clip, = sounds(at.project, '配乐')
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (500, 5000)              # cut off at end_s
    lane, = lanes(at.project, '配乐')
    assert not track_curve(at.project, lane).points and not track_curve(at.project, lane, 'duck').points
    path = write(at.folder / 'music-mix.wav', heard(at.project, only={lane})[RATE // 2:5 * RATE])
    assert sound_levels.whole(path, ffmpeg=FFMPEG) == pytest.approx(-32, abs=1.)
    assert done['sounds'][0]['target_db'] == pytest.approx(-32, abs=.3)
    # without an end it runs to the end of the film and does not make it longer
    at.page.undo_stack.undo()
    at.job('add_sounds', sounds=[{'file': str(song), 'at_s': 0, 'role': 'music'}])
    assert sounds(at.project, '配乐')[0].timeline_out_ms == 6000


def fades(project):
    """``[(clip id, edge, ms)]`` of the sounds that fade in or out."""
    from twobyteasr.timeline.studio_transitions import transition_records
    return [(row['left_clip_id'] or row['right_clip_id'], row['edge'], row['duration_ms'])
            for row in transition_records(project, 'audio')]


def test_music_starts_at_the_chosen_moment_of_the_file(film):
    """The quiet opening is left out, and the volume is set by what is heard of the song."""
    at = film([-20, -20, -20, -20])
    song = write(at.folder / '配乐.wav', np.concatenate((tone(4., -40), tone(8., -10))))
    row, = at.job('add_sounds', sounds=[{'file': str(song), 'at_s': .5, 'role': 'music', 'from_s': 4}])['sounds']
    clip, = sounds(at.project, '配乐')
    assert (clip.source_in_ms, clip.timeline_in_ms, clip.timeline_out_ms) == (4000, 500, 6000) and row['from_s'] == 4
    assert row['measured_db'] == pytest.approx(-10, abs=.5)
    assert level(at.folder, heard(at.project, only=lanes(at.project, '配乐')), 1., 4.)[0] == pytest.approx(-32, abs=.5)
    # the file's own end comes before the film's
    at.page.undo_stack.undo()
    row, = at.job('add_sounds', sounds=[{'file': str(song), 'at_s': 0, 'role': 'music', 'from_s': 9.5}])['sounds']
    assert row['end_s'] == 2.5 and '没有音乐' in row['notes'][0]


def test_the_loudest_moment_after_from_s_lands_on_the_moment(film):
    at = film([-20, -20, -20])
    quiet = lambda seconds: tone(seconds, -40, 500)
    own = write(at.folder / '两下.wav', np.concatenate((quiet(1.), tone(.2, -6), quiet(1.), tone(.2, -12), quiet(1.))))
    row, = at.job('add_sounds', sounds=[{'file': str(own), 'at_s': 2., 'land': 'peak', 'from_s': 1.6}])['sounds']
    clip, = sounds(at.project, '音效')
    assert clip.source_in_ms == 1600 and clip.timeline_in_ms == pytest.approx(1400, abs=60)      # the second one is at 2.2 s
    assert row['measured_db'] == pytest.approx(-12, abs=.5) and row['loudest_at_s'] == pytest.approx(2., abs=.01)


def test_from_s_must_be_inside_the_file(film):
    at = film([-20, -20])
    song, count = write(at.folder / '配乐.wav', tone(3., -10, 500)), at.page.undo_stack.count()
    with pytest.raises(BridgeError, match='第 1 个声音.*from_s.*3.0 秒') as refused:
        at.job('add_sounds', sounds=[{'file': str(song), 'at_s': 0, 'role': 'music', 'from_s': 3}])
    assert refused.value.code == 'bad_params'
    with pytest.raises(BridgeError, match='from_s'):
        at.call('add_sounds', sounds=[{'file': str(song), 'at_s': 0, 'role': 'music', 'from_s': -1}])
    assert at.page.undo_stack.count() == count


def test_music_that_is_cut_off_fades(film):
    """Cut into at the front and off at the end: no click and no dead stop, in what preview and export play."""
    from twobyteasr.playback.audio_graph import capture_audio_graph
    from twobyteasr.timeline.edit_ledger_commands import withdraw_command
    at = film([-20, -20, -20, -20])
    song = write(at.folder / '配乐.wav', tone(12., -10, 500))
    row, = at.job('add_sounds', sounds=[{'file': str(song), 'at_s': .5, 'role': 'music', 'from_s': 2.0005, 'end_s': 5.}])['sounds']
    assert fades(at.project) == [(row['clip_id'], 'out', 1500), (row['clip_id'], 'in', 30)] or \
        fades(at.project) == [(row['clip_id'], 'in', 30), (row['clip_id'], 'out', 1500)]
    assert (row['fade_in_s'], row['fade_out_s']) == (.03, 1.5)
    mix = heard(at.project, only=lanes(at.project, '配乐'))[:, 0]
    loud = np.abs(mix[RATE:3 * RATE]).max()
    assert np.abs(mix[RATE // 2:RATE // 2 + 48]).max() < .15 * loud and np.abs(mix[5 * RATE - 480:5 * RATE]).max() < .05 * loud
    assert np.abs(mix[round(4.2 * RATE):round(4.3 * RATE)]).max() == pytest.approx(loud * np.cos(np.pi / 4), rel=.12)
    segment, = [part for part in capture_audio_graph(at.project)['segments'] if part['audio_clip_id'] == row['clip_id']]
    assert {part['role'] for part in segment['audio_envelopes']} == {'in', 'out'}           # the same graph is previewed
    # one row in the list; taking it back takes the fades along
    listed, = edit_ledger.rows(at.project)
    assert listed['clips'] == [row['clip_id']] and not listed['hand']
    command, result = withdraw_command(at.project, [row['edit_id']])
    at.page.undo_stack.push(command)
    assert result['taken'] and fades(at.project) == []


def test_the_fade_stays_at_the_end_when_the_film_is_cut_before_it(film):
    at = film([-20, -20, -20, -20])
    song = write(at.folder / '配乐.wav', tone(12., -10, 500))
    row, = at.job('add_sounds', sounds=[{'file': str(song), 'at_s': .5, 'role': 'music', 'end_s': 5.}])['sounds']
    at.call('apply_cut_sheet', action='apply', sheet={'format': '2byteasr-cut/1', 'narration': {'drop': [
        {'vo_from': 2, 'vo_to': 3, 'why': '停顿'}]}})
    clip, = sounds(at.project, '配乐')
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (500, 4000) and fades(at.project) == [(row['clip_id'], 'out', 1500)]
    mix = heard(at.project, only=lanes(at.project, '配乐'))[:, 0]
    loud = np.abs(mix[RATE:2 * RATE]).max()
    assert np.abs(mix[round(2.4 * RATE):round(2.5 * RATE)]).max() == pytest.approx(loud, rel=.02)
    assert np.abs(mix[4 * RATE - 480:4 * RATE]).max() < .05 * loud and np.abs(mix[4 * RATE + 480:]).max() < .01 * loud


def test_music_that_ends_by_itself_is_left_as_it_is(film):
    at = film([-20, -20, -20, -20])
    row, = at.job('add_sounds', sounds=[{'file': str(write(at.folder / '短曲.wav', tone(3., -10, 500))), 'at_s': .5,
                                         'role': 'music'}])['sounds']
    assert fades(at.project) == [] and not {'fade_in_s', 'fade_out_s'} & set(row)
    at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1., 'end_s': 1.3}])
    assert fades(at.project) == []                                          # an effect keeps its attack and its tail


def test_a_file_with_silence_in_front_says_when_it_is_heard(film):
    at = film([-20, -20, -20, -20])
    late = write(at.folder / '重音.wav', np.concatenate((np.zeros(round(.4 * RATE)), tone(.3, -6))))
    song = write(at.folder / '配乐.wav', np.concatenate((np.zeros(RATE), tone(2., -6))))
    first, second, third = at.job('add_sounds', sounds=[
        {'file': str(late), 'at_s': 1.}, {'sound': 'hit', 'at_s': 2.}, {'file': str(song), 'at_s': 0, 'role': 'music'}])['sounds']
    assert first['at_s'] == first['start_s'] == 1. and first['loudest_at_s'] == pytest.approx(1.41, abs=.03)
    assert any('land="peak"' in note and '1.4' in note for note in first['notes'])
    assert second['loudest_at_s'] == pytest.approx(2.01, abs=.02) and second['notes'] == []
    assert 'loudest_at_s' not in third and not any('peak' in note for note in third['notes'])
    landed, = at.job('add_sounds', sounds=[{'file': str(late), 'at_s': 4., 'land': 'peak'}])['sounds']
    assert landed['loudest_at_s'] == pytest.approx(4., abs=.002) and landed['notes'] == []
    assert landed['start_s'] == pytest.approx(3.59, abs=.03)


def test_the_same_sound_is_not_put_on_one_moment_twice(film):
    """Repeated after a timeout, or beside one of the person's own."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    at = film([-20, -20, -20, -20])
    own = write(at.folder / '叮.wav', tone(.3, -10, 2000))
    first = at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.}, {'file': str(own), 'at_s': 2.5}])['sounds']
    count = at.page.undo_stack.count()
    for again, edit in (({'sound': 'hit', 'at_s': 1.25}, first[0]['edit_id']), ({'file': str(own), 'at_s': 2.4}, first[1]['edit_id']),
                        ({'sound': 'hit', 'at_s': 1.1, 'land': 'peak'}, first[0]['edit_id'])):
        with pytest.raises(BridgeError, match=f'{edit}.*withdraw_edits') as refused:
            at.job('add_sounds', sounds=[{'sound': 'pen', 'at_s': 4.}, again])
        assert refused.value.code == 'already_there' and '第 2 个声音' in str(refused.value)
    assert at.page.undo_stack.count() == count
    # another sound there, or the same one a little later, is a different thing
    at.job('add_sounds', sounds=[{'sound': 'whoosh', 'at_s': 1.}, {'sound': 'hit', 'at_s': 1.6}])
    assert at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.}], asked=True)['sounds'][0]['edit_id']

    def by_hand(working):
        clip = next(clip for track in working.audio_tracks for clip in track.clips if clip.id == first[1]['clip_id'])
        copy = type(clip)(**{**vars(clip), 'id': 'mine', 'timeline_in_ms': 4000, 'timeline_out_ms': 4300})
        next(track for track in working.audio_tracks if clip in track.clips).clips.append(copy)
    at.page.undo_stack.push(media_graph_command(at.project, '复制', by_hand))
    with pytest.raises(BridgeError, match='用户自己放的') as refused:
        at.call('add_sounds', sounds=[{'file': str(own), 'at_s': 4.1}])
    assert refused.value.code == 'already_there'


def test_cards_turning_over_one_by_one_are_one_call(film):
    at = film([-20, -20])
    done = at.job('add_sounds', sounds=[{'sound': 'card', 'at_s': 1 + step * .1} for step in range(4)])
    assert [row['start_s'] for row in done['sounds']] == pytest.approx([1., 1.1, 1.2, 1.3])
    with pytest.raises(BridgeError, match='第 2 个声音和第 1 个') as refused:
        at.call('add_sounds', sounds=[{'sound': 'hit', 'at_s': 2.}, {'sound': 'hit', 'at_s': 2.}])
    assert refused.value.code == 'bad_params'


def test_the_next_edit_uses_the_revision_the_job_left(film):
    """What get_job shows on top; the app's own chat checks the finished job against the project."""
    from twobyteasr.app.bunny_mcp import verify_completion
    at = film([-20, -20])
    started = at.bridge.revision
    done = at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.}])
    asked = max(at.bridge._production.jobs.values(), key=lambda job: job['created_at'])
    assert asked['revision'] == done['revision'] == at.bridge.revision > started == asked['started_at_revision']
    verify_completion(at.bridge, at.bridge._production.public_job(asked))


def test_a_file_that_is_too_quiet_is_replaced_not_pulled_up(film):
    at = film([-12, -12])
    faint, silence = write(at.folder / '重击旧录音.wav', tone(.3, -55)), write(at.folder / '空.wav', np.zeros(RATE))
    done = at.job('add_sounds', sounds=[{'file': str(faint), 'at_s': 1.}, {'file': str(silence), 'at_s': 2.5, 'sound': 'pen'}])
    first, second = done['sounds']
    assert (first['name'], second['name']) == ('重击', '划线') and all(row['gain_db'] <= 24 for row in done['sounds'])
    assert '太小声' in first['notes'][0] and '没有声音' in second['notes'][0]
    assert all('generated-media' in row['file'] for row in done['sounds'])
    count = at.page.undo_stack.count()
    with pytest.raises(BridgeError, match='第 1 个声音.*换一首'):
        at.job('add_sounds', sounds=[{'file': str(silence), 'at_s': 1, 'role': 'music'}])
    assert at.page.undo_stack.count() == count


def test_wrong_requests_say_what_is_right(film):
    at = film([-20, -20])
    note = at.folder / '说明.txt'
    note.write_text('不是声音', encoding='utf-8')
    count = at.page.undo_stack.count()
    for bad, words in (([], 'sounds'), ([{'sound': 'boom', 'at_s': 1}], '重击'), ([{'at_s': 1}], 'sound'),
                       ([{'sound': 'hit'}], 'at_s'), ([{'sound': 'hit', 'at_s': 99}], '不在片子里'),
                       ([{'sound': 'hit', 'at_s': 1, 'volume': 3}], 'offset_db'),
                       ([{'sound': 'hit', 'at_s': 1, 'offset_db': 6}], '1.5'),
                       ([{'sound': 'hit', 'at_s': 1, 'offset_db': 1.5}, {'sound': 'hit', 'at_s': 2, 'offset_db': -1.5}], '1.5'),
                       ([{'sound': 'hit', 'at_s': 1, 'role': 'music'}], 'file'),
                       ([{'sound': 'hit', 'at_s': 1, 'end_s': .5}], 'end_s')):
        with pytest.raises(BridgeError, match=words) as refused:
            at.call('add_sounds', sounds=bad)
        assert refused.value.code == 'bad_params'
    with pytest.raises(BridgeError, match='第 1 个声音.*没有.wav'):
        at.call('add_sounds', sounds=[{'file': str(at.folder / '没有.wav'), 'at_s': 1}])
    with pytest.raises(BridgeError, match='第 1 个声音.*说明.txt'):
        at.job('add_sounds', sounds=[{'file': str(note), 'at_s': 1}])
    at.bridge.settings['allow_edits'] = False
    with pytest.raises(BridgeError) as refused:
        at.call('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1}])
    assert refused.value.code == 'not_permitted' and at.call('list_sounds')['sounds']
    assert at.page.undo_stack.count() == count and not edit_ledger.rows(at.project)


def test_a_failure_while_writing_leaves_nothing(film, monkeypatch):
    """The sounds are already on the timeline when the list cannot be written."""
    from twobyteasr.timeline.edit_ledger_commands import Writing
    at = film([-20, -20])
    before, count, seen = at.project.to_dict(), at.page.undo_stack.count(), []

    def fails(self, rows):
        seen.append(len(sounds(self.project, '音效')))
        raise ValueError('写不下')
    monkeypatch.setattr(Writing, 'note_each', fails)
    with pytest.raises(BridgeError, match='写不下'):
        at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1}, {'sound': 'pen', 'at_s': 2}])
    assert seen == [2] and changed(before, at.project.to_dict()) == []
    assert at.page.undo_stack.count() == count and not at.page.undo_stack.canRedo()


def test_a_sound_the_person_took_back_is_not_put_there_again(film):
    from twobyteasr.timeline.edit_ledger_commands import withdraw_command
    at = film([-20, -20, -20])
    done = at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.}])
    command, _result = withdraw_command(at.project, [done['sounds'][0]['edit_id']])
    at.page.undo_stack.push(command)
    assert not sounds(at.project, '音效')
    with pytest.raises(BridgeError) as refused:
        at.call('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.2}])
    assert refused.value.code == 'not_wanted'
    at.job('add_sounds', sounds=[{'sound': 'pen', 'at_s': 1.2}, {'sound': 'hit', 'at_s': 4.}])
    at.job('add_sounds', sounds=[{'sound': 'hit', 'at_s': 1.2}], asked=True)
    assert len(sounds(at.project, '音效')) == 3


def test_the_persons_own_sounds_are_listed_first(film):
    from twobyteasr.studio.local_asset_vault import AssetVault
    at = film([-20])
    empty = at.call('list_sounds')
    assert empty['own_total'] == 0 and '素材库' in empty['note']
    assert not (at.folder / 'editor-tools').exists()                        # reading made no library
    mounted = at.folder / '我的音效'
    (mounted / 'bgm').mkdir(parents=True)
    write(mounted / '叮咚.wav', tone(.2, -10))
    write(mounted / 'bgm' / '轻快.wav', tone(.2, -10))
    AssetVault().mount(mounted)
    found = at.call('list_sounds')['sounds']
    assert [(row['name'], row['role']) for row in found[:2]] == [('叮咚', 'effect'), ('轻快', 'music')]
    assert found[0]['file'] == str(mounted.resolve() / '叮咚.wav')
    assert {'hit', 'riser'} <= {row.get('sound') for row in found[2:]} and all(row['suits'] for row in found[2:])
    asked = at.call('list_sounds', query='dingdong')['sounds']
    assert asked[0]['name'] == '叮咚' and 'file' not in asked[1]


def spoken(at, count):
    """How loud each of the film's lines is in the mix now."""
    mix = heard(at.project)
    return [level(at.folder, mix, index * 1.5, index * 1.5 + 1.)[0] for index in range(count)]


def recording_volumes(project):
    """``[(start ms, end ms, dB)]`` of the recording's pieces."""
    return [(clip.timeline_in_ms, clip.timeline_out_ms, clip.gain_db) for track in project.audio_tracks
            for clip in track.clips if clip.linked_video_clip_id]


def test_only_the_shouted_line_comes_down(film):
    at = film([-20, -20, -8, -20], tail_s=.5)
    count, saved, before = at.page.undo_stack.count(), at.project.to_dict(), heard(at.project)
    done = at.job('lower_loud_lines', why='这句喊得太响')
    after, levels = heard(at.project), spoken(at, 4)
    assert done['target_db'] == pytest.approx(-17, abs=.3)
    assert levels == pytest.approx([-20, -20, done['target_db'], -20], abs=.3)
    # the recording is cut in the pauses beside the line; outside them every sample is what it was
    assert [(start, end) for start, end, _gain in recording_volumes(at.project)] == [(0, 2850), (2850, 4150), (4150, 6500)]
    assert [gain for *_time, gain in recording_volumes(at.project)] == [0., pytest.approx(-9, abs=.3), 0.]
    for start, end in ((0, 2.84), (4.16, 6.4)):
        span = slice(round(start * RATE), round(end * RATE))
        assert np.abs(after[span] - before[span]).max() < 1e-5
    assert not at.project.studio_state.get('audio_keyframes')
    assert [row['cue_id'] for row in done['lowered']] == ['c3'] and done['skipped'] == []
    assert done['lowered'][0]['change_db'] == pytest.approx(-9, abs=.3)
    row, = edit_ledger.rows(at.project)
    assert '第3句台词' in row['what'] and row['why'] == '这句喊得太响' and (row['start_ms'], row['end_ms']) == (3000, 4000)
    assert row['id'] == done['lowered'][0]['edit_id']
    assert at.page.undo_stack.count() == count + 1
    at.page.undo_stack.undo()
    assert changed(saved, at.project.to_dict()) == []


def test_the_lower_volume_stays_on_its_line_and_can_be_taken_back(film):
    """A second of the film before the line is removed; then the person gives the line its volume back."""
    from twobyteasr.timeline.edit_ledger_commands import withdraw_command
    from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
    at = film([-20, -20, -8, -20])
    done = at.job('lower_loud_lines')
    at.page.undo_stack.push(ripple_ranges_command(at.project, [(1400, 2400)]))
    moved = [(start, end) for start, end, gain in recording_volumes(at.project) if gain]
    assert moved == [(1850, 3150)] and at.project.cues[2].start_ms == 2000
    assert level(at.folder, heard(at.project), 2., 3.)[0] == pytest.approx(done['target_db'], abs=.3)
    command, result = withdraw_command(at.project, [done['lowered'][0]['edit_id']])
    at.page.undo_stack.push(command)
    assert result['taken'] and not any(gain for *_time, gain in recording_volumes(at.project))
    again = at.job('lower_loud_lines')
    assert not again['lowered'] and not again['undoable'] and '撤掉过' in again['skipped'][0]['why']
    assert [row['cue_id'] for row in at.job('lower_loud_lines', cue_ids=['c3'], asked=True)['lowered']] == ['c3']


def test_a_line_can_be_lowered_again_and_named(film):
    at = film([-20, -20, -8, -20])
    at.job('lower_loud_lines')
    again = at.job('lower_loud_lines')
    assert not again['lowered'] and '没有哪一句' in again['note'] and not again['undoable']
    done = at.job('lower_loud_lines', cue_ids=['c3', 'c1'], to_db=-22)
    assert spoken(at, 4) == pytest.approx([-22, -20, -22, -20], abs=.4)
    assert {row['cue_id'] for row in done['lowered']} == {'c1', 'c3'}
    # its own piece is used again, and the film's first line needs one cut only
    assert [start for start, _end, _gain in recording_volumes(at.project)] == [0, 1150, 2850, 4150]


@pytest.mark.parametrize('first_end, second_start, cut_at', [(2750, 2750, 2750), (2700, 2801, 2750), (2900, 2700, 2900)])
def test_neighbours_are_cut_once_between_them(film, first_end, second_start, cut_at):
    """Two shouts whose captions touch, leave an odd pause, or overlap: one cut, no sliver, nothing lowered twice."""
    at = film([-20, -8, -14, -20, -20, -20])
    at.project.cues[1].end_ms, at.project.cues[2].start_ms = first_end, second_start
    done = at.job('lower_loud_lines', cue_ids=['c2', 'c3'], to_db=-20)
    assert spoken(at, 6) == pytest.approx([-20] * 6, abs=.4)
    assert [(start, round(gain)) for start, _end, gain in recording_volumes(at.project)] == [
        (0, 0), (1350, -12), (cut_at, -6), (4150, 0)]
    assert len({row['edit_id'] for row in done['lowered']}) == 2 == len(edit_ledger.rows(at.project))
    planted(at.page)


def test_a_caption_inside_another_goes_down_with_it(film):
    at = film([-20, -8, -20, -20])
    at.project.cues[1].end_ms, at.project.cues[2].start_ms, at.project.cues[2].end_ms = 2700, 1800, 2400
    done = at.job('lower_loud_lines', cue_ids=['c2', 'c3'], to_db=-17)
    assert [row['cue_id'] for row in done['lowered']] == ['c2'] and '重叠' in done['skipped'][0]['why']
    assert spoken(at, 2) == pytest.approx([-20, -17], abs=.3)
    planted(at.page)


def test_the_persons_volumes_count_and_stay(film):
    """A volume keyframe curve and a clip volume of their own: the line ends at the target, the curve as it was."""
    from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
    from twobyteasr.timeline.clip_gain import clip_gains_command
    at = film([-23, -11, -23, -11, -23])
    lane, clip = next((track.id, clip.id) for track in at.project.audio_tracks for clip in track.clips)
    own = (Keyframe(1200, 0., 'hold'), Keyframe(2000, -2., 'hold'), Keyframe(2300, 0., 'hold'))
    at.page.undo_stack.push(replace_curve_command(at.project, lane, 'manual', GainCurve(own)))
    at.page.undo_stack.push(clip_gains_command(at.project, {(lane, clip): 3.}))
    done = at.job('lower_loud_lines')
    assert done['speech_db'] == pytest.approx(-20, abs=.3)
    assert spoken(at, 5) == pytest.approx([-20, -17, -20, -17, -20], abs=.4)
    assert track_curve(at.project, lane).points == own
    assert sorted({round(gain) for *_time, gain in recording_volumes(at.project)}) == [-6, 3]


def test_separated_voices_are_lowered_on_their_own_tracks(film):
    """The recording was split into voice and background: those files are heard in its place."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, create_audio_track
    at = film([-30, -30, -30, -30])
    voice = write(at.folder / '人声.wav', np.concatenate([np.concatenate((tone(1., db), np.zeros(RATE // 2)))
                                                         for db in (-20, -20, -8, -20)]))
    source = next(track.id for track in at.project.audio_tracks if track.clips)

    def separate(working):
        asset = add_media_asset(working, str(voice), duration_ms=6000, video_metadata={'has_video': False},
                                audio_metadata={'has_audio': True, 'sample_rate': RATE, 'channels': 2}, materialize_audio=False)
        track = create_audio_track(working)
        add_audio_clip(working, track.id, asset.asset_id, timeline_in_ms=0, source_in_ms=0, source_out_ms=6000)
        working.studio_state['audio_stem_replacements'] = [{'source': source, 'lanes': [track.id], 'start': 0, 'end': 6000}]
    at.page.undo_stack.push(media_graph_command(at.project, '分离人声', separate))
    done = at.job('lower_loud_lines')
    assert [row['cue_id'] for row in done['lowered']] == ['c3'] and done['lowered'][0]['edit_id']
    assert spoken(at, 4) == pytest.approx([-20, -20, done['target_db'], -20], abs=.3)
    assert len(recording_volumes(at.project)) == 1                                 # the picture and its own sound stay whole


@pytest.mark.parametrize("game_muted", [False, True])
def test_a_voice_on_the_recordings_second_sound_track(film, game_muted):
    """Screen recorders keep the game and the voice apart: both are heard, both follow one picture."""
    def recorded(voice, seconds):
        game, out = write(voice.with_name('game.wav'), tone(seconds, -40, 200)), voice.with_suffix('.mkv')
        subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', f'color=c=blue:s=320x180:r=30:d={seconds}', '-i', str(game),
                        '-i', str(voice), '-map', '0:v', '-map', '1:a', '-map', '2:a', '-c:v', 'libx264', '-preset',
                        'ultrafast', '-c:a', 'pcm_s16le', str(out)], check=True, timeout=60)
        return out
    at = film([-20, -20, -8, -20], wrapped=recorded)
    from twobyteasr.timeline.studio_media_commands import media_graph_command

    def enable_voice(working):
        for track in working.audio_tracks:
            track.muted = game_muted and track.stream_ordinal != 1
            if track.muted and track.clips:
                track.clips[0].gain_db = -3.

    at.page.undo_stack.push(media_graph_command(at.project, '打开人声', enable_voice))
    saved, steps = at.project.to_dict(), at.page.undo_stack.count()
    done = at.job('lower_loud_lines')
    assert [row['cue_id'] for row in done['lowered']] == ['c3'] and done['lowered'][0]['edit_id']
    assert spoken(at, 4) == pytest.approx([-20, -20, done['target_db'], -20], abs=.4)
    voice = next(track for track in at.project.audio_tracks if track.stream_ordinal == 1)
    assert [(clip.timeline_in_ms, round(clip.gain_db)) for clip in voice.clips] == [(0, 0), (2850, -9), (4150, 0)]
    pictures = at.project.video_tracks[0].clips
    assert [(p.timeline_in_ms, p.timeline_out_ms) for p in pictures] == [(0, 2850), (2850, 4150), (4150, 6000)]
    for stream in (0, 1):
        lane, = (track for track in at.project.audio_tracks if track.clips and track.clips[0].stream_index == stream)
        assert [(c.linked_video_clip_id, c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.timeline_out_ms)
                for c in lane.clips] == [(p.id, p.source_in_ms, p.source_out_ms, p.timeline_in_ms, p.timeline_out_ms)
                                         for p in pictures]
        if stream == 0 and game_muted:
            assert lane.muted and [c.gain_db for c in lane.clips] == [-3., -3., -3.]
    assert at.page.undo_stack.count() == steps + 1
    at.page.undo_stack.undo()
    assert changed(saved, at.project.to_dict()) == []


def test_a_line_that_is_not_there_or_not_loud_is_named(film):
    at = film([-20, -8, -20, -np.inf])
    with pytest.raises(BridgeError, match='找不到字幕 c9'):
        at.call('lower_loud_lines', cue_ids=['c9'])
    count = at.page.undo_stack.count()
    done = at.job('lower_loud_lines', cue_ids=['c1', 'c4'])
    assert not done['lowered'] and [row['cue_id'] for row in done['skipped']] == ['c1', 'c4']
    assert all('不比目标响' in row['why'] for row in done['skipped']) and at.page.undo_stack.count() == count


def test_a_locked_recording_is_not_touched(film):
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    at = film([-20, -8, -20])
    at.project.video_tracks[0].locked = sequence_of(at.project).video_track_locked = True
    with pytest.raises(BridgeError) as refused:
        at.call('lower_loud_lines')
    assert refused.value.code == 'locked' and len(recording_volumes(at.project)) == 1
    planted(at.page)
