"""One accepted source load for the last included frame, otherwise seek normally."""
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin


@pytest.mark.parametrize("case", ["loaded", "ordinary", "unswitched", "unplaced", "other",
                                  "default", "moving", "intended", "hold", "sync", "stream", "bound"])
def test_terminal_seek_ownership(case):
    page = Mock(_empty_playback_state=False, _playback_mode="mapped")
    controller = Mock(owned_frames=None if case == "default" else object())
    video = page.video
    video.controller = controller
    video._paused = case != "moving"
    video.playback_intended = case == "intended"
    video._seek_hold_active = case == "hold"
    video._av_sync_map = case == "sync"
    video._media_streaming = case == "stream"
    video._playback_clock = SimpleNamespace(generation=5)

    def activate(ms):
        assert ms == 2999
        if case == "bound":
            page._next_decoder_cut_stop = (controller, ("clip", 1, 8.0))
        return {"source_ms": 7999, "mode": "other" if case == "other" else "primary",
                "switch_seek_posted": case != "unplaced"}, case != "unswitched"

    page._activate_multitrack_preview.side_effect = activate
    StudioPlaybackFlowMixin._seek_immediate(page, 2.999, terminal_edit=case != "ordinary")
    if case == "loaded":
        video.seek.assert_not_called()
    else:
        video.seek.assert_called_once_with(7.999, accurate=True, project_ms=2999)
    page._apply_project_playhead.assert_called_once_with(2999, defer_follow=True)
    page._show_video_error.assert_not_called()
