"""The primary decoder, project monitor and mixed layers must agree at their limits."""
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QComboBox
from twobyteasr.studio.studio_video_canvas import MpvCanvas
from twobyteasr.playback.playback_clock import PlaybackClock


@pytest.mark.parametrize('clip,monitor,effective',[(8.,1.5,1.), (4.,4.,2.),(.125,.5,.8),(2.,1.5,1.5)])
def test_compound_limit_preserves_the_requested_monitor_across_the_next_cut(clip, monitor, effective):
    app = QApplication.instance() or QApplication([])
    speed = QComboBox()
    for rate in (.5, 1., 1.5, 2., 4., 8.):
        speed.addItem(f'预览 {rate:g}×',rate)
    speed.setCurrentIndex(speed.findData(monitor))
    label = speed.currentText()
    speed.setToolTip('preview')
    page = SimpleNamespace(speed_box=speed, _shuttle_speed=monitor)

    class Canvas:
        _decoder_speed = MpvCanvas._decoder_speed
        set_source_rate_multiplier = MpvCanvas.set_source_rate_multiplier
        _source_rate_multiplier = 1.
        _playback_rate = monitor
        def _studio_page(self):
            return page
        def visual_position(self):
            return 0.
        def _adopt_playback_snapshot(self, snapshot, **kwargs):
            self._playback_rate = snapshot.playback_rate / self._source_rate_multiplier

    canvas = page.video = Canvas()
    sent = []
    canvas.controller = SimpleNamespace(post_set_speed=lambda v: sent.append(v) or True)
    canvas._playback_clock = PlaybackClock()
    canvas.set_source_rate_multiplier(clip)
    assert page._shuttle_speed == canvas._playback_rate == effective
    assert sent[-1] == effective*clip
    assert speed.currentData() == monitor
    if monitor != effective:
        assert f'{effective:g}×' in speed.currentText() and speed.currentText()!=label
    canvas.set_source_rate_multiplier(1.)
    assert page._shuttle_speed == canvas._playback_rate == monitor
    assert sent[-1] == monitor
    assert speed.currentData()==monitor and speed.currentText()==label and speed.toolTip()=='preview'
    speed.close()
    app.processEvents()
