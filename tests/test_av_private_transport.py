"""Pure decoder clock tests. No player, desktop, codecs or endpoint required."""
from fractions import Fraction as F
import math
import unittest

from twobyteasr.playback.fixture_media import Film, Transport


def film(starts, end):
    return Film(tuple(starts), end, 1, 1, tuple(bytes((i, 0, 0)) for i in range(len(starts))))


class TestPrivateTransport(unittest.TestCase):
    def test_only_the_float_round_trip_may_land_on_the_boundary(self):
        for rate in (F(24000, 1001), F(30000, 1001), F(60), F(60000, 1001)):
            bank = film([i/rate for i in range(180)], 180/rate)
            control = Transport(lambda: 0)
            for i, pts in enumerate(bank.starts[1:], 1):
                mark = float(pts)
                serial = control.load(i, mark)
                self.assertTrue(control.accept(serial, bank))
                self.assertEqual(control.sample()[1], i)
                for when, expected in ((math.nextafter(mark, -math.inf), i-1),
                                       (pts-F(1, 10**20), i-1), (mark, i)):
                    self.assertTrue(control.seek(when, i))
                    self.assertEqual(control.sample()[1], expected)

    def test_partial_vfr_hold_and_reverse(self):
        bank = film([F(0), F(1, 50), F(1, 8), F(13, 100)], F(1, 5))
        control = Transport(lambda: 0)
        control.accept(control.load(5, .124999), bank)
        self.assertEqual(control.sample()[1], 1)
        self.assertTrue(control.step(False))
        self.assertEqual(control.position(), F(1, 8))
        self.assertTrue(control.step(True))
        self.assertEqual(control.position(), F(1, 50))
        control.seek(bank.end, 6)
        self.assertEqual(control.sample()[1], 3)
        self.assertFalse(control.step(False))

    def test_only_the_current_load_can_install_a_picture(self):
        bank = film([F(0), F(1, 2)], F(1))
        control = Transport(lambda: 0)
        stale = control.load(1, 0)
        current = control.load(2, .1)
        self.assertTrue(control.seek(.8, 3))
        self.assertFalse(control.accept(stale, bank))
        self.assertIsNone(control.sample())
        self.assertTrue(control.accept(current, bank))
        self.assertFalse(control.accept(current, bank))
        self.assertFalse(control.seek(0, 1))
        self.assertIsNone(control.load(2, 0))
        self.assertEqual(control.sample()[1], 1)

    def test_fractional_speed_and_pause_do_not_quantize_to_frames(self):
        now = [0]
        control = Transport(lambda: now[0])
        control.accept(control.load(1, .123), film([F(0), F(1, 2)], F(1)))
        control.set_transport(paused=False, rate=.75)
        now[0] += 100_000_000
        control.set_transport(paused=True)
        now[0] += 5_000_000_000
        self.assertEqual(control.position(), F(198, 1000))
        control.set_transport(paused=False, rate=1.25)
        now[0] += 80_000_000
        self.assertEqual(control.position(), F(298, 1000))
        self.assertFalse(control.seek(float('nan'), 2))
        self.assertEqual(control.epoch, 1)
