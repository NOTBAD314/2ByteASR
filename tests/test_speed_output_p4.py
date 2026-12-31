"""Clock, pitch safety and BGM at Studio's export boundary; no media encoder."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_clip_speed import film
from twobyteasr.exports.audio_export import capture_audio_mix, compile_audio_mix
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.exports.studio_subtitle_export import _export_view_cues, compile_srt


def audible(project):
    # The clip-speed fixture deliberately uses absent media files.
    for asset in project.media_pool:
        asset.offline = False
    return capture_audio_mix(project)


def filters(rows):
    job = SimpleNamespace(start_seconds=0, duration_seconds=10, export_context={})
    return compile_audio_mix('unused', job, rows, audio_only=True, audio_verified=True)[1]


def test_speed_and_bgm_use_separate_clocks(film, tmp_path):
    film.speed(film.main[1].id, 2)
    bgm = film.put('音乐.mp3', 0, 10000)
    rows = audible(film.project)
    assert {r['playback_rate'] for r in rows if r['clip_id'] == bgm} == {1}
    assert [(r['timeline_in_ms'], r['timeline_out_ms']) for r in rows
            if r['playback_rate'] == 2] == [(4000, 6000)]
    chain = filters(rows)
    assert sum('atempo=2.000000' in line for line in chain) == 1
    assert 'amix=inputs=' in chain[-1]
    cues = list(_export_view_cues(film.project, styled=False))
    assert '00:00:04,000 --> 00:00:04,750' in compile_srt(cues)
    burned = export_project_snapshot(film.project, check_integrity=False)
    assert [(c.start_ms, c.end_ms) for c in burned.cues] == film.cues()
    job = request(film, tmp_path, duration=10.).build()
    assert job.video_graph['audio_mix'] == rows
    # At 25 fps the first frame outside [4000,4750) starts at 4760 ms.
    assert '0:00:04.00,0:00:04.76' in Path(job.ass_path).read_text('utf-8-sig')


@pytest.mark.parametrize('rate', [0, .12, 8.01, float('nan'), float('inf')])
def test_no_silent_clamp(film, rate):
    row = dict(audible(film.project)[0], playback_rate=rate)
    with pytest.raises(ValueError, match='速度'):
        filters([row])


@pytest.mark.parametrize('rate, expected', [(.125, 'atempo=0.500000'), (8, 'atempo=2.000000')])
def test_tempo_limits(film, rate, expected):
    row = dict(audible(film.project)[0], playback_rate=rate)
    assert filters([row])[0].count(expected) == 3


@pytest.fixture
def dsp(monkeypatch):
    import importlib.util
    import os
    import sys
    name = 'twobyteasr.playback.clip_pitch'
    if os.environ.get('P4_CLIP_PITCH'):
        spec = importlib.util.spec_from_file_location(name, os.environ['P4_CLIP_PITCH'])
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        monkeypatch.setitem(sys.modules, name, module)
    else:
        pytest.importorskip(name)


def test_natural_pitch_at_double_speed_is_not_preserve(film, tmp_path, dsp):
    film.speed(film.main[1].id, 2)
    audible(film.project)
    film.main[1].effects['playbackPitchV1'] = dict(mode='natural', cents=0, formant=False)
    job = request(film, tmp_path, duration=10.).build()
    chain = filters(job.video_graph['audio_mix'])
    assert sum('asetrate=96000' in part for part in chain) == 1
    assert not any('atempo=' in part for part in chain)


def test_pitch_cannot_disappear_before_mux(film, monkeypatch, tmp_path):
    import sys
    monkeypatch.setitem(sys.modules, 'twobyteasr.playback.clip_pitch', None)
    film.main[0].effects['playbackPitchV1'] = dict(mode='custom', cents=300, formant=False)
    audible(film.project)
    with pytest.raises(ValueError, match='音高'):
        request(film, tmp_path).build()


def request(film, tmp_path, *, start=0., duration=12., audio='copy'):
    from twobyteasr.exports.export_request import ExportRequest
    from twobyteasr.exports.studio_render import RenderSettings
    return ExportRequest(export_project_snapshot(film.project, check_integrity=False),
                         tmp_path/'output.mp4', RenderSettings(audio_codec=audio), start,
                         duration, duration, 'auto', False, False, 1, '', 'auto')


def test_audio_delivery_cannot_silently_drop_pitch(film, tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'twobyteasr.playback.clip_pitch', None)
    from twobyteasr.exports.audio_export_ui import audio_job
    from twobyteasr.exports.studio_render import RenderSettings
    audible(film.project)
    film.main[0].effects['playbackPitchV1'] = dict(mode='custom', cents=-200, formant=True)
    window = SimpleNamespace(project=film.project, _range_seconds=lambda: (0., 12., 12.))
    with pytest.raises(ValueError, match='音高'):
        audio_job(window, tmp_path/'audio.wav', RenderSettings(output_kind='audio'))


def test_unheard_pitch_does_not_block_other_ranges(film, tmp_path):
    audible(film.project)
    film.main[0].effects['playbackPitchV1'] = dict(mode='custom', cents=100, formant=False)
    assert request(film, tmp_path, start=4., duration=8.).build().duration_seconds == 8
    assert request(film, tmp_path, audio='none').build().settings.audio_codec == 'none'


def test_pitch_only_shared_with_audio_delivery(film, tmp_path, dsp):
    from twobyteasr.exports.audio_export_ui import audio_job
    from twobyteasr.exports.studio_render import RenderSettings
    film.put('音乐.mp3', 0, 10000)
    audible(film.project)
    film.main[0].effects['playbackPitchV1'] = dict(mode='custom', cents=1200, formant=False)
    mp4 = request(film, tmp_path, duration=10.).build()
    window = SimpleNamespace(project=film.project, _range_seconds=lambda: (0., 10., 10.))
    wav = audio_job(window, tmp_path/'a.wav', RenderSettings(output_kind='audio'))
    film.main[0].effects['playbackPitchV1']['cents'] = 0
    for layers in (mp4.video_graph['audio_mix'], wav.audio_graph['segments']):
        chain = filters(layers)
        assert sum('asetrate=96000' in part for part in chain) == 1
        assert 'amix=' in chain[-1]
        assert 'asetrate=' not in chain[-1]


@pytest.fixture
def audio_tools():
    import os
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    ff = os.environ.get('P4_FFMPEG') or str(ffmpeg_tool())
    if not Path(ff).is_file():
        pytest.skip('local FFmpeg required')

    def execute(*args):
        return run_hidden_subprocess([ff, '-nostdin', '-v', 'error', *args],
            purpose='pitch export short check', timeout=10, capture_output=True, check=True).stdout
    return ff, execute


@pytest.mark.parametrize('rate,mode,cents,silent', [
    (2., 'natural', 0, False), (1., 'custom', 1200, False), (1., 'custom', -1200, True)])
def test_native_samples(tmp_path, dsp, audio_tools, rate, mode, cents, silent):
    import numpy as np
    ff, execute = audio_tools
    src = str(tmp_path/'voice.wav')
    execute('-f', 'lavfi', '-i', 'anullsrc=r=48000:cl=mono:d=2' if silent
            else 'sine=frequency=440:r=48000:d=2', src)
    layer = dict(source_path=src, source_in_ms=0, timeline_in_ms=125, timeline_out_ms=1125,
                 gain_db=0., playback_rate=rate, playbackPitchV1=dict(mode=mode, cents=cents, formant=False))
    job = SimpleNamespace(start_seconds=0., duration_seconds=1.25)
    args, chain, label = compile_audio_mix(ff, job, [layer], input_offset=0, audio_only=True,
                                          audio_verified=True, sample_rate=44100)
    raw = execute(*args, '-filter_complex', ';'.join(chain), '-map', label, '-f', 'f32le', '-')
    pcm = np.frombuffer(raw, '<f4')
    assert len(pcm) == 55125 and not pcm[:5400].any() and not pcm[49700:].any()
    if silent:
        assert not pcm.any()
    else:
        peak = np.argmax(abs(np.fft.rfft(pcm[11025:33075]))) * 2
        print(mode, len(pcm), peak)
        assert abs(peak-880) <= 5


def test_pitch_only_video_copy(tmp_path, dsp, audio_tools):
    import av
    import numpy as np
    from twobyteasr.exports.studio_render import run_render_job
    from twobyteasr.exports.parallel_audio_export import direct_audio_copy
    from twobyteasr.exports.export_media import identity_video_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    ff, execute = audio_tools
    src = tmp_path/'short.mp4'
    execute('-f', 'lavfi', '-i', 'color=s=160x90:r=25:d=2', '-f', 'lavfi',
            '-i', 'sine=frequency=440:r=48000:d=2', '-c:v', 'libx264', '-threads', '1',
            '-c:a', 'aac', str(src))
    p = SubtitleProject(StudioMedia(str(src), duration_ms=2000, width=160, height=90))
    p.validate()
    p.media_pool[0].video_metadata.update(has_video=True, fps=25, width=160, height=90)
    clip = p.video_tracks[0].clips[0]
    clip.effects['playbackPitchV1'] = dict(mode='custom', cents=1200, formant=False)
    job = request(SimpleNamespace(project=p), tmp_path, duration=2.).build()
    graph = job.video_graph
    assert not identity_video_graph(graph, str(src))
    from dataclasses import replace
    assert direct_audio_copy(ff, replace(job, direct_video_graph=graph)) is None
    assert 'playbackPitchV1' in clip.effects
    assert 'playbackPitchV1' not in graph['video_tracks'][0]['clips'][0]['effects']
    output = run_render_job(ff, job)
    assert job.completion_metadata['packet_export']['encoded_frames'] == 0

    def packets(path):
        with av.open(str(path)) as mux:
            return [bytes(pkt) for pkt in mux.demux(video=0) if pkt.size]
    assert packets(output) == packets(src)
    with av.open(str(output)) as mux:
        pcm = np.concatenate([frame.to_ndarray()[0] for frame in mux.decode(audio=0)])
    assert abs(np.argmax(abs(np.fft.rfft(pcm[24000:72000])))-880) <= 5


def test_muted_pitch_not_bound(film, tmp_path, monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, 'twobyteasr.playback.clip_pitch', None)
    audible(film.project)
    film.main[0].audio_enabled = False
    film.main[0].effects['playbackPitchV1'] = dict(mode='custom', cents=300, formant=False)
    job = request(film, tmp_path).build()
    assert job.video_graph['audio_mix']
    assert all('playbackPitchV1' not in row for row in job.video_graph['audio_mix'])


def test_wav_entry_preserves_bgm(tmp_path, dsp, audio_tools):
    import numpy as np
    import wave
    from twobyteasr.exports.audio_export_ui import audio_job
    from twobyteasr.exports.studio_render import RenderSettings, run_render_job
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.timeline.studio_media_pool import add_audio_clip, add_media_asset, create_audio_track
    ff, execute = audio_tools
    voice, music = tmp_path/'speech.wav', tmp_path/'music.wav'
    for src, hz in ((voice, 440), (music, 220)):
        execute('-f', 'lavfi', '-i', f'sine=frequency={hz}:r=48000:d=2', str(src))
    p = SubtitleProject(StudioMedia(str(voice), duration_ms=2000, width=160, height=90))
    p.validate()
    bgm = add_media_asset(p, music, duration_ms=2000, video_metadata={'has_video': False},
                          audio_metadata={'has_audio': True})
    add_audio_clip(p, create_audio_track(p).id, bgm.asset_id, timeline_in_ms=0,
                   source_in_ms=0, source_out_ms=2000)
    p.video_tracks[0].clips[0].effects['playbackPitchV1'] = dict(mode='custom', cents=1200, formant=False)
    window = SimpleNamespace(project=p, _range_seconds=lambda: (0., 2., 2.))
    settings = RenderSettings(output_kind='audio', container='wav', audio_channels=1, audio_sample_rate=44100)
    job = audio_job(window, tmp_path/'out.wav', settings)
    output = run_render_job(ff, job)
    with wave.open(str(output), 'rb') as result:
        assert (result.getframerate(), result.getnframes()) == (44100, 88200)
        samples = np.frombuffer(result.readframes(88200), '<i2')
    spectrum = abs(np.fft.rfft(samples[22050:66150]))
    assert min(spectrum[880], spectrum[220]) > 20*spectrum[440]
    assert min(spectrum[880], spectrum[220]) > 1e6
