"""Numerical counterexamples for the S6 fade investigation. No media or device required."""
import json
import math

import numpy as np
import pytest

from scripts import verify_fade_pcm as probe
from scripts import verify_unified_mix as mix


def test_half_open_sample_boundaries():
    curve = probe.envelope()[:, 0]
    assert len(curve) == 384_000
    assert curve[0] == 0
    assert curve[1] == pytest.approx(math.sin(math.pi/28_800))
    assert np.all(curve[14_400:369_601] == 1)
    assert curve[-1] == pytest.approx(curve[1])
    np.testing.assert_allclose(curve[:14_400]**2 + curve[-14_400:]**2, 1., atol=1e-14, rtol=0)


@pytest.mark.parametrize('fault', ['missing', 'phase', 'gain', 'late', 'early', 'seam'])
def test_detects_broken_pcm_even_when_nearly_all_frames_match(fault):
    reference = np.repeat(probe.envelope(), 2, axis=1) * probe.GAIN
    data = reference.astype('<f4')
    boundaries = [0, probe.EDGE, probe.N-probe.EDGE, probe.N]
    assert probe.compare(data, reference, boundaries)['passed']
    if fault == 'missing':
        data[:probe.EDGE] = probe.GAIN
    elif fault == 'phase':
        data[:, 1] *= -1
    elif fault == 'gain':
        data *= 10 ** (-1 / 20)
    elif fault in ('late', 'early'):
        data = np.roll(data, 1 if fault == 'late' else -1, axis=0)
    else:
        data[probe.EDGE-1, 1] = 0
    report = probe.compare(data, reference, boundaries)
    assert not report['passed']
    if fault == 'seam':
        assert report['seam_peak']['14400'] > .2


def test_orthogonal_residual_defeats_old_energy_ratio_without_changing_fade():
    # Orthogonal dimensions: fade change has norm 1 and the residual norm 2.
    # Neither projection nor gain along the fade direction has changed.
    expected = np.array([[1., 0.]])
    observed = np.array([[1., 2.]])
    row = probe.energy_identity(observed, expected, np.zeros_like(expected))
    assert row['twice_cross_term'] == 0.
    assert row['improvement_db'] == pytest.approx(10 * math.log10(5/4))
    assert row['measured_extra_energy'] < row['required_extra_energy']
    assert mix.LIMITS['fade_improvement_db'] == 3.
    assert mix.LIMITS['fade_gain_error_db'] == 2.
    assert mix.LIMITS['fade_partial_correlation'] == .60


def test_aac_gain_and_phase_are_still_required():
    assert mix.fade_track_passes(dict(gain_db=-14., partial_correlation=.60))
    assert not mix.fade_track_passes(dict(gain_db=-14.001, partial_correlation=.99))
    assert not mix.fade_track_passes(dict(gain_db=-12., partial_correlation=-1.))


@pytest.mark.parametrize('skip, gap, passed', [(1024, 0, True), (0, 0, False), (1024, 1, False)])
def test_packet_clock_requires_priming_compensation_and_contiguous_pts(monkeypatch, skip, gap, passed):
    metadata = dict(streams=[dict(codec_name='aac', time_base='1/48000', sample_rate='48000',
                                  channels=2, start_pts=0, duration_ts=384000)],
                    packets=[dict(pts=-1024, duration=1024, side_data_list=[dict(skip_samples=skip)]),
                             dict(pts=gap, duration=384000-gap)])
    monkeypatch.setattr(probe, 'run', lambda command: json.dumps(metadata))
    assert probe.packet_clock('sample')['passed'] is passed


def test_changed_aac_byte_fails_control(monkeypatch):
    replies = iter([b'abc', b'abd'])
    monkeypatch.setattr(probe, 'run', lambda *args: next(replies))
    assert not probe.compare_aac('sample', np.zeros((1, 2)))['passed']
