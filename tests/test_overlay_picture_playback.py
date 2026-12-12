"""2026-12-09 (user): a PNG above the main video was not drawn while playing and its keyframes
did not move it; it came back on pause.

A picture rode the GIF path as "one frame every five seconds": its time came from that frame's
stamp, so its keyframes stepped once per five seconds, and nothing woke the playback compositor
in between. It is now a one-frame layer like a colour matte.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import threading

from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.media.animated_gif import STILL_IMAGE_DURATION_MS, is_one_picture
from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
from twobyteasr.playback.video_decode_pipe import PipeFrame


def test_a_picture_is_one_frame_and_an_animation_is_not():
    assert is_one_picture('a.png', STILL_IMAGE_DURATION_MS, 30.)
    assert is_one_picture('A.JPG', STILL_IMAGE_DURATION_MS)            # fps unknown (older projects)
    assert not is_one_picture('a.gif', STILL_IMAGE_DURATION_MS, 30.)   # a GIF always plays
    assert not is_one_picture('a.webp', 1200, 10.)                     # an animated WebP
    assert not is_one_picture('a.webp', STILL_IMAGE_DURATION_MS, 20.)
    assert not is_one_picture('a.mp4', STILL_IMAGE_DURATION_MS, 30.)


def test_the_layer_builder_marks_pictures_as_one_frame():
    import inspect
    from twobyteasr.studio import studio_video_flow
    source = inspect.getsource(studio_video_flow)
    assert 'is_one_picture(' in source and 'one_frame=True' in source


def test_a_keyframed_picture_moves_with_the_playhead_without_new_frames():
    QApplication.instance() or QApplication([])
    image = QImage(64, 64, QImage.Format_ARGB32)
    image.fill(0xffff00ff)
    payload = memoryview(bytes(image.constBits()))
    base = dict(position_x=.5, position_y=.5, scale_x=.25, scale_y=.25, rotation=0., opacity=1.)
    effects = {'video_keyframes': {'position_x': [[0, .2, 'linear'], [8000, .8, 'linear']]}}

    def layer(source_ms):
        return dict(clip_id='picture', path='picture.png', generation=1, decode_epoch=1, one_frame=True,
                    source_ms=source_ms, transform=dict(base, position_x=.2 + .6 * source_ms / 8000), effects={},
                    keyframe_source=(base, effects))

    def state(project_ms):
        return dict(size=(640, 360), display_rect=(0, 0, 640, 360), base=False, project_ms=project_ms,
                    publication_epoch=1, layers=[layer(project_ms)])

    delivered, ready = [], threading.Event()

    def publish(image, rect, context):
        delivered.append(rect.center().x())
        ready.set()

    worker = VideoCompositionWorker(publish)
    try:
        worker.configure(state(0))
        # The frame decoded while paused: stamped at the start of its five-second cycle, sent once.
        worker.receive('picture', PipeFrame(1, 1, 'picture.png', 0, 0, 64, 64, payload))
        assert ready.wait(2)
        for project_ms in (2000, 4000, 6000):
            ready.clear()
            worker.configure(state(project_ms))
            assert ready.wait(2), 'the playhead alone must redraw a keyframed picture'
        assert delivered == sorted(delivered) and len(set(delivered)) == 4
        assert abs(delivered[-1] - (.2 + .6 * 6000 / 8000) * 640) <= 2
    finally:
        worker.close()
        worker.thread.join(2)
