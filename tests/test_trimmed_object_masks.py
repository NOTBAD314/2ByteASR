"""Trimmed, non-zero-origin FLV, queued UI commands, and old silent cutout lanes."""
from dataclasses import replace
from fractions import Fraction
import os
from pathlib import Path

import av
import numpy as np
import pytest

from twobyteasr.media import smart_object_mask as som, sam2_engine
from twobyteasr.timeline.object_masks import ObjectMask, Shape, EFFECT_KEY
from .test_w2e_object_mask_and_tracking import await_gui, Sequence, moving_scene
from .test_sam2_object_masks import stand_in

LOW, ANCHOR, HIGH = 2123, 2900, 22123


@pytest.fixture
def flv(tmp_path):
    path = tmp_path / 'trimmed.flv'
    with av.open(str(path), 'w') as mux:
        video = mux.add_stream('libx264', rate=10)
        video.width, video.height, video.pix_fmt = 96, 64, 'yuv420p'
        video.options = {'g': '120', 'sc_threshold': '0', 'bf': '2'}
        rgb = np.zeros((64, 96, 3), 'uint8')
        rgb[14:50, 20:55] = (200, 60, 70)
        for i in range(250):
            rgb[:3, 0] = i
            frame = av.VideoFrame.from_ndarray(rgb, format='rgb24')
            frame.pts, frame.time_base = i+50, Fraction(1, 10)
            mux.mux(video.encode(frame))
        mux.mux(video.encode())
    return path


def test_flv_clipped_forward_reverse_read_once_per_long_gop(flv, monkeypatch):
    with av.open(str(flv)) as mux:
        assert mux.start_time > 0
        origin = mux.start_time
        frames = [(round(float(f.time)*1000-origin/1000), f.key_frame) for f in mux.decode(video=0)]
    assert len(frames) == 250 and sum(k for _,k in frames) <= 3
    source = som.VideoFrames(flv)
    stamps = [ms for ms,_ in frames if LOW <= ms < HIGH]
    anchor = source.at(ANCHOR+17).ms
    calls = []
    decode = source._decode
    def counted(*a, **kw):
        calls.append(kw.get('seek_ms'))
        yield from decode(*a, **kw)
    monkeypatch.setattr(source, '_decode', counted)
    for sign in (1, -1):
        actual = [f.ms for f in source.walk(anchor, sign, LOW, HIGH, lambda: False)]
        assert actual == [ms for ms in stamps[::sign] if (ms-anchor)*sign > 0]
    calls.clear()
    assert [f.ms for f in source.walk(HIGH, -1, LOW, HIGH, lambda:False)] == stamps[::-1]
    assert len(calls) <= 3
    # Force lossless spill on a long GOP and compare its colours and PTS with
    # sequential decode, including B frames. Normal production budget is larger.
    monkeypatch.setattr(som, 'REVERSE_BUFFER_BYTES', 1)
    expected = {f.ms:f.rgb for f in source.walk(4000,1,4001,4901,lambda:False)}
    actual = list(source.walk(4901,-1,4001,4901,lambda:False,lazy=True))
    assert [f.ms for f in actual] == list(reversed(expected))
    for f in actual:
        np.testing.assert_array_equal(f.rgb, expected[f.ms])


def test_model_can_recover_after_one_rejected_frame_without_writing_it(stand_in, monkeypatch):
    engine = stand_in()
    original = engine.next
    calls = []
    def flicker(rgb, **kw):
        alpha, present = original(rgb, **kw)
        calls.append(1)
        return alpha, len(calls) != 2
    monkeypatch.setattr(engine, 'next', flicker)
    mask = ObjectMask.new(320, Shape.bitmap(moving_scene(4)[1].astype('uint8')*255))
    result = som.propagate(Sequence(), 320, mask, 'forward', 0, 800)
    assert not result.lost and not result.stops
    assert [k.ms for k in result.keys] == [400,560,640,720]


def test_old_cutout_only_drops_untouched_empty_auto_link():
    from .test_multi_audio_tracks import _project_with
    from twobyteasr.projects.studio_project import AudioTrack, AVTrackGroup, SubtitleProject
    from twobyteasr.timeline.object_masks import extract_command
    p = _project_with([dict(ordinal=0, default=True), dict(ordinal=1)])
    base = p.video_tracks[0]
    clip = base.clips[0]
    mask = ObjectMask.new(500, Shape.box('rect', (.1,.2,.6,.7)))
    clip.effects[EFFECT_KEY] = [mask.to_dict()]
    lanes = [(a.id, [c.id for c in a.clips]) for a in p.audio_tracks]
    cmd, track_id, _ = extract_command(p, base.id, clip.id, mask.id)
    def check():
        p.validate()
        assert [(a.id, [c.id for c in a.clips]) for a in p.audio_tracks] == lanes
        assert all(g.video_track_id != track_id for g in p.av_track_groups)
    cmd.redo(); check()
    assert track_id == 'V2'
    cmd.undo(); check()
    cmd.redo(); check()
    from copy import deepcopy
    from dataclasses import asdict
    raw = p.to_dict()
    raw['audio_tracks'].append(asdict(AudioTrack('A9','A9', linked_video_track_id=track_id)))
    raw['av_track_groups'].append(asdict(AVTrackGroup('av-v2-a9', track_id, 'A9')))
    loaded = SubtitleProject.from_dict(deepcopy(raw))
    assert not any(a.id=='A9' for a in loaded.audio_tracks)
    for field,val in [('linked', False), ('name', '保留我的音轨'), ('muted', True)]:
        keep = deepcopy(raw)
        row = next(g for g in keep['av_track_groups'] if g['audio_track_id']=='A9') if field=='linked' else next(a for a in keep['audio_tracks'] if a['id']=='A9')
        row[field]=val
        assert any(a.id=='A9' for a in SubtitleProject.from_dict(keep).audio_tracks)


def test_trimmed_flv_panel_can_continue_on_pending_frame(flv, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    app = QApplication.instance() or QApplication([])
    p = SubtitleProject(media=StudioMedia(str(flv), flv.name, 25000, 'trim', width=96,height=64),
                        cues=[StudioCue('cue', 0, 25000, '裁切追踪')])
    p.validate()
    clip = p.video_tracks[0].clips[0]
    clip.source_in_ms,clip.source_out_ms = LOW,HIGH
    clip.timeline_in_ms,clip.timeline_out_ms = 0,HIGH-LOW
    seed = Shape.box('rect', (20/96,14/64,55/96,50/64))
    mask = ObjectMask.new(ANCHOR,seed,ANCHOR+100)
    clip.effects[EFFECT_KEY] = [mask.to_dict()]
    p.media_pool[0].video_metadata.update(has_video=True,width=96,height=64,fps=10)
    path = save_project(p, tmp_path/'trim.2byteproj')
    cap = os.getenv('MASK_TRIM_CAPTURE')
    if not cap:
        monkeypatch.setattr(MpvCanvas, 'load', lambda *a,**kw: None)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, '_generate_waveform', lambda *a,**kw:None)
    # A deterministic model following a stationary subject. The real decoder,
    # controller, workers, event loop and history all stay active.
    class Model:
        def seed(self, rgb, alpha): self.alpha = alpha
        def next(self, rgb): return self.alpha, True
        def end(self): pass
    from contextlib import nullcontext
    if model_path := os.getenv('MASK_TRIM_SAM'):
        import sys
        worker = Path(__file__).resolve().parents[1] / 'scripts' / 'sam2_mask_worker.py'
        monkeypatch.setattr(sam2_engine, 'model_path', lambda:Path(model_path))
        monkeypatch.setattr(sam2_engine, 'worker_script', lambda:worker)
        monkeypatch.setattr(sam2_engine, 'runtime_python', lambda:sys.executable)
        assert sam2_engine.warm()
    else:
        m = Model()
        monkeypatch.setattr(sam2_engine, 'shared', lambda:m)
        monkeypatch.setattr(sam2_engine, 'lease', lambda **_:nullcontext())
    def wait_track(done):
        # Return the GIL between Qt event turns so the real Python decoder and
        # IPC reader run as they do under the application's normal event loop.
        import time
        deadline = time.monotonic() + (40 if model_path else 16)
        while time.monotonic() < deadline:
            app.processEvents()
            if done():
                return
            time.sleep(.012)
        assert done(), (c.panel.status.text(), c._track_latest and c._track_latest[3])
    try:
        page.resize(1520,920); page.show()
        ready = []
        page.open_project(path,on_ready=lambda:ready.append(True))
        await_gui(lambda:ready and page.object_mask_button.isVisible(),seconds=15)
        page.object_mask_button.click()
        c = page.video.object_masks
        page._seek((ANCHOR-LOW)/1000)
        c.refresh()
        await_gui(lambda:c.frame and c.frame.ms==ANCHOR, c.panel.status.text,seconds=8)
        c.select(mask.id)
        assert c.panel.track_bar.span[:2] == (LOW,HIGH)
        c.tracking, c.track_span = (object(), c._identity(), mask), (ANCHOR-700, ANCHOR+100, ANCHOR)
        c.panel._reflect_tracking((), mask)
        left, right = c.panel.track_bar.fraction()
        assert right-left == pytest.approx(.8/20)
        c.tracking = None
        # Locking with explicit In/Out limits the display as well as the run.
        c.panel._reflect_tracking((),replace(mask,range_locked=True))
        assert c.panel.track_bar.span[:2] == (ANCHOR,ANCHOR+100)
        c.panel.controls['both'].click()
        wait_track(lambda:not c.tracking)
        assert c.current().keys[0].ms == LOW and c.current().keys[-1].ms == 22100
        assert c.frame.ms == 22100 and page.timeline.playhead_ms == 22100-LOW
        summary = c.panel.status.text()
        assert '追踪完成' in summary
        if model_path:
            assert sam2_engine.LABEL in c.panel.status.toolTip()
        c.refresh(); QTest.qWait(120)
        assert c.panel.status.text() == summary
        if cap: page.grab().save(str(Path(cap)/'tracked.png'))
        # Click immediately after asking the player for another still.
        page._seek((4000-LOW)/1000); c.refresh()
        assert c.frame is None
        c.panel.controls['forward'].click()
        assert c._pending_track and '自动开始' in c.panel.status.text()
        wait_track(lambda:c._pending_track is None and not c.tracking and c.frame and c.frame.ms==22100)
        assert '追踪完成' in c.panel.status.text()
        c.panel.controls['extract'].click()
        assert len(page.project.video_tracks)==2
        assert all(g.video_track_id!='V2' for g in page.project.av_track_groups)
        if cap: page.grab().save(str(Path(cap)/'extracted.png'))
        QTest.keyClick(c.canvas,Qt.Key_Z,Qt.ControlModifier)
        assert len(page.project.video_tracks)==1
        page.undo_stack.redo()
        assert page.project.video_tracks[1].id=='V2'
        assert all(a.linked_video_track_id!='V2' for a in page.project.audio_tracks)
    finally:
        page.close_page(); page.close(); page.deleteLater(); app.processEvents()
        if model_path:
            sam2_engine.shutdown()


def test_seek_after_requested_time_retries_with_the_container_origin(flv):
    source = som.VideoFrames(flv)
    with av.open(str(flv)) as mux:
        class LateIndex:
            start_time = mux.start_time
            streams = mux.streams
            decode = mux.decode
            attempts = []
            def seek(self, pts, **kw):
                self.attempts.append(pts)
                tick = float(kw['stream'].time_base)
                mux.seek(pts + (int(18/tick) if len(self.attempts)==1 else 0), **kw)
        index = LateIndex()
        actual = [f.ms for f in source._decode(3000,3300,container=index)]
        assert actual == [3000,3100,3200] and len(index.attempts) == 2


def test_encoder_oom_splits_only_unconsumed_frames():
    from contextlib import nullcontext
    from types import SimpleNamespace
    from scripts.sam2_mask_worker import Masks
    class OOM(RuntimeError): pass
    masks = object.__new__(Masks)
    masks.batch_limit = 3
    masks._run = lambda:(nullcontext(), nullcontext())
    masks._image = lambda buf,*a,**kw:(np.asarray([buf[0]]), None)
    masks.torch = SimpleNamespace(stack=np.stack,cuda=SimpleNamespace(OutOfMemoryError=OOM,empty_cache=lambda:None))
    sizes = []
    def encode(images):
        sizes.append(len(images))
        if len(sizes)==2: raise OOM()
        return dict(backbone_fpn=[images],vision_pos_enc=[images])
    masks.predictor = SimpleNamespace(forward_image=encode)
    masks.next = lambda *a,image,**kw:int(image[0])
    assert masks.batch(bytes(n for n in range(6) for _ in range(3)),1,1,6) == list(range(6))
    assert sizes == [3,3,1,1,1]


def test_short_forward_decode_reports_the_last_source_timestamp(flv,stand_in):
    stand_in()
    mask = ObjectMask.new(24000, Shape.box('rect',(.2,.2,.6,.8)))
    r = som.propagate(som.VideoFrames(flv),24000,mask,'forward',22000,27000)
    assert r.keys and '往结尾' in r.stops[0] and '24900 ms' in r.stops[0] and '27000 ms' in r.stops[0]


@pytest.mark.parametrize('code,word', [(1,'存在分数'), (2,'16 像素'), (3,'且有效前景')])
def test_worker_rejection_is_distinct_from_postprocessing(code,word):
    from types import SimpleNamespace
    tracker = som._Sam2Track(SimpleNamespace(resized_output=True))
    plane = np.zeros((4,8),dtype=np.uint8)
    assert tracker.alpha((plane,False,code), (8,4)) is None
    assert word in tracker.miss_reason
    assert tracker.alpha((plane,True,0), (8,4)) is None
    assert tracker.miss_reason == '轮廓清理后为空'
