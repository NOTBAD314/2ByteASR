"""The decoder may become visible after the final paused composition decision."""
from PySide6.QtWidgets import QApplication, QWidget
import pytest


def _film(clip_id, x=.5, scale=1., opacity=1.):
    return dict(clip_id=clip_id, source_w=240, source_h=136, source_path=clip_id+'.mov',
                transform=dict(scale_x=scale, scale_y=scale, position_x=x, position_y=.5, opacity=opacity))


@pytest.mark.parametrize('paused', [True, False])
@pytest.mark.parametrize('depth', [1, 2])
def test_unbound_raster_owns_background_even_before_a_paused_first_picture(paused, depth):
    from twobyteasr.studio.object_mask_ui import MaskCompositionScene
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    scene = MaskCompositionScene(owner)
    try:
        scene._paused = paused
        scaled = [_film('B', .25, .5), _film('C', .75, .5)][:depth]
        assert scene._raster_plan(scaled, None) == (True, None)
        assert scene._raster_plan(scaled, scaled[0]) == (True, None)
        assert scene._raster_plan([_film('B', opacity=.4)], None) == (True, None)
        # A bound ordinary parent is the sole owner again on return.
        parent = _film('A')
        assert scene._raster_plan([parent, *scaled], parent) == (False, None)
        assert scene._raster_plan([], None) == (False, None)
        assert scene._raster_plan(scaled, None) == (True, None)
    finally:
        owner.close()
        owner.deleteLater()
        app.processEvents()

def test_a_late_qt_frame_is_not_a_background_for_a_pending_full_composition():
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from twobyteasr.studio.studio_qt_preview import EmbeddedVideoSurface
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner.resize(240, 136)
    scene = SimpleNamespace(has_video_overlays=True, _composes_base=True)
    page = SimpleNamespace(video_compositor=scene)
    owner._studio_page = lambda: page
    owner.VIDEO_OVERLAY_ID = 0
    surface = EmbeddedVideoSurface(owner)
    surface.frame = QImage(240, 136, QImage.Format_RGB32)
    surface.frame.fill(Qt.red)
    try:
        assert surface.grab().toImage().pixelColor(223, 124) == Qt.black
        assert surface.painted_frame_key is None
        # A caption/handle slot cannot make the untransformed film visible.
        handle = QImage(12, 12, QImage.Format_RGB32)
        handle.fill(Qt.green)
        surface.overlays[2] = (handle, (0, 0, 12, 12))
        assert surface.grab().toImage().pixelColor(223, 124) == Qt.black
        scene.has_video_overlays = False
        assert surface.grab().toImage().pixelColor(223, 124) == Qt.red
        assert surface.painted_frame_key == surface.frame.cacheKey()
        scene.has_video_overlays = True
        scene._composes_base = False
        assert surface.grab().toImage().pixelColor(223, 124) == Qt.red
    finally:
        owner.close()
        owner.deleteLater()
        app.processEvents()
