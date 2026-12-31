"""A film change, and an order given just as the player ends, on a player that answers late (independent review, 2026-12-25)."""
import pytest

from tests.player_simulator import SimPipe
from tests.test_player_simulator import CALM, canvas, media, play, world  # noqa: F401


@pytest.mark.parametrize('late', [.05, .45, .8, 1.6])
@pytest.mark.parametrize('after', [2., 5., 8.])
@pytest.mark.parametrize('between', [None, .3, 1., 2.])
def test_the_playhead_is_where_the_picture_is_after_a_film_change(canvas, tmp_path, monkeypatch, late, after, between):
    # A place of the last film ended the wait for the next one. Paused, every right place after it was refused as a
    # step back: the playhead said 235 s beside the picture of 131 s, and an edit there went somewhere else.
    video, world = canvas
    say = SimPipe.say

    def later(pipe, payload):
        due = pipe.due = max(getattr(pipe, 'due', 0.), world.now + getattr(pipe.player, 'wire', 0.))
        world.at(due, lambda: say(pipe, payload)) if due > world.now else say(pipe, payload)
    monkeypatch.setattr(SimPipe, 'say', later)
    world.card = CALM
    play(video, world, media(tmp_path), seconds=240.)
    player = world.player
    player.wire, player.crowded = late, True            # every answer comes late, for ``after`` seconds
    world.after(after, lambda: setattr(player, 'wire', 0.))
    world.run(.2)
    if between is not None:                             # the playhead went over another film on its way
        world.ui(video.switch_media_at_async)(media(tmp_path, 'C.mp4'), '', source_seconds=232., project_ms=232000)
        world.run(between)
    world.ui(video.load)(media(tmp_path, 'B.mp4'), start_seconds=131.)
    world.run(30)
    assert video._startup_state == 'READY' and world.player.properties['time-pos'] == 131.
    assert abs(video.visual_position() - 131.) < .5


@pytest.mark.parametrize('playing', [True, False])
@pytest.mark.parametrize('order', ['speed', 'pause', 'play'])
def test_an_order_given_as_the_player_ends_reaches_the_next_one(canvas, tmp_path, order, playing):
    # The page looks at the player every 150 ms. What was asked for in between was lost, and the page stayed dead.
    video, world = canvas
    world.card = CALM
    play(video, world, media(tmp_path))
    if not playing:
        world.ui(video.set_paused)(True)
    world.run(2)
    for _round in range(3):
        world.run(.03)
        want = dict(pause=video._paused, speed=video._playback_rate)
        world.player.exit()
        if order == 'speed':
            want['speed'] = 2. if want['speed'] == 1. else 1.
            world.ui(video.set_speed)(want['speed'])
        else:
            want['pause'] = order == 'pause'
            world.ui(video.set_paused)(want['pause'])
        world.run(12)
        assert video._startup_state == 'READY' and not video.playback_source_dead
        assert {name: world.player.properties[name] for name in want} == want
        if (video._paused, video._playback_rate) != (not playing, 1.):
            world.ui(video.set_speed)(1.)
            world.run(1)
            world.ui(video.set_paused)(not playing)
        world.run(70)
