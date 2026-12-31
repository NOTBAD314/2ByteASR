"""A stopped decoder cannot keep advancing; a retry belongs to its own media/clock."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.studio.fixture_controller import FixtureController
from twobyteasr.studio.studio_readiness import player_surface_ready
from twobyteasr.studio.canvas_reconcile import _embedded_reload_landed


def test_failure_freezes_the_decoder_before_notifying_the_canvas():
    events = []
    timer = NS(stop=lambda: events.append("stop"))
    transport = NS(set_transport=lambda paused: events.append(("pause", paused)))
    actor = NS(_pulse=timer, _transport=transport, _desired_paused=False,
               _seek_applied={'generation': 12}, _seek_pending=True, _properties={},
               parent=lambda: NS(error=NS(emit=lambda text: events.append("error"))))
    FixtureController._fail(actor, "synthetic")
    assert events == ["stop", ("pause", True), "error"]
    assert not actor._seek_applied and not actor._seek_pending and actor._desired_paused
    assert actor._properties == {'seeking': False, 'pause': True}
    actor._require_gui = lambda: None
    FixtureController.set_paused(actor, False)
    assert actor._desired_paused and events[-1] == "error"


@pytest.mark.parametrize('case', ['valid', 'old_ack', 'previous_generation', 'wrong_source', 'still_dead'])
def test_a_ready_observation_cannot_revive_another_request(case):
    actor = NS(source_epoch=9 if case == 'previous_generation' else 10,
               applied_seek_state=lambda: dict(generation=9 if case == 'old_ack' else 10),
               owns_video_picture=lambda path: path == 'demo.mov' and case != 'wrong_source',
               source_alive=lambda: case != 'still_dead')
    canvas = NS(controller=actor, _media_path='demo.mov', _playback_clock=NS(generation=10))
    assert _embedded_reload_landed(canvas) is (case == 'valid')


def test_old_painted_frame_on_a_dead_transport_is_not_a_ready_signal():
    info = dict(pts=1., end=1.04, generation=10, load_serial=4)
    frame = NS(isNull=lambda: False, cacheKey=lambda: 1)
    actor = NS(source_epoch=10, backend='diagnostic-video-memory',
               applied_seek_state=lambda: dict(generation=10, load_serial=4),
               observed_properties=lambda: {'time-pos': 1.02, 'path': 'demo.mov', 'video-frame-info': info},
               surface=NS(frame=frame, isVisible=lambda: True, painted_frame_key=1))
    canvas = NS(controller=actor, _media_path='demo.mov', _playback_clock=NS(generation=10, exact_seek_pending=False),
                _startup_state='READY', _playback_source_dead=True)
    assert not player_surface_ready(NS(video=canvas))
    canvas._playback_source_dead = False
    assert player_surface_ready(NS(video=canvas))
