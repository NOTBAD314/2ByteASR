"""A completed seek may still be covered by the preceding image until a queued update."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.playback.studio_mpv import VIDEO_OVERLAY_ID, ADVANCED_OVERLAY_ID
from twobyteasr.studio.studio_qt_preview import QtEmbeddedVideoController


@pytest.mark.parametrize('visible,paused,covered,has_base,slot,immediate', [
    (True, True, True, True, VIDEO_OVERLAY_ID, True),
    (True, False, True, True, VIDEO_OVERLAY_ID, False),
    (True, True, False, True, VIDEO_OVERLAY_ID, False),
    (False, True, True, True, VIDEO_OVERLAY_ID, False),
    (True, True, True, False, VIDEO_OVERLAY_ID, False),
    (True, True, True, True, ADVANCED_OVERLAY_ID, False),
])
def test_removing_overlapping_video_presents_before_ack(visible, paused, covered, has_base, slot, immediate):
    events = []
    surface = NS(overlays={slot: object()} if covered else {}, isVisible=lambda: visible,
                 frame=NS(isNull=lambda: not has_base), update=lambda: events.append('later'))
    def render():
        assert slot not in surface.overlays
        events.append('paint')
    surface.repaint = render
    def ack(index, active):
        assert index == slot and not active
        events.append('ack')
    controller = NS(_require_gui=lambda: None, surface=surface, _desired_paused=paused,
                    _record_visual=ack)
    QtEmbeddedVideoController.remove_overlay(controller, slot)
    assert events == (['paint','ack'] if immediate else ['later','ack'])
