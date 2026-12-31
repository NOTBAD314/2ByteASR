"""Synthetic inputs only. Never open a widget, play a sound or load preferences."""
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from twobyteasr.app import bunny_chat, tour_mascot, ui_zoom
from twobyteasr.design import bunny_life, bunny_physics


def _home():
    home = object()
    window = NS(settings_scroll=home, pages=NS(currentWidget=lambda: home))
    mascot = NS(keep_lively=Mock(), reduced_motion=False, held_still=False)
    return NS(window_=window, mascot=mascot, _owner_suspended=False)


class TestHomeInput(unittest.TestCase):
    def test_activity_expires_without_shortening_an_existing_deadline(self):
        chat = _home()
        clock = NS(perf_counter=lambda: now)
        with patch.dict(bunny_chat.BunnyChat._mascot_input.__globals__, time=clock):
            for now in (3., 3.001, 3.02, 3.04):
                bunny_chat.BunnyChat._mascot_input(chat)
            chat.mascot.keep_lively.assert_called_once()
            self.assertAlmostEqual(chat.window_._interaction_busy_until, 3.25)
            now = 3.12
            bunny_chat.BunnyChat._mascot_input(chat)
            self.assertAlmostEqual(chat.window_._interaction_busy_until, 3.37)
            chat.window_._interaction_busy_until = 12.
            now = 4.
            bunny_chat.BunnyChat._mascot_input(chat)
            self.assertEqual(chat.window_._interaction_busy_until, 12.)

    def test_other_pages_and_suspended_sessions_stay_untouched(self):
        for mode in ("studio", "suspended", "not_ready"):
            chat = _home()
            if mode == "suspended":
                chat._owner_suspended = True
            elif mode == "studio":
                chat.window_.pages.currentWidget = object
            else:
                chat.window_.settings_scroll = None
                chat.window_.pages.currentWidget = lambda: None
            bunny_chat.BunnyChat._mascot_input(chat)
            chat.mascot.keep_lively.assert_not_called()
            self.assertFalse(hasattr(chat.window_, "_interaction_busy_until"))

    def test_motion_policy_is_not_overridden(self):
        for field in ("held_still", "reduced_motion"):
            chat = _home()
            setattr(chat.mascot, field, True)
            bunny_chat.BunnyChat._mascot_input(chat)
            chat.mascot.keep_lively.assert_not_called()

    def test_first_line_has_only_one_measurement_and_no_stale_width(self):
        for click in (True, False):
            for change in ("same", "font", "width", "text"):
                label = Mock()
                label.font.return_value = "regular"
                chat = NS(box=NS(label=label, text_width=lambda w: w), DIALOG_WIDTH=240,
                          _box_height=lambda: 50, _click_lines=click, _colors={})
                chat._dialog_line = bunny_chat.BunnyChat._dialog_line.__get__(chat)
                chat._together = bunny_chat.BunnyChat._together.__get__(chat)
                with patch.object(ui_zoom, 'px', lambda x: x), \
                        patch.object(tour_mascot, 'marked_html', lambda s, *a, **k: s), \
                        patch.object(tour_mascot, 'balanced_width', side_effect=[120, 155]) as measure:
                    self.assertEqual(bunny_chat.BunnyChat._reply_box_height(chat, ["hello"]), 50)
                    if change == "font":
                        label.font.return_value = "bold"
                    elif change == "width":
                        chat.DIALOG_WIDTH = 300
                    chat._dialog_line("new" if change == "text" else "hello")
                    self.assertEqual(measure.call_count, 1 if change == "same" else 2)
                    label.setFixedWidth.assert_called_with(120 if change == "same" else 155)
                    self.assertNotIn("_reserved_dialog_width", vars(chat))


class TestLiftStops(unittest.TestCase):
    def test_taps_do_not_reset_other_parts(self):
        for name, kick in (("glasses", 420), ("paws", 520)):
            for gap in (.008, .016, .032):
                for taps in ((0,), (0, 2, 4)):
                    life = bunny_life.BunnyLife()
                    life.next_twitch = life.next_glance = math.inf
                    life.advance(0, .25, 0.)
                    rig = life.rig
                    limit = bunny_physics.PART_BY_ID[name].length
                    positions = []
                    for i in range(1, 1 + round(1.6 / gap)):
                        if i - 1 in taps:
                            life.part(name).lift_v -= kick
                        status, _, _, steps = life.advance(i * gap, .25, 0.)
                        self.assertEqual(status, "")
                        self.assertIs(life.rig, rig)
                        self.assertLessEqual(steps, bunny_life.MAX_STEPS)
                        positions.append(life.part(name).lift)
                    self.assertLess(min(positions), -1.)
                    self.assertLessEqual(max(map(abs, positions)), limit)
                    self.assertLess(abs(positions[-1]), .1)

    def test_invalid_input_still_resets(self):
        for value in (math.inf, -math.inf, math.nan, 1e9):
            life = bunny_life.BunnyLife()
            life.part("glasses").lift = value
            self.assertEqual(life.advance(0, .25, 0.)[0], "invalid_input")
            self.assertTrue(life.valid_pose(.25))
