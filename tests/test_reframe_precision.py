"""Half-pixel motion on a downscaled local track, and exact Studio sample times."""
from types import SimpleNamespace
from fractions import Fraction

import numpy as np
import pytest
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QImage

from twobyteasr.media.smart_object_mask import Frame, propagate
from twobyteasr.timeline.object_masks import ObjectMask, Key, Shape, _shape_bounds
from .test_studio_portrait_layout import page_for, project


def test_source_milliseconds_are_not_rounded_into_the_previous_frame(monkeypatch):
    from twobyteasr.studio import host_selection
    from twobyteasr.exports import frame_export
    app = QApplication.instance() or QApplication([])
    page = page_for(project())
    page.timeline = SimpleNamespace(playhead_ms=1200)
    page.video = QWidget()
    page.video.resize(640, 360)
    page._show_studio_hint = lambda message: None
    page._multitrack_preview_layers = lambda ms: [
        dict(source_path="synthetic.mkv", source_ms=ms, source_in_ms=0, source_out_ms=3000)]
    calls = []
    image = QImage(320, 180, QImage.Format_RGB888)
    image.fill(0)

    def decode(path, seconds):
        calls.append(Fraction(seconds) * 1000)
        return image, {}

    monkeypatch.setattr(frame_export, "decode_frame", decode)
    host_selection.begin(page, True)
    try:
        assert calls == [1200, 700, 950, 1200, 1450, 1700]
    finally:
        page.host_picker.close()
        page.video.close()
        app.processEvents()


class Pan:
    """A small high-contrast avatar on a stationary background, with half-pixel edges."""
    size = (192, 136)

    def __init__(self, dx, dy):
        self.dx = dx
        self.dy = dy
        yy, xx = np.mgrid[:self.size[1], :self.size[0]]
        image = np.full((self.size[1], self.size[0], 3), [24, 35, 52], dtype=np.uint8)
        image[(xx-88)**2 + (yy-62)**2 <= 22**2] = (249, 176, 85)
        for x in (80, 96):
            image[(xx-x)**2 + (yy-58)**2 <= 4**2] = (22, 15, 31)
        image[69:73, 79:98] = (142, 29, 71)
        image[40:44, 79:95] = (30, 190, 231)
        self.image = image

    def at(self, ms):
        index = ms // 50
        raw = self.image.astype(np.float32)
        for axis, value in ((0, self.dy*index), (1, self.dx*index)):
            n = int(np.floor(value))
            a = value - n
            raw = np.roll(raw, n, axis=axis)*(1-a) + np.roll(raw, n+1, axis=axis)*a
        return Frame(ms, np.rint(raw).astype(np.uint8), 50)

    def walk(self, ms, sign, low, high, cancel):
        while not cancel() and low <= (ms := ms + sign*50) < high:
            yield self.at(ms)

    def key(self, index):
        w, h = self.size
        x, y = self.dx*index, self.dy*index
        return Key(index*50, Shape.box("rect", ((61+x)/w, (35+y)/h, (116+x)/w, (90+y)/h)))


@pytest.mark.parametrize("dx,dy", [(1.5, 0), (-1.5, 0), (0, 1.5), (0, -1.5), (0, 0), (2, -1)])
def test_basic_tracking_does_not_accumulate_rounding_between_manual_keys(dx, dy):
    pan = Pan(dx, dy)
    manual = (pan.key(0), pan.key(12), pan.key(24))
    mask = ObjectMask("subject", manual, end_ms=1250)
    result = propagate(pan, 600, mask, "both", 0, 1250, use_sam2=False)
    assert result.backend == "local" and not result.lost and not result.cancelled
    updated = mask.with_tracked(result.keys, 600, frame_duration=50)
    assert len(updated.keys) == 25 and tuple(k for k in updated.keys if k.manual) == manual
    errors = []
    for i, key in enumerate(updated.keys):
        actual = np.array(_shape_bounds(key.shape)).reshape(2, 2).mean(axis=0)
        expected = np.array(_shape_bounds(pan.key(i).shape)).reshape(2, 2).mean(axis=0)
        errors.append(float(np.linalg.norm((actual-expected)*pan.size)))
    assert max(errors) < 1.75, errors
