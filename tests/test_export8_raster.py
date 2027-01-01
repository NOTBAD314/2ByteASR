"""Regression checks for a transformed clip inside an otherwise ordinary recording."""
from fractions import Fraction
from types import SimpleNamespace

import pytest

from twobyteasr.exports import native_frame_windows, video_export, cuda_effect_route
from twobyteasr.exports.export_media import MediaIndex
from twobyteasr.exports.static_caption_raster import raster_windows
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


@pytest.fixture
def raster(tmp_path, monkeypatch):
    path = tmp_path/'长录像.mp4'
    path.touch()
    index = MediaIndex(str(path), Fraction(1, 100), Fraction(1, 1000),
                       (60, 77, 94, 110, 127, 143, 160), Fraction(60), '{}', 0.)
    def clip(first, last, scale):
        return dict(id=str(first), track_id='V1', asset_id='v', timeline_in_ms=first, timeline_out_ms=last,
                    source_in_ms=first-1000, source_out_ms=last-1000, transform={'scale_x': scale})
    clips = [clip(1000, 1084, 1.), clip(1084, 1117, 3.), clip(1117, 1150, 1.)]
    graph = dict(video_tracks=[dict(id='V1', clips=clips)])
    st = path.stat()
    data = dict(width=1920, height=1080, frame_count=9, fps=60, start=1.,
                indexes={str(path): index}, clips=clips, assets={'v': dict(canonical_source=str(path))})
    job = RenderJob('mixed.wav', '', str(tmp_path/'film.mp4'),
                    RenderSettings(width=1920,height=1080,fps=60,audio_codec='aac'),
                    start_seconds=1.,duration_seconds=.15,composition_resolved=True,
                    export_context={'raw_video_input':{'token':'test'}})
    feed = SimpleNamespace(raster_plan=(graph,data), sources={str(path):(st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)})
    monkeypatch.setattr(video_export,'composed_stream_feeder', lambda job: feed)
    monkeypatch.setattr('twobyteasr.exports.static_caption_raster._fixed_disk', lambda path: True)
    monkeypatch.setattr(native_frame_windows,'_stream_shape',
                        lambda *a,**k:(1920,1080,5,1,Fraction(60),True,(1,1,1,1)))
    return job, graph, clips


def test_frame_at_cut_uses_preceding_pts_not_nearest_and_holds_lead(raster):
    job, _, _ = raster
    cuts = raster_windows(job, Fraction(60))
    # Frame 7 starts at 1116.667 ms, stored as 1117: the cut lies on it.
    assert [(w.first, w.last, w.paint) for w in cuts] == [(0,6,False),(6,7,True),(7,9,False)]
    pts = [w.stamp(i)*1000 for w in cuts for i in range(w.first, w.last)]
    # Stamps are whole milliseconds here: the picture of 66.667 ms is stamped 67 and counts as begun.
    assert pts == [50, 50, 50, 50, 67, 67, 100, 117, 133]


def test_audio_extending_three_frames_keeps_black_canvas_and_no_extra_decode(raster):
    job, graph, clips = raster
    plan = video_export.composed_stream_feeder(job).raster_plan[1]
    graph.update(duration_ms=1094060, audio_mix=[dict(timeline_in_ms=0,timeline_out_ms=1094060)])
    clips[:] = [dict(clips[-1],timeline_in_ms=0,timeline_out_ms=1094001)]
    plan.update(frame_count=65644,start=0,frame_clock={'requested_duration_seconds':1094.06})
    windows = raster_windows(job, Fraction(60))
    assert [(w.first,w.last,w.black) for w in windows] == [(0,65641,False),(65641,65644,True)]
    assert not hasattr(windows[-1],'stamp')


@pytest.mark.parametrize('case', ['missing_audio','short_audio','long_tail','earlier_trim','hole','chapter',
                                  'muted','clock'])
def test_unproven_picture_gap_preserves_raster_fallback(raster, case):
    job, graph, clips = raster
    plan = video_export.composed_stream_feeder(job).raster_plan[1]
    graph.update(duration_ms=1200, audio_mix=[dict(timeline_in_ms=0,timeline_out_ms=1200)])
    plan.update(frame_count=12, frame_clock={'requested_duration_seconds':.2})
    if case == 'missing_audio':
        graph['audio_mix'] = []
    if case == 'short_audio':
        graph['audio_mix'][0]['timeline_out_ms'] = 1199
    if case == 'earlier_trim':
        graph['duration_ms'] = 1230
    if case == 'long_tail':
        graph['duration_ms'] = graph['audio_mix'][0]['timeline_out_ms'] = 1300
        plan.update(frame_count=18,frame_clock={'requested_duration_seconds':.3})
    if case == 'hole':
        clips.pop(1)
    if case == 'chapter':
        graph['chapter_bar'] = {'enabled':True}
    if case == 'muted':
        job.settings.audio_codec = 'none'
    if case == 'clock':
        plan['frame_count'] = 13
    with pytest.raises(cuda_effect_route.Unsupported):
        raster_windows(job,Fraction(60))


def test_tail_uses_one_black_bt709_surface_and_preserves_timed_caption(raster):
    from twobyteasr.exports.static_caption_cuda import StaticLane
    job, graph, _ = raster
    plan = video_export.composed_stream_feeder(job).raster_plan[1]
    graph.update(duration_ms=1200, audio_mix=[dict(timeline_in_ms=0,timeline_out_ms=1200)])
    plan.update(frame_count=12, frame_clock={'requested_duration_seconds':.2})
    events, snapshots = [], []
    def upload(data):
        assert data.shape == (6, 8)
        assert (data[:4] == 16).all() and (data[4:] == 128).all()
        events.append('upload')
        return 1000
    lane = object.__new__(StaticLane)
    lane.windows = raster_windows(job, Fraction(60))
    lane.next, lane.stats = 9, {'compose_seconds':0.}
    lane.shape_windows, lane.shape_bound = [], True
    lane.slot = lambda:2000
    lane.pump = SimpleNamespace(spec={'width':8,'height':4}, pitch=8,
            buffers=SimpleNamespace(upload=upload),
            driver=SimpleNamespace(synchronize=lambda: events.append('sync')),
            captions={'spans':[(9,11,'text')]},caption_memory={'text':123})
    parameters = {}
    lane.calls = (SimpleNamespace(set=parameters.__setitem__,run=lambda:snapshots.append(parameters.copy())),
                  SimpleNamespace(set=lambda *a:None,run=lambda:None))
    for _ in range(3):
        lane.submit_next()
    assert events == ['upload','sync']
    assert [args[5] for args in snapshots] == [123,123,0]
    assert all((args[0],args[1],args[2],args[14]) == (1000,1032,8,0) for args in snapshots)
    assert lane.next == 12


def test_last_lane_opens_on_a_real_picture_even_if_only_one_exists(raster, monkeypatch):
    from twobyteasr.exports import static_caption_cuda, export_acceleration
    job, graph, clips = raster
    plan = video_export.composed_stream_feeder(job).raster_plan[1]
    graph.update(duration_ms=1060, audio_mix=[dict(timeline_in_ms=0,timeline_out_ms=1060)])
    clips[:] = [dict(clips[0],timeline_out_ms=1015)]
    plan.update(frame_count=4, frame_clock={'requested_duration_seconds':.06})
    job.settings.encoder = 'h264_nvenc'
    job.export_context['caption_layers'] = True
    monkeypatch.setattr(static_caption_cuda,'capacity',lambda *args:4)
    monkeypatch.setattr(export_acceleration,'device_observation',lambda:{})
    monkeypatch.setattr('shutil.disk_usage',lambda path:SimpleNamespace(free=32*1024**3))
    spec = static_caption_cuda.plan(job,'ffmpeg',dict(bounds=(0,0,8,4),scenes=1,spans=[(0,4,'text')]))
    assert spec['count'] == 4 and spec['workers'] == 1
    assert spec['source_windows'][-1].first == 1 and len(spec['origins']) == 1


@pytest.mark.parametrize('cause', ['transition','crop','unknown','gap','overlap','key','rate','subtitle_fx',
                                   'recovery','vfr','profile'])
def test_unsupported_graph_stays_on_original_renderer(raster, cause, monkeypatch):
    job, graph, clips = raster
    if cause == 'transition':
        graph['clip_transitions'] = [{'media':'video'}]
    elif cause == 'gap':
        clips[1]['timeline_in_ms'] += 20
    elif cause == 'overlap':
        clips[1]['timeline_in_ms'] -= 20
    elif cause == 'rate':
        clips[1]['playback_rate'] = 1.5
    elif cause == 'recovery':
        job.export_context['damage_recovery'] = True
    elif cause == 'key':
        clips[0]['effects'] = dict(chromaKey={'enabled':True})
    elif cause in ('vfr','profile'):
        monkeypatch.setattr(native_frame_windows,'_stream_shape',
                            lambda *a,**k:(1920,1080,5,1,60,cause!='vfr',(1,1 if cause=='vfr' else 2,1,1)))
    else:
        clips[0]['effects'] = {cause:{}}
    with pytest.raises(cuda_effect_route.Unsupported):
        raster_windows(job, Fraction(60))


def test_original_range_starts_at_zero_in_prepared_pcm(raster, tmp_path):
    from twobyteasr.exports.parallel_audio_export import continuous_audio_command
    job, _, _ = raster
    command = continuous_audio_command('ffmpeg',job,tmp_path)['command']
    assert '-ss' not in command and command[command.index('-i')+1] == 'mixed.wav'
    job.composition_resolved = False
    assert '-ss' in continuous_audio_command('ffmpeg',job,tmp_path)['command']


def test_replaced_recording_stops_instead_of_mixing_with_previous_audio(raster,tmp_path):
    from twobyteasr.exports.parallel_video_export import SourceChanged
    (tmp_path/'长录像.mp4').write_bytes(b'changed')
    with pytest.raises(SourceChanged):
        raster_windows(raster[0], Fraction(60))


def test_mp4_box_index_equals_full_decode_for_bframes_and_nonzero_start(tmp_path):
    import av
    from tests.test_packet_index_20261223 import film
    from twobyteasr.exports.export_media import _mp4_table, _build_probe
    ffmpeg, path = film(tmp_path,'offset.mp4','-output_ts_offset','1.5')
    with av.open(str(path)) as mux:
        stream = mux.streams.video[0]
        table = _mp4_table(str(path), stream, stream.average_rate, None)
    assert table == _build_probe(ffmpeg,str(path),None).pts


@pytest.mark.parametrize('outcome', ['success','cancel','mix_error','replace','early_exit'])
def test_pcm_worker_finishes_whole_mix_or_stops_before_publication(monkeypatch,tmp_path,outcome):
    import threading
    from contextlib import ExitStack
    from twobyteasr.exports.parallel_video_export import SourceChanged
    source = tmp_path/'original.wav'
    source.write_bytes(b'original')
    audio = tmp_path/'mix.wav'
    job = RenderJob(str(source),'',str(tmp_path/'test.mp4'),RenderSettings(encoder='h264_nvenc'),
                    video_graph={'audio_mix':[{'source_path':str(source)}]},
                    export_context={'advanced_display':True,'caption_layers':True,
                                    'raw_video_input':dict(token='private',audio=True,width=8,height=8,fps=60)})
    feed = SimpleNamespace()
    monkeypatch.setitem(video_export._STREAMS,'private',feed)
    release, started, cancelled = (threading.Event() for _ in range(3))
    def mix(*args, **kwargs):
        assert kwargs['prepared_args'] == ['-map','sound']
        started.set()
        while not release.wait(.01):
            if kwargs['cancelled']():
                raise InterruptedError('cancel mix')
        if outcome == 'mix_error':
            raise ValueError('original mixer error')
        if outcome == 'replace':
            source.write_bytes(b'replaced file')
        audio.write_bytes(b'complete')
        return audio
    monkeypatch.setattr(video_export,'_audio_arguments',lambda *args: ['-map','sound'])
    monkeypatch.setattr(video_export,'_render_audio_track',mix)
    with ExitStack() as stack:
        target = video_export._prepare_pcm('ffmpeg', job, audio, stack, feed,
                                           cancelled=cancelled.is_set, progress=None)
        assert target==audio and started.wait(2) and not audio.exists()
        if outcome == 'cancel':
            cancelled.set()
            with pytest.raises(InterruptedError):
                video_export.wait_for_pcm(job)
        elif outcome != 'early_exit':
            release.set()
            if outcome == 'success':
                video_export.wait_for_pcm(job)
                assert audio.read_bytes()==b'complete'
            elif outcome == 'mix_error':
                with pytest.raises(ValueError,match='original mixer error'):
                    video_export.composed_input_args(job,[])
            else:
                with pytest.raises(SourceChanged):
                    video_export.wait_for_pcm(job)
    assert feed.pcm.done() and not any(t.name.startswith('raster-pcm') for t in threading.enumerate())
    if outcome == 'early_exit':
        with pytest.raises(InterruptedError):
            feed.pcm.result()


def test_transform_never_uploads_past_cut_and_waits_for_all_rows(monkeypatch):
    import threading
    from PySide6.QtGui import QImage
    from twobyteasr.exports.static_caption_raster import PaintedLayer
    events = []
    decoder = SimpleNamespace(close=lambda: events.append('decoder closed'))
    monkeypatch.setattr(video_export, 'SequentialExportDecoder', lambda *a,**k:decoder)
    pump = SimpleNamespace(buffers=SimpleNamespace(alloc=lambda size:123),
                            driver=SimpleNamespace(upload=lambda addr,data:events.append(('upload',int(data[0]))),
                                                   synchronize=lambda:events.append('sync')))
    lane = SimpleNamespace(pump=pump, last=6, halted=lambda:False)
    cut = SimpleNamespace(shape=(12,10),clip={},media=None,last=5)
    paint = PaintedLayer(lane,cut)
    requested = []
    def draw(read):
        canvas = QImage(12,10,QImage.Format.Format_ARGB32)
        canvas.fill(read.result())
        return canvas
    monkeypatch.setattr(paint,'_read',lambda frame:requested.append(frame) or frame)
    monkeypatch.setattr(paint,'_draw',draw)
    try:
        for frame in (3,4):
            assert paint.texture(frame) == (123,12,0,0)
    finally:
        paint.close()
    assert events == [('upload',3),'sync',('upload',4),'sync','decoder closed']
    assert requested == [3,4]
    assert not any(t.name.startswith('raster-transform') for t in threading.enumerate())


@pytest.mark.parametrize('encoder', ['h264_nvenc','auto','hevc_nvenc'])
def test_replaced_external_audio_after_successful_mix_blocks_fallback_and_publication(
        monkeypatch, tmp_path, encoder):
    from contextlib import ExitStack
    from twobyteasr.exports import export_validation, export_bitrate
    from twobyteasr.exports.parallel_video_export import SourceChanged
    video, wav, target = tmp_path/'source.mp4',tmp_path/'voice.wav',tmp_path/'film.mp4'
    video.write_bytes(b'video')
    wav.write_bytes(b'voice')
    target.write_bytes(b'previous')
    raw = dict(token='audio-swap',audio=True,width=8,height=8,fps=60)
    graph = dict(video_tracks=[{'clips':[{'asset_id':'a'}]}],
                 media_pool=[dict(asset_id='a',canonical_source=str(video))],
                 audio_mix=[dict(source_path=str(wav))])
    job = RenderJob(str(video),'',str(target),RenderSettings(encoder=encoder), overwrite_existing=True,
                    video_graph=graph, export_context={'advanced_display':True,'caption_layers':True,
                                                      'raw_video_input':raw})
    feed = SimpleNamespace()
    monkeypatch.setitem(video_export._STREAMS,raw['token'],feed)
    monkeypatch.setattr(video_export,'_audio_arguments',lambda *args:['-map','sound'])
    monkeypatch.setattr(video_export,'_render_audio_track',lambda *args,**kwargs: args[2])
    monkeypatch.setattr(export_validation,'completion_statistics',lambda *args:{})
    monkeypatch.setattr(export_bitrate,'target_comparison',lambda *args:{})
    with ExitStack() as resources:
        video_export._prepare_pcm('ffmpeg',job,tmp_path/'mix.wav',resources,feed,
                                  cancelled=None,progress=None)
        video_export.wait_for_pcm(job)
        assert set(feed.sources)=={str(video),str(wav)}
        other = tmp_path/'new.wav'
        other.write_bytes(b'other')
        other.replace(wav)
        with pytest.raises(SourceChanged):
            video_export.composed_input_args(job,[])
        staged = tmp_path/'partial.mp4'
        staged.write_bytes(b'new')
        with pytest.raises(SourceChanged):
            export_validation.publish_output(staged,target,job,{})
        assert target.read_bytes() == b'previous' and staged.exists()


@pytest.mark.parametrize('stage,source', [
    ('resolve','video'), ('resolve','audio'),
    ('preflight','video'), ('preflight','audio'),
    ('preflight','proxy_video'), ('preflight','proxy_audio'),
    ('planning','video'), ('planning','audio'),
    ('planning','proxy_video'), ('planning','proxy_audio'),
    ('pcm_args','audio'),
])
def test_raster_freezes_originals_before_resolution_and_copies_before_preflight(
        tmp_path, monkeypatch, stage, source):
    from twobyteasr.exports import timeline_media
    from twobyteasr.exports.parallel_video_export import SourceChanged
    files = dict(video=tmp_path/'v.mp4', audio=tmp_path/'a.wav',
                 proxy_video=tmp_path/'seek.mp4', proxy_audio=tmp_path/'seek.wav')
    for key in ('video', 'audio'):
        files[key].write_bytes(b'old')
    target = tmp_path/'film.mp4'
    target.write_bytes(b'previous')
    active = dict(timeline_in_ms=0,timeline_out_ms=1000,source_in_ms=0,source_out_ms=1000)
    graph = dict(video_tracks=[dict(id='V1', clips=[dict(id='one',asset_id='v', **active)])],
                 media_pool=[dict(asset_id='v',canonical_source=str(files['video']))],
                 audio_mix=[dict(source_path=str(files['audio']), **active),
                            dict(source_path=str(tmp_path/'unused.wav'),timeline_in_ms=3000,timeline_out_ms=4000)])
    # The synthetic bytes are only version markers. Declare the frame
    # clock so preflight never asks ffprobe to decode an invalid MP4.
    job = RenderJob(str(files['video']),'',str(target),RenderSettings(encoder='h264_nvenc',fps=30),
                    duration_seconds=1., video_graph=graph, overwrite_existing=True,
                    export_context=dict(advanced_display=True, caption_layers=True))
    seen = []
    def swap(phase):
        seen.append(phase)
        if stage == phase:
            other = tmp_path/'replacement'
            other.write_bytes(b'new')
            other.replace(files[source])
    def resolve(graph,*args,**kwargs):
        assert len(graph['audio_mix']) == 1
        for key in ('video','audio'):
            files['proxy_'+key].write_bytes(files[key].read_bytes())
        graph['media_pool'][0]['canonical_source'] = str(files['proxy_video'])
        graph['audio_mix'][0]['source_path'] = str(files['proxy_audio'])
        swap('resolve')
        return graph
    monkeypatch.setattr(timeline_media,'resolve_video_graph',resolve)
    monkeypatch.setattr(video_export,'identity_video_graph',lambda *args:False)
    monkeypatch.setattr(video_export,'preflight_video_job',lambda *a,**k: swap('preflight') or {})
    monkeypatch.setattr(video_export,'_composition_plan',lambda *a,**k: swap('planning') or {})
    monkeypatch.setattr(video_export,'_audio_arguments',lambda *a: swap('pcm_args') or ['-map','sound'])
    monkeypatch.setattr(video_export,'_render_audio_track',lambda *a,**k:pytest.fail('started stale mix'))
    with pytest.raises(SourceChanged):
        with video_export.prepared_video_job('ffmpeg',job,stream=True):
            pytest.fail('yielded a stale job')
    assert seen[-1] == stage
    assert target.read_bytes() == b'previous'
    assert not list(tmp_path.glob('.video-composition-*'))


@pytest.mark.parametrize('swap_at', ['resolve_audio','optimize_video','optimize_audio','after_original','after_proxy'])
def test_first_seekable_flv_resolution_checks_original_before_and_after_time_contract(
        tmp_path, monkeypatch, swap_at):
    from twobyteasr.exports import timeline_media
    from twobyteasr.exports.parallel_video_export import SourceChanged
    source, audio, proxy = tmp_path/'in.flv', tmp_path/'voice.wav', tmp_path/'copy.mp4'
    source.write_bytes(b'video')
    audio.write_bytes(b'voice')
    def swap(path):
        new = tmp_path/'replacement'
        new.write_bytes(b'other')
        new.replace(path)
    class Cache:
        def prepare_timeline_source(self, path, **kwargs):
            if path == str(audio) and swap_at == 'resolve_audio':
                swap(audio)
            return dict(path=path)
        def wait_optimized(self, path, **kwargs):
            proxy.write_bytes(source.read_bytes())
            if swap_at.startswith('optimize'):
                swap(source if swap_at == 'optimize_video' else audio)
            return str(proxy)
    span = dict(timeline_in_ms=0,timeline_out_ms=1000,source_in_ms=0,source_out_ms=1000)
    graph = dict(video_tracks=[dict(id='V1',clips=[dict(id='c',asset_id='v',**span)])],
                 media_pool=[dict(asset_id='v',canonical_source=str(source))],
                 audio_mix=[dict(source_path=str(audio),**span)])
    def first_resolution():
        return timeline_media.resolve_video_graph(graph,'ffmpeg',cache=Cache(),seekable=True)
    if not swap_at.startswith('after'):
        with pytest.raises(SourceChanged):
            first_resolution()
        return
    resolved = first_resolution()
    assert resolved['media_time_contract'] == timeline_media.TIME_CONTRACT
    assert resolved['media_pool'][0]['canonical_source'] == str(proxy)
    assert timeline_media.resolve_video_graph(resolved,'ffmpeg') is resolved
    swap(source if swap_at == 'after_original' else proxy)
    job = RenderJob(str(source),'',str(tmp_path/'out.mp4'),RenderSettings(),duration_seconds=1.,video_graph=resolved)
    monkeypatch.setattr(video_export,'preflight_video_job',lambda *a,**k: pytest.fail('stale preflight'))
    with pytest.raises(SourceChanged):
        with video_export.prepared_video_job('ffmpeg',job,stream=True):
            pytest.fail('stale resolution reused')
