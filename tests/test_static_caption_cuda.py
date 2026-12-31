"""Static PNG timing, eligibility, encoder parity and GPU recovery."""
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from twobyteasr.exports import static_caption_cuda as cuda
from twobyteasr.exports import gpu_caption_layers, parallel_video_export
from twobyteasr.exports.cuda_effect_route import encoder_options
from twobyteasr.exports.static_caption_timeline import build_caption_timeline
from twobyteasr.exports.static_caption_contract import shared_static_recipe
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


def test_shadow_is_static_and_only_soft_shadow_requires_the_advanced_renderer():
    from twobyteasr.caption_style.style_recipe import route_recipe
    shadow = dict(enabled=True, opacity=.8, offset_x=5, offset_y=6, blur_radius=8)
    recipe = dict(name='柔影', motion={'mode': 'none'}, outline={'shadow': shadow})
    assert 'soft glyph shadow' in str(route_recipe(recipe).reasons)
    assert shared_static_recipe(recipe)
    shadow['blur_radius'] = 0
    assert route_recipe(recipe).engine == 'remotion'
    shadow['opacity'] = 1
    assert route_recipe(recipe).engine == 'native'
    shadow['blur_radius'] = 8
    assert route_recipe(recipe).engine == 'remotion'
    assert not shared_static_recipe(dict(recipe, webTheme={'html': '<div/>'}))
    assert not shared_static_recipe(dict(recipe, motion={'preset': 'blur_reveal'}))


def test_png_is_never_uploaded_in_gaps_and_held_across_seam(tmp_path):
    folder = tmp_path / '实测,逗号'
    folder.mkdir()
    png = folder / 'caption-0.png'
    Image.new('RGBA', (5, 3), (10, 20, 30, 129)).save(png)
    box = (101, 23, 106, 26)
    sparse = build_caption_timeline([dict(path=png, bounds=box, start=a, end=b)
                                     for a, b in ((.001, .1), (.491, .527), (.70, .75))],
                                    folder, fps=60, duration=1)
    calls = []
    def upload(data):
        calls.append(data[0,0].tolist())
        return 123
    def sync():
        assert len(pump.caption_memory) == 1
        calls.append('ready')
    pump = SimpleNamespace(captions=sparse, buffers=SimpleNamespace(upload=upload),
                           driver=SimpleNamespace(synchronize=sync), caption_memory={})
    cuda.StaticLane.prepare_assets(pump, lambda: False)
    on = [i for i in range(60) if cuda.StaticLane._png(SimpleNamespace(pump=pump), i)]
    assert on == [1,2,3,4,5,30,31,42,43,44]
    assert calls == [[10,20,30,129], 'ready']


def test_auto_and_explicit_lanes_respect_both_memory_budgets():
    gib = 1024**3
    device = dict(free_vram_bytes=8*gib, encoder_percent=0, decoder_percent=0, gpu_percent=0)
    def count(requested=0, available=8*gib, **changes):
        return cuda.capacity(36000, 1920*1080, 300*1024**2, requested, dict(device, **changes), available)
    assert count() == count(4) == 4
    assert count(4, available=2*gib) == 2
    assert count(4, available=3*gib) == 4
    assert count(4, free_vram_bytes=2*gib) == 2
    assert count(4, encoder_percent=90) == 1
    assert count(1) == 1
    with pytest.raises(cuda.Unsupported, match='memory'):
        count(free_vram_bytes=gib)
    with pytest.raises(cuda.Unsupported, match='memory'):
        count(available=gib*9//10)


@pytest.fixture
def job(tmp_path):
    source = tmp_path/'中文,输入.mp4'
    source.touch()
    return RenderJob(str(source), '', str(tmp_path/'成片,输出.mp4'),
                     RenderSettings(encoder='h264_nvenc', quality_mode='cq', quality=20,
                                    width=1920, height=1080, fps=60, preset='p4'),
                     duration_seconds=60, export_context={'caption_layers': True})


@pytest.mark.parametrize('change', ['vfr', 'offset', 'dimensions', 'rate', 'range', 'mixed', 'animated'])
def test_unproven_sources_do_not_use_the_card(job, monkeypatch, change):
    from twobyteasr.exports import native_frame_windows
    monkeypatch.setattr(native_frame_windows, '_stream_shape',
                        lambda *a, **kw: (1920,1080,Fraction(60),1,Fraction(60),change!='vfr',(1,1,2,2)))
    if change=='offset':
        job.start_seconds = -.002
        job.duration_seconds = 10
    if change=='dimensions':
        job.settings.width = 1280
    if change=='rate':
        job.settings.fps = 30
    if change=='range':
        job.duration_seconds = 61
    if change=='mixed':
        job.export_context['raw_video_input'] = {'width':1920}
    if change=='animated':
        job.export_context['effect_stream'] = {'active':True}
    with pytest.raises(cuda.Unsupported):
        cuda.plan(job, 'ffmpeg', dict(spans=[(0,60,'unused')], scenes=1))


def attempt(job, cancelled=None):
    return cuda.attempt(job, 'ffmpeg', {}, 'h264_nvenc', 1920, 1080, 60, 60, None, cancelled, None)


def test_session_failure_retries_original_job_and_preserves_preset(job, monkeypatch):
    monkeypatch.setattr(cuda, 'plan', lambda *a: dict(workers=2))
    def fail(binary, ready, **kwargs):
        assert encoder_options(ready) == dict(rc='vbr', cq='20', b='0', preset='p4', profile='high')
        raise RuntimeError('NVENC unavailable')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', fail)
    assert attempt(job) is None
    assert job.completion_metadata['parallel_segments']==1
    assert 'static_cuda' not in job.export_context
    assert job.settings.profile == ''
    assert '原路线' in gpu_caption_layers.route_text(job.completion_metadata['caption_route'])


def test_cancel_never_starts_the_fallback(job, monkeypatch):
    monkeypatch.setattr(cuda, 'plan', lambda *a: dict(workers=2))
    def cancelled(*args, **kwargs):
        raise InterruptedError('cancelled')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', cancelled)
    with pytest.raises(InterruptedError):
        attempt(job)
    assert not Path(job.output_path).exists()


def test_receipt_has_gpu_session_count_or_resource_reason():
    text = gpu_caption_layers.route_text
    assert 'CUDA，2 路' in text(dict(route='card', static=True, segments=2))
    assert '显存' in text(dict(route='cpu', reason='memory'))


@pytest.mark.parametrize('rate,index', [(Fraction(60),2102), (Fraction(30),1051),
                                        (Fraction(30000,1001),1051), (Fraction(60000,1001),2102)])
def test_recover_millisecond_cut(rate, index):
    shape = (1920,1080,62336/rate,1,rate,True,(1,1,2,2))
    saved = Fraction(round(index*1000/rate),1000)
    origin, count = cuda.aligned_clock(shape,1920,1080,rate,saved, Fraction(100,1)/rate)
    assert origin == index/rate
    assert count == 100


def test_tail_clamped_to_real_frames_and_clock_reason_logged(monkeypatch):
    from twobyteasr.exports import export_run_log
    events = []
    monkeypatch.setattr(export_run_log, 'note_export', lambda name, data: events.append((name,data)))
    shape = (1920,1080,Fraction(62336,60),1,Fraction(60),True,(1,1,2,2))
    def clock(ms):
        return cuda.aligned_clock(shape,1920,1080,Fraction(60),Fraction(35033,1000),Fraction(ms,1000))
    assert clock(1003900) == clock(1003901) == (Fraction(2102,60),60234)
    with pytest.raises(cuda.Unsupported, match='end'):
        clock(1003902)
    name, data = events.pop()
    assert name == 'static_cuda_clock'
    assert data['condition'] == 'end' and data['start_plus_offset'] == '35033/1000'
    assert data.keys() >= {'shape','rate','duration','width','height'}


def test_empty_decoder_does_not_wait_for_a_second_eof():
    from twobyteasr.exports.cuda_effect_route import _Decoder
    decoder = _Decoder.__new__(_Decoder)
    decoder.cancelled = decoder.current = decoder.future = None
    decoder.origin = 0
    decoder.eof = False
    decoder.error = None
    values = iter([None])
    decoder.queue = SimpleNamespace(get=lambda **kwargs: next(values))
    with pytest.raises(ValueError):
        decoder.at(Fraction(0))


def test_input_change_is_not_retried(job, monkeypatch):
    monkeypatch.setattr(cuda, 'plan', lambda *a: dict(workers=2))
    def changed(*args, **kwargs):
        raise parallel_video_export.SourceChanged('changed')
    monkeypatch.setattr(parallel_video_export, 'render_parallel_native', changed)
    with pytest.raises(parallel_video_export.SourceChanged):
        attempt(job)


def test_cut_uses_global_grid_in_each_lane(job, monkeypatch):
    from twobyteasr.exports import native_frame_windows, export_acceleration
    import shutil
    monkeypatch.setattr(shutil, 'disk_usage', lambda path: SimpleNamespace(free=100*1024**3))
    import psutil
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=16*1024**3))  # not this computer's
    monkeypatch.setattr(export_acceleration, 'device_observation', lambda: dict(
        free_vram_bytes=8*1024**3, gpu_percent=0, encoder_percent=0, decoder_percent=0))
    monkeypatch.setattr(native_frame_windows, '_stream_shape', lambda *a, **k:
                        (1920,1080,Fraction(62336,60),0,Fraction(60),True,(0,2,2,2)))
    clips = [dict(asset_id='v', timeline_in_ms=a, timeline_out_ms=b, source_in_ms=a+d,
                  source_out_ms=b+d) for a,b,d in [(0,20333,35033),(20333,41500,37033),(41500,60000,0)]]
    job.direct_video_graph = dict(video_tracks=[dict(id="V1",clips=clips)], audio_mix=[],
                                  media_pool=[dict(asset_id='v', canonical_source=job.media_path)])
    def plan():
        return cuda.plan(job, __file__, dict(spans=[(1,2,'a')], scenes=1, bounds=(1,2,3,4)))
    assert plan()['origins'] == [(0,Fraction(2102,60)),(1220,Fraction(2221,60)),(2490,0)]
    clips[1]['timeline_in_ms'] += 1
    with pytest.raises(cuda.Unsupported, match='cut'):
        plan()


def test_static_ffmpeg_converts_only_the_sparse_layer_and_sampled_preview(job,tmp_path):
    from twobyteasr.exports.static_caption_ffmpeg import arguments
    job.export_context.update(_native_count=3600, static_ffmpeg=dict(
        width=1920,height=1088,signature=(1,1,2,2),
        cuts=[SimpleNamespace(first=0,last=3600,path=job.media_path,source=0,origin=0,ahead=Fraction(1,25000),
                              stamp=lambda i: Fraction(2), grid=SimpleNamespace(mux=2,scale=60000),
                              shape=(1920,1080,60,1,Fraction(30)))],
        sparse=dict(path=tmp_path/'captions.ffconcat', bounds=(13,17,61,40),sparse=True)))
    args = arguments(job)
    graph = args[args.index('-filter_complex')+1]
    assert 'overlay_cuda=x=26:y=34' in graph and 'hwdownload' not in graph
    assert 'setsar=1' in graph and 'round=up' in graph
    assert 'hwupload' in graph and '-hwaccel_output_format' in args
    job.preview_url = 'preview'
    graph = arguments(job)[args.index('-filter_complex')+1]
    assert graph.index('fps=2:') < graph.index('hwdownload') < graph.index('min(960,iw)')


def test_hidden_export_skips_observer(job):
    from twobyteasr.exports.export_preview import preview_enabled
    class Page:
        _export_preview_visible = False
        def observe(self, *args):
            pass
    page = Page()
    job.preview_callback = page.observe
    assert not preview_enabled(job)
    page._export_preview_visible = True
    assert preview_enabled(job)

def test_recording_with_over_100k_b_frames_nonzero_edit_and_jitter(tmp_path):
    import struct
    from twobyteasr.exports.mp4_frame_clock import sample_grid, regular_video_samples
    from twobyteasr.exports.static_caption_clock import Presentation
    def box(kind, payload):
        return struct.pack('>I4s', len(payload)+8, kind) + payload
    n = 115440
    edit = box(b'elst', struct.pack('>IIIIhhIIhh', 0,2,2000,0xffffffff,1,0,1924000,2000,1,0))
    times = box(b'stts', struct.pack('>IIIIIIII', 0,3,100,1000,1,998,n-101,1000))
    offsets = box(b'ctts', struct.pack('>II',0,n)+struct.pack('>IIII',1,3000,1,1000)*(n//2))
    mp4 = tmp_path/'record.mp4'
    header = box(b'mdhd', struct.pack('>IIII',0,0,0,60000))+box(b'hdlr', bytes(8)+b'vide')
    table = box(b'minf', box(b'stbl',times+offsets))
    mp4.write_bytes(box(b'moov',box(b'trak',box(b'edts',edit)+box(b'mdia',header+table))))
    rate = Fraction('60.00000116706317')
    size = mp4.stat().st_size
    assert not regular_video_samples(mp4,size,rate,n)
    grid = Presentation(*sample_grid(mp4,size,rate,n,recording=True),Fraction(2),Fraction(2))
    assert grid.stamp(n-1) == Fraction((n-1)*1000-2,60000)
    assert grid.on_screen(Fraction(1800935,1000),Fraction(1,25000),Fraction(60),1) == 108056
    assert sample_grid(mp4,size,rate,n+1,recording=True) is None


def test_subframe_cut_to_end_preserves_output_count(job, monkeypatch):
    from twobyteasr.exports import native_frame_windows
    from twobyteasr.exports.static_caption_clock import Presentation, windows
    import numpy as np
    grid = Presentation(60000,np.arange(60)*1000,Fraction(2),Fraction(2))
    shape = (1920,1080,Fraction(1),1,Fraction('60.000001'),True,(1,1,2,2),grid)
    monkeypatch.setattr(native_frame_windows,'_stream_shape',lambda *a,**k: shape)
    job.start_seconds = .010
    job.duration_seconds = .990
    cut, = windows(job,__file__,Fraction(60))
    assert (cut.first,cut.last,cut.source)==(0,60,1)
    assert cut.stamp(59)==cut.stamp(58)==Fraction(59,60)
    job.start_seconds = 0
    job.duration_seconds = 1.007
    cut, = windows(job,__file__,Fraction(60))
    assert cut.last == 61
    job.duration_seconds = 1.1
    with pytest.raises(cuda.Unsupported,match='end'):
        windows(job,__file__,Fraction(60))


def test_multisource_grid_and_ffmpeg_pts(job,tmp_path,monkeypatch):
    import numpy as np
    from twobyteasr.exports import native_frame_windows, static_caption_ffmpeg
    from twobyteasr.exports.static_caption_clock import Presentation, windows
    second = tmp_path/'second.mp4'
    second.touch()
    def probe(path,*args,**kw):
        assert kw['recording']
        start = Fraction(2 if path == job.media_path else 1)
        grid = Presentation(60000,np.arange(600)*1000,start,start)
        return 1920,1080,Fraction(10),1,Fraction(60),True,(1,1,2,2),grid
    monkeypatch.setattr(native_frame_windows,'_stream_shape',probe)
    job.duration_seconds = 4
    clips = [dict(asset_id=k,timeline_in_ms=a,timeline_out_ms=b,source_in_ms=c,source_out_ms=c+b-a)
             for k,a,b,c in [('a',0,2037,5007),('b',2037,4000,47)]]
    job.direct_video_graph = dict(video_tracks=[dict(id='V1',clips=clips)],audio_mix=[],
        media_pool=[dict(asset_id='a',canonical_source=job.media_path),dict(asset_id='b',canonical_source=str(second))])
    cuts = windows(job,__file__,Fraction(60))
    assert [(c.first,c.last,c.source) for c in cuts] == [(0,123,300),(123,240,3)]
    job.export_context.update(_native_count=240,static_ffmpeg=dict(cuts=cuts,width=1920,height=1088,
        signature=(1,1,2,2),sparse=dict(path=tmp_path/'c.ffconcat',bounds=(10,10,100,100),sparse=True)))
    args = static_caption_ffmpeg.arguments(job)
    graph = args[args.index('-filter_complex')+1]
    assert args.count('-hwaccel') == 2 and args.count('-init_hw_device') == 1
    assert 'trim=start_pts=420000' in graph and 'trim=start_pts=63000' in graph
    assert 'concat=n=2' in graph and graph.count('overlay_cuda')==1 and 'hwdownload' not in graph


def test_clock_diagnostics_are_distinct():
    codes = ('stream','dimensions','rate','vfr','range','end','surface','subframe')
    assert len({gpu_caption_layers.route_text(dict(route='cpu',reason=c)) for c in codes})==len(codes)


def test_audio_lead_repeats_first_sample_without_moving_caption_timeline(job, monkeypatch):
    import numpy as np
    from twobyteasr.exports import native_frame_windows
    from twobyteasr.exports.static_caption_clock import Presentation, windows
    grid = Presentation(60000,np.arange(720)*1000,Fraction(2),Fraction(1978667,1000000))
    shape = (1920,1080,Fraction(12),1,Fraction(60),True,(1,1,2,2),grid)
    monkeypatch.setattr(native_frame_windows,'_stream_shape',lambda *a,**k: shape)
    job.duration_seconds = 12
    cut, = windows(job,__file__,Fraction(60))
    assert cut.lead == 1 and cut.last == 720
    assert cut.stamp(0) == cut.stamp(1) == grid.delay
    assert cut.stamp(2) == grid.delay + Fraction(1,60)
    assert cut.stamp(719) == grid.delay + Fraction(718,60)
