"""One ruler for speech, sound effects and music, and the effects the app makes itself (2026-12-22)."""
import subprocess
import wave

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from twobyteasr.media import sound_levels, sound_synth
from twobyteasr.playback.audio_engine import studio_ffmpeg_path

RATE = 48_000
FFMPEG = str(studio_ffmpeg_path())


@pytest.fixture(scope='module', autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def tone(seconds, db, hz=1000.):
    return 10 ** (db / 20) * np.sin(2 * np.pi * hz * np.arange(round(seconds * RATE)) / RATE)


def write(path, mono, rate=RATE):
    pcm = np.repeat(np.round(np.clip(mono, -1, 1) * 32767).astype('<i2')[:, None], 2, axis=1)
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, rate, 0, 'NONE', 'not compressed'))
        stream.writeframes(pcm.tobytes())
    return path


def samples(path):
    with wave.open(str(path)) as stream:
        assert (stream.getnchannels(), stream.getframerate()) == (2, RATE)
        return np.frombuffer(stream.readframes(stream.getnframes()), '<i2').reshape(-1, 2) / 32768


def recording(tmp_path, levels, *, line_s=1., gap_s=.3):
    """A project whose recording says one line per level (dB of a tone), a pause after each."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    gap, pieces, cues, at = np.zeros(round(gap_s * RATE)), [], [], 0
    for number, level in enumerate(levels, 1):
        pieces += [tone(line_s, level) if np.isfinite(level) else np.zeros(round(line_s * RATE)), gap]
        cues.append(StudioCue(f'c{number}', at, at + round(line_s * 1000), f'第{number}句'))
        at += round((line_s + gap_s) * 1000)
    source = write(tmp_path / 'recording.wav', np.concatenate(pieces))
    project = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=at), cues=cues)
    project.validate()
    project.video_tracks[0].locked = sequence_of(project).video_track_locked = False
    project.audio_tracks[0].locked = False
    return project


def changed(project, change):
    """Run a direct edit of the media graph the way the Studio's commands do."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    media_graph_command(project, '测试', change).redo()
    return project


def test_the_ruler_reads_a_known_tone(tmp_path):
    plain = write(tmp_path / 'tone.wav', tone(1.5, -20))
    late = write(tmp_path / 'late.wav', np.concatenate((np.zeros(RATE), tone(1.5, -20))))
    level, moment = sound_levels.loudest(plain, ffmpeg=FFMPEG)
    later, later_moment = sound_levels.loudest(late, ffmpeg=FFMPEG)
    assert level == pytest.approx(-20., abs=.3) and later == pytest.approx(level, abs=.05)
    assert later_moment - moment == pytest.approx(1., abs=.006)
    # a stretch from the middle reads the same, in the file's own time, without the filter starting afresh
    part, at = sound_levels.loudest(late, 1.5, .5, ffmpeg=FFMPEG)
    assert part == pytest.approx(-20., abs=.1) and 1.5 <= at <= 2.
    assert sound_levels.loudest(late, 0., .9, ffmpeg=FFMPEG)[0] == -np.inf
    assert sound_levels.whole(plain, ffmpeg=FFMPEG) == pytest.approx(-20., abs=.3)
    with pytest.raises(ValueError, match='读不出'):
        sound_levels.loudest(tmp_path / 'missing.wav', ffmpeg=FFMPEG)


def test_the_loudest_moment_is_found_across_a_long_file(tmp_path):
    """Longer than one block of the filter; a short burst, at another sample rate."""
    quiet = tone(9., -40)
    start = round(7.25 * RATE)
    quiet[start:start + RATE // 10] = tone(.1, -10)
    path = tmp_path / 'burst.wav'
    write(path, quiet)
    other = tmp_path / 'burst.flac'
    subprocess.run([FFMPEG, '-v', 'error', '-i', str(path), '-ar', '32000', str(other)], check=True, timeout=30)
    for source in (path, other):
        level, moment = sound_levels.loudest(source, ffmpeg=FFMPEG)
        assert level == pytest.approx(-10., abs=.4) and 7.25 <= moment <= 7.35


def test_a_stream_that_begins_late_keeps_its_time(tmp_path):
    burst = write(tmp_path / 'burst.wav', tone(.5, -12))
    film = tmp_path / 'late.mkv'
    subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'color=black:size=64x64:rate=25:duration=2',
                    '-itsoffset', '1.2', '-i', str(burst), '-map', '0:v', '-map', '1:a', '-c:a', 'pcm_s16le',
                    '-c:v', 'libx264', str(film)], check=True, timeout=30)
    assert 1.2 <= sound_levels.loudest(film, ffmpeg=FFMPEG)[1] <= 1.3


def test_lines_are_read_as_the_timeline_plays_them(tmp_path):
    from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, replace_curve_command
    project = recording(tmp_path, [-20, -20, -8])
    found = sound_levels.speech(project, ffmpeg=FFMPEG)
    assert found['level'] == pytest.approx(-20, abs=.3) and found['lines'] == 3
    assert [row['cue_id'] for row in found['loud']] == ['c3'] and found['loud'][0]['level'] == pytest.approx(-8, abs=.3)

    def quieter(working):
        for track in working.audio_tracks:
            for clip in track.clips:
                clip.gain_db = -6.
    changed(project, quieter)
    assert sound_levels.speech(project, ffmpeg=FFMPEG)['level'] == pytest.approx(-26, abs=.3)
    # the volume keyframes of the track bring the shout down, and that is what is read
    curve = GainCurve((Keyframe(2500, 0.), Keyframe(2600, -12.), Keyframe(3600, -12.), Keyframe(3700, 0.)))
    replace_curve_command(project, project.audio_tracks[0].id, 'manual', curve).redo()
    levels = sound_levels.measure(sound_levels.heard(project), ffmpeg=FFMPEG)
    assert levels == {'c1': pytest.approx(-26, abs=.3), 'c2': pytest.approx(-26, abs=.3), 'c3': pytest.approx(-26, abs=.3)}


def test_a_trimmed_and_faster_recording_is_found_in_the_file(tmp_path):
    project = recording(tmp_path, [-30, -20, -10])
    lines = {line.cue_id: line for line in sound_levels.heard(project)}
    assert (lines['c2'].parts[0].source_in_ms, lines['c2'].parts[0].source_out_ms) == (1300, 2300)

    def halve(working):                                         # the film starts at 1.3 s and runs at twice the speed
        for track in (*working.video_tracks, *working.audio_tracks):
            for clip in track.clips:
                clip.source_in_ms, clip.source_out_ms, clip.playback_rate = 1300, 3900, 2.
                clip.timeline_in_ms, clip.timeline_out_ms = 0, 1300
    changed(project, halve)
    project.cues = [cue for cue in project.cues if cue.id != 'c3']
    project.cues[0].start_ms, project.cues[0].end_ms = 0, 500                  # what was line 2
    project.cues[1].start_ms, project.cues[1].end_ms = 650, 1150               # what was line 3
    levels = sound_levels.measure(sound_levels.heard(project), ffmpeg=FFMPEG)
    assert levels == {'c1': pytest.approx(-20, abs=.3), 'c2': pytest.approx(-10, abs=.3)}


def test_no_audible_line_gives_no_level(tmp_path):
    silent = recording(tmp_path, [-np.inf, -np.inf])
    assert sound_levels.speech(silent, ffmpeg=FFMPEG) is None
    spoken = recording(tmp_path, [-20, -20])

    def mute(working):
        for track in working.audio_tracks:
            track.muted = True
    changed(spoken, mute)
    assert sound_levels.speech(spoken, ffmpeg=FFMPEG) is None
    spoken = recording(tmp_path, [-20, -20])
    spoken.cues = []
    assert sound_levels.speech(spoken, ffmpeg=FFMPEG) is None


def test_a_replay_the_ai_placed_is_not_the_line(tmp_path):
    """The recording again over line 1, from its loud end: the ruler still reads line 1."""
    from twobyteasr.projects.studio_project import VideoClip, sync_linked_av_contract
    from twobyteasr.timeline.edit_ledger_commands import Writing
    from twobyteasr.timeline.studio_media_pool import create_video_track
    project = recording(tmp_path, [-30, -30, -6])
    project.media_pool[0].video_metadata.update(has_video=True, width=64, height=64)

    def replay(working):
        track = create_video_track(working, '画面')
        track.clips.append(VideoClip('replay', working.media_pool[0].asset_id, 2600, 3600, 0, 1000))
        sync_linked_av_contract(working)
    writing = Writing(project, lambda command: command.redo())
    changed(project, replay)
    assert sound_levels.measure(sound_levels.heard(project), ffmpeg=FFMPEG)['c1'] == pytest.approx(-6, abs=.3)
    writing.note('重播一次')
    writing.close()
    assert sound_levels.measure(sound_levels.heard(project), ffmpeg=FFMPEG)['c1'] == pytest.approx(-30, abs=.3)


def test_a_long_film_is_sampled_from_first_to_last():
    lines = tuple(range(1000))
    chosen = sound_levels.spread(lines)
    assert len(chosen) == 40 and chosen[0] == 0 and chosen[-1] == 999
    assert max(np.diff(chosen)) - min(np.diff(chosen)) <= 1
    assert sound_levels.spread(lines[:12]) == lines[:12]


def test_measuring_can_be_cancelled(tmp_path):
    project = recording(tmp_path, [-20, -20])
    with pytest.raises(InterruptedError):
        sound_levels.speech(project, ffmpeg=FFMPEG, cancelled=lambda: True)


def test_the_made_sounds_are_clean(tmp_path):
    assert {'riser', 'hit', 'whoosh', 'whoosh_short', 'pen', 'card', 'miss', 'answer'} <= set(sound_synth.KINDS)
    names = [kind['name'] for kind in sound_synth.KINDS.values()]
    assert len(set(names)) == len(names)
    for kind, about in sound_synth.KINDS.items():
        path = sound_synth.make(kind, tmp_path / 'first')
        again = sound_synth.make(kind, tmp_path / 'second')
        other = sound_synth.make(kind, tmp_path / 'first', seed=1)
        assert path.read_bytes() == again.read_bytes() != other.read_bytes(), kind
        for made in (path, other):
            sound = samples(made)
            ends = np.abs(np.concatenate((sound[:2], sound[-2:]))).max()
            assert ends < 10 ** (-50 / 20), (kind, ends)
            assert np.abs(sound).max() < 10 ** (-1 / 20) and np.abs(sound).max() > .3, kind
            assert len(sound) / RATE == pytest.approx(about['length_s'], abs=.01)
            level, moment = sound_levels.loudest(made, ffmpeg=FFMPEG)
            assert level > -30 and moment == pytest.approx(about['peak_s'], abs=.06), (kind, moment)
        assert about['suits']
    # a second call uses the file that is there
    stamp = path.stat().st_mtime_ns
    assert sound_synth.make(kind, tmp_path / 'first') == path and path.stat().st_mtime_ns == stamp
    with pytest.raises(ValueError, match='没有这种声音'):
        sound_synth.make('boom', tmp_path)
