"""The final film picture must still settle after an edit put the cursor at EOF."""
import time
import pytest

from tests.test_playback_lifecycle import _playing_canvas


@pytest.mark.parametrize('rejected', ['stale', 'busy', 'playing', 'pending', 'none'])
def test_paused_terminal_seek_settles_on_its_own_picture_without_moving_cursor(rejected):
    canvas, controller = _playing_canvas(paused=True)
    canvas._navigation_visible = True
    events = []
    canvas.position_changed.connect(events.append)
    try:
        clock = canvas._playback_clock
        target = clock.begin_seek(3899)
        canvas._adopt_playback_snapshot(target, emit=False)
        generation = clock.generation
        controller.source_epoch = generation
        canvas._eof_reached = True
        status = {'time-pos': 3.899, 'pause': True, 'seeking': False,
                  'video-frame-info': {'pts': 116/30, 'picture-type': 'I'}}
        controller.observed.update(status)
        obs = dict(position=3.899, source_generation=generation, actor_sequence=5, source='picture',
                   observed_monotonic_ts=time.monotonic(), seek_completed=True, paused=True)
        controller.observed_position = lambda: dict(obs)
        if rejected != 'none':
            if rejected == 'stale':
                obs['source_generation'] -= 1
            elif rejected == 'busy':
                controller.observed['seeking'] = True
            elif rejected == 'playing':
                controller.observed['pause'] = False
            else:
                obs['seek_completed'] = False
                controller.observed['video-frame-info'] = {}
            canvas._reconcile_position()
            assert clock.exact_seek_pending and canvas.at_eof and canvas._paused
            obs.update(source_generation=generation, actor_sequence=6, seek_completed=True,
                       observed_monotonic_ts=time.monotonic())
            controller.observed.update(status)
        canvas._reconcile_position()
        assert not clock.exact_seek_pending
        assert canvas.at_eof and canvas._paused and not events
        controller.observed.update({'time-pos': 8., 'pause': False})
        obs.update(actor_sequence=7, position=8.)
        canvas._reconcile_position()
        assert canvas.at_eof and canvas._paused and not events
    finally:
        canvas._timer.stop()
        canvas._sync_timer.stop()
        canvas.close_player()
        canvas.deleteLater()
