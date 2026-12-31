"""Every wait of the preview ends: by an event, by a bounded check, or in words the user can read."""
import time
from types import SimpleNamespace

import pytest

from tests.player_simulator import SimPlayer
from tests.test_player_simulator import CALM, SHORT, canvas, healthy, media, play, world  # noqa: F401


@pytest.fixture
def said(canvas):
    video, world = canvas
    words = []
    video._studio_page()._show_studio_hint = lambda text: words.append((round(world.now - 1000, 1), text))
    return words


# ---- no state is a dead end
@pytest.mark.parametrize('stall', [.7, 2., 6.])
@pytest.mark.parametrize('operation', ['pause', 'load'])
def test_a_core_that_stands_still_right_after_a_command_leaves_nothing_waiting(canvas, tmp_path, operation, stall):
    # One moment in a few milliseconds loses the answers that prove the
    # picture. Paused, the player said nothing more, and Play was ignored.
    video, world = canvas
    play(video, world, media(tmp_path))
    first = 24 if operation == 'pause' else 76
    for step in range(first, first + 20):
        world.ui(video.set_paused)(False)
        world.run(1)
        player = world.player
        if operation == 'pause':
            world.ui(video.set_paused)(True)
        else:
            world.ui(video.load)(media(tmp_path, f'{step}.mp4'), start_seconds=30.)
        world.after(step / 1000, lambda: player.busy(stall))
        world.run(stall + 5)
        assert video._startup_state == 'READY', step
        world.ui(video.set_paused)(False)
        world.run(1)
        assert world.player.properties['pause'] is False, step
        world.run(3)
    healthy(video, world)


@pytest.mark.parametrize('operation', ['load', 'load then seek', 'seek', 'pause', 'pause then play', 'speed'])
@pytest.mark.parametrize('late', [.2, .6, 1.4])
def test_a_player_that_answers_everything_late_is_waited_for(canvas, tmp_path, operation, late):
    video, world = canvas
    play(video, world, media(tmp_path))
    player = world.player
    player.latency = late
    world.user(4, setattr, player, 'latency', .0005)
    if 'load' in operation:
        world.user(.1, video.load, media(tmp_path, 'B.mp4'), start_seconds=30.)
    if 'seek' in operation:
        world.user(.4, video.seek, 50.)
    if 'pause' in operation:
        world.user(.1, video.set_paused, True)
    if 'play' in operation:
        world.user(.5, video.set_paused, False)
    if operation == 'speed':
        world.user(.1, video.set_speed, 2.)
    world.run(12)
    healthy(video, world)
    if 'seek' in operation:
        assert world.player.properties['time-pos'] >= 50.
    if operation in ('pause', 'pause then play'):
        assert world.player.properties['pause'] is (operation == 'pause')


def test_a_player_that_is_done_without_a_picture_is_asked_again_and_then_given_up(canvas, tmp_path):
    video, world = canvas
    world.card = CALM

    def blind(player):
        change = player.change
        player.change = lambda name, value: None if name == 'video-frame-info' else change(name, value)
        return player
    world.make = lambda: blind(SimPlayer(world))
    blind(world.player)
    world.ui(video.load)(media(tmp_path), start_seconds=5.)
    world.run(90)
    assert video._startup_state == 'FAILED' and video.messages[-1].endswith('。')
    assert len(world.players) <= 3 and len(world.player.ran('loadfile')) <= 2
    world.make = lambda: SimPlayer(world)
    world.ui(video.revive_dead_source)(paused=False)
    world.run(5)
    assert video._startup_state == 'READY' and world.player.properties['pause'] is False


def test_a_position_behind_the_last_picture_shows_the_last_picture(canvas, tmp_path):
    # Sound longer than the picture: mpv lands on the last one, far from what was asked.
    video, world = canvas
    world.player.film_seconds = 40.
    world.ui(video.load)(media(tmp_path), start_seconds=55.)
    world.run(5)
    healthy(video, world)
    assert len(world.player.ran('loadfile')) == 1


def test_play_to_the_end_and_open_the_next_film(canvas, tmp_path):
    video, world = canvas
    world.player.film_seconds = 8.
    play(video, world, media(tmp_path))
    world.run(6)
    assert video._paused and world.player.properties['eof-reached']
    world.ui(video.load)(media(tmp_path, 'B.mp4'), start_seconds=2.)
    world.player.busy(2)
    world.run(6)
    healthy(video, world)
    world.ui(video.set_paused)(False)
    world.run(1)
    assert world.player.properties['pause'] is False and world.player.properties['time-pos'] > 2.5


# ---- slow is not dead
@pytest.mark.parametrize('late,spell,card', [(.8, 20, SHORT), (1.4, 5, SHORT), (1.4, 20, SHORT), (2.5, 10, SHORT),
                                             (1.4, 12, CALM)])
def test_a_process_whose_second_connection_is_late_too_is_not_dead(canvas, tmp_path, late, spell, card):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = card
    world.player.fault = lambda command: late if command[0] in ('get_time_us', 'disable_event') else 0
    world.player.busy(spell)
    world.run(spell + 3)
    healthy(video, world)
    assert video.controller.transport.clock._held <= spell + .1


def test_a_process_that_is_seen_running_is_not_dead(canvas, tmp_path):
    # It answers neither connection, but Windows counts its cycles.
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    world.player.crowded = True
    world.player.no_new_connections = True
    world.player.busy(9)
    world.run(12)
    healthy(video, world)


@pytest.mark.parametrize('open_time', [3., 6., 9., 14., 30.])
def test_a_file_that_opens_slowly_keeps_its_player_and_the_last_wish(canvas, tmp_path, said, open_time):
    video, world = canvas
    world.card = CALM
    world.player.open_time = open_time
    world.ui(video.load)(media(tmp_path), start_seconds=5.)
    world.user(.5, video.seek, 8.)
    world.user(1.5, video.seek, 11.)
    world.user(2., video.set_paused, False)
    world.run(open_time + 6)
    healthy(video, world)
    assert len(world.player.ran('loadfile')) == 1
    assert world.player.properties['pause'] is False and world.player.properties['time-pos'] > 11.
    if open_time > 4:
        assert [('读取很慢' in text, '已恢复' in text) for _, text in said] == [(True, False), (False, True)]
        assert said[0][0] < 5.


def test_seeks_that_take_seconds_keep_their_player(canvas, tmp_path):
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    world.player.decode_time = 8.
    for index in range(4):
        world.user(index * 10, video.seek, 20. + index * 10)
    world.run(52)
    healthy(video, world)
    assert len(world.player.ran('loadfile')) == 1


# ---- a read that does not return
@pytest.mark.parametrize('doing', ['playing', 'seeking', 'opening'])
def test_a_drive_that_does_not_answer_is_told_within_seconds(canvas, tmp_path, said, doing):
    video, world = canvas
    world.card = CALM
    if doing == 'opening':
        world.player.open_time = 1e6
        world.ui(video.load)(media(tmp_path), start_seconds=5.)
    else:
        play(video, world, media(tmp_path))
        world.player.hang_demuxer(40)
        if doing == 'seeking':
            for index in range(8):
                world.user(index * .8, video.seek, 20. + index)
    began = world.now - 1000
    heard = []
    video.waiting_told.connect(heard.append)
    world.run(30)
    assert heard == [text for _, text in said]
    assert len(said) == 1 and '读取很慢' in said[0][1] and said[0][0] - began < 5
    assert len(world.players) == 1 and not video._recovery_blocked
    if doing != 'opening':
        world.run(20)
        healthy(video, world)
        assert [text for _, text in said[1:]] == ['画面已恢复。']


@pytest.mark.parametrize('doing', ['playing', 'seeking', 'opening', 'closed first'])
def test_another_film_opens_while_a_read_of_the_last_one_hangs(canvas, tmp_path, doing):
    video, world = canvas
    world.card = CALM
    if doing == 'opening':
        world.player.open_time = 1e6
        world.ui(video.load)(media(tmp_path), start_seconds=5.)
        world.run(1)
        world.player.hang_demuxer(1e6)
    else:
        play(video, world, media(tmp_path))
        world.player.hang_demuxer(1e6)
        if doing == 'seeking':
            world.ui(video.seek)(20.)
    world.run(5)
    if doing == 'closed first':
        world.ui(video.unload_project_media)()
        world.run(1)
    second = media(tmp_path, 'B.mp4')
    world.ui(video.load)(second, start_seconds=7.)
    world.ui(video.set_paused)(False)
    assert world.run(8, until=lambda: video._startup_state == 'READY')
    world.run(1)
    assert world.player.properties['path'] == second and world.player.properties['time-pos'] > 7.
    assert len(world.players) == 2 and not video._recovery_blocked


@pytest.mark.parametrize('answers', [True, False])
def test_the_same_film_opens_again_when_only_the_player_hangs(canvas, tmp_path, answers):
    video, world = canvas
    world.card, world.drive_answers = CALM, answers
    path = media(tmp_path)
    play(video, world, path)
    world.player.hang_demuxer(1e6)
    world.run(5)
    world.ui(video.load)(path, start_seconds=40.)
    opened = world.run(10, until=lambda: video._startup_state == 'READY')
    assert opened is answers and len(world.players) == 1 + answers
    if answers:
        assert world.player.properties['time-pos'] == pytest.approx(40., abs=1.5)


def test_reading_a_little_of_every_file_says_whether_it_can_be_read(tmp_path):
    from twobyteasr.playback.media_sources import FileCheck
    first = tmp_path / 'a.mp4'
    first.write_bytes(bytes(400_000))

    def answer(paths):
        check = FileCheck(paths)
        end = time.perf_counter() + 5
        while check.readable is None and time.perf_counter() < end:
            time.sleep(.01)
        return check.readable
    assert answer({str(first)}) is True
    assert answer({str(first), str(tmp_path / 'gone.mp4')}) is False


def test_a_replacement_says_why_and_says_once_that_it_is_over(canvas, tmp_path):
    video, world = canvas
    world.card = CALM
    page, words = video._studio_page(), []
    page.save_state = SimpleNamespace(setText=words.append)
    play(video, world, media(tmp_path))
    world.player.exit()
    assert world.run(8, until=lambda: len(world.players) == 2 and video._startup_state == 'READY')
    assert any('意外关闭' in text for text in video.messages)
    assert words == ['播放器已恢复']
    world.run(120)
    world.ui(video.load)(media(tmp_path, 'B.mp4'), start_seconds=3.)
    assert world.run(8, until=lambda: video._startup_state == 'READY')
    assert words == ['播放器已恢复']


def test_the_same_drive_is_not_asked_by_one_new_player_after_the_other(canvas, tmp_path):
    video, world = canvas
    world.card = CALM
    path = media(tmp_path)
    play(video, world, path)
    world.player.hang_demuxer(25)
    edits = []
    for index in range(3):
        cut = tmp_path / f'cut{index}.edl'
        cut.write_bytes(f'# mpv EDL v0\n%{len(path.encode())}%{path},{index}.0,300.0\n'.encode())
        edits.append(str(cut))
    for index, cut in enumerate(edits):
        world.user(1 + index * 5, video.load, cut, start_seconds=3.)
    world.run(35)
    healthy(video, world)
    assert world.player.properties['path'] == edits[-1]


def test_a_process_that_windows_cannot_end_does_not_hold_the_next_one(canvas, tmp_path, monkeypatch):
    # Killed inside a read of a dead drive, a process stays until the drive answers.
    import subprocess
    video, world = canvas
    play(video, world, media(tmp_path))
    first = world.player

    def wait(self, timeout=None):
        if self is first and timeout is not None:
            raise subprocess.TimeoutExpired('mpv', timeout)
        return 0
    monkeypatch.setattr(SimPlayer, 'wait', wait)
    monkeypatch.setattr(SimPlayer, 'poll', lambda self: None if self is first else self.code)
    first.freeze(1e6)
    world.run(9)
    healthy(video, world, players=2)
    assert world.player.properties['pause'] is False


# ---- what is said
def test_a_picture_is_called_back_only_when_there_is_one(canvas, tmp_path, said):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = SHORT
    world.player.busy(1e6)
    world.run(6)
    world.player.freeze(1e6)
    world.run(3)
    assert len(said) == 1 and '显卡正忙' in said[0][1]
    world.run(10)
    healthy(video, world, players=2)
    assert not any('已恢复' in text for _, text in said[1:]) or video._startup_state == 'READY'


def test_a_calm_card_is_not_blamed(canvas, tmp_path, said):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = CALM
    world.player.busy(3.4)
    world.run(6)
    assert len(said) == 2 and '显卡' not in said[0][1] and said[1][1] == '画面已恢复。'


@pytest.mark.parametrize('end', ['unload_project_media', 'close_player'])
def test_work_on_the_card_goes_on_when_the_preview_is_gone(canvas, tmp_path, end):
    from twobyteasr.system.resource_governor import GLOBAL_RESOURCE_GOVERNOR as governor, ResourceKind
    video, world = canvas
    play(video, world, media(tmp_path))
    world.card = SHORT
    world.run(1)
    assert governor.should_yield(ResourceKind.PROXY)
    world.ui(getattr(video, end))()
    assert not governor.should_yield(ResourceKind.PROXY)


def test_closing_while_the_player_is_judged_does_not_break_its_thread(canvas, tmp_path, monkeypatch):
    from twobyteasr.playback import player_liveness
    video, world = canvas
    play(video, world, media(tmp_path))
    actor, polled = video.controller._actor, []
    poll = player_liveness.PlayerLiveness.poll

    def closed_meanwhile(self, now):
        answer = poll(self, now)
        if not polled:
            polled.append(answer)
            actor._end_busy('disconnected')
        return answer
    monkeypatch.setattr(player_liveness.PlayerLiveness, 'poll', closed_meanwhile)
    world.player.busy(2)
    world.run(5)
    assert polled
    healthy(video, world)


def test_news_of_the_card_grows_old(monkeypatch):
    from twobyteasr.system import resource_governor
    now = [100.]
    monkeypatch.setattr(resource_governor, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    governor = resource_governor.ResourceGovernor()
    for _ in range(20):
        governor.set_card_short(True)
        now[0] += 1
        assert governor.should_yield(resource_governor.ResourceKind.PROXY)
    now[0] += 5
    assert not governor.should_yield(resource_governor.ResourceKind.PROXY)


# ---- the last wish, whoever carries it out
@pytest.fixture
def replacing(canvas, tmp_path, monkeypatch):
    """The player died; the next one needs three seconds to start."""
    from twobyteasr.studio import studio_video_canvas
    video, world = canvas
    play(video, world, media(tmp_path))

    class Later:
        def __init__(self, target=None, args=(), kwargs=None, **_):
            self.work = lambda: target(*args, **(kwargs or {}))

        def start(self):
            world.after(3, self.work)

        def is_alive(self):
            return False

        def join(self, timeout=None):
            pass
    monkeypatch.setattr(studio_video_canvas.threading, 'Thread', Later)
    world.player.exit()
    world.run(1)
    assert video._recovery_request is not None
    return video, world


def test_seek_pause_and_speed_reach_the_next_player(replacing):
    video, world = replacing
    world.ui(video.set_speed)(2.)
    world.ui(video.seek)(40.)
    world.ui(video.set_paused)(True)
    world.ui(video.seek)(50.)
    world.run(8)
    healthy(video, world, players=2)
    has = world.player.properties
    assert (has['time-pos'], has['pause'], has['speed']) == (50., True, 2.)
    assert video._paused and len(world.player.ran('loadfile')) == 1


def test_a_seek_while_playing_reaches_the_next_player(replacing):
    video, world = replacing
    world.ui(video.seek)(50.)
    world.run(8)
    healthy(video, world, players=2)
    assert world.player.properties['pause'] is False and world.player.properties['time-pos'] >= 50.


def test_the_last_of_two_new_sources_reaches_the_next_player(replacing, tmp_path):
    video, world = replacing
    second, third = media(tmp_path, 'B.mp4'), media(tmp_path, 'C.mp4')
    world.user(.1, video.load, second, start_seconds=7.)
    world.user(.2, video.switch_media_at_async, third, '', source_seconds=9., project_ms=9000)
    world.user(.3, video.set_paused, False)
    world.run(8)
    healthy(video, world, players=2)
    assert world.player.properties['path'] == third and world.player.properties['time-pos'] > 9.


@pytest.mark.parametrize('orders,want', [
    ((('set_paused', True), ('seek', 50.)), dict(pause=True, at=50., speed=1.)),
    ((('set_speed', 2.), ('set_paused', True), ('set_paused', False)), dict(pause=False, at=0., speed=2.)),
    ((('seek', 50.), ('set_paused', True), ('set_speed', 1.5), ('seek', 60.), ('set_speed', .5)),
     dict(pause=True, at=60., speed=.5)),
])
@pytest.mark.parametrize('spell', [.3, 1.2, 3.])
def test_orders_given_while_the_core_is_silent_are_all_carried_out(canvas, tmp_path, orders, want, spell):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.busy(spell)
    for index, (name, value) in enumerate(orders):
        world.user(.05 + index * .1, getattr(video, name), value)
    world.run(spell + 5)
    healthy(video, world)
    has = world.player.properties
    assert has['pause'] is want['pause'] and has['speed'] == want['speed'] and has['time-pos'] >= want['at']
    if want['pause']:
        assert has['time-pos'] == want['at']


def test_the_speed_outlives_the_file_it_was_set_on(canvas, tmp_path):
    # mpv names its speed only when that changes, so after a new file nobody said it.
    video, world = canvas
    play(video, world, media(tmp_path))
    world.ui(video.set_speed)(.5)
    world.run(1)
    world.ui(video.load)(media(tmp_path, 'B.mp4'), start_seconds=20.)
    world.run(1)
    world.ui(video.set_paused)(False)
    world.run(1)
    world.ui(video.switch_media_at_async)(media(tmp_path, 'C.mp4'), '', source_seconds=9., project_ms=9000)
    world.run(2)
    assert video._playback_rate == world.player.properties['speed'] == .5
    assert abs(video.visual_position() - world.player.properties['time-pos']) < .2


def test_a_speed_set_just_before_a_new_file_counts(canvas, tmp_path):
    video, world = canvas
    play(video, world, media(tmp_path))
    world.player.latency = .15
    world.user(.1, video.set_speed, 2.)
    world.user(.13, video.load, media(tmp_path, 'B.mp4'), start_seconds=20.)
    world.run(5)
    assert video._playback_rate == world.player.properties['speed'] == 2.


@pytest.mark.parametrize('paused', [True, False])
def test_play_or_pause_just_before_another_source_counts(canvas, tmp_path, paused):
    # The new source retired the order that had not been sent yet.
    video, world = canvas
    play(video, world, media(tmp_path))
    if not paused:
        world.ui(video.set_paused)(True)
        world.run(1)
    world.player.latency = .4
    world.user(.1, video.seek, 30.)
    world.user(.2, video.set_paused, paused)
    world.user(.25, video.switch_media_at_async, media(tmp_path, 'B.mp4'), '', source_seconds=9., project_ms=9000)
    world.run(8)
    healthy(video, world)
    assert world.player.properties['pause'] is paused and video._paused is paused


def test_a_shown_time_far_from_the_picture_is_not_kept():
    from twobyteasr.playback.playback_clock import PlaybackClock
    clock = PlaybackClock(now=0.)
    clock.force_position(272_000., paused=False, reason='test')
    for index in range(40):
        clock.observe(156_000. + index * 100, source_generation=0, actor_sequence=index + 1,
                      observed_monotonic_ts=index / 10, playback_rate=1., paused=False, seeking=False,
                      now=index / 10, decoder_owned=True)
    assert abs(clock.presentation_position_ms(now=3.9) - 159_900.) < 300.


def test_a_crowded_machine_that_answers_after_seconds_keeps_its_player(canvas, tmp_path, monkeypatch):
    """Replies and events all come late, in their order, as they do on one pipe."""
    from tests.player_simulator import SimPipe
    say = SimPipe.say

    def later(pipe, payload):
        due = pipe.due = max(getattr(pipe, 'due', 0.), world.now + getattr(pipe.player, 'wire', 0.))
        if due > world.now:
            world.at(due, lambda: say(pipe, payload))
        else:
            say(pipe, payload)
    monkeypatch.setattr(SimPipe, 'say', later)
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    for index, late in enumerate((.45, 2.5)):
        world.player.wire, world.player.crowded = late, True
        world.user(6., setattr, world.player, 'wire', 0.)
        world.user(.1, video.load, media(tmp_path, f'{index}.mp4'), start_seconds=30.)
        world.user(.4, video.seek, 50.)
        world.run(14)
        healthy(video, world)
        assert world.player.properties['time-pos'] == 50.


@pytest.mark.parametrize('seed', range(4))
def test_random_work_under_random_trouble_ends_where_the_user_left_it(canvas, tmp_path, seed):
    import random
    from twobyteasr.playback.card_pressure import UNKNOWN
    video, world = canvas
    chance = random.Random(seed)
    files = [media(tmp_path, name) for name in ('A.mp4', 'B.mp4', 'C.edl')]
    play(video, world, files[0])
    for trial in range(12):
        card = world.card = chance.choice([SHORT, CALM, UNKNOWN])
        trouble = chance.choice(['busy', 'busy', 'freeze', 'late', 'none', 'exit'])
        player, players, when = world.player, len(world.players), chance.random() * .6
        # A core that says nothing for more than 4 s on a card with room is replaced.
        spells = [.4, 1.5, 3.5] + [7.] * (card is not CALM)
        if trouble == 'busy':
            world.user(when, player.busy, chance.choice(spells))
        if trouble == 'freeze':
            world.user(when, player.freeze, chance.choice([.4, .9, 1.6, 3.]))
        if trouble == 'late':
            player.fault = lambda command, chance=random.Random(trial): chance.random() * .8
            world.user(3., setattr, player, 'fault', None)
        if trouble == 'exit':
            world.user(when, player.exit)
        want = dict(pause=video._paused, speed=video._playback_rate, path=video._media_path)
        target, at, asked = None, 0., [trouble]
        for _ in range(chance.randint(1, 7)):
            at += chance.choice([.01, .1, .3, .8])
            order = chance.choice(['pause', 'play', 'seek', 'seek', 'speed', 'load', 'switch'])
            asked.append(order)
            if order in ('pause', 'play'):
                want['pause'] = order == 'pause'
                world.user(at, video.set_paused, want['pause'])
            elif order == 'speed':
                want['speed'] = chance.choice([.5, 1., 2.])
                world.user(at, video.set_speed, want['speed'])
            else:
                target = 20. + chance.randrange(300)
                if order == 'seek':
                    world.user(at, video.seek, target)
                    continue
                want['path'] = chance.choice(files)
                if order == 'load':
                    want['pause'] = True
                    world.user(at, video.load, want['path'], start_seconds=target)
                else:
                    world.user(at, video.switch_media_at_async, want['path'], '',
                               source_seconds=target, project_ms=int(target * 1000))
        world.run(20)
        has = world.player.properties
        assert video._startup_state == 'READY' and not world.ui_waits, (trial, asked)
        assert {key: has[key] for key in want} == want, (trial, asked)
        assert (video._paused, video._playback_rate) == (want['pause'], want['speed']), (trial, asked)
        assert abs(video.visual_position() - has['time-pos']) < .5, (trial, asked)
        if target is not None:
            assert target - .1 <= has['time-pos'] <= target + 45, (trial, asked)
        assert len(world.players) <= players + (trouble == 'exit'), (trial, asked)
        world.run(60)


# ---- which file, and is it stuck or at work
@pytest.mark.parametrize('spell, kept', [(3.3, True), (5., True), (8., True), (1e6, False)])
@pytest.mark.parametrize('next_film', [True, False])
def test_a_core_at_work_may_take_its_time_to_put_the_old_film_away(canvas, tmp_path, next_film, spell, kept):
    # An ordinary cut opens the same film again; on a crowded machine that cost a healthy player.
    video, world = canvas
    world.card, world.drive_answers = CALM, True
    path = media(tmp_path)
    play(video, world, path)
    player, leave = world.player, world.player.leave
    player.computing = True
    player.leave = lambda then: (player.busy(spell), leave(then))
    if next_film:
        target = media(tmp_path, 'B.mp4')
    else:
        target = str(tmp_path / 'cut.edl')
        (tmp_path / 'cut.edl').write_bytes(f'# mpv EDL v0\n%{len(path.encode())}%{path},1.0,300.0\n'.encode())
    world.ui(video.load)(target, start_seconds=7.)
    world.run(min(spell, 30) + 8)
    assert (world.player is player) is kept and video._startup_state == 'READY'


@pytest.mark.parametrize('late', [0., .4, 1.5])
@pytest.mark.parametrize('gap', [.05, .3, 1.])
def test_a_film_the_user_left_before_it_was_accepted_can_be_the_one_that_hangs(canvas, tmp_path, late, gap):
    video, world = canvas
    world.card, world.drive_answers = CALM, True
    play(video, world, media(tmp_path))
    player, second, third = world.player, media(tmp_path, 'B.mp4'), media(tmp_path, 'C.mp4')
    player.fault = lambda command: late if command[0] == 'loadfile' else 0
    load = player.load

    def hang_in_the_second(path, start, pause):
        player.open_time = 1e6 if path == second else .05
        load(path, start, pause)
        if path == second:
            world.after(.02, lambda: player.hang_demuxer(1e6))
    player.load = hang_in_the_second
    world.ui(video.load)(second, start_seconds=5.)
    world.user(gap, video.load, third, start_seconds=9.)
    assert world.run(25, until=lambda: video._startup_state == 'READY' and world.player.properties['path'] == third)


@pytest.mark.parametrize('crowded, words', [(True, '播放器响应很慢，正在等它。剪辑可以继续。'),
                                            (False, '视频文件读取很慢，画面还没出来。剪辑可以继续，也可以打开别的工程。')])
def test_a_slow_player_is_not_called_a_slow_file(canvas, said, tmp_path, crowded, words):
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    world.player.open_time = 8.
    world.player.computing = True
    world.ui(video.load)(media(tmp_path, 'B.mp4'), start_seconds=7.)
    if crowded:
        for at in (.2, 1.4, 2.6, 3.8):
            world.after(at, lambda: world.player.busy(1.))
    world.run(20)
    healthy(video, world)
    assert [text for _, text in said] == [words, '画面已恢复。']


def test_a_card_that_is_short_again_after_the_page_was_away_holds_background_work_back(monkeypatch):
    from twobyteasr.system import resource_governor
    now = [100.]
    monkeypatch.setattr(resource_governor, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    governor, kind = resource_governor.ResourceGovernor(), resource_governor.ResourceKind.PROXY
    governor.set_card_short(True)
    now[0] += 300                               # another page for five minutes: no news of the card
    assert not governor.should_yield(kind)
    governor.set_card_short(True)
    assert governor.should_yield(kind)
