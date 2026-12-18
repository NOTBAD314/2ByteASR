"""Recording offsets are source time. Only the final mixed bus is time-stretched."""
import json
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from twobyteasr.playback import project_edl
from twobyteasr.playback.av_audio_decoder import AvSourceCache
from twobyteasr.playback.playback_plan import playback_plan
from twobyteasr.playback.project_pcm import ProjectPcm, TempoPcm
from tests.test_cut_preview import project_for


@pytest.fixture
def tone(tmp_path):
    data = (12000*np.sin(2*np.pi*440*np.arange(48000*4)/48000)).astype('<i2')
    path = tmp_path/'tone.wav'
    with wave.open(str(path), 'wb') as f:
        f.setparams((1,2,48000,0,'NONE',''))
        f.writeframes(data.tobytes())
    return str(path), data.astype('float32')/32768


def render(tmp_path, rows, stop, start=0, speed=1):
    path = tmp_path/'timeline.edl'
    path.with_suffix('.pcm.json').write_text(json.dumps(rows))
    cache = AvSourceCache()
    source = ProjectPcm(path, cache, SimpleNamespace(sample_rate=48000,channels=1), start, stop)
    reader = source if speed == 1 else TempoPcm(source, speed)
    pieces = []
    try:
        while len(block := reader.read(1019)):
            pieces.append(block)
        return np.concatenate(pieces)[:,0]
    finally:
        source.close()
        cache.close_all()


@pytest.mark.parametrize('start', [0, 120, 220, 698, 1030])
def test_delay_is_inserted_once_even_after_seeking(tmp_path, tone, start):
    path, data = tone
    rows = [[0,1000,100,'A1',path,0,0.,275.5,[]], [1000,1700,1500,'A1',path,0,0.,275.5,[]]]
    actual = render(tmp_path, rows, 1700, start)
    expected = np.concatenate([np.zeros(8424), data[:39576], data[58776:92376]])
    np.testing.assert_allclose(actual,expected[start*48:],atol=1e-6)


@pytest.mark.parametrize('speed', [2,4,8])
def test_review_speed_preserves_pitch_and_project_duration(tmp_path,tone,speed):
    path,_ = tone
    rows = [[i*1000,(i+1)*1000,src,'A1',path,0,0.,0.,[]] for i,src in enumerate([0,2200,600,1800])]
    actual = render(tmp_path, rows, 4000, speed=speed)
    assert len(actual)==192000//speed
    assert abs(np.argmax(abs(np.fft.rfft(actual)))*48000/len(actual)-440)<4
    for cut in (1000,2000,3000):
        n=cut*48//speed
        assert np.sqrt(np.mean(actual[n-100:n+100]**2))>.1


def test_flv_offset_survives_missing_base_and_long_overlay(tmp_path):
    p=project_for(tmp_path/'录播.flv', [(0,500),(900,1800)])
    p.media_pool[0].audio_metadata['streams']=[dict(ordinal=0,index=1,start_ms=53)]
    plan=playback_plan(p)
    plan.duration_ms=3500
    right=p.video_tracks[0].clips[1]
    right.timeline_in_ms+=200
    right.timeline_out_ms+=200
    spec=project_edl.describe(p,plan)
    assert spec.duration_ms==3500 and spec.sound[0][7]==53
    assert [r.end_ms-r.start_ms for r in spec.runs if not r.path]==[200,1900]


def test_gap_demux_has_real_black_frames(tmp_path):
    import av
    from twobyteasr.playback.cut_preview import CutRun
    spec=project_edl.EditList('V1',(CutRun('',0,10500,None,0.),),10500,())
    path=project_edl.prepare(spec,tmp_path)
    assert path.read_text().count('gap.mp4')==2
    with av.open(str(tmp_path/'gap.mp4')) as source:
        assert source.duration == 10000000
        assert not next(source.decode(video=0)).to_ndarray(format='rgb24').any()


@pytest.mark.parametrize('speed', [.5,1.5,2,4,8])
def test_speed_preserves_the_final_twenty_ms(tmp_path,tone,speed):
    path,_ = tone
    actual = render(tmp_path, [[0,1000,0,'A1',path,0,0.,0.,[]]], 1000, 980, speed)
    assert len(actual)==round(960/speed)
    assert np.max(abs(actual)) > .05


def test_recording_index_needs_a_verified_clock_and_honors_cancellation(tmp_path,monkeypatch):
    import time
    source=str(tmp_path/'capture.flv')
    cache=SimpleNamespace(playback_source=lambda p:('indexed.mp4','optimized'),
                          sync_map=lambda p:None)
    with pytest.raises(InterruptedError):
        project_edl._recording_source(source,cache,lambda:True,time.monotonic()+1)
    with pytest.raises(TimeoutError):
        project_edl._recording_source(source,cache,lambda:False,time.monotonic()-1)
    cache.playback_source=lambda p:('folded.mkv','proxy')
    cache.sync_map=lambda p:SimpleNamespace(is_identity=False)
    assert project_edl._recording_source(source,cache,lambda:False,time.monotonic()+1)=='folded.mkv'
    from twobyteasr.playback.cut_preview import CutRun
    rows=[(0,1000,0,'A2',source,0,0.,0.,[])]
    spec=project_edl.EditList('V1',(CutRun('main.mp4',0,1000,None,0.),),1000,rows)
    from twobyteasr.media import indexed_media
    monkeypatch.setattr(indexed_media,'GLOBAL_INDEXED_MEDIA',cache)
    result=project_edl.prepare(spec,tmp_path)
    assert json.loads(result.with_suffix('.pcm.json').read_text())[0][4]=='folded.mkv'


def test_edit_list_video_lookahead_and_real_container_origin(tmp_path):
    from twobyteasr.playback.studio_mpv import MpvController, mpv_startup_arguments
    from tests.test_studio_mpv import _RunningProcess, _RecordingActor
    exe = tmp_path/'mpv.exe'
    exe.write_bytes(b'mpv')
    args = mpv_startup_arguments(exe, 1, 'test')
    assert '--demuxer-lavf-probe-info=yes' in args
    ctl = MpvController(exe)
    ctl._process = _RunningProcess()
    ctl._actor = _RecordingActor()
    commands = []
    ctl._send = lambda command, timeout=2.: commands.append(command) or {}
    assert ctl.post_load_at(tmp_path/'cuts.edl', 2., generation=12)
    ctl._actor.posts[0][0]()
    options = commands[0][-1]
    assert options['vd-queue-enable'] == 'yes'
    assert 0 < int(options['vd-queue-max-samples']) <= 12
    assert options['start'] == '2.000000'
    assert 'framedrop' not in options


def test_settlement_only_consumes_the_same_live_epoch():
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    observed = []
    clock = SimpleNamespace(generation=4, exact_seek_pending=True)
    video = SimpleNamespace(_playback_clock=clock, controller=object(),
                            _reconcile_position=lambda:observed.append(True))
    MpvCanvas._settle_observed_seek(video, object(), 4)
    MpvCanvas._settle_observed_seek(video, video.controller, 3)
    MpvCanvas._settle_observed_seek(video, video.controller, 4)
    clock.exact_seek_pending = False
    MpvCanvas._settle_observed_seek(video, video.controller, 4)
    assert observed == [True]


def test_empty_native_preview_retires_old_caption_without_cold_libass(tmp_path):
    from twobyteasr.playback.studio_mpv import MpvController
    exe=tmp_path/'mpv.exe'
    exe.write_bytes(b'mpv')
    ctl=MpvController(exe)
    ctl._subtitle_media_ready=True
    sent=[]
    def send(command, timeout=2.):
        sent.append(command)
        if command == ['get_property','track-list']:
            return {'data':[dict(type='sub',id=4,external=True)]}
        return {'data':5}
    ctl._send=send
    ass=tmp_path/'studio.ass'
    head='[Script Info]\n; Generated by 2ByteASR Subtitle Studio\n[Events]\n'
    ass.write_text(head,encoding='utf8')
    ctl.set_subtitle_file(ass)
    assert sent[-2:]==[['sub-remove',4],['set_property','sid','no']]
    assert ctl._studio_subtitle_sid is None
    ass.write_text(head+'Dialogue: 0,0:00:00.00,0:00:02.00,Default,,0,0,0,,看\n',encoding='utf8')
    ctl.set_subtitle_file(ass)
    assert sent[-2]==['sub-add',str(ass.resolve()),'select']
    assert ctl._studio_subtitle_sid==5
