"""GUI state regression under a blocked actor. No mpv process or rendering."""
from types import SimpleNamespace
import time

import pytest

from .test_player_recovery_gui import canvas, recovery_fixture, until


def test_failure_latches_across_edit_rebinds_until_user_retries(canvas, monkeypatch):
    video, old = canvas
    entered, release, closes, loads = recovery_fixture(video, old, monkeypatch)
    errors = []
    video.error.connect(errors.append)
    video._recovery_attempts = video.PLAYER_REBUILD_LIMIT
    assert not video._request_player_recovery('injected_timeout')
    assert video._startup_state == 'FAILED' and len(errors) == 1
    video._recovery_window_at = time.monotonic() - 61.
    for i in range(14):
        assert not video._request_player_recovery('mpv_transport_stalled')
        video._reconcile_position()
        assert not video.switch_media_at_async(f'{i}.edl', '', source_seconds=2., project_ms=2000)
        assert not video.switch_media_async('source.mp4')
    assert not closes and not loads and len(errors) == 1
    try:
        assert video.revive_dead_source(paused=False)
        assert entered.wait(1)
        assert video._recovery_request['intent']['playing']
        assert not video._recovery_blocked and video._sync_timer.isActive()
    finally:
        release.set()
    until(lambda: video._recovery_request is None)
    assert len(closes) == len(loads) == 1


def test_current_project_cannot_refresh_budget_by_changing_paths(canvas, monkeypatch):
    video, controller = canvas
    page = SimpleNamespace(project=object(), _studio_trace=lambda *a, **kw: None)
    monkeypatch.setattr(video, '_studio_page', lambda: page)
    monkeypatch.setattr(controller, 'post_load_at', lambda *a, **kw: True)
    monkeypatch.setattr(controller, 'post_set_speed', lambda *a: True)
    video._media_path = 'source.mp4'
    video._recovery_owner = video._recovery_owner_for(video._media_path)
    video._recovery_attempts = 1
    video.load('new.edl', start_seconds=0.)
    assert video._recovery_attempts == 1
    video._fail_player_recovery('manual retry required')
    video.load('second.edl', start_seconds=0.)
    assert video._startup_state == 'FAILED'
    assert video._media_path == 'new.edl'
    page.project = object()
    video.load('second.edl', start_seconds=0.)
    assert video._recovery_attempts == 0
    assert not video.playback_source_dead
    assert video._startup_state == 'MEDIA_OPENING'


def test_queued_expiry_waits_for_health_then_rebinds_once_and_hands_over(canvas, monkeypatch):
    video, controller = canvas
    video._media_path = 'A.mp4'
    video._base_time = 3.
    calls = []
    monkeypatch.setattr(video, '_restore_player_intent', lambda current, intent: calls.append((current, intent)))
    commands = controller.transport
    old = commands.issue('seek', controller.source_epoch)
    commands.finish(old, 'timeout')
    video._reconcile_expired_command(old, dict(last_exchange_ok_ts=old.submitted, seconds_since_exchange=2.))
    video._reconcile_expired_command(old, dict(last_exchange_ok_ts=old.deadline, active_command_id=old.command_id))
    assert not calls and commands.check_deadlines() is old
    video._reconcile_expired_command(old, dict(last_exchange_ok_ts=old.deadline))
    assert len(calls) == 1 and calls[0][0] is controller and calls[0][1]['seconds'] == 3.
    assert video._recovery_attempts == 0
    asked = []
    monkeypatch.setattr(video, '_request_player_recovery', lambda reason: asked.append(reason) or True)
    repeated = commands.issue('load', controller.source_epoch)
    commands.finish(repeated, 'timeout')
    video._reconcile_expired_command(repeated, dict(last_exchange_ok_ts=repeated.deadline))
    # The reload has not brought the picture back: no second one, the bounded replacement decides.
    assert asked == ['commands_keep_expiring'] and len(calls) == 1 and not video._recovery_blocked


def test_late_pause_success_does_not_issue_another_seek_or_unpause(canvas, monkeypatch):
    video, controller = canvas
    controller._remember_desired('pause', ['set_property', 'pause', False])
    controller._actor._remember_property('pause', False)
    commands = controller.transport
    old = commands.issue('pause', controller.source_epoch)
    commands.finish(old, 'timeout')
    monkeypatch.setattr(controller, 'post_set_paused', lambda *a, **kw: (_ for _ in ()).throw(AssertionError()))
    video._reconcile_expired_command(old, dict(last_exchange_ok_ts=old.deadline))
    assert commands.check_deadlines() is None
    assert video._last_local_retry is None and not video._recovery_request


def test_terminal_failure_revokes_stale_seek_and_parks_once(canvas, monkeypatch):
    import threading
    video, controller = canvas
    video._media_path = 'A.mp4'
    busy, release = threading.Event(), threading.Event()
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    actor = controller._actor
    actor.post(lambda: (busy.set(), release.wait(2)))
    assert busy.wait(1)
    try:
        assert controller.post_set_paused(False)
        assert controller.post_seek(8., generation=10)
        video._fail_player_recovery('decoder unavailable')
        video._fail_player_recovery('duplicate')
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert sent == [['set_property', 'pause', True]]
    assert not controller.applied_seek_state()
    assert controller.transport.status()['state'] == 'Error'
    assert controller.transport.status()['pending'] == 0


@pytest.mark.parametrize('variant', ['already_requested_pause', 'queue_over_2s', 'new_media'])
def test_failure_park_after_inflight_unpause(canvas, monkeypatch, variant):
    import threading
    video, controller = canvas
    actor = controller._actor
    video._media_path = 'initial.mp4'
    entered, release = threading.Event(), threading.Event()
    sent = []

    def send(cmd):
        if cmd == ['set_property', 'pause', False]:
            entered.set()
            assert release.wait(5)
        sent.append(cmd)
        return {}

    monkeypatch.setattr(controller, '_send', send)
    assert controller.post_set_paused(False)
    assert entered.wait(1)
    try:
        if variant == 'already_requested_pause':
            assert controller.post_set_paused(True)
            assert video._paused and controller.requested_pause() is True
        video._fail_player_recovery('failed')
        video._fail_player_recovery('duplicate')
        if variant == 'queue_over_2s':
            time.sleep(2.25)
        if variant == 'new_media':
            assert controller.post_load('next.mp4')
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert sent[0] == ['set_property', 'pause', False]
    if variant == 'new_media':
        assert [cmd[0] for cmd in sent] == ['set_property', 'loadfile']
    else:
        assert sent[1:] == [['set_property', 'pause', True]]
        assert controller.requested_pause() is True
        assert controller.transport.status()['state'] == 'Error'


@pytest.mark.parametrize('include_load', [False, True])
def test_seek_intent_survives_pause_and_speed_queue_expiry(canvas, monkeypatch, include_load):
    import threading
    from twobyteasr.playback import player_commands
    video, controller = canvas
    video._media_path = 'clip.mp4'
    actor = controller._actor
    entered, release = threading.Event(), threading.Event()
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    now = [time.monotonic()]
    monkeypatch.setattr(player_commands, 'monotonic', lambda: now[0])
    actor.post(lambda: (entered.set(), release.wait(3)))
    assert entered.wait(1)
    try:
        if include_load:
            assert controller.post_load_at('clip.mp4', 1., generation=1, paused=True)
        actor._remember_property('pause', True)
        assert controller.post_seek(3.5, generation=2)
        assert controller.post_set_paused(True)
        assert controller.post_set_speed(2.)
        now[0] += 2.25
        expired = controller.transport.check_deadlines()
        assert expired.kind == ('load' if include_load else 'seek')
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert not sent
    video._reconcile_expired_command(expired, dict(last_exchange_ok_ts=now[0]))
    actor.call(lambda: None, 1)
    loads = [cmd for cmd in sent if cmd[0] == 'loadfile']
    assert len(loads) == 1 and loads[0][-1]['start'] == '3.500000'
    assert loads[0][-1]['pause'] == 'yes' and not video._startup_play_requested
    assert ['set_property', 'speed', 2.] in sent
    assert controller.transport.check_deadlines() is None


def test_speed_reconciliation_uses_latest_requested_rate(canvas, monkeypatch):
    video, controller = canvas
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    controller._actor._remember_property('speed', 1.)
    controller._remember_desired('speed', ['set_property', 'speed', 2.])
    ticket = controller.transport.issue('speed', 1)
    controller.transport.finish(ticket, 'timeout')
    assert controller.transport.check_deadlines() is ticket
    video._reconcile_expired_command(ticket, dict(last_exchange_ok_ts=ticket.deadline))
    controller._actor.call(lambda: None, 1)
    assert sent == [['set_property', 'speed', 2.]]


@pytest.mark.parametrize('want_play', [False, True])
def test_recovery_pause_reconciliation_must_respect_ui_and_pcm_gate(canvas, monkeypatch, want_play):
    video, controller = canvas
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    controller._actor._remember_property('pause', True)
    controller._remember_desired('pause', ['set_property', 'pause', False])
    old = controller.transport.issue('pause', 1)
    controller.transport.finish(old, 'timeout')
    video._navigation_visible = True
    video._startup_state = 'RECOVERING'
    video._startup_play_requested = True
    video.set_paused(not want_play)
    video._reconcile_expired_command(old, dict(last_exchange_ok_ts=old.deadline))
    controller._actor.call(lambda: None, 1)
    assert ['set_property', 'pause', False] not in sent
    assert video._startup_play_requested is want_play
    if not want_play:
        assert controller.requested_pause() is True
    video._startup_state = 'READY'
    video.playback_ready = lambda: False
    video.resume_requested_playback()
    controller._actor.call(lambda: None, 1)
    assert ['set_property', 'pause', False] not in sent
    if want_play:
        assert video._buffered_play_pending
        video.playback_ready = lambda: True
        video._advance_buffered_play()
        controller._actor.call(lambda: None, 1)
        assert sent.count(['set_property', 'pause', False]) == 1


def test_expired_unpause_keeps_play_gated_when_decoder_is_still_paused(canvas, monkeypatch):
    video, controller = canvas
    video._startup_state = 'RECOVERING'
    video._startup_play_requested = True
    controller._remember_desired('pause', ['set_property', 'pause', False])
    controller._actor._remember_property('pause', True)
    command = controller.transport.issue('pause', 2)
    controller.transport.finish(command, 'timeout')
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    video._reconcile_expired_command(command, dict(last_exchange_ok_ts=command.deadline))
    controller._actor.call(lambda: None, 1)
    assert video._startup_play_requested and not sent
    actor = SimpleNamespace(_exchange_on_pipe=lambda cmd, **kw: sent.append(cmd))
    controller._restore_desired_state(actor)
    assert not sent


def test_expiry_of_speed_and_pause_can_be_reconciled_independently(canvas, monkeypatch):
    video, controller = canvas
    sent = []
    monkeypatch.setattr(controller, '_send', lambda cmd: sent.append(cmd) or {})
    controls = controller.transport
    for name, observed, desired in [('speed', 1., 2.), ('pause', False, True)]:
        controller._actor._remember_property(name, observed)
        controller._remember_desired(name, ['set_property', name, desired])
        ticket = controls.issue(name, 2)
        controls.finish(ticket, 'timeout')
    for kind in ('speed', 'pause'):
        expired = controls.check_deadlines()
        assert expired.kind == kind
        video._reconcile_expired_command(expired, dict(last_exchange_ok_ts=expired.deadline))
    controller._actor.call(lambda: None, 1)
    assert not video._recovery_blocked and controls.check_deadlines() is None
    assert sent == [['set_property', 'speed', 2.], ['set_property', 'pause', True]]
