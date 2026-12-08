"""Playback health stays in the log without filling it."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from twobyteasr.studio import studio_performance as sp


@pytest.fixture
def page(monkeypatch):
    values, lag = {'frame-drop-count': 0}, {'max_lag_ms': 5.}
    monkeypatch.setattr(sp, 'performance_snapshot', lambda page, compact: {'full': True})
    monkeypatch.setattr(sp, 'stall_context', lambda page: {'small': True})
    monkeypatch.setattr(sp, '_gui_loop_stats', lambda: lag)
    return SimpleNamespace(audio_engine=SimpleNamespace(_telemetry={'state': 'PLAYING'}), values=values, lag=lag,
                           video=SimpleNamespace(controller=SimpleNamespace(observed_properties=lambda: values)))


def test_quiet_playback_writes_one_full_record_a_minute(page):
    rows = [sp.health_record(page, 1000. + second) for second in range(900)]
    assert sum(bool(row and row.get('full')) for row in rows) == 15
    assert sum(bool(row and row.get('small')) for row in rows) == 75


def test_trouble_is_written_in_full_at_once(page):
    sp.health_record(page, 1000.)
    assert sp.health_record(page, 1006.) is None
    page.values['frame-drop-count'] = 9
    assert sp.health_record(page, 1007.)['trouble'] == ['frames_dropped']
    assert sp.health_record(page, 1008.) is None
    page.lag['max_lag_ms'] = 400.
    assert sp.health_record(page, 1010.) is None                # the same spell
    assert sp.health_record(page, 1013.)['trouble'] == ['gui_lag']
    page.lag['max_lag_ms'] = 5.
    page.audio_engine._telemetry = {'state': 'DECODER_FAILED'}
    assert sp.health_record(page, 1019.)['trouble'] == ['audio']


def test_slow_drops_add_up_and_a_new_file_starts_over(page):
    sp.health_record(page, 1000.)
    page.values['frame-drop-count'] = 3
    assert sp.health_record(page, 1006.) is None
    page.values['frame-drop-count'] = 5
    assert sp.health_record(page, 1007.)['trouble'] == ['frames_dropped']
    page.values['frame-drop-count'] = 0
    assert sp.health_record(page, 1014.) is None
    page.values['frame-drop-count'] = 6
    assert sp.health_record(page, 1015.)['trouble'] == ['frames_dropped']


def test_a_healthy_sink_changing_state_is_not_trouble(page):
    for second in range(50):
        page.audio_engine._telemetry = {'state': ('PLAYING', 'SYNCED')[second % 2], 'sink_error': 'NoError'}
        row = sp.health_record(page, 1000. + second)
        assert not (row or {}).get('trouble')
    page.audio_engine._telemetry = {'state': 'PLAYING', 'sink_error': 'FatalError'}
    assert sp.health_record(page, 1051.)['trouble'] == ['audio']
