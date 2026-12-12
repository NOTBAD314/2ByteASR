"""2026-12-10 (user): 3D pictures with parents stood still while playing and jumped into place on
pause; hiding V1 (its eye switched off) was what set it off.

With nothing under the pictures but V1's hidden film (or a gap, or a GIF at the bottom), the canvas
runs on its own project clock without a file (``enter_timeline_gap``: ``_clock_only``, no attached
media). The playback compositor still drew every frame in time, but the canvas refused all of its
pictures because it asked for attached media only; the paused painter (``publish_compositor_overlay``)
already accepted the clock-only canvas, so the last paused picture stayed on screen until the next pause.

Measured in the real window with ``scripts/verify_parent3d_playback_headed.py``.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import queue
import threading

from PySide6.QtCore import QRect
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
from twobyteasr.playback.video_decode_pipe import PipeFrame
from twobyteasr.studio.canvas_overlays import CanvasOverlaysMixin
from twobyteasr.timeline import layer3d, parenting


class Canvas(CanvasOverlaysMixin):
    """The parts of ``MpvCanvas`` its raster mailbox reads."""
    VIDEO_TRANSFORM_OVERLAY_ID = 3

    def __init__(self, *, attached, clock_only):
        self._media_attached, self._clock_only = attached, clock_only
        self.controller = object()
        self._video_overlay_epoch = 4
        self._sync_overlay_generation = {}
        self._video_fast_queue = queue.Queue()


def image():
    picture = QImage(8, 8, QImage.Format_ARGB32_Premultiplied)
    picture.fill(0xffff00ff)
    return picture


def test_the_canvas_takes_playback_pictures_while_it_runs_on_its_own_clock():
    QApplication.instance() or QApplication([])
    gap = Canvas(attached=False, clock_only=True)          # V1 hidden: pictures over no film
    assert gap.queue_video_raster(image(), QRect(0, 0, 8, 8), dict(publication_epoch=4)) is True
    assert gap._video_fast_queue.qsize() == 1
    film = Canvas(attached=True, clock_only=False)
    assert film.queue_video_raster(image(), QRect(0, 0, 8, 8), dict(publication_epoch=4)) is True


def test_pictures_after_the_media_is_gone_or_from_an_older_epoch_are_still_refused():
    QApplication.instance() or QApplication([])
    unloaded = Canvas(attached=False, clock_only=False)     # back to the library, another project
    assert unloaded.queue_video_raster(image(), QRect(0, 0, 8, 8), dict(publication_epoch=4)) is False
    stale = Canvas(attached=False, clock_only=True)
    assert stale.queue_video_raster(image(), QRect(0, 0, 8, 8), dict(publication_epoch=3)) is False
    stopped = Canvas(attached=False, clock_only=True)
    stopped.controller = None
    assert stopped.queue_video_raster(image(), QRect(0, 0, 8, 8), dict(publication_epoch=4)) is False
    assert unloaded._video_fast_queue.qsize() == stale._video_fast_queue.qsize() == stopped._video_fast_queue.qsize() == 0


def test_a_3d_child_turning_with_its_parent_reaches_the_clock_only_canvas_on_every_tick():
    """The user's case end to end below the GUI: a 3D picture with orientation keys, a 3D child bound
    to it, V1 hidden. Every playhead tick has to put a new picture into the canvas's mailbox."""
    QApplication.instance() or QApplication([])
    canvas = Canvas(attached=False, clock_only=True)
    picture = QImage(64, 64, QImage.Format_ARGB32)
    picture.fill(0xffff00ff)
    payload = memoryview(bytes(picture.constBits()))
    half = 0.7071067811865476
    parent_effects = {
        layer3d.KEY: layer3d.cleaned(dict(enabled=True, keys=dict(orientation=[[0, [0., 0., 0., 1.]], [8000, [0., half, 0., half]]]))),
        'video_keyframes': {'position_x': [[0, .3, 'linear'], [8000, .6, 'linear']]}}
    parent_base = dict(position_x=.3, position_y=.5, scale_x=.25, scale_y=.25, rotation=0., opacity=1.,
                       anchor_x=.5, anchor_y=.5, fit_mode='contain')
    rig = [dict(clip_id='parent', transform=parent_base, effects=parent_effects, source=[64., 64.], clock=[0., 0., 1.],
                rest=dict(transform=dict(parent_base), space=dict(z=0., rx=0., ry=0., q=[0., 0., 0., 1.])), follow_size=True)]
    child_effects = {layer3d.KEY: layer3d.cleaned(dict(enabled=True, keys=dict(rotation_x=[[0, 0.], [8000, 60.]])))}
    child_base = dict(parent_base, position_y=.2, scale_x=.12, scale_y=.12)

    def layers(project_ms):
        from twobyteasr.studio.video_keyframe_editor import sample_layer
        made = []
        for name, base, effects, follow in (('parent', parent_base, parent_effects, None),
                                            ('child', child_base, child_effects, rig)):
            transform = parenting.carried(dict(base), follow, project_ms) if follow else dict(base)
            made.append(sample_layer(dict(clip_id=name, path=f'{name}.png', generation=1, decode_epoch=1, one_frame=True,
                                          source_ms=project_ms, transform=transform, effects=effects)))
        return made

    def state(project_ms):
        return dict(size=(320, 180), display_rect=(0, 0, 320, 180), base=False, project_ms=project_ms,
                    publication_epoch=4, layers=layers(project_ms))

    arrived = threading.Condition()
    seen = []

    def publish(picture, rect, context):
        accepted = canvas.queue_video_raster(picture, rect, context)
        if accepted:
            with arrived:
                seen.append((context['project_ms'], bytes(picture.constBits())))
                arrived.notify_all()
        return accepted

    def reached(project_ms):
        with arrived:
            return arrived.wait_for(lambda: any(ms == project_ms for ms, _pixels in seen), 5)

    worker = VideoCompositionWorker(publish)
    try:
        worker.configure(state(0))
        for name in ('parent', 'child'):
            worker.receive(name, PipeFrame(1, 1, f'{name}.png', 0, 0, 64, 64, payload))
        assert reached(0), 'the first picture must reach the canvas'
        for project_ms in (1500, 3000, 4500, 6000):
            worker.configure(state(project_ms))
            assert reached(project_ms), f'the playhead at {project_ms} ms must reach the clock-only canvas'
        pictures = {ms: pixels for ms, pixels in seen}      # the last picture drawn for each tick
        assert sorted(pictures) == [0, 1500, 3000, 4500, 6000]
        assert len(set(pictures.values())) == 5, 'every tick shows the layers somewhere else'
        assert canvas._video_fast_queue.qsize() == len(seen)
    finally:
        worker.close()
        worker.thread.join(2)
