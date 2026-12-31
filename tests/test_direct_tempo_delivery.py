"""Exercise the complete short direct-graph encode, including AAC readback."""
from copy import deepcopy
from pathlib import Path
import wave

import av
import numpy as np
import pytest

from tests.test_precise_delivery import job_for
from tests.test_transport_tempo import markers
from twobyteasr.exports.studio_render import run_render_job
from twobyteasr.playback.audio_engine import studio_ffmpeg_path
from twobyteasr.system.processes import run_hidden_subprocess


def _samples(path):
    with av.open(str(path)) as movie:
        stream = movie.streams.audio[0]
        assert stream.rate == 48000
        count = round(stream.duration * stream.time_base * stream.rate)
        return np.concatenate([v.to_ndarray()[0] for v in movie.decode(stream)])[:count].astype(float)


@pytest.mark.parametrize('gain', [0., -6.])
def test_direct_graph_skips_neither_transients_nor_gain(tmp_path, gain):
    ffmpeg = studio_ffmpeg_path()
    events, signal = markers()
    dry = tmp_path / 'impulses.wav'
    with wave.open(str(dry), 'wb') as out:
        out.setparams((2, 2, 48000, 0, 'NONE', ''))
        out.writeframes(np.rint(np.tile(signal[:, :2], (3, 1))*32767).astype('<i2').tobytes())
    src = tmp_path / 'signals.mp4'
    run_hidden_subprocess([str(ffmpeg), '-nostdin', '-v', 'error', '-f', 'lavfi', '-i',
        'color=c=teal:s=320x180:r=60:d=7.2', '-i', str(dry), '-c:v', 'libx264', '-threads', '2',
        '-crf', '12', '-preset', 'veryfast', '-g', '60', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
        '-b:a', '224k', str(src)], purpose='cut source', timeout=22, check=True)
    job = job_for(src, tmp_path/'fixed.mp4', [(src, i*2400, (i+1)*2400) for i in range(3)], 'full')
    job.duration_seconds = 2.1
    graph = job.video_graph
    graph.update(fps=60, duration_ms=2100)
    for group in (graph['video_tracks'][0]['clips'], graph['audio_mix']):
        for row,r,start in zip(group,(2,4,8),(0,1200,1800)):
            row.update(playback_rate=float(r), timeline_in_ms=start, timeline_out_ms=start+2400//r)
    for row in graph['audio_mix']:
        row.update(gain_db=gain)
    before = deepcopy(graph['audio_mix'])
    commands = []
    def note(tag, value):
        if tag == 'command_created':
            commands.append(list(value))
    output = run_render_job(ffmpeg, job, trace=note)
    assert graph['audio_mix'] == before
    assert commands and not any('rubberband=' in s or 'atempo=' in s for s in commands[-1])
    staged = [Path(v) for v in commands[-1] if str(v).endswith('.wav')]
    assert len(staged)==3 and not any(p.exists() for p in staged)
    raw, y = _samples(src), _samples(output)
    assert len(y) == 100800
    for n,(r,start) in enumerate(zip((2,4,8),(0,1200,1800))):
        for m in events:
            i = (n*2400+m+5)*48
            j = start*48+round((m+5)*48/r)
            half = 2000//r
            baseline = raw[i-2000:i+2000] ** 2
            energy = y[j-half:j+half] ** 2
            ratio = energy.sum()*r/baseline.sum()/10**(gain/10)
            assert .55 < ratio < 1.5, (r,m,ratio)
            assert abs(energy@np.arange(-half,half)/energy.sum()) < 96


def test_unprobed_silent_picture_does_not_suppress_an_independent_sound(tmp_path):
    ffmpeg = studio_ffmpeg_path()
    silent = tmp_path/'silent.mp4'
    run_hidden_subprocess([str(ffmpeg),'-v','error','-nostdin','-f','lavfi','-i',
        'color=c=black:s=320x180:r=30:d=2.4','-an','-c:v','libx264','-threads','1',str(silent)],
        check=True,timeout=15,purpose='silent picture fixture')
    job = job_for(silent,tmp_path/'audible.mp4',[(silent,0,2400)],'full')
    job.duration_seconds = 1.2
    graph = job.video_graph
    graph.update(duration_ms=1200)
    graph['video_tracks'][0]['clips'][0].update(playback_rate=2.,timeline_out_ms=1200)
    graph['audio_mix'][0].update(playback_rate=2.,timeline_out_ms=1200,audio_unprobed=True)
    from tests.test_transport_delivery import sample_files
    _, bed = sample_files(tmp_path,streams=2)
    bed.update(source_out_ms=1200,timeline_out_ms=1200,gain_db=0.,stream_index=0)
    graph['audio_mix'].append(bed)
    y = _samples(run_render_job(ffmpeg,job))
    assert len(y)==57600 and np.std(y)>.05
    assert abs(np.argmax(abs(np.fft.rfft(y*np.hanning(len(y)))))/1.2-701.) < 1.
    # An explicitly selected, missing sound must still be reported.
    from twobyteasr.exports.tempo_delivery import prepared_mix
    for bad in (dict(bed, stream_index=2, playback_rate=2., timeline_out_ms=600),
                dict(graph['audio_mix'][0], audio_unprobed=False)):
        with pytest.raises(ValueError):
            with prepared_mix(ffmpeg, job, [bad]):
                pytest.fail('A missing selected audio stream must not become a successful mix')


def test_naturally_short_mkv_track_keeps_its_silent_tail(tmp_path):
    ffmpeg = studio_ffmpeg_path()
    src = tmp_path/'shorter.mkv'
    run_hidden_subprocess([str(ffmpeg),'-v','error','-nostdin','-f','lavfi','-i',
        'color=c=black:s=320x180:r=30:d=2.4','-f','lavfi','-i',
        'sine=frequency=550:sample_rate=48000:duration=1','-c:v','libx264','-threads','1',
        '-c:a','pcm_s16le',str(src)],check=True,timeout=17,purpose='legitimate silent tail')
    job = job_for(src,tmp_path/'tail.mp4',[(src,0,2400)],'full')
    job.duration_seconds = 1.2
    graph = job.video_graph
    graph.update(duration_ms=1200)
    graph['video_tracks'][0]['clips'][0].update(playback_rate=2.,timeline_out_ms=1200)
    graph['audio_mix'][0].update(playback_rate=2.,timeline_out_ms=1200)
    y = _samples(run_render_job(ffmpeg,job))
    assert len(y)==57600 and np.std(y[:21000])>.02 and abs(y[35000:]).max()<.002
