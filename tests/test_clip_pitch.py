"""Short file-to-pipe checks only. No device, Studio session or user media."""
import copy
import os
from pathlib import Path
import subprocess
import wave

import numpy as np
import pytest

from twobyteasr.playback.audio_engine import build_audio_decode_command, build_audio_mix_command


KEY = 'playbackPitchV1'
HZ = 48000


def effect(mode, cents=0, formant=False):
    return {KEY: dict(mode=mode, cents=cents, formant=formant)}


@pytest.fixture(scope='module')
def ffmpeg():
    repo = Path(__file__).resolve().parents[1]
    candidates = [Path(os.environ.get('SPEED_FFMPEG', '')), repo/'tools/ffmpeg/bin/ffmpeg.exe',
                  repo.parents[1]/'tools/ffmpeg/bin/ffmpeg.exe']
    exe = next((p for p in candidates if p.is_file()), None)
    assert exe, 'Set SPEED_FFMPEG to the bundled FFmpeg'
    return str(exe)


def source(folder, hz=440, sr=HZ, level=.95):
    path = folder/f'{hz}-{sr}.wav'
    t = np.arange(2*sr)/sr
    x = np.rint(level*32767*np.sin(2*np.pi*hz*t)).astype('<i2')
    with wave.open(str(path), 'wb') as f:
        f.setparams((1,2,sr,0,'NONE',''))
        f.writeframes(x.tobytes())
    return str(path)


def decode(cmd, channels=1):
    run = subprocess.run([cmd[0],'-threads','1','-filter_threads','1',*cmd[1:]],
                         stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                         creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert run.returncode == 0, run.stderr.decode('utf8','replace')
    result = np.frombuffer(run.stdout,'<f4').reshape(-1,channels)
    assert np.isfinite(result).all() and np.max(np.abs(result)) <= 1.000001
    return result


def fundamental(x):
    part = x[len(x)//5:4*len(x)//5]
    spec = np.abs(np.fft.rfft(part*np.hanning(len(part)), n=4*len(part)))
    return spec.argmax()*HZ/(4*len(part))


def layer(path, effects, rate=1.):
    return dict(source_path=path,source_ms=0,source_out_ms=2000,playback_rate=rate,
                effects=effects,track_id=path,stream_index=0,gain_db=0.)


def test_custom_clip_and_bgm_at_same_rate(ffmpeg,tmp_path):
    mic = layer(source(tmp_path),effect('custom',700))
    bgm = layer(source(tmp_path,307),{})
    untouched = copy.deepcopy([mic,bgm])
    cmd = build_audio_mix_command(ffmpeg,[mic,bgm],channels=1,pcm_format='f32le',separate=True)
    mixed = decode(cmd,2)
    expected = decode(build_audio_decode_command(ffmpeg,bgm['source_path'],source_ms=0,
                      source_out_ms=2000,rate=1,channels=1,pcm_format='f32le'))[:,0]
    assert len(mixed)==2*HZ
    assert np.array_equal(mixed[:,1],expected)
    assert [mic,bgm]==untouched
    assert fundamental(mixed[:,0]) == pytest.approx(440*2**(700/1200),abs=1.5)


@pytest.mark.parametrize('rate,fx,expected',[
    (1.,{},440), (.125,{},440), (8.,effect('preserve'),440),
    (1.5,effect('natural'),660), (.5,effect('natural'),220),
    (2.,effect('custom',-1200),220), (.5,effect('custom',1200),880),
    (8.,effect('custom',-1200),220), (.125,effect('custom',1200),880),
    (1.,effect('custom',700,True),440*2**(700/1200)),
])
def test_bounded_clip_pitch(ffmpeg,tmp_path,rate,fx,expected):
    cmd = build_audio_decode_command(ffmpeg,source(tmp_path),source_ms=0,rate=rate,
                                    source_out_ms=2000,effects=fx,channels=1,pcm_format='f32le')
    data=decode(cmd)[:,0]
    freq=fundamental(data)
    print('PCM',rate,fx,round(float(freq),3),len(data),float(abs(data).max()))
    assert len(data)==round(2*HZ/rate)
    assert freq == pytest.approx(expected,abs=2.)
    tail = float(np.sqrt(np.mean(data[-HZ//20:]**2)))
    print('last 50ms RMS',round(tail,5))
    assert tail > .02


def test_transport_does_not_multiply_natural_pitch(ffmpeg,tmp_path):
    fx=effect('natural')
    path=source(tmp_path,sr=44100)
    # rate is the effective decode speed, including transport.
    cmd=build_audio_decode_command(ffmpeg,path,source_ms=0,rate=1.,transport_rate=.5,
                                   source_out_ms=2000,effects=fx,channels=1,pcm_format='f32le')
    x=decode(cmd)[:,0]
    assert len(x)==2*HZ
    assert fundamental(x)==pytest.approx(880,abs=1.5)


def test_overdrive_stays_finite_and_in_range(ffmpeg,tmp_path):
    from twobyteasr.playback.clip_pitch import clip_audio_filter, fit_samples
    # Float input can exceed nominal full scale, even before device gains.
    path = tmp_path/'overload.f32'
    hot = (1.35*np.sin(2*np.pi*440*np.arange(HZ)/HZ)).astype('<f4')
    hot.tofile(path)
    filters = ['apad=pad_dur=0.1', clip_audio_filter(1.,effect('custom',700)), fit_samples(HZ)]
    args = [ffmpeg,'-loglevel','error','-nostdin','-f','f32le','-ar',str(HZ),'-ac','1','-i',str(path),
            '-af',','.join(filters),'-ac','1','-ar',str(HZ),'-f','f32le','pipe:1']
    y = decode(args)[:,0]
    print('overload',float(abs(hot).max()),float(abs(y).max()))
    assert len(y)==HZ and .9 < abs(y).max() <= 1.000001
    assert fundamental(y)==pytest.approx(440*2**(700/1200),abs=1.5)


def test_pitch_only_changes_decoder_identity_and_disables_dry_shortcuts():
    from types import SimpleNamespace
    from twobyteasr.playback.audio_engine import _AudioEngineWorker, _decoder_owner, can_keep_live_pcm
    from twobyteasr.playback.project_edl import _sound
    base = dict(clip_id='v',source_ms=30,audible=True,paused=False,transport_rate=1,clip_rate=1,
                decoder_span=(0,1000,0,1000,'a',0,0.),playback_rate=1.,audio_envelopes=[])
    shifted = dict(base,effects=effect('custom',-700))
    assert _decoder_owner(base)!=_decoder_owner(shifted)
    assert not can_keep_live_pcm(base,shifted)
    assert _sound(SimpleNamespace(audio_graph={'segments':[shifted]})) is None
    for fx,mix in [(shifted['effects'],()),(None,(base,shifted))]:
        worker=SimpleNamespace(_output_spec=object(),_clip_effects=fx,_mix_layers=mix)
        assert _AudioEngineWorker._av_lane_specs(worker) is None


def test_unknown_rate_refused_in_each_command():
    from twobyteasr.playback.audio_engine import _atempo_chain
    for rate in (0, .12499, 8.01, float('nan')):
        with pytest.raises(ValueError):
            _atempo_chain(rate)
        with pytest.raises(ValueError):
            build_audio_decode_command('ffmpeg','input',source_ms=0,rate=rate)
        with pytest.raises(ValueError):
            build_audio_mix_command('ffmpeg',[layer('input',{},rate)])


def test_filter_contract(ffmpeg):
    from twobyteasr.playback.clip_pitch import clip_audio_filter, require_filters
    result = subprocess.run([ffmpeg,'-hide_banner','-filters'],stdin=subprocess.DEVNULL,
                            capture_output=True,check=True,timeout=10,
                            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    available = {fields[1] for row in result.stdout.decode('utf8','replace').splitlines()
                 if len(fields:=row.split())>=3 and '->' in fields[2]}
    assert clip_audio_filter(1.,{})=='anull'
    assert clip_audio_filter(1.25,None)=='atempo=1.250000'
    require_filters(clip_audio_filter(.125,effect('custom',1200)),available)
    for fx in ({},effect('natural'),effect('custom',1),effect('custom',-900,True)):
        require_filters(clip_audio_filter(1.25,fx),available)
    with pytest.raises(ValueError,match='rubberband'):
        require_filters(clip_audio_filter(1.,effect('custom',700,True)),available-{'rubberband'})
    for rate in (0,-1,.12499,8.001,float('nan'),float('inf'),True):
        with pytest.raises(ValueError):
            clip_audio_filter(rate,{})
    for fx in (effect('custom',1201),effect('custom',-1201),effect('natural',100),
               effect('other'),effect('custom',.1),effect('custom',15,1),{KEY:None}):
        with pytest.raises(ValueError):
            clip_audio_filter(1.,fx)


def test_pitch_survives_graph_without_bleeding_into_adjacent_clip(tmp_path):
    from twobyteasr.playback.audio_graph import audio_graph_signature
    from twobyteasr.playback.playback_plan import PlaybackPlan
    from twobyteasr.projects.studio_project import StudioMedia,SubtitleProject
    project=SubtitleProject(StudioMedia(str(tmp_path/'film.mp4'),duration_ms=4000,width=320,height=180))
    project.validate()
    asset=project.media_pool[0]
    asset.offline=False
    asset.video_metadata.update(has_video=True)
    asset.audio_metadata.update(has_audio=True)
    v,a=project.video_tracks[0].clips,project.audio_tracks[0].clips
    for lane in (v,a):
        second=copy.deepcopy(lane[0])
        lane[0].source_out_ms=lane[0].timeline_out_ms=2000
        second.id+='-second'
        second.source_in_ms=second.timeline_in_ms=2000
        lane.append(second)
    a[1].linked_video_clip_id=v[1].id
    initial=audio_graph_signature(project)
    v[0].effects.update(effect('custom',700))
    assert initial!=audio_graph_signature(project)
    plan=PlaybackPlan(project,0)
    first=plan.audio_at(0,decoder_spans=True)[0]
    second=plan.audio_at(2000,decoder_spans=True)[0]
    assert first['effects']==effect('custom',700)
    assert not second.get('effects')
    assert 'decoder_span' not in first or first['decoder_span'][3]==2000
    v[0].effects[KEY]['cents']=900
    assert first['effects'][KEY]['cents']==700
