"""Do not shorten preroll across sparse frames, unknown clocks or broken probes."""
import json
from types import SimpleNamespace
import pytest
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.video_seek_window import video_seek_window


@pytest.mark.parametrize('times,origin,codec,expected', [
    ([19.2,19.9,20.,20.1],0,'h264',19.),
    ([19.2,19.9,20.,20.1],0,'hevc',19.),
    ([15.,18.,21.],0,'h264',10.),
    ([19.5,20.,20.5],2,'h264',10.),
    ([19.5,20.,20.5],0,'av1',10.),
    ([float('nan'),20.],0,'h264',10.),
])
def test_packet_predecessor_and_clock_gate(monkeypatch,times,origin,codec,expected):
    import twobyteasr.system.processes as processes
    calls=[]
    def probe(command,**kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=json.dumps(dict(format=dict(start_time=str(origin)),
            streams=[dict(codec_name=codec,start_time='0')],
            packets=[dict(pts_time=str(v)) for v in times])))
    monkeypatch.setattr(processes,'run_hidden_subprocess',probe)
    job=RenderJob('input.mp4','','output.mp4',RenderSettings())
    assert video_seek_window('ffmpeg.exe',job,'input.mp4',20)==expected
    assert video_seek_window('ffmpeg.exe',job,'input.mp4',20)==expected
    assert len(calls)==1
    assert video_seek_window('ffmpeg.exe',job,'input.flv',20)==0
    assert video_seek_window('ffmpeg.exe',job,'input.mkv',20)==10


@pytest.mark.parametrize('video_start,expected', [(0.049,19.), (0.6,19.), (-0.049,10.), (19.5,10.)])
def test_audio_leading_video_uses_container_time_only_with_valid_predecessor(monkeypatch, video_start, expected):
    import twobyteasr.system.processes as processes
    def probe(*args,**kwargs):
        return SimpleNamespace(stdout=json.dumps({
            'format': {'start_time': '0'},
            'streams': [{'codec_name':'h264','start_time':str(video_start)}],
            'packets': [{'pts_time':str(t)} for t in (19.5, 19.984, 20.001, 20.48)],
        }))
    monkeypatch.setattr(processes,'run_hidden_subprocess',probe)
    job=RenderJob('input.mp4','','output.mp4',RenderSettings())
    assert video_seek_window('ffmpeg.exe',job,'input.mp4',20)==expected


def test_active_source_reuses_packet_reader_and_falls_back_on_missing_proof(monkeypatch):
    from fractions import Fraction
    import av
    from twobyteasr.exports import video_seek_window as seeking
    from twobyteasr.system import processes
    calls=[]
    video=SimpleNamespace(start_time=49,time_base=Fraction(1,1000),
                          codec_context=SimpleNamespace(name='h264'))
    class Fake:
        streams=SimpleNamespace(video=[video])
        start_time=0

        def close(self):
            calls.append('close')

        def seek(self, stamp, **_):
            self.stamp=stamp
            calls.append(stamp)

        def demux(self, _):
            # No predecessor for the cut at 30s. The compatible probe must
            # remain the authority when the reused reader cannot prove it.
            points=(19920,20000,20017) if self.stamp==19000 else (30017,30030)
            return iter(SimpleNamespace(pts=p,dts=p) for p in points)
    def open_media(path,timeout):
        calls.append(('open',path,timeout))
        return Fake()
    def legacy(*args,**kwargs):
        calls.append('ffprobe')
        return SimpleNamespace(stdout=json.dumps({
            'format':{'start_time':'0'}, 'streams':[{'codec_name':'h264','start_time':'.049'}],
            'packets':[{'pts_time': t} for t in (29.5, 30.0, 30.017)]
        }))
    monkeypatch.setattr(av,'open',open_media)
    monkeypatch.setattr(processes,'run_hidden_subprocess',legacy)
    job=RenderJob('input.mp4','','output.mp4',RenderSettings())
    with seeking.SeekPacketReader() as reader:
        assert seeking.video_seek_window('ffmpeg.exe',job,'input.mp4',20,reader=reader)==19
        assert seeking.video_seek_window('ffmpeg.exe',job,'input.mp4',30,reader=reader)==29
        assert seeking.video_seek_window('ffmpeg.exe',job,'input.mp4',20,reader=reader)==19
    assert calls==[('open','input.mp4',4),19000,29000,'ffprobe','close']


def test_multiple_sources_and_cancelled_graph_do_not_leak_shared_readers(monkeypatch):
    import av
    from twobyteasr.exports.video_seek_window import SeekPacketReader
    from fractions import Fraction
    operations=[]
    class Container:
        start_time=0
        streams=SimpleNamespace(video=[SimpleNamespace(start_time=0, time_base=Fraction(1,1000),
                                                       codec_context=SimpleNamespace(name='h264'))])

        def __init__(self, source):
            self.source=source

        def close(self):
            operations.append(('close',self.source))

        def seek(self,*args,**kwargs):
            pass

        def demux(self,_):
            return iter(SimpleNamespace(pts=t,dts=t) for t in (19500, 20000))
    def open_media(source,timeout):
        operations.append(('open',source))
        if source=='missing.mp4':
            raise OSError('missing')
        return Container(source)
    monkeypatch.setattr(av,'open',open_media)
    with pytest.raises(InterruptedError):
        with SeekPacketReader() as first, SeekPacketReader() as other:
            assert first.evidence('a.mp4',19.,20.) is not None
            assert other.evidence('a.mp4',19.,20.) is not None
            assert first.evidence('b.mp4',19.,20.) is not None
            assert first.evidence('missing.mp4',19.,20.) is None
            assert first.evidence('missing.mp4',19.,20.) is None
            raise InterruptedError('export cancelled')
    assert operations==[
        ('open','a.mp4'),('open','a.mp4'),('close','a.mp4'),('open','b.mp4'),
        ('close','b.mp4'),('open','missing.mp4'),('close','a.mp4'),
    ]


def test_optional_probe_failure_keeps_established_route(monkeypatch):
    import subprocess
    import twobyteasr.system.processes as processes
    def fail(*args,**kwargs):raise subprocess.TimeoutExpired('probe',8)
    monkeypatch.setattr(processes,'run_hidden_subprocess',fail)
    job=RenderJob('input.mp4','','output.mp4',RenderSettings())
    assert video_seek_window('ffmpeg.exe',job,'input.mp4',20)==10


def test_explicit_encoder_does_not_probe_other_vendors(monkeypatch):
    import twobyteasr.exports.studio_render as render
    calls=[]
    monkeypatch.setattr(render,'cached_encoder_choices',lambda *a:None)
    monkeypatch.setattr(render,'available_encoders',lambda *a:{'h264_nvenc','h264_amf'})
    monkeypatch.setattr(render,'probe_encoder',lambda path,name:calls.append(name) or True)
    assert render.select_encoder('ffmpeg.exe',RenderSettings(encoder='h264_nvenc'))=='h264_nvenc'
    assert calls==['h264_nvenc']


@pytest.mark.parametrize('sparse,start,fps,delayed_video', [
    (False,12.137,30000/1001,False), (True,11.137,24.,False), (False,12.137,60.,True)])
def test_shorter_seek_keeps_every_output_frame_with_long_gop_and_vfr(tmp_path,sparse,start,fps,delayed_video):
    from dataclasses import replace
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.exports.export_filtergraph import compile_video_filtergraph
    ffmpeg=ffmpeg_tool();source=tmp_path/'long-gop.mp4'
    command=[str(ffmpeg),'-v','error']
    if delayed_video: command+=['-itsoffset','0.049']
    command+=['-f','lavfi','-i',f'testsrc2=s=320x180:r={60 if delayed_video else 30}:d=16']
    if delayed_video:
        command+=['-f','lavfi','-i','sine=frequency=440:sample_rate=48000:duration=16',
                  '-map','0:v','-map','1:a','-c:a','aac','-fps_mode','passthrough',
                  '-enc_time_base','1/16000','-video_track_timescale','16000']
    if sparse:command+=['-vf',r'select=not(between(t\,10\,12))','-fps_mode','vfr']
    command+=['-c:v','libx264','-preset','ultrafast','-threads','2','-g','150',str(source)]
    run_hidden_subprocess(command,purpose='long GOP / sparse VFR seek fixture',capture_output=True,check=True,timeout=30)
    project=SubtitleProject(StudioMedia(str(source),duration_ms=16000,width=320,height=180))
    job=RenderJob(str(source),'',str(tmp_path/'out.mp4'),
        RenderSettings(encoder='libx264',width=320,height=180,fps=fps,audio_codec='none'),
        start_seconds=start,duration_seconds=2.433,direct_video_graph=capture_video_graph(project))
    if delayed_video:
        import av
        with av.open(str(source)) as reader:
            assert reader.start_time == 0
            stream=reader.streams.video[0]
            assert 0 < float(stream.start_time * stream.time_base) < .1
        assert video_seek_window(ffmpeg,job,str(source),start) == pytest.approx(start-1)
    outputs=[]
    for mode in ['legacy','bounded']:
        current=replace(job,export_context={'video_preroll':mode})
        args=compile_video_filtergraph(ffmpeg,current,'null')
        result=run_hidden_subprocess([str(ffmpeg),'-v','error',*args,'-f','framemd5','-'],
            purpose='compare every exact seek output frame',capture_output=True,check=True,timeout=30)
        outputs.append([line for line in result.stdout.splitlines() if not line.startswith(b'#')])
    assert outputs[0]==outputs[1] and len(outputs[0])>=58
