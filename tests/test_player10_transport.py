"""Replay decoder stalls and the post-edit hold without an mpv process."""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.playback.studio_mpv import MpvController, _MpvCommandActor


class Pipe:
    def __init__(self):
        self.writes = []
        self.inbox = b''

    def read_ready(self, timeout):
        data, self.inbox = self.inbox, b''
        return data

    def write(self, data):
        self.writes.append(json.loads(data))

    def close(self):
        pass


@pytest.fixture
def player(tmp_path, monkeypatch):
    exe = tmp_path / 'mpv.exe'
    exe.touch()
    controller = MpvController(exe)
    controller._process = SimpleNamespace(poll=lambda: None)
    heartbeat = _MpvCommandActor._heartbeat
    monkeypatch.setattr(_MpvCommandActor, '_heartbeat', lambda self: None)
    actor = controller._actor = _MpvCommandActor(controller)
    actor.pulse = lambda: heartbeat(actor)
    actor._pipe = Pipe()
    try:
        yield controller, actor
    finally:
        actor.close()


def test_decoder_stall_does_not_reconnect_or_delay_seek(player):
    controller, actor = player

    def replay():
        pipe = actor._pipe
        actor.pulse()
        first = pipe.writes[0]['request_id']
        actor.pulse()
        assert len(pipe.writes) == 1
        actor._last_exchange_ok_ts -= 1.
        actor._probe = (first, time.monotonic() - .1, *actor._probe[2:])
        actor.pulse()
        assert actor.status()['heartbeat_timeouts'] == 1
        assert actor.status()['transport_failures'] == 0  # Late is not broken.
        assert not actor._degraded  # One delayed probe does not cancel play intent.
        actor.begin_seek(7, 2.)
        # Delayed old probes and a current seek ack share one read.
        pipe.inbox = b''.join(json.dumps(dict(request_id=i, error='success', data=42.)).encode() + b'\n'
                              for i in (first, first + 1, first + 2))
        ack = actor.exchange(['seek', 2., 'absolute+exact'])
        assert ack['request_id'] == first + 2
        assert actor._probe is None
        assert actor.position_observation()['position'] is None
        assert controller.source_alive()
        assert actor._pipe is pipe
        assert not actor._reconnect_attempts
        assert not actor._transport_failures

    actor.call(replay, 1)


def test_unanswered_probes_end_the_player_after_the_outage_budget_only(player):
    controller, actor = player

    def replay():
        actor.pulse()
        actor._last_exchange_ok_ts -= 2
        for _ in range(3):
            probe = actor._probe
            actor._probe = (probe[0], time.monotonic() - .1, *probe[2:])
            actor.pulse()
        assert not actor.recovery_exhausted()  # Three questions in a moment are no silence of seconds.
        actor._outage_started -= actor.OUTAGE_BUDGET_S
        assert actor.recovery_exhausted()
        assert not controller.source_alive()
        writes = len(actor._pipe.writes)
        actor.pulse()
        assert len(actor._pipe.writes) == writes

    actor.call(replay, 1)


def test_heartbeat_cannot_overwrite_more_recent_observation(player):
    controller, actor = player

    def replay():
        actor.pulse()
        actor._remember_property('time-pos', 4.5)
        actor._pipe.inbox = b'{"request_id":1,"error":"success","data":1.0}\n'
        actor._drain_property_events()
        assert actor._probe is None
        assert controller.observed_position()['position'] == 4.5

    actor.call(replay, 1)


def test_seek_flood_preserves_latest_and_discards_late_ack(player, monkeypatch):
    controller, actor = player
    started, release = threading.Event(), threading.Event()
    sent = []

    def send(command):
        sent.append(command[1])
        if len(sent) == 1:
            started.set()
            release.wait(2)
        return {}

    monkeypatch.setattr(controller, '_send', send)
    controller.transport.timeline(SimpleNamespace(_studio_state_runtime=SimpleNamespace(revision=652)))
    try:
        assert controller.post_seek(4., generation=973)
        assert started.wait(1)
        for index in range(974, 1074):
            assert controller.post_seek(index / 1000, generation=index)
        assert actor.status()['queue_depth'] == 1
        assert not controller.post_seek(9., generation=974)
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert sent == [4., 1.073]
    status = controller.actor_status()['transport']
    assert status['counts'] == {'submitted': 101, 'superseded': 100, 'completed': 1}
    assert status['last']['revision'] == 652
    assert status['last']['command_id'] == controller.applied_seek_state()['command_id']
    assert len({r['command_id'] for r in controller.transport.history()}) == 101


def test_backpressure_reserves_transport_slot(player):
    _, actor = player
    started, release = threading.Event(), threading.Event()
    assert actor.post(lambda: (started.set(), release.wait(2)))
    assert started.wait(1)
    try:
        for _ in range(actor.QUEUE_LIMIT):
            assert actor.post(lambda: None)
        assert not actor.post(lambda: None)
        assert actor.post(lambda: None, coalesce_key='pause')
        assert actor.status()['queue_rejections'] == 1
    finally:
        release.set()


def test_player_states_timeout_and_cancel(monkeypatch):
    from twobyteasr.playback import player_commands
    commands = player_commands.PlayerCommands('test')
    assert commands.status()['state'] == 'Idle'
    commands.bind(1, True)
    commands.observed(True, ready=True)
    commands.observed(False)
    commands.timeline(SimpleNamespace(_studio_state_runtime=SimpleNamespace(revision=85)))
    commands.issue('seek', 1)
    commands.recovering()
    commands.bind(2, True)
    ticket = commands.issue('load', 2)
    monkeypatch.setattr(player_commands, 'monotonic', lambda: ticket.deadline + .001)
    assert not commands.current(ticket)
    commands.close()
    assert [r['outcome'] for r in commands.history()] == ['cancelled', 'timeout']
    status = commands.status()
    assert status['pending'] == 0
    assert status['transitions'] == ['Loading', 'Ready', 'Paused', 'Playing', 'UpdatingTimeline',
                                     'Playing', 'Seeking', 'Recovering', 'Loading', 'Error', 'Closing']


def test_inflight_deadline_rejects_ack_without_newer_seek(player, monkeypatch):
    from twobyteasr.playback import player_commands
    controller, actor = player
    started, release = threading.Event(), threading.Event()
    now = [10.]
    monkeypatch.setattr(player_commands, 'monotonic', lambda: now[0])
    monkeypatch.setattr(controller, '_send', lambda command: (started.set(), release.wait(2)))
    try:
        assert controller.post_seek(1., generation=9)
        assert started.wait(1)
        now[0] = 12.01
        assert controller.transport.check_deadlines().source_epoch == 9
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert not controller.applied_seek_state()
    assert controller.transport.status()['counts'] == {'submitted': 1, 'timeout': 1}


def test_deferred_seek_keeps_id_and_newer_seek_wins(player, monkeypatch):
    controller, actor = player
    controller._begin_subtitle_media('source.mp4')
    sent = []
    monkeypatch.setattr(controller, '_send', lambda command: sent.append(command) or {})
    monkeypatch.setattr(controller, 'get_property', lambda *args: 'source.mp4')
    assert controller.post_seek(2., generation=970)
    actor.call(lambda: None, 1)
    assert controller.transport.status()['pending'] == 1
    assert controller.post_seek(3.608, generation=974)
    actor.call(lambda: None, 1)
    ticket = controller._pending_media_seek[4]
    controller._subtitle_file_loaded()
    actor.call(lambda: None, 1)
    actor.call(lambda: None, 1)
    assert sent == [['seek', 3.608, 'absolute+exact']]
    assert controller.applied_seek_state()['command_id'] == ticket.command_id
    assert controller.transport.status()['counts'] == {'submitted': 2, 'completed': 1, 'superseded': 1}


def test_recovery_projects_latest_edit_and_user_intent_on_replacement():
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    seen = []
    project = SimpleNamespace(_studio_state_runtime=SimpleNamespace(revision=651))
    intent = dict(project=project, path='prior.mp4', seconds=4., project_seconds=None,
                  generation=8, playing=True, revision=651, request=None, open_generation=None,
                  streaming=False)
    token = dict(cancel=threading.Event(), intent=intent)
    video = SimpleNamespace(_recovery_request=token, _media_path='prior.mp4', _load_generation=8,
        _request_native_region_sync=lambda **kwargs: None, _recovery_attempts=1,
        _apply_preview_scale=lambda: seen.append('scale'), _native_subtitle_visible=False,
        set_paused=lambda paused: intent.update(playing=not paused), _paused=True, controller=None,
        set_speed=lambda speed: seen.append(('speed', speed)))
    timeline = SimpleNamespace(_bounded_time_ms=lambda value: value, set_playhead=lambda value: None)
    page = SimpleNamespace(video=video, project=project, timeline=timeline,
        _sync_play_button=lambda paused: seen.append(('pause', paused)),
        _apply_active_video_track_volume=lambda track: seen.append('volume'),
        _seek=lambda seconds, **kwargs: seen.append(('seek', seconds)),
        _preview_timer=SimpleNamespace(start=lambda ms: None))
    video._studio_page = lambda: page
    StudioPlaybackFlowMixin._seek(page, 2.)
    StudioPlaybackFlowMixin._seek(page, 4.)
    assert intent['timeline_ms'] == 4000
    StudioPlaybackFlowMixin._toggle_playback(page)
    assert not intent['playing']
    intent['speed'] = 1.25
    project._studio_state_runtime.revision = 652
    timeline.playhead_ms = 3608
    new = SimpleNamespace(post_set_subtitle_visible=lambda visible: seen.append(('subtitle', visible)))
    MpvCanvas._receive_player_recovery(video, token, new, '')
    assert seen == [('pause', True), ('seek', 3.608), ('pause', True), ('speed', 1.25),
                    'scale', 'volume', ('subtitle', False)]
    assert not video._startup_play_requested and video.controller is new


@pytest.mark.parametrize('block', ['pause', 'open'])
def test_same_cut_replacement_still_sends_outpoint(player, monkeypatch, block):
    controller, actor = player
    controller._begin_subtitle_media('clip.mp4')
    controller._subtitle_media_ready = True
    entered, release = threading.Event(), threading.Event()

    class DelayedAck(Pipe):
        def write(self, data):
            super().write(data)
            self.inbox = json.dumps(dict(request_id=self.writes[-1]['request_id'], error='success')).encode() + b'\n'

        def read_ready(self, timeout):
            if block == 'pause' and self.inbox and len(self.writes) == 1:
                entered.set()
                assert release.wait(1)
            return super().read_ready(timeout)

    pipe = actor._pipe = DelayedAck()
    original_open = actor._open_pipe

    def open_pipe(timeout):
        if block == 'open' and len(pipe.writes) == 1:
            entered.set()
            assert release.wait(1)
        original_open(timeout)

    monkeypatch.setattr(actor, '_open_pipe', open_pipe)
    try:
        assert controller.post_seek(1., generation=1, source_out_ms=6000)
        assert entered.wait(1)
        assert controller.post_seek(2., generation=2, source_out_ms=6000)
    finally:
        release.set()
    actor.call(lambda: None, 1)
    assert controller.post_source_out(6000)
    actor.call(lambda: None, 1)
    assert [r['command'] for r in pipe.writes] == [
        ['set_property', 'pause', True], ['set_property', 'pause', True],
        ['set_property', 'file-local-options/end', '5.999999'],
        ['seek', 2., 'absolute+exact']]
    assert controller._source_out_applied == (1, 6000)
    assert controller.applied_seek_state()['generation'] == 2
    assert not actor.status()['degraded']
    assert not actor.status()['reconnect_attempts']


def test_activation_during_unattached_startup_and_real_exit(player):
    from twobyteasr.studio.canvas_reconcile import CanvasReconcileMixin
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
    calls = []
    controller, _ = player
    page = SimpleNamespace(project=object(), session=SimpleNamespace(generation=4),
                           isVisible=lambda: True, _project_view_state='open')
    page._foreground_transport_owner = (id(page.project), 4)
    timer = SimpleNamespace(isActive=lambda: True)
    class Canvas(CanvasReconcileMixin):
        _media_path = 'clip.mp4'
        _navigation_visible = _paused = True
        _eof_reached = _clock_only = _media_attached = False
        _startup_state = 'MEDIA_OPENING'
        _load_generation = 5
        _sync_timer = _timer = timer
        _recovery_request = controller = None
        _initial_player_request = dict(intent=dict(project=page.project, generation=5, path='clip.mp4'),
                                       deadline=time.monotonic()+15)
        def _studio_page(self): return page
        def _external_clock_active(self): return False
        def _enter_playback_source_dead(self, reason): calls.append(('dead', reason))
        def _request_player_recovery(self, reason): calls.append(('recover', reason))
        def _fail_player_recovery(self, detail): calls.append(('timeout', detail))
    video = page.video = Canvas()
    page._position_changed = lambda *a, **kw: calls.append(('stale', 'position'))
    video.visual_position = lambda: 0.
    video._playback_clock = SimpleNamespace(generation=0)
    page.timeline = SimpleNamespace(restore_transport_paint=lambda: None, playhead_ms=0, _scrub_drag=False)
    page._studio_trace = lambda *a, **kw: None
    StudioPlaybackFlowMixin._restore_foreground_transport(page)
    video._reconcile_position()
    assert calls == []
    token = video._initial_player_request
    token['deadline'] = time.monotonic()-1
    video._reconcile_position()
    assert calls[-1][0] == 'timeout'
    assert video._initial_player_request is None
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    closed = threading.Event()
    MpvCanvas._receive_initial_player(video, token, SimpleNamespace(close=closed.set), '')
    assert closed.wait(1) and video.controller is None
    video._reconcile_position()
    assert calls[-1] == ('dead', 'mpv_process_exited')
    video.controller = controller
    controller._process = SimpleNamespace(poll=lambda: 1)
    video._reconcile_position()
    assert calls[-1] == ('recover', 'mpv_process_exited')


def test_timed_out_pause_is_not_replayed_or_reconnected(player, monkeypatch):
    from twobyteasr.playback.studio_mpv import MpvIPCTimeoutError
    controller, actor = player
    pipe = actor._pipe

    def simulate_busy_decoder(*args, **kwargs):
        raise MpvIPCTimeoutError('delayed pause after GPU pressure')

    monkeypatch.setattr(actor, '_readline_with_timeout', simulate_busy_decoder)
    assert controller.post_set_paused(False)
    actor.call(lambda: None, 1)
    assert [row['command'] for row in pipe.writes] == [['set_property', 'pause', False]]
    expired = controller.transport.check_deadlines()
    assert expired.kind == 'pause' and actor._degraded
    assert actor._pipe is pipe and actor._reconnect_attempts == 0

    def late_reply():
        actor.pulse()
        assert pipe.writes[-1]['command'] == ['get_property', 'time-pos']
        pipe.inbox = (b'{"request_id":1,"error":"success","data":9999}\n'
                      b'{"event":"property-change","name":"pause","data":false}\n'
                      b'{"request_id":2,"error":"success","data":4.125}\n')
        actor._drain_property_events()

    actor.call(late_reply, 1)
    assert controller.source_alive()
    assert controller.observed_position()['position'] == 4.125
    assert controller.observed_property('pause') is False
    # The pause was done, late. Nobody has to ask for it again.
    assert not controller.transport.claim_expiry(expired)
    assert controller.transport.check_deadlines() is None
    assert len(pipe.writes) == 2 and actor._pipe is pipe


def test_final_probe_vetoes_rebuild_without_adopting_old_time(player):
    from twobyteasr.playback.studio_mpv import MpvRecoveryExhaustedError
    controller, actor = player

    def replay():
        pipe = actor._pipe
        actor.pulse()
        actor._last_exchange_ok_ts -= 3
        for _ in range(3):
            actor._probe = (actor._probe[0], time.monotonic() - .1, *actor._probe[2:])
            actor.pulse()
        actor._outage_started -= actor.OUTAGE_BUDGET_S
        assert actor.recovery_exhausted()
        with pytest.raises(MpvRecoveryExhaustedError):
            actor.exchange(['get_property', 'time-pos'])
        assert actor._pipe is pipe
        actor._probe = (actor._probe[0], time.monotonic() - .1, *actor._probe[2:])
        pipe.inbox = b'{"request_id":%d,"error":"success","data":12.5}\n' % actor._probe[0]
        actor._drain_property_events()
        assert controller.source_alive() and not actor._degraded
        assert controller.observed_position()['position'] is None

    actor.call(replay, 1)


def test_failure_park_uses_one_bounded_exchange_even_after_budget_exhaustion(player, monkeypatch):
    controller, actor = player
    pipe = actor._pipe
    actor._transport_failures = actor.MAX_TRANSPORT_FAILURES
    waits = []

    def reply(timeout, *, deadline):
        waits.append((timeout, deadline - time.monotonic()))
        return b'{"request_id":1,"error":"success"}\n'

    monkeypatch.setattr(actor, '_readline_with_timeout', reply)
    controller.transport.fail()
    assert controller.post_failure_park()
    actor.call(lambda: None, 1)
    assert [row['command'] for row in pipe.writes] == [['set_property', 'pause', True]]
    assert len(waits) == 1 and 0 < waits[0][1] <= waits[0][0] == 2.
    assert actor._reconnect_attempts == 0
    assert actor.recovery_exhausted() and controller.transport.status()['state'] == 'Error'


def test_failure_park_cannot_reach_replacement_actor(player, monkeypatch):
    controller, actor = player
    queued, sent = [], []
    monkeypatch.setattr(actor, 'post', lambda callback, **kw: queued.append(callback) or True)
    monkeypatch.setattr(controller, '_send', lambda command: sent.append(command))
    assert controller.post_failure_park()
    monkeypatch.setattr(controller, '_actor', object())
    queued.pop()()
    assert not sent


def test_prompt_replies_do_not_turn_the_seek_poll_into_a_busy_loop(player, monkeypatch):
    """Each reply wakes the actor. Only the cadence may send the next probe."""
    from twobyteasr.playback import studio_mpv
    controller, actor = player

    class PromptPipe(Pipe):
        def write(self, data):
            super().write(data)
            self.inbox += json.dumps(dict(request_id=self.writes[-1]['request_id'],
                                          error='success', data=6.)).encode() + b'\n'

        def wait_activity(self, wake, timeout):
            if not self.inbox:
                time.sleep(timeout)

    class CoarseClock:
        """A 15.6 ms monotonic step where (tick + .008) - tick rounds above .008."""
        start = time.perf_counter()

        def __getattr__(self, name):
            return getattr(time, name)

        def monotonic(self):
            return 89290.828 + (time.perf_counter() - self.start) // .015625 * .015625

    assert (89290.828 + .008) - 89290.828 > .008
    clock = CoarseClock()
    pipe = PromptPipe()

    def arm():
        actor._pipe = pipe
        monkeypatch.setattr(studio_mpv, 'time', clock)
        monkeypatch.setattr(_MpvCommandActor, '_heartbeat', lambda self: self.pulse())
        actor._seek_poll_until = clock.monotonic() + 10

    actor.call(arm, 1)
    time.sleep(.2)
    sent = len(pipe.writes)
    assert 3 <= sent <= 30, sent
