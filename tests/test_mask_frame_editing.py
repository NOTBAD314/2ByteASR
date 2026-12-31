"""Regression routes for paused object editing and clip-owned selection."""
from dataclasses import replace
from fractions import Fraction

import av
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from twobyteasr.media.smart_object_mask import VideoFrames
from twobyteasr.playback.video_decode_worker import source_pts_ms
from twobyteasr.timeline.object_masks import ObjectMask, Shape
from .test_w2e_object_mask_and_tracking import await_gui, drag, movie, on_canvas, studio_masks


def test_offset_container_and_vfr_match_player(tmp_path):
    path = str(tmp_path/'offset.mkv')
    with av.open(path, 'w') as container:
        video = container.add_stream('ffv1', rate=25)
        video.width, video.height, video.pix_fmt = 48, 32, 'bgr0'
        audio = container.add_stream('pcm_s16le', rate=8000)
        audio.layout = 'mono'
        sample = av.AudioFrame.from_ndarray(np.zeros((1, 800), np.int16), format='s16', layout='mono')
        sample.sample_rate, sample.time_base, sample.pts = 8000, Fraction(1, 8000), 8000
        container.mux(audio.encode(sample))
        for i, pts in enumerate((29, 30, 34, 35)):
            frame = av.VideoFrame.from_ndarray(np.full((32, 48, 3), 30+i*40, np.uint8), format='rgb24')
            frame.pts, frame.time_base = pts, Fraction(1, 25)
            container.mux(video.encode(frame))
        container.mux(video.encode())
        container.mux(audio.encode())
    with av.open(path) as container:
        stream = container.streams.video[0]
        assert float(stream.start_time*stream.time_base) > container.start_time/1e6 > 0
        expected = [(source_pts_ms(f, container.start_time), f.to_ndarray(format='rgb24')) for f in container.decode(stream)]
    source = VideoFrames(path)
    for (stamp, rgb), (end, _) in zip(expected, expected[1:]):
        for requested in (stamp, end-1):
            frame = source.at(requested)
            assert (frame.ms, frame.duration_ms) == (stamp, end-stamp)
            np.testing.assert_array_equal(frame.rgb, rgb)


def test_gpu_lease_timeout_keeps_selection(monkeypatch):
    from twobyteasr.media import sam2_engine, smart_object_mask
    monkeypatch.setattr(sam2_engine, 'shared', lambda: object())
    def busy(*, timeout):
        assert timeout > .25
        raise TimeoutError('VRAM busy')
    monkeypatch.setattr(sam2_engine, 'lease', busy)
    with pytest.raises(RuntimeError, match='VRAM busy'):
        smart_object_mask.Segmenter().segment(np.zeros((32, 48, 3), np.uint8), box=(2, 3, 20, 24))


def test_cutout_samples_inside_outside_and_revision(movie):
    from twobyteasr.studio.cutout_thumbnail import cutout_sample
    base = ObjectMask.new(200, Shape.box('rect', (.1, .1, .5, .6)), 500)
    mask = replace(base, use='cutout')
    record = [mask.to_dict()]
    assert cutout_sample(str(movie), record, 199).isNull()
    assert cutout_sample(str(movie), record, 500).isNull()
    image = cutout_sample(str(movie), record, 200)
    assert image.pixelColor(32, 32).alpha() == 255 and image.pixelColor(120, 64).alpha() == 0
    revised = replace(mask, invert=True)
    assert cutout_sample(str(movie), [revised.to_dict()], 200).pixelColor(32, 32).alpha() == 0


def test_video_context_and_pen_interaction(studio_masks):
    page, c = studio_masks
    track, clip, _ = c.target
    page._video_clip_selected(track.id, clip.id)
    # 2026-12-06: the 蒙版 page is withdrawn; masks are the 对象蒙版 card of 视频.
    assert page.context_drawer.currentIndex() == page.video_transform_tab_index and c.opened
    page.select_cue('cue')
    page.show_tool_panel('style')
    page._video_clip_selected(track.id, clip.id)
    # 2026-12-23: a page the user asked for stays; the mask tool stays with it.
    assert c.opened and page.context_drawer.currentIndex() == 1
    page.show_tool_panel('video')
    page.cue_controller.sync_playhead_target(100, rule='edit', force=True)
    assert not page.session.selected_cue_id and not page.cue_table.selectionModel().selectedRows()
    assert not page.selection_model.scope.count()
    page.timeline.selected_video_clip_id = ''
    page.cue_controller.sync_playhead_target(100, rule='edit')
    assert page.session.playhead_target_id == 'cue' and not page.session.selected_cue_id
    await_gui(lambda: c.frame is not None)
    c.set_tool('pen')
    canvas = c.canvas
    def click(x, y):
        QTest.mouseClick(canvas, Qt.LeftButton, pos=on_canvas(c, x, y))
    click(30, 20)
    QTest.mouseMove(canvas, on_canvas(c, 70, 20))
    assert canvas.hover and len(canvas.knots) == 1
    drag(c, (70, 20), (76, 25))
    click(58, 52)
    QTest.keyClick(canvas, Qt.Key_Backspace)
    assert len(canvas.knots) == 2
    click(55, 49)
    click(30, 20)
    mask = c.current()
    assert mask and mask.keys[0].shape.kind == 'pen' and mask.active_at(c.frame.ms)
    old = mask.keys[0].shape.coords
    drag(c, (70, 20), (65, 18))
    assert c.current().keys[0].shape.coords[1] != old[1]
    assert c.panel.controls['both'].isEnabled()
    c.panel.controls['both'].click()
    await_gui(lambda: not c.tracking, c.panel.status.text, seconds=30)
    assert len(c.current().keys) > 1


def test_box_queued_while_loading_and_same_frame_sync(studio_masks, monkeypatch):
    page, c = studio_masks
    calls = []
    def work(kind, token, fn):
        calls.append((kind, token, fn))
    monkeypatch.setattr(c, '_work', work)
    saved, target = c.frame, c.target_token
    c.frame = None
    drag(c, (20, 16), (70, 61))
    assert c.canvas.waiting_box and c.canvas.box and not calls
    frames = {target[0][2]: saved}
    c._receive('frame', c.desired, (frames, {}, None), '')
    assert not c.canvas.waiting_box and calls[-1][0] == 'segment'
    epoch = c.seg_epoch
    c.sync(c.layers, saved.ms + 1, True)
    assert c.target_token == target and c.seg_epoch == epoch
    kind, token, fn = calls[-1]
    c._receive(kind, token, fn(), '')
    assert c.current().active_at(saved.ms)
    c.discard_input()
    c.set_tool('negative')
    QTest.mouseClick(c.canvas, Qt.LeftButton, pos=on_canvas(c, 65, 53))
    kind, token, fn = calls[-1]
    prior = c.current().alpha(saved.ms, saved.rgb.shape[1::-1], styled=False)
    from twobyteasr.media.smart_object_mask import Segmenter
    def refine(self, image, points, box, *, prior):
        np.testing.assert_array_equal(prior, expected)
        assert box and not points[-1][2]
        return 'restored'
    expected = prior
    monkeypatch.setattr(Segmenter, 'segment', refine)
    assert fn() == 'restored'


def test_guide_explains_a_saved_mask_outside_its_interval(studio_masks):
    page, c = studio_masks
    c.commit_shape(Shape.box('rect', (.1, .1, .4, .4)))
    page.timeline.set_playhead(400)
    c.refresh()
    await_gui(lambda: c.frame is not None and c.frame.ms == 400)
    assert not c.current().active_at(c.frame.ms)
    assert '范围外' in c.mode_label()[0] and '0.000' in c.mode_label()[0]


def test_cutout_worker_never_blocks_paint_or_reuses_an_old_mask(tmp_path, monkeypatch):
    import threading
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio import cutout_thumbnail
    from twobyteasr.studio.video_filmstrip import FilmstripCache
    app = QApplication.instance() or QApplication([])
    started, release = threading.Event(), threading.Event()
    def sample(source, records, stamp):
        started.set()
        assert release.wait(3)
        image = QImage(32, 16, QImage.Format_ARGB32)
        image.fill(Qt.red if records[0]['rev'] == 1 else Qt.blue)
        return image
    monkeypatch.setattr(cutout_thumbnail, 'cutout_sample', sample)
    cache = FilmstripCache(cache_root=tmp_path)
    cell = QRectF(0, 0, 32, 16)
    def paint(records):
        image = QImage(32, 16, QImage.Format_ARGB32)
        painter = QPainter(image)
        try:
            cache.paint_cutout(painter, 'source.flv', 'clip', records, [(cell, 200)])
        finally:
            painter.end()
        return image
    first, second = [{'rev': 1}], [{'rev': 2}]
    try:
        empty = paint(first)
        assert started.wait(1) and empty.pixelColor(2, 2) != empty.pixelColor(8, 2)
        assert paint(second) == empty
        release.set()
        await_gui(lambda: len(cache._cutout_images) == 2)
        assert paint(second).pixelColor(2, 2).blue() == 255
        assert not cache.memory
    finally:
        release.set()
        cache.close()
        cache.thread.join(2)
