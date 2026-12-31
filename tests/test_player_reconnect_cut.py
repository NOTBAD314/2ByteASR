"""Fractional monotonic epochs must not leave one millisecond of an expired clip."""
from copy import deepcopy

import pytest

from twobyteasr.playback.audio_process import _after_endpoint_restart


@pytest.mark.parametrize("rate", [.5, .75, 1., 1.25, 1.5, 2., 4.])
@pytest.mark.parametrize("start", [8., 3600., 123456.])
def test_exact_endpoint_handoff_at_seven_rates(start, rate):
    step = int(rate * 100)
    original = dict(source_path="film.mov", stream_index=1, source_ms=3056-step,
                    source_out_ms=3056, project_ms=870, playback_rate=1.)
    background = dict(source_path="bed.wav", stream_index=0, source_ms=240,
                      source_out_ms=7000, project_ms=870, playback_rate=.5)
    request = dict(original, mix_layers=[original, background], transport_rate=rate,
                   submitted_monotonic=start, paused=False, audible=True)
    untouched = deepcopy(request)
    on = _after_endpoint_restart(request, start + .1)
    assert [x["source_path"] for x in on["mix_layers"]] == ["bed.wav"]
    assert on["source_path"] == "bed.wav" and on["clip_rate"] == .5
    assert on["project_ms"] == 870 + step and on["source_ms"] == 240 + step // 2
    assert on["audible"] and not on["paused"]
    before = _after_endpoint_restart(request, start + .1 - 1/48000)
    assert len(before["mix_layers"]) == 2
    assert before["source_path"] == "film.mov" and before["source_ms"] == 3055
    after = _after_endpoint_restart(request, start + .1 + 1/48000)
    assert [x["source_path"] for x in after["mix_layers"]] == ["bed.wav"]
    assert request == untouched


@pytest.mark.parametrize("elapsed", [.001, .04, .1])
def test_ended_single_input_is_parked_and_not_replayed(elapsed):
    original = dict(source_path="film.mov", source_ms=3056-int(elapsed*1000), source_out_ms=3056,
                    playback_rate=1., transport_rate=1., submitted_monotonic=8., paused=False, audible=True)
    current = _after_endpoint_restart(original, 8. + elapsed)
    assert not current["source_path"] and current["paused"] and not current["audible"]


def test_sub_millisecond_delay_is_not_rounded_up_to_the_next_sample():
    old = dict(source_path="film.mov", source_ms=3055, source_out_ms=3056, playback_rate=1.,
               transport_rate=1., submitted_monotonic=3600., paused=False, audible=True)
    assert _after_endpoint_restart(old, 3600.000999)["source_ms"] == 3055
    assert _after_endpoint_restart(old, 3599.)["source_ms"] == 3055
    assert _after_endpoint_restart(old, 3600.000999)["audible"]
