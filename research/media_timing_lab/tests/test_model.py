"""The model against numbers worked out by hand, not against its own output."""
from dataclasses import replace
from fractions import Fraction as F

import pytest

from mtlab import oracle
from mtlab.audio import AudioTrack
from mtlab.domains import Domain, DomainError, Instant
from mtlab.timebase import FLOOR, MPEG, MS, NEAR_AWAY, RATES, as_rate, rescale
from mtlab.timeline import CENTER, GAP, RULES, SNAP, START, TRIM, Cue, Plan, Source, ripple_delete, sequence, stored
from mtlab.video import cfr, coded_order, decode_times, from_times

NTSC = F(30000, 1001)
SOUND = AudioTrack(48000, 48000 * 4)


def numbers(plan, sources, rule):
    return [frame for _, frame in plan.pictures(sources, rule)]


def test_ntsc_frame_in_mpeg_ticks():
    # 1001/30000 s * 90000 = 3003 ticks exactly; frame 100 lies at 300300.
    track = cfr(NTSC, 200, base=MPEG)
    assert track.pts[1] - track.pts[0] == 3003 and track.pts[100] == 300300


@pytest.mark.parametrize('written, exact', [('59.94', F(60000, 1001)), (59.94005994005994, F(60000, 1001)), ('23.976', F(24000, 1001)),
                                            ('29.97003', NTSC), (30.0, F(30)), ('25', F(25)), ('12.5', F(25, 2)), ('60000/1001', F(60000, 1001))])
def test_rates_as_people_write_them(written, exact):
    assert as_rate(written) == exact


def test_milliseconds_cannot_hold_thirtieths():
    assert rescale(10, F(1, 30), MS, NEAR_AWAY) == 333 and rescale(20, F(1, 30), MS, NEAR_AWAY) == 667
    assert rescale(20, F(1, 30), MS, FLOOR) == 666


def test_a_cut_stored_before_its_frame():
    # Frame 10 of 30 fps begins at 333.33 ms; the project says 333 ms. At 333 ms frame 9 is still on screen.
    source = Source(cfr(30, 120), (SOUND,), key=1)
    plan = stored(sequence([('A', F(10, 30), F(16, 30))], 30))
    assert plan.clips[0].src_in == F(333, 1000)
    assert numbers(plan, {'A': source}, START) == [9, 10, 11, 12, 13, 14]
    assert numbers(plan, {'A': source}, SNAP) == [10, 11, 12, 13, 14, 15]
    assert numbers(plan, {'A': source}, CENTER) == [10, 11, 12, 13, 14, 15]


def test_trim_drops_the_frame_already_on_screen():
    # The clip starts 5 ms into frame 3 (100 ms at 30 fps). `trim=start` knows only frames that begin later.
    source = Source(cfr(30, 120), (SOUND,), key=1)
    plan = sequence([('A', '0.105', '0.305')], 30)
    assert numbers(plan, {'A': source}, SNAP)[:3] == [3, 4, 5]
    assert numbers(plan, {'A': source}, TRIM)[:3] == [4, 4, 5]


def test_frame_count_of_a_rounded_length():
    # 46 frames at 60 fps are 766.67 ms, stored as 767 ms; 0.767 * 60 = 46.02.
    plan = stored(sequence([('A', 0, F(46, 60))], 60))
    assert plan.frame_count(START) == 47 and plan.frame_count(SNAP) == 46


def test_double_speed_and_its_sound():
    source = Source(cfr(30, 120), (SOUND,), key=1)
    plan = sequence([('A', 1, 2, 2)], 30)
    assert plan.duration == F(1, 2) and numbers(plan, {'A': source}, SNAP) == list(range(30, 60, 2))
    assert plan.sample_count() == 24000


def test_variable_rate_holds_a_frame_until_the_next():
    source = Source(from_times([0, F(1, 10), F(1, 2), F(6, 10)], F(1, 90000)), key=1)
    plan = sequence([('A', 0, '0.6')], 10)
    assert numbers(plan, {'A': source}, SNAP) == [0, 1, 1, 1, 1, 2]


def test_gap_is_a_gap():
    source = Source(cfr(10, 20), key=1)
    plan = sequence([('A', 0, '0.2'), ('A', 1, '1.2')], 10, gap=F(1, 10))
    assert numbers(plan, {'A': source}, SNAP) == [0, 1, GAP, 10, 11]


def test_captions_belong_to_frames():
    # 23.976 fps: frame 31 begins at 1292.958 ms. Rounded to 1293 ms a player shows the cue one frame late.
    fps = F(24000, 1001)
    plan = sequence([('A', 0, 3)], fps)
    plan = Plan(plan.fps, plan.clips, plan.duration, cues=(Cue(31 / fps, 45 / fps),))
    assert plan.cue_frames(plan.cues[0], SNAP) == (31, 45)
    late = Plan(plan.fps, plan.clips, plan.duration, cues=(Cue(F(1293, 1000), F(1877, 1000)),))
    assert late.cue_frames(late.cues[0], START)[0] == 32 and late.cue_frames(late.cues[0], SNAP)[0] == 31


def test_ripple_delete_closes_the_hole():
    plan = ripple_delete(sequence([('A', 0, 3)], 30), 1, F(3, 2))
    assert plan.duration == F(5, 2)
    assert [(c.tl_in, c.src_in) for c in plan.clips] == [(0, 0), (1, F(3, 2))]


def test_b_frames_are_decoded_before_they_are_shown():
    # I P B B with a closed GOP of 7: 0 3 1 2 6 4 5
    order = coded_order(7, 7, 2)
    assert [frame for frame, _ in order] == [0, 3, 1, 2, 6, 4, 5]
    track = cfr(25, 7)
    dts = decode_times(track, order)
    assert dts == sorted(dts) and all(d <= track.pts[frame] for d, (frame, _) in zip(dts, order))


def test_times_of_different_kinds_do_not_mix():
    a, b = Instant(Domain.PROJECT, 'p', 1), Instant(Domain.SOURCE, 'a.mp4', 1)
    with pytest.raises(DomainError):
        a - b                                               # noqa: B018


@pytest.mark.parametrize('rule', RULES)
@pytest.mark.parametrize('fps', [F(24000, 1001), F(25), NTSC, F(60), F(120)])
def test_two_separate_implementations_agree(rule, fps):
    sources = {'A': Source(cfr(NTSC, 150, base=F(1, 30000)), (SOUND,), key=1), 'B': Source(cfr(50, 200), (SOUND,), key=2)}
    plan = stored(sequence([('A', '0.4171', '1.0009'), ('B', '0.703', '1.555', F(5, 4)), ('A', '2.0', '2.0501')], fps))
    assert plan.pictures(sources, rule) == oracle.pictures(plan, sources, rule)


@pytest.mark.parametrize('rate', list(RATES))
def test_a_millisecond_container_shows_every_picture_once(rate):
    """Matroska and FLV round each picture to 1 ms; a cut on a frame edge must still run 0, 1, 2, 3 …"""
    fps = RATES[rate]
    source = Source(cfr(fps, 200, base=F(1, 1000)))
    for first in range(0, 60, 7):
        plan = stored(sequence([('A', first / fps, (first + 40) / fps)], fps))
        assert numbers(plan, {'A': source}, SNAP)[:39] == list(range(first, first + 39)), (rate, first)


def test_only_a_millisecond_clock_gets_that_allowance():
    """AVI counts whole frames and MP4 fine ticks: neither rounds, so neither may show a picture early."""
    late = F(4, 10) / 1000                                    # a picture that starts 0.4 ms after the instant looked at
    for base in (F(1, 25), F(1, 90000)):
        source = Source(cfr(25, 50, base=base))
        plan = sequence([('A', F(1, 25), F(10, 25))], 1 / (F(1, 25) - late))
        assert numbers(plan, {'A': source}, SNAP)[:2] == [1, 1]


@pytest.mark.parametrize('rate', list(RATES))
def test_matroska_and_mp4_of_the_same_pictures_have_the_same_answer(rate):
    fps, checked = RATES[rate], 0
    exact, whole_ms = (Source(cfr(fps, 200, base=base)) for base in (None, F(1, 1000)))
    for output in (fps, F(30), NTSC, F(60)):
        for at in range(3, 700, 41):                          # cuts anywhere, also between two frames
            for speed in (1, F(3, 4), 2):
                plan = stored(sequence([('A', F(at, 1000), F(at + 503, 1000), speed), ('A', F(at + 211, 1000), F(at + 600, 1000))], output))
                assert numbers(plan, {'A': whole_ms}, SNAP) == numbers(plan, {'A': exact}, SNAP), (rate, output, at, speed)
                checked += 1
    assert checked == 204


def test_stored_times_stand_where_the_declared_rate_does_not_explain_them():
    uneven = from_times([F(0), F(33, 1000), F(90, 1000), F(100, 1000), F(150, 1000)], F(1, 1000))
    assert replace(uneven, rate=F(30)).true().pts == uneven.pts
    assert uneven.true() is uneven
