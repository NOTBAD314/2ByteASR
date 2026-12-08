"""2026-12-06: the composition scene asks the canvas to remove a video slot only when a
picture was handed to that slot. One 15-minute session logged 2,140 removals of slots
that were already empty (each one an mpv command and a log line)."""
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.studio_mpv import VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID
from twobyteasr.playback.video_compositor import VideoCompositionScene

APP = QApplication.instance() or QApplication([])


class Canvas(QWidget):
    """The Studio video canvas, as far as publishing goes."""

    def __init__(self):
        super().__init__()
        self.published, self.removed, self.active = [], [], set()

    def publish_compositor_overlay(self, slot, image, rect, **_options):
        self.published.append(int(slot))
        return False          # queued: not on screen yet

    def remove_compositor_overlay(self, slot, **options):
        assert options.get('force') is True
        self.removed.append(int(slot))
        self.active.discard(int(slot))
        return True

    def active_compositor_overlay_ids(self):
        return sorted(self.active)


def _scene():
    canvas = Canvas()
    scene = VideoCompositionScene(canvas)
    canvas.resize(320, 180)
    scene.setGeometry(0, 0, 320, 180)
    canvas.show(); scene.show()
    APP.processEvents()
    canvas.published.clear(); canvas.removed.clear()
    return canvas, scene


def _picture():
    picture = QImage(320, 180, QImage.Format_ARGB32_Premultiplied)
    picture.fill(0xff336699)
    return picture


def _close(canvas):
    canvas.close(); canvas.deleteLater(); APP.processEvents()


def test_empty_slots_are_never_removed():
    canvas, scene = _scene()
    try:
        for width in range(320, 300, -1):          # every publish, at a new geometry
            scene.setGeometry(0, 0, width, 180)
            scene._native_frames = (QImage(), QImage())
            scene._publish_native_frames()
        scene.hide(); scene.show(); scene.hide()
        assert canvas.removed == [] and canvas.published == []
    finally:
        _close(canvas)


def test_a_published_slot_is_removed_once_even_if_the_picture_was_only_queued():
    canvas, scene = _scene()
    try:
        scene._native_frames = (_picture(), _picture())
        scene._publish_native_frames()
        assert canvas.published == [VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID]
        for width in (319, 318, 317):
            scene.setGeometry(0, 0, width, 180)
            scene._native_frames = (QImage(), QImage())
            scene._publish_native_frames()
        assert canvas.removed == [VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID]
        scene.hide()
        assert canvas.removed == [VIDEO_OVERLAY_ID, VIDEO_TRANSFORM_OVERLAY_ID]
    finally:
        _close(canvas)


def test_hiding_removes_what_the_worker_or_anyone_else_put_on_the_canvas():
    canvas, scene = _scene()
    try:
        scene._async_video_active = True           # the worker posts pictures on its own thread
        scene.hide()
        assert canvas.removed == [VIDEO_OVERLAY_ID] and not scene._async_video_active
        scene.show(); APP.processEvents(); canvas.removed.clear()
        canvas.active.add(VIDEO_TRANSFORM_OVERLAY_ID)   # the canvas knows a picture the scene did not track
        scene.hide()
        assert canvas.removed == [VIDEO_TRANSFORM_OVERLAY_ID]
        scene.show(); scene.hide()
        assert canvas.removed == [VIDEO_TRANSFORM_OVERLAY_ID]
    finally:
        _close(canvas)
