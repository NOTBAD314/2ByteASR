"""File-to-PCM tests against the real bounded decoder and exporter. No playback hardware."""
import math
import os
import subprocess
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from tests.test_clip_pitch import ffmpeg
from twobyteasr.exports.audio_export import compile_audio_mix
from twobyteasr.playback.audio_engine import build_audio_decode_command, build_audio_mix_command
from twobyteasr.playback.clip_pitch import KEY

HZ = 48000
POINTS = (.27, .635, 1.025, 1.355, 1.773, 2.128)


def write_signal(path, bed=0., seconds=2.4, opposite=False):
    t = np.arange(round(seconds*HZ)) / HZ
    pcm = bed*np.sin(2*np.pi*440*t)
    for pt in POINTS:
        region = abs(t-pt) < .005
        pcm[region] += .29*(1 + np.cos(np.pi*(t[region]-pt)/.005))*np.sin(2*np.pi*3137*t[region])
    with wave.open(str(path), 'wb') as f:
        f.setparams((2,2,HZ,0,'NONE',''))
        f.writeframes(np.rint(32767*np.column_stack([pcm, -pcm if opposite else pcm])).astype('<i2').tobytes())


def read_pcm(args, channels=2):
    run = subprocess.run(args, timeout=12, check=True, capture_output=True,
                         creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    samples = np.frombuffer(run.stdout,'<f4').reshape(-1,channels)
    assert np.isfinite(samples).all()
    return samples


def deliver(ffmpeg, path, speed, pitch=None):
    duration = 2.4/speed
    job = SimpleNamespace(start_seconds=0.,duration_seconds=duration,export_context={})
    layer = dict(source_path=str(path), timeline_in_ms=0, timeline_out_ms=round(1000*duration), source_in_ms=0,
                 source_out_ms=2400, stream_index=0, playback_rate=speed, gain_db=0.)
    if pitch:
        layer[KEY] = dict(pitch[KEY])
    inputs, rows, last = compile_audio_mix(ffmpeg, job, [layer], input_offset=0, audio_only=True, audio_verified=True)
    return read_pcm([ffmpeg,'-v','error','-nostdin','-threads','1',*inputs,'-filter_complex_threads','1',
                     '-filter_complex',';'.join(rows),'-map',last,'-ar','48000','-ac','2','-f','f32le','-'])


def positions(pcm, speed, ratio=1.):
    data = np.fft.rfft(pcm)
    hz = np.fft.rfftfreq(len(pcm), 1/HZ)
    data[(hz < 2000*ratio) | (hz > 4400*ratio)] = 0.
    power = np.fft.irfft(data,n=len(pcm))**2
    values = []
    for point in POINTS:
        at = point*HZ/speed
        radius = min(.05,.12/speed)*HZ
        lo,hi = round(at-radius),round(at+radius)
        block = power[lo:hi]
        # A 10 ms, 0.58-peak Hann burst. An erased event has no meaningful centroid.
        assert block.sum()*speed > .02 * (.58**2 * 480 * 3/16), (point, speed, block.sum())
        values.append((lo + np.average(np.arange(len(block)),weights=block)-at) * 1000/HZ)
    return np.array(values)


@pytest.mark.parametrize('bed', [0., .085])
@pytest.mark.parametrize('speed', [.5, .75, 1.25, 1.5, 2., 4., 8.])
def test_short_attacks_are_not_erased_or_shifted_between_monitored_and_exported_audio(ffmpeg, tmp_path, speed, bed):
    path = tmp_path/'hits.wav'
    write_signal(path, bed)
    live = read_pcm(build_audio_decode_command(ffmpeg, path, source_ms=0, source_out_ms=2400,
                                               rate=speed, pcm_format='f32le'))
    file = deliver(ffmpeg, path, speed)
    assert len(live) == len(file) == round(2.4*HZ/speed)
    a,b = positions(live[:,0], speed), positions(file[:,0], speed)
    assert np.max(np.abs(a-b)) < .25
    assert max(np.max(np.abs(a)), np.max(np.abs(b))) < 6.
    if bed:
        assert np.sqrt(np.mean(live[:2400,0]**2))>.018
        assert np.sqrt(np.mean(live[-2400:,0]**2))>.018


@pytest.mark.parametrize('speed',[.5,.75,1.25,1.5,2.,4.,8.])
def test_synchronous_tracks_retain_phase_and_cancel(ffmpeg, tmp_path, speed):
    plus, minus = tmp_path/'a.wav',tmp_path/'b.wav'
    write_signal(plus,.1)
    with wave.open(str(plus),'rb') as f:
        samples = np.frombuffer(f.readframes(f.getnframes()),'<i2')
    with wave.open(str(minus),'wb') as f:
        f.setparams((2,2,HZ,0,'NONE',''))
        f.writeframes((-samples).tobytes())
    layers = [dict(source_path=str(p),source_ms=0,source_out_ms=2400,stream_index=0,
                   playback_rate=speed,gain_db=0.) for p in (plus,minus)]
    got = read_pcm(build_audio_mix_command(ffmpeg,layers,pcm_format='f32le',separate=True),4)
    assert len(got) == round(2.4*HZ/speed)
    assert np.max(np.abs(got)) > .04
    assert np.max(np.abs(got[:,:2]+got[:,2:])) < .00001
    positions(got[:,0],speed)
    # The other two channels must not move a beat in the first pair.
    third = tmp_path/'guide.wav'
    y = .095*np.sin(2*np.pi*171*np.arange(len(got)*speed)/HZ)
    with wave.open(str(third),'wb') as f:
        f.setparams((2,2,HZ,0,'NONE',''))
        f.writeframes(np.repeat(np.rint(32767*y).astype('<i2'),2).tobytes())
    layers.append(dict(layers[0],source_path=str(third)))
    mixed = read_pcm(build_audio_mix_command(ffmpeg,layers,pcm_format='f32le',separate=True),6)
    np.testing.assert_allclose(mixed[:,:4], got, atol=1e-6, rtol=0.)
    positions(mixed[:,0],speed)


@pytest.mark.parametrize('speed,cents',[(1.,350),(1.5,-225)])
def test_independent_pitch_and_timing_use_one_signal_path(ffmpeg,tmp_path,speed,cents):
    path=tmp_path/'voice.wav'
    write_signal(path,.085)
    effects={KEY:dict(mode='custom',cents=cents,formant=False)}
    live = read_pcm(build_audio_decode_command(ffmpeg, path, source_ms=0, source_out_ms=2400,
                                              rate=speed, effects=effects, pcm_format='f32le'))
    file = deliver(ffmpeg,path,speed,effects)
    ratio=2.**(cents/1200)
    x,y=positions(live[:,0],speed,ratio),positions(file[:,0],speed,ratio)
    assert max(abs(x-y)) < .35 and max(abs(x)) < 6.
    spec=abs(np.fft.rfft(file[:,0]*np.hanning(len(file)),n=262144))
    hz=np.argmax(spec)*HZ/262144
    assert abs(1200*math.log2(hz/(440*ratio))) < 4


def test_no_probe_on_original_natural_or_unknown_tool(monkeypatch):
    import twobyteasr.system.processes as processes
    def unexpected(*a,**kw):
        raise AssertionError('No probe for unchanged audio')
    monkeypatch.setattr(processes,'run_hidden_subprocess',unexpected)
    for rate,fx in ((1.,None),(1.5,{KEY:{'mode':'natural'}})):
        command=build_audio_decode_command('ffmpeg','input.wav',source_ms=0,source_out_ms=1800,rate=rate,effects=fx)
        assert 'rubberband' not in command[command.index('-af')+1]
    old=build_audio_decode_command('unavailable','input.wav',source_ms=0,source_out_ms=1800,rate=2.)
    assert 'atempo=2.000000' in old[old.index('-af')+1]


@pytest.mark.parametrize('speed',[.5,.75,1.25,1.5,2.,4.,8.])
def test_stereo_channel_and_delivery_polarity(ffmpeg, tmp_path, speed):
    path = tmp_path/'stereo.wav'
    write_signal(path,.1,opposite=True)
    live = read_pcm(build_audio_decode_command(ffmpeg,path,source_ms=0,source_out_ms=2400,rate=speed,pcm_format='f32le'))
    assert np.max(np.abs(live)) > .035
    assert np.max(np.abs(live[:,0]+live[:,1])) < .00001
    plus, minus = tmp_path/'positive.wav',tmp_path/'negative.wav'
    write_signal(plus,.1)
    with wave.open(str(plus),'rb') as f:
        data=np.frombuffer(f.readframes(f.getnframes()),'<i2')
    with wave.open(str(minus),'wb') as f:
        f.setparams((2,2,HZ,0,'NONE',''))
        f.writeframes((-data).tobytes())
    job=SimpleNamespace(start_seconds=0.,duration_seconds=2.4/speed,export_context={})
    rows=[dict(source_path=str(p),source_in_ms=0,source_out_ms=2400,
               timeline_in_ms=0,timeline_out_ms=round(2400/speed),stream_index=0,
               playback_rate=speed,gain_db=0.) for p in (plus,minus)]
    inputs,filters,final=compile_audio_mix(ffmpeg,job,rows,input_offset=0,audio_only=True,audio_verified=True)
    samples=read_pcm([ffmpeg,'-nostdin','-v','error','-threads','1',*inputs,'-filter_complex_threads','1',
                      '-filter_complex',';'.join(filters),'-map',final,'-f','f32le','-'])
    assert len(samples)==round(2.4*HZ/speed)
    assert np.max(np.abs(samples)) < .00001
