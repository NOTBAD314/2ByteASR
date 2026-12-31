"""The long editing run's failures, replayed on a player the test controls."""
import pytest

from twobyteasr.playback.card_pressure import Card
from tests.player_simulator import World, retire_canvas, simulated_canvas


@pytest.fixture
def world(monkeypatch):
    import twobyteasr.studio.studio_video_canvas  # noqa: F401  (its clocks are replaced below)
    return World(monkeypatch)


@pytest.fixture
def canvas(world, tmp_path, monkeypatch):
    video, page = simulated_canvas(world, tmp_path, monkeypatch)
    yield video, world
    retire_canvas(video)
    from twobyteasr.system.resource_governor import GLOBAL_RESOURCE_GOVERNOR
    GLOBAL_RESOURCE_GOVERNOR.set_card_short(False)


def media(tmp_path, name='A.mp4'):
    path = tmp_path / name
    path.touch()
    return str(path)


def play(video, world, path, seconds=5.):
    world.ui(video.load)(path, start_seconds=seconds)
    assert world.run(3, until=lambda: video._startup_state == 'READY')
    world.ui(video.set_paused)(False)
    assert world.run(3, until=lambda: world.player.properties['pause'] is False)
    world.run(.5)


def test_an_ordinary_session_plays(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    at = world.player.properties['time-pos']
    world.run(2)
    assert world.player.properties['time-pos'] > at + 1.9
    assert abs(video.visual_position() - world.player.properties['time-pos']) < .1
    assert not world.ui_waits and len(world.players) == 1


def healthy(video, world, *, players=1):
    """The preview is alive again by itself, on as few processes as needed."""
    assert video._startup_state == 'READY'
    assert not video._recovery_blocked and not video.playback_source_dead
    assert len(world.players) == players
    assert not world.ui_waits


def test_a_new_player_waits_for_play_on_its_first_picture(canvas, tmp_path):
    """The page's first binding names no pause: a player that ran on left the position it was asked for."""
    video, world = canvas
    assert world.ui(video.switch_media_at_async)(media(tmp_path), '', source_seconds=5., project_ms=5000)
    world.run(3)
    assert world.player.properties['pause'] is True and world.player.properties['time-pos'] == 5.
    assert video._paused
    world.ui(video.set_paused)(False)
    world.run(2)
    assert world.player.properties['time-pos'] > 6.


def test_a_busy_core_is_not_a_dead_player(canvas, tmp_path):
    # 27 minutes into the long run: the card is full, the core answers nothing
    # for seconds, the process and its connections are fine.
    video, world = canvas
    play(video, world, media(tmp_path))
    at = world.player.properties['time-pos']
    world.player.busy(6)
    world.run(9)
    healthy(video, world)
    assert world.player.properties['pause'] is False
    assert world.player.properties['time-pos'] > at + 1.5
    assert not any('重新打开' in m for m in video.messages)
    assert not world.player.ran('loadfile')[1:]


def test_two_busy_spells_within_a_minute_do_not_end_the_preview(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    for target in (20., 40.):
        world.player.busy(5)
        world.ui(video.seek)(target)
        world.run(12)
        healthy(video, world)
        assert target <= world.player.properties['time-pos'] < target + 9
    assert len(world.player.ran('loadfile')) == 1


def test_only_the_latest_of_many_cuts_reaches_a_busy_player(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.busy(5)
    before = len(world.player.ran('seek'))
    for index in range(20):                       # Q/W held down
        world.user(index / 10, video.seek, 30. + index)
    world.run(10)
    healthy(video, world)
    seeks = [command[1] for command in world.player.ran('seek')[before:]]
    assert seeks[-1] == pytest.approx(49.)
    assert len(seeks) <= 3                        # the one already sent, then the newest
    assert 49. <= world.player.properties['time-pos'] < 56.


def test_a_pause_during_a_busy_spell_is_kept(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.busy(4)
    world.user(1, video.set_paused, True)
    world.run(9)
    healthy(video, world)
    assert world.player.properties['pause'] is True and video._paused
    at = world.player.properties['time-pos']
    world.run(3)
    assert world.player.properties['time-pos'] == at


def test_new_media_during_a_busy_spell_gets_nothing_of_the_old(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.busy(4)
    second = media(tmp_path, 'B.mp4')
    world.user(0, video.seek, 90.)
    world.user(.3, video.load, second, start_seconds=7.)
    world.run(9)
    healthy(video, world)
    assert world.player.properties['path'] == second
    assert world.player.properties['time-pos'] == pytest.approx(7.)
    when = next(at for at, command in world.player.executed if command[:2] == ['loadfile', second])
    assert not [c for at, c in world.player.executed if at > when and c[0] == 'seek' and c[1] == 90.]


def test_a_dead_process_is_replaced_once_even_on_a_slow_card(canvas, tmp_path):
    # 1602-1612 s of the second run: the replacement needed seconds to create
    # its device, was called dead, and the preview stayed down for good.
    video, world = canvas
    from tests.player_simulator import SimPlayer
    path = media(tmp_path)
    play(video, world, path)

    def slow():
        player = SimPlayer(world)
        player.busy(6)
        return player
    world.make = slow
    world.player.exit()
    world.run(14)
    healthy(video, world, players=2)
    assert world.player.properties['path'] == path
    assert world.player.properties['pause'] is False


def test_a_frozen_process_is_dead(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    first = world.player
    first.freeze(1000)
    started = world.now
    assert world.run(8, until=lambda: world.player is not first)
    assert world.now - started < 5
    world.run(3)
    healthy(video, world, players=2)
    assert world.player.properties['pause'] is False


def test_a_hopeless_player_is_not_restarted_forever(canvas, tmp_path):
    video, world = canvas
    from tests.player_simulator import SimPlayer
    play(video, world, media(tmp_path))

    def frozen():
        player = SimPlayer(world)
        player.freeze(1e6)
        return player
    world.make = frozen
    world.player.freeze(1e6)
    for second in range(300):
        world.user(second, video.seek, 10. + second % 7)
    world.run(300)
    assert len(world.players) <= 4
    assert video._startup_state == 'FAILED'
    assert len(video.messages) <= 6


def test_missing_frames_are_not_a_dead_player(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.no_frames(6)
    world.run(9)
    healthy(video, world)
    assert not world.player.ran('loadfile')[1:]


def test_lost_and_slow_replies_do_not_replace_the_player(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    lost = []

    def fault(command):
        if command[0] == 'seek' and not lost:
            lost.append(command)
            return None                           # mpv ran it, its answer never arrives
        return .3 if command[0] == 'get_property' else 0
    world.player.fault = fault
    world.ui(video.seek)(33.)
    world.run(12)
    healthy(video, world)
    assert lost and 33. <= world.player.properties['time-pos'] < 46.


def test_a_quickly_changing_plan_ends_on_the_last_one(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    files = [media(tmp_path, f'{index}.edl') for index in range(10)]
    world.player.busy(1.5)
    for index, path in enumerate(files):
        world.user(index * .08, video.switch_media_at_async, path, '', source_seconds=index, project_ms=index * 1000)
    world.run(6)
    healthy(video, world)
    assert world.player.properties['path'].endswith('9.edl')
    assert len(world.player.ran('loadfile')) <= 4


def test_a_seek_does_not_flood_the_pipe_with_probes(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.received.clear()
    world.ui(video.seek)(50.)
    world.run(.35)
    probes = [c for _, c in world.player.received if c == ['get_property', 'time-pos']]
    assert len(probes) <= 60
    world.player.received.clear()
    world.player.busy(1.4)
    world.run(1.4)
    waiting = [c for _, c in world.player.received if c[0] not in world.player.LOCAL]
    assert len(waiting) <= 3                      # nothing piles up behind a silent core


def test_eight_bad_minutes_leave_a_working_preview(canvas, tmp_path):
    # Minutes 27 to 34: cuts, seeks and playback go on while the core stands
    # still again and again. 22 restarts and 54 failures were counted there.
    video, world = canvas
    play(video, world, media(tmp_path))
    first = world.player
    for spell in range(48):
        world.user(spell * 10, lambda: world.player.busy(5.5))
        world.user(spell * 10 + 1, video.seek, 20. + spell)
        world.user(spell * 10 + 3, video.set_paused, True)
        world.user(spell * 10 + 4, video.set_paused, False)
    world.run(480)
    healthy(video, world)
    assert world.player is first and first.properties['pause'] is False
    assert first.properties['time-pos'] == pytest.approx(video.visual_position(), abs=.2)
    assert not video.messages


SHORT = Card(memory_short=True, busy=True, free=200 << 20, total=16 << 30, load=99)
CALM = Card(memory_short=False, busy=False, free=9 << 30, total=16 << 30, load=20)


def test_a_full_card_is_waited_for(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = SHORT
    world.player.busy(40)
    world.user(37, setattr, world, 'card', CALM)
    world.run(43)
    healthy(video, world)
    assert world.player.properties['pause'] is False
    assert not video.messages


def test_a_core_silent_on_a_calm_card_is_replaced_within_the_old_budget(canvas, tmp_path):
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    first = world.player
    first.busy(1e6)
    started = world.now
    assert world.run(9, until=lambda: world.player is not first)
    assert world.now - started < 5.5
    world.run(3)
    healthy(video, world, players=2)


def test_a_player_that_never_comes_back_on_a_full_card_is_replaced_once(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = SHORT
    world.player.busy(1e6)
    world.run(75)
    healthy(video, world, players=2)


def test_the_preview_returns_when_the_card_is_free_again(canvas, tmp_path):
    # Minute 36 of the long run: the card was free, the preview stayed down.
    video, world = canvas
    from tests.player_simulator import SimPlayer
    path = media(tmp_path)
    play(video, world, path)

    def hopeless():
        player = SimPlayer(world)
        player.freeze(1e6)
        return player
    world.card, world.make = SHORT, hopeless
    world.player.freeze(1e6)
    world.run(120)
    assert video._startup_state == 'FAILED' and len(video.messages) <= 4
    failed = len(world.players)
    world.run(200)
    assert len(world.players) == failed           # nothing is tried while nothing has changed
    world.card, world.make = CALM, lambda: SimPlayer(world)
    world.run(6)
    healthy(video, world, players=failed + 1)
    assert video._paused and world.player.properties['pause'] is True
    assert world.player.properties['path'] == path


def test_a_process_that_listens_late_keeps_its_first_commands(canvas, tmp_path):
    video, world = canvas
    from tests.player_simulator import SimPlayer
    path = media(tmp_path)
    play(video, world, path)

    def late():
        player = SimPlayer(world)
        player.no_new_connections = True
        world.after(7, lambda: setattr(player, 'no_new_connections', False))
        return player
    world.make = late
    world.player.exit()
    world.run(13)
    healthy(video, world, players=2)
    assert world.player.properties['path'] == path and world.player.properties['pause'] is False
    assert len(world.player.ran('loadfile')) == 1


def test_a_full_card_reads_ahead_less_until_it_has_room(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    queues = []
    for name, card in (('1.edl', SHORT), ('2.edl', CALM)):
        world.card = card
        world.ui(video.switch_media_at_async)(media(tmp_path, name), '', source_seconds=1, project_ms=1000)
        world.run(1)
        queues.append(world.player.ran('loadfile')[-1][4]['hwdec-extra-frames'])
    assert queues == ['6', '14']


def test_the_connection_breaks_but_the_process_lives(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.pipes[0].close()
    world.run(4)
    healthy(video, world)


def test_the_export_page_mutes_a_busy_preview_without_waiting(canvas, tmp_path):
    from twobyteasr.exports.studio_export_ui import _post_preview_volume, _preview_volume
    video, world = canvas
    play(video, world, media(tmp_path))
    world.ui(video.controller.post_set_volume)(40.)
    world.run(.2)
    world.player.busy(3)
    before = world.ui(_preview_volume)(video.controller)
    world.ui(_post_preview_volume)(video.controller, 0.)
    world.run(4)
    assert before == 40. and world.player.properties['volume'] == 0.
    healthy(video, world)


def test_closing_the_preview_does_not_wait_for_the_process(canvas, tmp_path):
    import threading
    video, world = canvas
    play(video, world, media(tmp_path))
    controller, player = video.controller, world.player
    waited, release = threading.Event(), threading.Event()

    def wait(timeout=None):
        waited.set()
        release.wait(5)
        return player.code
    player.poll = lambda: None                    # terminated, but its driver has not let go yet
    player.terminate = lambda: None
    player.wait = wait
    world.actors[-1].close = lambda: None
    started = threading.main_thread()
    closing = []
    controller.close, close = lambda: (closing.append(threading.current_thread()), close()), controller.close
    video.close_player()
    assert waited.wait(2) and closing[0] is not started
    release.set()
    closing[0].join(2)


def test_late_and_reordered_replies_change_nothing(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    waits = iter([.45, .02, .3, 0, .4, .1] * 200)
    world.player.fault = lambda command: next(waits)
    for index in range(12):
        world.user(index * .15, video.seek, 20. + index)
    world.run(8)
    healthy(video, world)
    assert 31. <= world.player.properties['time-pos'] < 40.
    assert abs(video.visual_position() - world.player.properties['time-pos']) < .6


def test_cuts_while_playing_do_not_reload_or_stop_the_player(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    for index in range(60):                       # Q and W, twice a second, for half a minute
        world.user(index / 2, video.seek, 20. + (index * 7) % 90)
    world.run(33)
    healthy(video, world)
    assert world.player.properties['pause'] is False
    assert len(world.player.ran('loadfile')) == 1
    assert len(world.player.ran('seek')) <= 62
    assert 20. + (59 * 7) % 90 <= world.player.properties['time-pos'] < 20. + (59 * 7) % 90 + 4


def test_closing_a_project_cancels_what_a_busy_player_still_owes(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.busy(4)
    world.user(.8, video.seek, 77.)
    world.user(1., video.unload_project_media)
    world.run(8)
    assert world.player.properties['path'] is None
    assert not any(command[1] == 77. for command in world.player.ran('seek'))
    second = media(tmp_path, 'next.mp4')
    world.ui(video.load)(second, start_seconds=2.)
    world.run(3)
    healthy(video, world)
    assert world.player.properties['path'] == second


def test_a_closed_project_is_not_revived_when_the_card_is_free(canvas, tmp_path):
    video, world = canvas
    from tests.player_simulator import SimPlayer
    play(video, world, media(tmp_path))

    def hopeless():
        player = SimPlayer(world)
        player.freeze(1e6)
        return player
    world.card, world.make = SHORT, hopeless
    world.player.freeze(1e6)
    world.run(60)
    assert video._recovery_blocked
    world.ui(video.unload_project_media)()
    count = len(world.players)
    world.card = CALM
    world.run(10)
    assert len(world.players) == count


def test_the_page_says_why_the_picture_waits_and_when_it_is_back(canvas, tmp_path):
    from twobyteasr.system.resource_governor import GLOBAL_RESOURCE_GOVERNOR, ResourceKind
    video, world = canvas
    said = []
    video._studio_page()._show_studio_hint = said.append
    play(video, world, media(tmp_path))
    assert not GLOBAL_RESOURCE_GOVERNOR.should_yield(ResourceKind.PROXY)
    world.card = SHORT
    world.player.busy(8)
    world.run(6)
    assert len(said) == 1 and '自动恢复' in said[0]
    assert GLOBAL_RESOURCE_GOVERNOR.should_yield(ResourceKind.PROXY)
    world.card = CALM
    world.run(6)
    assert said[1:] == ['画面已恢复。']
    assert not GLOBAL_RESOURCE_GOVERNOR.should_yield(ResourceKind.PROXY)


def test_a_process_standing_still_for_moments_keeps_its_player(canvas, tmp_path):
    # Found in a real window: a second such moment within a minute ended the preview for good.
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    for spell in range(3):
        world.player.freeze(3.)
        for index in range(12):
            world.user(.02 + index * .07, video.seek, 3. + spell * 30 + index * .7)
        world.run(12)
        healthy(video, world)
        assert not video._paused and not video.messages
        assert 10.7 + spell * 30 <= world.player.properties['time-pos'] < 24. + spell * 30


def test_a_player_that_answers_but_misses_every_command_is_replaced_once(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    first = world.player
    first.fault = lambda command: None if command[0] in ('seek', 'loadfile') else 0
    first.seek = lambda target: None
    first.load = lambda *args: None
    world.ui(video.seek)(33.)
    world.run(40)
    healthy(video, world, players=2)
    assert world.player.properties['time-pos'] >= 33. and world.player.properties['pause'] is False
