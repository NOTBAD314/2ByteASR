"""CUDA input planes match the disk still timeline without waiting for the entire movie."""
import json
import threading
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest

from twobyteasr.exports.static_caption_cuda import StaticLane
from twobyteasr.exports.static_caption_stream import CaptionStream, paint_order
from twobyteasr.exports.static_caption_timeline import build_caption_timeline


@pytest.mark.parametrize('fps', [60, 30000/1001])
def test_same_pixels_seams_gaps_and_paint_order(tmp_path, fps):
    rows, layers = [], []
    for i, (left, top, start, end, alpha) in enumerate([
            (3, 4, 401, 659, 181), (2, 2, 0, 501, 133), (1, 5, 720, 1000, 255),
            (0, 1, 810, 901, 7), (0, 0, 1, 2, 255)]):
        path = tmp_path / f'caption-{i}.png'
        Image.new('RGBA', (7, 4), (42*i, 15, 208, alpha)).save(path)
        rows.append(dict(startMs=start, endMs=end))
        layers.append(dict(path=path, bounds=(left, top, left+7, top+4),
                           start=start/1000, end=end/1000))
    disk = build_caption_timeline(layers, tmp_path, fps=fps, duration=1)
    def prepare(order, stream):
        for i in order:
            stream.publish(i, layers[i])
    stream = CaptionStream(rows, fps, 1, 12, 10, prepare)
    stream.start(disk['entries'][-1][1], 2)
    try:
        allocations, plane, args = {}, {}, {}
        def allocate(n):
            allocations[n] = n
            return n
        driver = SimpleNamespace(upload=lambda p, data: plane.update({p: data}), synchronize=lambda: None)
        pump = SimpleNamespace(captions=stream.sparse, driver=driver,
                               buffers=SimpleNamespace(alloc=allocate, release=allocations.pop))
        lane = SimpleNamespace(pump=pump, halted=lambda: False, stats={},
                               calls=[SimpleNamespace(set=args.__setitem__)])
        StaticLane.prepare_assets(pump, lane.halted)
        assert not allocations
        for first, end, name in disk['entries']:
            with Image.open(tmp_path/name) as raster:
                expected = np.asarray(raster.convert('RGBA'))
            for index in range(first, end):
                actual = np.zeros_like(expected)
                pointer = StaticLane._png(lane, index)
                if pointer:
                    x, y, w, h = (args[i] for i in range(6,10))
                    actual[y:y+h, x:x+w] = plane[pointer]
                assert len(allocations) <= 1
                assert np.array_equal(actual, expected)
        stream.finish()
        stream.write_index(tmp_path, fps)
        index = json.loads((tmp_path/'caption-stream.json').read_text())
        assert index['layers'][0] == ['caption-0.png', [3, 4, 10, 8]]
        assert any(indices == [0, 1] for _, _, indices in index['spans'])
    finally:
        stream.close()


def test_both_lane_starts_before_future_cues_and_unsampled_validation():
    spans = [(10, 18, (0,)), (18, 50, (1,)), (50, 51, (2,)), (51, 56, (3,))]
    assert paint_order(5, spans, 100, 2) == [2, 3, 0, 1, 4]
    assert paint_order(5, spans, 100, 1) == [0, 1, 2, 3, 4]


def test_first_plane_without_waiting_and_late_failure_is_fatal():
    gate = threading.Event()
    def prepare(order, stream):
        stream.publish(order[0], None)
        assert gate.wait(3)
        raise RuntimeError('missing ink')
    stream = CaptionStream([dict(startMs=0, endMs=500), dict(startMs=500, endMs=1000)],
                           60, 1, 100, 100, prepare)
    stream.start(60, 1)
    try:
        assert stream.pixels((0,), lambda: False) is None
        assert not stream.future.done()
        with pytest.raises(InterruptedError):
            stream.pixels((1,), lambda: True)
        gate.set()
        with pytest.raises(RuntimeError, match='missing ink'):
            stream.finish()
        with pytest.raises(RuntimeError, match='missing ink'):
            stream.pixels((1,), lambda: False)
    finally:
        gate.set()
        stream.close()


@pytest.mark.parametrize('fail_late', [False, True])
def test_real_qt_rasters_through_stream_then_fallback(tmp_path, monkeypatch, fail_late):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.exports import static_caption_export, static_caption_cuda, static_caption_fallback, studio_render
    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia('fixture', duration_ms=1600, width=320, height=180),
        styles=[SubtitleStyle('g','Gradient',font_size=80)],
        cues=[StudioCue(f'id-{i}',i*100,(i+1)*100,f'Caption {i}',style_id='g') for i in range(16)])
    project.style_recipes['g'] = dict(name='Gradient',engine='remotion',motion={'mode':'none'},
        outline={'shadow':dict(enabled=True, opacity=.8, offset_x=5, offset_y=6, blur_radius=8)})
    job = studio_render.RenderJob('fixture','',str(tmp_path/'test.mp4'),
         studio_render.RenderSettings(encoder='h264_nvenc', width=320, height=180, fps=30, audio_codec='none'),
         duration_seconds=1.6, composition_resolved=True, export_context={'raw_video_input': {'width':320}},
         completion_metadata={'_receipt_active':True})
    monkeypatch.setattr(studio_render,'select_encoder', lambda *_: 'h264_nvenc')
    observed = []
    def attempt(job, ffmpeg, sparse, *args):
        stream = sparse['stream']
        stream.start(48, 2)
        for i in (0, 8):
            rect, pixels = stream.pixels((i,),lambda:False)
            assert pixels[:,:,3].max() > 0
            observed.append((rect,pixels))
        return None
    def fallback(job, ffmpeg, sparse, *args):
        assert len(observed) == 2
        assert len(sparse['spans']) == 16
        left,top,*_ = sparse['bounds']
        for i, ((x,y,w,h), data) in zip((0,8),observed):
            with Image.open(sparse['spans'][i][2]) as image:
                assert np.array_equal(np.asarray(image)[y-top:y-top+h, x-left:x-left+w],data)
        return 'fallback'
    monkeypatch.setattr(static_caption_cuda,'attempt',attempt)
    monkeypatch.setattr(static_caption_fallback,'attempt',fallback)
    if fail_late:
        from pathlib import Path
        from PySide6.QtGui import QImage
        from twobyteasr.rendering import advanced_live_renderer
        project.cues[-1].text = 'Uncached final glyph'
        original = advanced_live_renderer.render_live_snapshot
        def missing(snapshot, **kwargs):
            if snapshot.cue_id != 'id-15':
                return original(snapshot, **kwargs)
            empty = QImage(320,180,QImage.Format_ARGB32_Premultiplied)
            empty.fill(0)
            return empty
        monkeypatch.setattr(advanced_live_renderer,'render_live_snapshot',missing)
        job.overwrite_existing = True
        Path(job.output_path).write_bytes(b'previous movie')
        with pytest.raises(RuntimeError, match='id-15.*unexpected_empty_raster'):
            static_caption_export.render_static_graph(project,'ffmpeg',job)
        assert Path(job.output_path).read_bytes() == b'previous movie'
        assert len(observed) == 2
        assert not any(t.name.startswith(('caption-stream','caption-raster')) for t in threading.enumerate())
        return
    assert static_caption_export.render_static_graph(project,'ffmpeg',job) == 'fallback'
    assert job.completion_metadata['caption_assets']['static']['total'] == 16
    assert app is not None


def test_encoder_progress_counts_only_muxed_packets_and_keeps_frame_zero(monkeypatch):
    import av
    import queue
    import time
    from twobyteasr.exports import cuda_driver
    from twobyteasr.exports.cuda_effect_route import Lane
    lane = object.__new__(Lane)
    lane.pump = SimpleNamespace(spec=dict(width=4,height=4,sparse={'stream':True}),pitch=4,driver=SimpleNamespace(owned=False))
    lane.first = 0
    lane.lent, lane.lock = 0, threading.Lock()
    lane.failure = []
    lane.decoder = SimpleNamespace(stream=SimpleNamespace(codec_context=None))
    lane.stats = dict(encode_seconds=0.)
    lane.ready = queue.Queue()
    for item in [(0, 100), (1, 200), None]:
        lane.ready.put(item)
    events = []
    def encode(frame):
        if frame is None:
            return [SimpleNamespace(pts=1)]
        events.append(('submit',frame.pts))
        return [] if frame.pts == 0 else [SimpleNamespace(pts=0)]
    monkeypatch.setattr(av.video.frame,'CudaContext',lambda *_:None)
    monkeypatch.setattr(av,'VideoFrame',SimpleNamespace(from_dlpack=lambda *a,**k: SimpleNamespace()))
    monkeypatch.setattr(cuda_driver,'device_capsule',lambda *_:None)
    monkeypatch.setattr(cuda_driver,'share_frames_context',lambda *_, own:None)
    mux = SimpleNamespace(mux=lambda p:events.append(('mux',p.pts)))
    video = SimpleNamespace(encode=encode,codec_context=None)
    counter = SimpleNamespace(add=lambda:events.append('progress'))
    job = SimpleNamespace(completion_metadata=dict(started_monotonic=time.monotonic()))
    lane._encode(job, (mux,video), None,lambda:False,counter)
    assert not lane.failure
    assert events == [('submit',0),('submit',1),('mux',0),'progress',('mux',1),'progress']
    assert lane.stats['frame_zero_packet_seconds'] >= lane.stats['frame_zero_submitted_seconds']


def test_consumer_cancel_releases_unfinished_pcm_without_destroying_fallback(monkeypatch):
    from concurrent.futures import Future
    from twobyteasr.exports import video_export
    future = Future()
    feed = SimpleNamespace(pcm=future)
    monkeypatch.setattr(video_export, 'composed_stream_feeder', lambda _: feed)
    with pytest.raises(InterruptedError):
        video_export.wait_for_pcm(None, cancelled=lambda: True)
    assert not future.done()
    future.set_exception(OSError('mix failed'))
    with pytest.raises(OSError, match='mix failed'):
        video_export.wait_for_pcm(None)


def test_close_joins_waiting_producer_and_wakes_blocked_consumer():
    from concurrent.futures import ThreadPoolExecutor
    entered = threading.Event()
    def producer(order, stream):
        assert stream.stop.wait(3)
    stream = CaptionStream([dict(startMs=0, endMs=500)],60,1,100,100,producer)
    stream.start(60, 1)
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(stream.pixels, (0,), entered.set)
        try:
            assert entered.wait(2)
        finally:
            stream.close()
        with pytest.raises(InterruptedError):
            waiting.result(timeout=2)
    assert stream.future.done() and not any(t.name.startswith('caption-stream') for t in threading.enumerate())


def test_nonunit_source_clocks_and_output_caption_grid_at_lane_boundaries(tmp_path, monkeypatch):
    from fractions import Fraction
    from twobyteasr.exports import native_frame_windows, static_caption_raster
    from twobyteasr.exports.cut_frames import GUARD, HALF, on_grid
    from twobyteasr.exports.export_media import MediaIndex
    from twobyteasr.exports.static_caption_stream import frame_spans
    path = tmp_path/'video.mp4'
    path.touch()
    media = MediaIndex(str(path),Fraction(21,1000),Fraction(1,1000),
                       tuple(21+round(i*1000/60) for i in range(180)), Fraction(60),'{}',0.)
    monkeypatch.setattr(static_caption_raster,'_fixed_disk',lambda *_:True)
    monkeypatch.setattr(native_frame_windows,'_stream_shape',
                        lambda *a,**kw:(640,360,3,1,Fraction(60),True,(1,1,1,1)))
    rate = Fraction(str(60000/1001))
    clips = [dict(id=str(i),track_id='V1',asset_id='a',timeline_in_ms=a,timeline_out_ms=b,source_in_ms=start,
                  source_out_ms=start+round((b-a)*speed),playback_rate=speed,transform={})
             for i,(a,b,start,speed) in enumerate([
                 (1000,1491,100,.5),(1491,1830,500,2),(1860,2006,200,.75),(2006,2990,750,1.25)])]
    plan = dict(start=1,frame_count=120,fps=rate,frame_clock=dict(frame_range=[0,120],
        requested_start_seconds=1,duration_seconds=float(120/rate)),clips=clips,
        assets={'a':dict(canonical_source=str(path))},indexes={str(path):media})
    graph = dict(video_tracks=[dict(id='V1',clips=clips)])
    cuts = static_caption_raster._indexed_windows(plan,graph,(640,360),rate)
    spans = list(frame_spans([dict(startMs=815,endMs=1150)],float(rate),float(120/rate)))
    assert spans == [(49,69,(0,))]
    assert any(c.black for c in cuts)
    for i in range(120):
        cut, = [c for c in cuts if c.first <= i < c.last]
        ms = 1000 + 1000*i/rate
        # A cut less than half a millisecond behind the start of a frame is on that frame.
        active = [c for c in clips if c['timeline_in_ms'] <= ms + Fraction(1,2) < c['timeline_out_ms']]
        assert cut.black == (not active)
        if active:
            c, = active
            begin = on_grid(Fraction(c['timeline_in_ms'],1000),rate)
            expected = Fraction(c['source_in_ms'],1000)+(max(ms/1000,begin)-begin)*Fraction(str(c['playback_rate']))+HALF+GUARD
            assert cut.source(i) == expected
            assert cut.stamp(i) == max(p*media.time_base-media.origin for p in media.pts
                                       if p*media.time_base-media.origin <= expected)
