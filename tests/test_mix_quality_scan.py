"""The edited stereo bus, including manual automation, measured in replaceable ranges."""
from pathlib import Path
import wave

import numpy as np
import pytest

from twobyteasr.media.vocal_studio_bridge import JobControl, media_tool
from twobyteasr.playback.project_loudness import analyze_baseline, freeze_baseline
from twobyteasr.projects.studio_project import AudioClip, AudioTrack, MediaAsset, StudioMedia, SubtitleProject
from twobyteasr.studio import mix_quality_scan as scan
from twobyteasr.timeline.studio_edit_sequence import sequence_of


def wav(path, values):
    with wave.open(str(path), 'wb') as stream:
        stream.setparams((2, 2, 48000, 0, 'NONE', 'not compressed'))
        stream.writeframes(np.rint(np.clip(values, -1, 1) * 32767).astype('<i2').tobytes())
    return path


def project_for(tmp_path, duration=2400):
    t = np.arange(48 * duration) / 48000
    wave1 = .14 * np.sin(t * (997 * 2 * np.pi))
    source = wav(tmp_path / 'talk.wav', np.stack([wave1, wave1], axis=1))
    p = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=duration))
    p.validate()
    for asset in p.media_pool:
        asset.audio_metadata.update(has_audio=True, channels=2, sample_rate=48000)
    p.video_tracks[0].locked = p.audio_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.studio_state['audio_master_mode'] = 'mix_all'
    p.audio_tracks[0].name = '主持人'
    return p


def add_bed(p, tmp_path, start, end, name='BGM', level=.29):
    t = np.arange(48 * (end - start)) / 48000
    bed = level * np.sin(2 * np.pi * 157 * t)
    path = wav(tmp_path / (name + '.wav'), np.column_stack([bed, bed]))
    p.media_pool.append(MediaAsset(name, str(path), duration_ms=end-start, audio_metadata={'has_audio': True}))
    p.audio_tracks.append(AudioTrack(name, name, [AudioClip('clip-' + name, name, 0, end-start, start, end)]))
    return p.audio_tracks[-1]


def test_lufs_true_peak_and_track_rms_match_export_reference(tmp_path):
    p = project_for(tmp_path)
    add_bed(p, tmp_path, 0, 2400)
    p.studio_state['project_gain_db'] = -2.
    p.studio_state['audio_track_gain_db'] = {'A1': 4.}
    p.studio_state['audio_keyframes'] = {'A1': {'manual': [[0, -2., 'linear'], [2400, -5., 'linear']]}}
    before = p.to_dict()
    frame = scan.freeze(p)
    result = scan.measure(frame, JobControl(), tmp_path)
    _, baseline = freeze_baseline(p, media_tool('ffmpeg'))
    expected = analyze_baseline(media_tool('ffmpeg'), baseline)
    assert result.integrated == pytest.approx(expected['integrated'] - 2, abs=.2)
    assert result.true_peak == pytest.approx(expected['true_peak'] - 2, abs=.2)
    assert len(result.mix.power) == 120
    assert np.median(result.tracks['BGM'].power) == pytest.approx(.29**2 / 2 * 10**(-2/10), rel=.02)
    assert result.tracks['A1'].power[0] > result.tracks['A1'].power[-1]
    assert p.to_dict() == before


def test_anti_phase_partial_tail_and_intersample_peak():
    t = np.arange(48000 + 48) / 48000
    x = 1.13 * np.sin(2 * np.pi * 12000 * t + np.pi/4)
    raw = np.column_stack([x, -x]).astype('f')
    features = scan.summarize(raw, 0, len(raw), bus=True)
    assert len(features.power) == 51 and features.power[-1] == pytest.approx(.63845, abs=.001)
    assert not features.mono.any() and features.peak.max() < .81
    assert features.tp[20] > 1.1
    assert scan.integrated(features.weighted[:19]) is None
    assert scan.integrated(np.zeros(200)) is None
    raw[101, 0] = np.nan
    with pytest.raises(ValueError):
        scan.summarize(raw, 0, len(raw), bus=True)


def test_cached_middle_edit_and_source_replacement(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, 'CHUNK_MS', 1200)
    p = project_for(tmp_path, 3600)
    bed = add_bed(p, tmp_path, 1500, 2100)
    cold = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    assert cold.updated == ((0, 1200), (1200, 2400), (2400, 3600))
    unchanged = scan.measure(scan.freeze(p), JobControl(), tmp_path, cold)
    assert unchanged.updated == ()
    bed.clips[0].gain_db = -7
    changed = scan.measure(scan.freeze(p), JobControl(), tmp_path, cold)
    assert changed.updated == ((1200, 2400),)
    fresh = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    assert np.array_equal(changed.mix.power, fresh.mix.power)
    assert np.array_equal(changed.mix.tp, fresh.mix.tp)
    assert changed.integrated == fresh.integrated != cold.integrated
    wav(tmp_path / 'BGM.wav', np.zeros((28800, 2)))
    replacement = scan.measure(scan.freeze(p), JobControl(), tmp_path, changed)
    assert replacement.updated == ((1200, 2400),)
    assert not replacement.tracks['BGM'].power.any()
    bed.muted = True
    assert 'BGM' not in scan.measure(scan.freeze(p), JobControl(), tmp_path, replacement).tracks
    p.media_pool[0].offline = True
    with pytest.raises(ValueError, match='失联'):
        scan.freeze(p)


def test_no_cache_publication_on_cancel_or_failure(tmp_path):
    from twobyteasr.recognition.service import CancelledError
    p = project_for(tmp_path)
    plan = scan.freeze(p)
    with pytest.raises(CancelledError):
        scan.measure(plan, JobControl(lambda: True), tmp_path)
    Path(p.media.path).write_bytes(b'broken')
    with pytest.raises((ValueError, RuntimeError, OSError)):
        scan.measure(plan, JobControl(), tmp_path)
    assert not list(tmp_path.glob('mix-*'))


def test_partial_manual_curve_edit_expires_only_support(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, 'CHUNK_MS', 1200)
    p = project_for(tmp_path, 3600)
    keys = [[1400, 0., 'linear'], [1800, -1., 'linear'], [2100, 0., 'linear']]
    p.studio_state['audio_keyframes'] = {'A1': {'manual': keys}}
    old = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    keys[1][1] = -8.
    middle = scan.measure(scan.freeze(p), JobControl(), tmp_path, old)
    assert middle.updated == ((1200, 2400),)
    assert middle.mix.power[89] < old.mix.power[89]*.3
    p.studio_state['project_gain_db'] = -6.
    whole = scan.measure(scan.freeze(p), JobControl(), tmp_path, middle)
    assert whole.updated == old.updated
    assert whole.integrated == pytest.approx(middle.integrated-6, abs=.01)


def test_crossing_chunk_seam_has_no_artificial_step(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, 'CHUNK_MS', 1200)
    p = project_for(tmp_path, 3907)
    parts = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    monkeypatch.setattr(scan, 'CHUNK_MS', 12000)
    single = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    assert np.allclose(single.mix.power, parts.mix.power, atol=1e-7)
    assert np.allclose(single.mix.tp, parts.mix.tp, atol=1e-5)
    assert np.allclose(single.mix.step, parts.mix.step, atol=1e-6)
    assert parts.integrated == pytest.approx(single.integrated, abs=.01)


def test_insert_remove_and_retime_a_short_clip_in_long_voice_only_invalidates_its_block(tmp_path, monkeypatch):
    monkeypatch.setattr(scan, 'CHUNK_MS', 1200)
    p = project_for(tmp_path, 4800)
    before = {row[0]:row[-1] for row in scan._chunks(scan.freeze(p))}
    bed = add_bed(p, tmp_path, 1500, 1950)

    def changed():
        return [row[0] for row in scan._chunks(scan.freeze(p)) if before[row[0]] != row[-1]]

    assert changed() == [1200]
    bed.clips[0].timeline_in_ms += 1100
    bed.clips[0].timeline_out_ms += 1100
    assert changed() == [2400]
    p.audio_tracks.pop()
    assert not changed()


def test_mono_first_layout_uses_actual_export_bus(tmp_path):
    p = project_for(tmp_path, 3000)
    t = np.arange(144000)/48000
    with wave.open(str(p.media.path), 'wb') as mono:
        mono.setparams((1, 2, 48000, 0, 'NONE', 'not compressed'))
        mono.writeframes((.14*np.sin(2*np.pi*250*t)*32767).astype('<i2').tobytes())
    p.media_pool[0].audio_metadata['channels'] = 1
    add_bed(p, tmp_path, 0, 3000)
    out_of_phase = .31*np.sin(2*np.pi*600*t)
    wav(tmp_path/'BGM.wav', np.column_stack([out_of_phase, -out_of_phase]))
    m = scan.measure(scan.freeze(p), JobControl(), tmp_path)
    reference = scan.render(m.snapshot.layers, 0, 3000, tmp_path, JobControl(), 'reference')
    assert np.allclose(m.mix.power, scan.window_power(reference, 960), atol=1.e-7)
    assert np.max(np.abs(m.mix.peak-np.max(np.abs(reference).reshape(150,-1),axis=1)))<1e-6
