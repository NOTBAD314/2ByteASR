"""A picture the canvas takes off its slot goes, also when the next film begins to load before the player is asked.

The player's queue drops what was meant for the film before: frames, seeks, late bitmaps. A remove is never out of date
in that way. The canvas has already forgotten the slot by then, so a dropped one left the tools of the old project
standing on the next one's picture.
"""
import os

import pytest

from tests.test_canvas_log_storm_20261206 import GEOMETRY, _canvas, _real_controller
from twobyteasr.playback.studio_mpv import ADVANCED_OVERLAY_ID, SEEK_COVER_OVERLAY_ID, VIDEO_OVERLAY_ID

EVERY_SLOT = range(19)


class Player:
    """mpv as far as slots go: what is on screen after the commands sent to it."""

    def __init__(self, tmp_path):
        self.shown, self.commands = {}, []
        self.controller = _real_controller(tmp_path)
        self.controller._send = self.send

    def send(self, command, timeout=2.0):
        self.commands.append(command[:2])
        if command[0] == 'overlay-add':
            self.shown[command[1]] = os.path.basename(command[4])
        elif command[0] == 'overlay-remove':
            self.shown.pop(command[1], None)
        return {'error': 'success'}


@pytest.fixture
def player(tmp_path):
    return Player(tmp_path)


def test_every_slot_is_empty_in_the_next_project(player, tmp_path):
    canvas, _page = _canvas()
    canvas.controller = player.controller
    try:
        for slot in EVERY_SLOT:
            player.controller.post_raw_overlay(slot, tmp_path/'old.bgra', **GEOMETRY)
            canvas._active_compositor_overlays.add(slot)
        player.controller._actor.run()
        assert set(player.shown) == set(EVERY_SLOT)
        canvas._media_attached = True
        canvas.enter_empty_playback_state()                 # the removes are asked for, then the film is let go at once
        assert canvas.active_compositor_overlay_ids() == []
        player.controller._actor.run()
        assert player.shown == {}
    finally:
        canvas.deleteLater()


@pytest.mark.parametrize('slot', (VIDEO_OVERLAY_ID, ADVANCED_OVERLAY_ID, SEEK_COVER_OVERLAY_ID, 17))
def test_a_remove_outlives_its_film_and_an_old_picture_does_not(player, tmp_path, slot):
    controller, dropped = player.controller, []
    controller.post_raw_overlay(slot, tmp_path/'old.bgra', **GEOMETRY)
    controller._actor.run()
    controller.post_remove_overlay(slot)
    controller.post_raw_overlay(slot+20, tmp_path/'late.bgra', **GEOMETRY, on_applied=dropped.append)
    controller._begin_subtitle_media('next.mp4')
    controller._actor.run()
    assert player.shown == {} and dropped == [False]        # as before: a picture belongs to its film
    assert not controller.overlay_may_show(slot)


def test_an_old_remove_leaves_the_next_films_picture(player, tmp_path):
    """The video slot's rasters wait under a name of their own and may be sent first: then there is nothing to take off."""
    controller = player.controller
    controller.post_raw_overlay(0, tmp_path/'old.bgra', **GEOMETRY)
    controller._actor.run()
    controller.post_remove_overlay(0)
    controller._begin_subtitle_media('next.mp4')
    controller.post_raw_overlay(0, tmp_path/'new.bgra', coalesce_key='video-raster', **GEOMETRY)
    controller._actor.queue.reverse()
    controller._actor.run()
    assert player.shown == {0: 'new.bgra'} and controller.overlay_may_show(0)


def test_a_remove_for_another_player_is_dropped(player, tmp_path):
    controller, queue = player.controller, player.controller._actor
    controller.post_remove_overlay(17)
    controller._actor = type(queue)()                       # mpv was started again: its slots are empty
    player.commands.clear()
    queue.run()
    assert player.commands == []
