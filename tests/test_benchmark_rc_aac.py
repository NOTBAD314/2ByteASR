"""Check AAC benchmark measurement against known artificial errors."""
import numpy as np

from scripts.benchmark_rc_aac import compare


def test_delayed_stereo_and_extra_tail():
    ref = np.random.default_rng(7).normal(size=(48000, 2)).astype('f')
    delayed = np.pad(ref, ((37, 91), (0, 0)))
    report = compare(ref, delayed, [0, 24000, len(ref)])
    assert report['raw_samples'] - report['expected'] == 128
    assert [w['lag'] for w in report['windows']] == [37, 37, 37]


def test_silent_window_has_no_measurable_lag():
    ref = np.zeros((48000, 2), dtype='f')
    ref[1000, 1] = .5
    report = compare(ref, ref.copy(), [1000, 36000])
    assert report['windows'][0]['lag'] == 0
    assert report['windows'][1]['lag'] is None
    assert report['correlation'] > .9999
