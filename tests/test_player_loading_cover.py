"""An opening card can cover the whole canvas, including the first loaded picture."""
from types import SimpleNamespace as NS

import pytest
from twobyteasr.studio.studio_readiness import _covered_picture_prepared, player_surface_ready


@pytest.mark.parametrize("condition", [
    "covered", "pending", "different_serial", "different_media", "stale_epoch",
    "no_frame", "out_of_range", "retired", "disabled", "uncovered", "exposed",
    "not_hydrated", "empty", "other_backend",
])
def test_loading_view_can_prepare_but_not_confirm_hidden_paint(condition):
    frame = NS(isNull=lambda: condition == "no_frame", cacheKey=lambda: 987)
    surface = NS(frame=frame, painted_frame_key=123, isVisible=lambda: True,
                 updatesEnabled=lambda: condition != "disabled",
                 visibleRegion=lambda: NS(isEmpty=lambda: condition != "exposed"),
                 size=lambda: NS(isEmpty=lambda: condition == "empty"))
    info = dict(pts=2., end=2.125, number=57, generation=7,
                load_serial=10 if condition == "different_serial" else 9)
    state = {"path": "other.mp4" if condition == "different_media" else "sample.mp4",
             "time-pos": 2.125 if condition == "out_of_range" else 2.11, "video-frame-info": info}
    actor = NS(backend="other" if condition == "other_backend" else "diagnostic-video-memory",
               source_epoch=7, surface=surface, observed_properties=lambda: state,
               applied_seek_state=lambda: dict(generation=7, load_serial=9))
    clock = NS(generation=8 if condition == "stale_epoch" else 7,
               exact_seek_pending=condition == "pending")
    page = NS(video=NS(_media_path="sample.mp4", _startup_state="READY",
                       _playback_clock=clock, controller=actor))
    gate = NS(page=page, hydrated=condition != "not_hydrated", _owns_request=lambda: condition != "retired",
              overlay=NS(isVisible=lambda: condition != "uncovered"))
    assert not player_surface_ready(page)
    assert _covered_picture_prepared(gate) == (condition == "covered")
    assert not player_surface_ready(page)
    if condition == "covered":
        surface.painted_frame_key = 987
        assert player_surface_ready(page)
