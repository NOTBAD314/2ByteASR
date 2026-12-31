"""Retain an unchanged later shot on live undo/redo. A file name alone is insufficient."""
from types import MethodType, SimpleNamespace as NS

import pytest
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
from twobyteasr.timeline import studio_edit_sequence


def example(monkeypatch):
    source = dict(track_id="V1", clip_id="right", asset_id="m", source_path="fixture.mov", mode="primary",
                  playback_rate=1., timeline_in_ms=266, timeline_out_ms=3266, source_in_ms=5000, source_out_ms=8000)
    media = NS(timeline_in_ms=2581, timeline_out_ms=5581, source_in_ms=5000, source_out_ms=8000,
               duration_ms=3000, source_duration_ms=3000)
    index = {"right": media}
    monkeypatch.setattr(studio_edit_sequence, "runtime_of", lambda p: NS(segment_by_id=index))
    def layers(point):
        return [dict(source, source_ms=5000+point-source['timeline_in_ms'])]
    observed = dict(position=5.2191007, source_generation=5, seeking=False, paused=False)
    actor = NS(observed_position=lambda: observed)
    clock = NS(generation=5, exact_seek_pending=False)
    video = NS(controller=actor, _playback_clock=clock, _paused=False, _media_attached=True, _media_path="fixture.mov",
               _project_time_mapping_enabled=False, _clock_only=False, _startup_state="READY")
    page = NS(video=video, project=NS(video_tracks=[object()]), _playback_mode="mapped",
              timeline=NS(playhead_ms=476), _active_video_preview_clip_id="right", _multitrack_preview_layers=layers)
    for method in ('_live_split_cursor','_live_history_sample','_live_history_cursor'):
        setattr(page, method, MethodType(getattr(StudioPlaybackFlowMixin, method), page))
    return page, source, index, observed


@pytest.mark.parametrize("state", ["survives","removed","same_file","different_asset","shorter","paused","pending",
                                    "epoch","replacement","changed_project","overlay","retimed","transition","renamed"])
def test_history_sample_needs_the_matching_clip_and_binding(monkeypatch, state):
    page, layer, index, obs = example(monkeypatch)
    sample = page._live_history_sample()
    assert sample is not None
    layer.update(timeline_in_ms=2581,timeline_out_ms=5581)
    if state == "removed":index.clear()
    if state == "same_file":layer["clip_id"]="different"
    if state == "different_asset":layer["asset_id"]="replacement"
    if state == "shorter":layer["source_out_ms"]-=1
    if state == "paused":page.video._paused=True
    if state == "pending":page.video._playback_clock.exact_seek_pending=True
    if state == "epoch":page.video._playback_clock.generation+=1
    if state == "replacement":page.video.controller=object()
    if state == "changed_project":page.project=NS(video_tracks=[object()])
    if state == "overlay":page._multitrack_preview_layers=lambda p: [layer,layer]
    if state == "retimed":layer["playback_rate"]=2.
    if state == "transition":layer["transition_active"]=True
    if state == "renamed":layer["source_path"]="elsewhere.mov"
    assert page._live_history_cursor(sample,266) == (2801 if state=="survives" else 266)


@pytest.mark.parametrize("state", ["stale","old_file","hold","loading","lost","old_clip","early","still"])
def test_wrong_or_dying_decoder_does_not_supply_a_history_position(monkeypatch, state):
    page, layer, index, obs = example(monkeypatch)
    if state=="stale":obs['source_generation']-=1
    if state=="old_file":page.video._media_path="another.mov"
    if state=="hold":page.video._seek_hold_active=True
    if state=="loading":page.video._startup_state="MEDIA_OPENING"
    if state=="lost":page.video._playback_source_dead=True
    if state=="old_clip":page._active_video_preview_clip_id="old"
    if state=="early":obs['position']=4.99
    if state=="still":layer['one_frame']=True
    assert page._live_history_sample() is None
