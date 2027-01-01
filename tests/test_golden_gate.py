"""The offline gate must fail closed without disclosing a worker's output."""
import json
import os
import sys
from pathlib import Path
import subprocess
import time
from types import SimpleNamespace

import pytest

from scripts import golden_gate as gate


def test_isolated_process_has_no_operator_credentials_or_test_filters(monkeypatch, tmp_path):
    for key in ('CLOUD_API_KEY', 'PYTEST_ADDOPTS', 'TWOBYTEASR_REAL_DATA', 'TWOBYTE_DOCUMENT_EXE'):
        monkeypatch.setenv(key, 'outside')
    env = gate._environment(tmp_path, 'w2_edits')
    assert 'outside' not in env.values()
    assert env['TWOBYTEASR_TEST_ROOT'] == env['2BYTEASR_USER_DATA_ROOT'] == str(tmp_path)
    assert env['TWOBYTE_UNIFIED_HOME'] == str(tmp_path)
    assert env['TWOBYTE_REQUIRE_NATIVE_CONTRACT'] == '1'
    assert Path(env['TWOBYTE_DOCUMENT_EXE']).is_relative_to(gate.TREE)


def test_wave_smokes_isolate_opt_ins_and_writer_roots(monkeypatch, tmp_path):
    flags = {'TWOBYTEASR_NATIVE_PLAYBACK', 'TWOBYTEASR_NATIVE_CAPTION_FX',
             'TWOBYTEASR_UNIFIED_WGPU', 'TWOBYTEASR_NATIVE_TIMELINE', 'TWOBYTEASR_NATIVE_STYLE',
             'TWOBYTEASR_ASR_NEXTGEN', 'TWOBYTEASR_NATIVE_BINARY_ONLY', 'TWOBYTEASR_MEDIA_RUNTIME'}
    for flag in flags:
        monkeypatch.setenv(flag, '1')
    groups, names = zip(*gate.CHECKS)
    assert {f'W{i}' for i in range(7, 20)} <= set(groups)
    assert len(names) == len(set(names))
    assert {'native_playback_engine', gate.FX_PIXELS, 'w11_writer', 'rust_native_commands'} <= set(names)
    for name in names:
        env = gate._environment(tmp_path, name)
        expected = {'native_playback_engine': 'TWOBYTEASR_NATIVE_PLAYBACK',
                    gate.FX_PIXELS: 'TWOBYTEASR_NATIVE_CAPTION_FX'}.get(name)
        assert {key: env[key] for key in flags & env.keys()} == ({expected: '1'} if expected else {})
        if name in ('w11_writer', 'rust_native_commands'):
            assert env['TWOBYTE_UNIFIED_HOME'] == str(tmp_path)
            assert env['TWOBYTE_UNIFIED_STUDIO'] == '1'


def test_global_budget_includes_later_files_and_keeps_cleanup_time(tmp_path, monkeypatch):
    seen = []

    def timeout(name, folder, deadline, row):
        seen.append(deadline)
        raise subprocess.TimeoutExpired('private', 1)

    monkeypatch.setattr(gate, '_run', timeout)
    end = time.monotonic() + 20
    assert gate._step('G', 'test', tmp_path, end)['status'] == 'TIMEOUT'
    assert gate._step('G', 'test', tmp_path, 0)['status'] == 'BLOCKED'
    assert seen == [end] and gate.LIMIT == 600 and gate.RESERVE >= 5


@pytest.mark.parametrize('outcome', ['skipped', 'failed', 'error', 'xfailed', 'xpassed', 'deselected'])
def test_non_pass_and_sensitive_exception_are_not_published(tmp_path, monkeypatch, outcome):
    path = tmp_path / 'receipt'
    monkeypatch.setenv('GOLDEN_RECEIPT', str(path))
    crash = SimpleNamespace(path='private/test_demo.py', lineno=37, message='ValueError: private')
    fail = SimpleNamespace(nodeid='test_demo.py::test_safety[private]', longrepr=SimpleNamespace(reprcrash=crash))
    terminal = SimpleNamespace(stats={outcome: [fail]})
    pm = SimpleNamespace(getplugin=lambda _: terminal)
    gate.pytest_sessionfinish(SimpleNamespace(config=SimpleNamespace(pluginmanager=pm), testscollected=1), 0)
    raw = path.read_text('utf8')
    assert 'private' not in raw
    assert gate._check_tests(json.loads(raw)) == f'{outcome} test_safety ValueError test_demo.py:37'


def _green():
    return dict(collected=1, passed=1, failed=0, error=0, skipped=0, xfailed=0, xpassed=0, deselected=0, first='')


def test_native_crash_after_green_receipt_and_missing_results_are_fatal(tmp_path, monkeypatch):
    def crash(command, env, deadline):
        Path(env['GOLDEN_RECEIPT']).write_text(json.dumps(_green()))
        return 0xC0000409, 'private'

    monkeypatch.setattr(gate, '_invoke', crash)
    row = gate._step('G', 'test', tmp_path, time.monotonic() + 5)
    assert row['status'] == 'FAIL' and 'C0000409' in row['first_cause'] and 'private' not in str(row)
    monkeypatch.setattr(gate, '_invoke', lambda *args: (0, 'private'))
    assert gate._step('G', 'test', tmp_path, time.monotonic() + 5)['status'] == 'FAIL'
    assert gate._check_tests(dict(first='', passed=0, collected=0))


def test_all_10000_cue_ceilings_and_real_undo_are_required():
    rows = [dict(op=op, blocked_ms=ms, undo_redo=True) for op, ms in gate.EDIT_MS.items()]
    receipt = dict(size=10000, cuts=60, rows=rows)
    assert not gate._check_edits(receipt)
    for row in rows:
        row['blocked_ms'] += 1
        assert row['op'] in gate._check_edits(receipt)
        row['blocked_ms'] -= 1
    rows[-1].update(undo_redo=False)
    assert gate._check_edits(receipt)
    rows.pop()
    assert gate._check_edits(receipt)


@pytest.mark.skipif(os.name != 'nt', reason='Windows Job object')
def test_deadline_terminates_descendants_holding_the_output_pipe(tmp_path):
    import psutil

    marker = tmp_path / 'child.pid'
    spawn = """
import subprocess, sys, time
from pathlib import Path
child = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(15)'])
Path(sys.argv[1]).write_text(str(child.pid))
time.sleep(15)
"""
    start = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        gate._invoke([sys.executable, '-I', '-c', spawn, marker],
                     gate._environment(tmp_path, 'timeout'), start + 2)
    assert not psutil.pid_exists(int(marker.read_text()))
    assert time.monotonic() - start < 9


def test_skip_identifies_missing_engine_without_serializing_its_exception():
    report = SimpleNamespace(nodeid='tests/test_lane.py::test_lane[private]',
                             longrepr=('private', 78, 'Skipped: no CUDA driver: private'))
    assert gate._failure('skipped', report) == 'skipped test_lane CUDA'


def test_all_counters_are_required_and_non_pass_counts_beat_an_empty_cause():
    assert not gate._check_tests(_green())
    for name in ('failed', 'error', 'skipped', 'xfailed', 'xpassed', 'deselected'):
        assert gate._check_tests(dict(_green(), **{name: 1}))
    for name in _green():
        missing = _green()
        del missing[name]
        assert gate._check_tests(missing)
        for value in (False, True, -1, 0.0, '1', None, [], {}):
            assert gate._check_tests(dict(_green(), **{name: value}))
    for malformed in (None, [], {}, dict(_green(), collected=True, passed=True)):
        assert gate._check_tests(malformed)


@pytest.mark.parametrize('value', [True, False, None, '2', -4, 0, float('inf'), float('nan'), 10**400])
def test_edit_times_are_positive_finite_numbers_only(value):
    rows = [dict(op=op, blocked_ms=value, undo_redo=True) for op in gate.EDIT_MS]
    assert gate._check_edits(dict(size=10000, cuts=60, rows=rows))


def test_worker_cannot_inject_diagnostics_or_mask_failure_with_duplicate_keys(tmp_path, monkeypatch):
    for raw in (json.dumps(dict(_green(), first='private', failed=1)),
                json.dumps(dict(_green(), unexpected='private')),
                json.dumps(_green()).replace('"failed": 0', '"failed": 1, "failed": 0')):
        def bad(command, env, deadline):
            Path(env['GOLDEN_RECEIPT']).write_text(raw)
            return 0, 'private'
        monkeypatch.setattr(gate, '_invoke', bad)
        result = gate._step('G', 'test', tmp_path, time.monotonic() + 5)
        assert result['status'] == 'FAIL' and 'private' not in json.dumps(result)
        assert set(result.get('pytest', {})) <= (set(_green()) - {'first'})


@pytest.mark.parametrize('cleanup,limit', [(False, 10), (True, 10), (False, 300)])
def test_process_or_directory_cleanup_finishing_late_cannot_pass(tmp_path, monkeypatch, cleanup, limit):
    now = [0.]
    original = gate.tempfile.TemporaryDirectory

    class SlowCleanup(original):
        def __exit__(self, *args):
            super().__exit__(*args)
            if cleanup:
                now[0] += limit

    def late(name, folder, deadline, row):
        if not cleanup:
            now[0] += min(limit, 180)
        return ''

    monkeypatch.setattr(gate, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(gate.tempfile, 'TemporaryDirectory', SlowCleanup)
    monkeypatch.setattr(gate, '_run', late)
    row = gate._step('G', 'test', tmp_path, limit)
    assert row['status'] == 'TIMEOUT' and row['seconds'] == min(limit, 180)


@pytest.mark.parametrize('delay', [2, 598, 610])
def test_json_publication_is_in_the_deadline(tmp_path, monkeypatch, delay):
    now = [0.]
    write = gate._write_json

    def slow_write(path, report):
        write(path, report)
        now[0] = delay

    path = tmp_path / 'gate.json'
    report = dict(first_cause='', passed=True)
    monkeypatch.setattr(gate, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(gate, '_write_json', slow_write)
    gate._publish(path, report, 0.)
    assert json.loads(path.read_text('utf8')) == report
    assert report['seconds'] == delay
    assert report['passed'] is (delay == 2)
    if delay >= 598:
        assert report['first_cause'] == 'global deadline'


@pytest.mark.parametrize('late_phase', ['refresh', 'replace'])
def test_slow_refresh_or_final_rename_cannot_leave_green_json(tmp_path, monkeypatch, late_phase):
    path = tmp_path / 'gate.json'
    now = [0.]
    write, move = gate._write_json, os.replace

    def delayed_refresh(candidate, report):
        write(candidate, report)
        if not now[0]:
            now[0] = 1.
        elif late_phase == 'refresh':
            assert not path.exists()
            now[0] = gate.LIMIT

    def delayed_move(source, dest):
        move(source, dest)
        if dest == path and late_phase == 'replace':
            now[0] = gate.LIMIT

    monkeypatch.setattr(gate, 'time', SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(gate, '_write_json', delayed_refresh)
    monkeypatch.setattr(os, 'replace', delayed_move)
    report = dict(first_cause='', passed=True)
    gate._publish(path, report, 0.)
    assert json.loads(path.read_text('utf8')) == report
    assert not report['passed'] and report['first_cause'] == 'global deadline'


def test_parallel_gate_preserves_every_result_and_excludes_benchmarks(monkeypatch, tmp_path):
    from threading import Lock
    lock = Lock()
    active = set()
    seen = set()

    def step(group, name, root, deadline):
        with lock:
            assert name not in seen and deadline == 100 and root == tmp_path
            seen.add(name)
            active.add(name)
            if group == 'W2':
                assert active == {name}
        time.sleep(0.005)
        with lock:
            if group == 'W2':
                assert active == {name}
            active.remove(name)
        return (group, name)

    monkeypatch.setattr(gate, '_step', step)
    assert tuple(gate._run_groups(tmp_path, 100)) == gate.CHECKS
    assert not active
