"""A queued playback update must not outlive a paused edit to the same frame."""
from fractions import Fraction

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.fixture_media import Film
from twobyteasr.studio.fixture_controller import FixtureController


@pytest.mark.parametrize("target", [2.775, 2.79, 2.8])
def test_pending_picture_on_edit(target):
    app = QApplication.instance() or QApplication([])
    canvas = QWidget()
    canvas.resize(160, 90)
    canvas._paused = True
    ctrl = FixtureController(canvas)
    try:
        canvas.show()
        ctrl.start()
        app.processEvents()
        film = Film((Fraction(82, 30), Fraction(83, 30), Fraction(84, 30)),
                    Fraction(85, 30), 16, 9,
                    tuple(bytes(rgb) * 144 for rgb in ((255, 0, 0), (0, 255, 0), (0, 0, 255))))
        clock = ctrl._transport
        ns = [0]
        clock.now = lambda: ns[0]
        assert clock.accept(clock.load(1, 2.74), film)
        ctrl._seek(2.74, 1)
        surface = ctrl.surface
        assert surface.painted_frame_key == surface.frame.cacheKey()
        canvas._paused = False
        ctrl.set_paused(False)
        ns[0] += 35_000_000
        ctrl._sample()
        frame = surface.frame.cacheKey()
        assert ctrl._shown == 1 and surface.painted_frame_key != frame
        # Pause and seek in one GUI turn. No event pumping after this point.
        canvas._paused = True
        ctrl.set_paused(True)
        assert ctrl.post_seek(target, generation=2)
        assert ctrl.applied_seek_state()['target'] == target
        assert ctrl._shown == (1 if target < 2.8 else 2)
        assert (surface.frame.cacheKey() == frame) == (target < 2.8)
        assert surface.painted_frame_key == surface.frame.cacheKey()
        count = surface.painted_frames
        assert ctrl.post_seek(target + .001, generation=3)
        assert ctrl.applied_seek_state()['generation'] == 3
        assert surface.painted_frames == count
    finally:
        ctrl.close()
        canvas.close()
        canvas.deleteLater()
        app.processEvents()
