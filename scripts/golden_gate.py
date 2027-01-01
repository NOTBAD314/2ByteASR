"""Offline Windows acceptance. Run with python -X utf8 scripts/golden_gate.py.

Requires main Python dependencies, the matching release document/render workers
and timeline DLL, tools/ffmpeg/bin and an NVIDIA runner with NVDEC and NVENC.
Build the matching Python 3.10 engine and canvas extensions, and release
tb_playback (--features python) and tb_caption_fx DLLs before running.
--json sends the same report to stdout, keeping the progress table on stderr.
No worker build, download, API access, user profile or unfiltered child log.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time

TREE = Path(__file__).resolve().parents[1]
LIMIT = 600
RESERVE = 12  # terminate and join the Windows Job, retire scratch and publish
NON_PASS = ('failed', 'error', 'skipped', 'xfailed', 'xpassed', 'deselected')
COUNTERS = ('collected', 'passed', *NON_PASS)
UNIFIED = {'w2_edits', 'unified_highlight_recut', 'product_native_contract',
           'w11_writer', 'rust_native_commands'}
FX_PIXELS = 'native_caption_fx::test_bilingual_clipping_highlight_strike_sweep_and_nv12_alpha'
# Only the hardware checks opt in. All product defaults and other children stay untouched.
OPT_IN = {'native_playback_engine': 'TWOBYTEASR_NATIVE_PLAYBACK', FX_PIXELS: 'TWOBYTEASR_NATIVE_CAPTION_FX'}
NATIVE = {
    'TWOBYTE_DOCUMENT_EXE': 'rust-document/target/release/twobyte-document.exe',
    'TWOBYTE_RENDER_WORKER': 'rust-render/target/release/twobyte-render-worker.exe',
    'TWOBYTE_TIMELINE_DLL': 'rust-timeline/target/release/twobyte_timeline.dll',
}
# W2 measured the slowest cut at 2.85 s after grouping, over 108 s before.
# Hard ceilings on synchronous work, allowing headroom for a loaded CI host.
EDIT_MS = {'single': 350, 'replace': 4500, 'delete': 400, 'ai': 9000}
# One entry per process. Keep the real media and hardware cases in the suites.
CHECKS = (
    ('W1', 'w1_project_safety'),
    ('W1', 'release_blocker_subtitle_publication'),
    ('W1', 'finished_film_is_kept'),
    ('W1', 'chinese_output_integrity'),
    ('W1', 'paid_retry_ownership'),
    ('W1', 'recovery_model_ownership'),
    ('W2', 'w2_fast_export'),
    ('W2', 'w2_ffmpeg_ranges'),
    ('W2', 'w2_export_inputs'),
    ('W2', 'w2_cuda_intervals'),
    ('W2', 'w2_device_join::test_push_and_retimed_neighbor_share_clock_and_single_audio_track'),
    ('W2', 'w2_edits'),
    ('W2', 'w2_edit_bench.py'),
    ('W3', 'ai_feature_gate::test_hymt_unlocks_only_translation_and_restores_saved_mode'),
    ('#70', 'highlight_recut_state'),
    ('#70', 'unified_highlight_recut'),
    ('W3', 'translation_srt_delivery'),
    ('W3', 'audio_output_plan'),
    ('W4', 'product_native_contract'),
    ('W4', 'rust_bridge'),
    ('W5', 'w5_qwen_stream'),
    ('W5', 'w5_moss_replay'),
    ('W5', 'w5_design_replay'),
    ('W5', 'w5_amount_replay'),
    ('W5', 'w5_translation_replay'),
    ('W5', 'w5_handoff_replay'),
    ('W5', 'bunny_draw_ai'),
    ('W5', 'bunny_hands'),
    ('W5', 'bunny_editing::test_a_cut_by_chat_is_a_row_in_the_list_and_one_undo_step'),
    ('W5', 'mcp_clips::test_locked_tracks_stop_a_cut_before_them'),
    ('W5', 'mcp_code_clips::test_a_plan_places_and_moves_a_card_in_one_step'),
    ('W5', 'qt_thread_teardown'),
    ('W5', 'w5_support_snapshot'),
    ('W6', 'automation_cli'),
    ('W7', 'slim_retire'),
    ('W7', 'workspace_modes'),
    ('W8', 'render_frame_ir'),
    ('W8', 'unified_render_routes'),
    ('W9', 'w9_native_timeline'),
    ('W9', 'w9_virtual_caption_list'),
    ('W10', 'native_playback_engine'),
    ('W11', 'w11_isolation'),
    ('W11', 'w11_overlap'),
    ('W11', 'w11_writer'),
    ('W12', 'caption_fx_compiler'),
    ('W12', 'native_caption_fx::test_disabled_by_default_does_not_load_extension'),
    ('W12', FX_PIXELS),
    ('W13', 'w13_core_extraction'),
    ('W13', 'chaos_invariants'),
    ('W13', 'rust_native_commands'),
    ('W14', 'nle_exchange_w14::test_roundtrip_through_disk_preserves_tracks_frames_and_words'),
    ('W14', 'portable_bundle_w14::test_thin_bundle_relinks_only_matching_content'),
    ('W14', 'lan_offload_w14::test_lost_replies_do_not_duplicate_jobs_asr_and_download'),
    ('W15', 'w15_media_runtime::test_off_import_and_missing_runtime_preserve_stable_canvas_and_job'),
    ('W15', 'w15_media_runtime::test_preserve_single_owner_before_first_plan_and_after_release'),
    ('W16', 'w16_multimodal_golden'),
    ('W17', 'director_harness_tools::test_creator_locks_redraft_reopen_stale_and_undo'),
    ('W18', 'team_handoff_w18::test_two_editors_200_dual_rows_5_conflicts_and_one_cut'),
    ('W18', 'delivery_gop_w18'),
    ('W19', 'w19_caption_redo'),
    ('W19', 'w19_export_acceleration'),
    ('Lane', 'lane_process'),
    ('Gate', 'golden_gate'),
    ('Repo', 'build_identity'),
    ('Repo', 'project_fields'),
    ('Repo', 'package_layout'),
    ('Repo', 'repo_rules'),
    ('Repo', 'repo_rules.py'),
)


def _failure(kind, report):
    # No tracebacks, assertion values, captured output, paths or parameter ids.
    name = report.nodeid.split('[', 1)[0].split('::')[-1]
    parts = [kind]
    if re.fullmatch(r'test_[a-z0-9_]+', name):
        parts.append(name)
    detail = getattr(report, 'longrepr', None)
    if kind == 'skipped' and isinstance(detail, tuple):
        reason = str(detail[-1]).lower()
        parts.extend(tag for tag in ('CUDA', 'NVDEC', 'NVENC', 'FFmpeg', 'Rust', 'Windows')
                     if tag.lower() in reason)
    crash = getattr(detail, 'reprcrash', None)
    if crash:
        label = crash.message.partition(':')[0]
        if re.fullmatch(r'[A-Za-z_]+(?:Error|Exception|Exit)|Failed', label):
            parts.append(label)
        source = Path(crash.path).name
        if re.fullmatch(r'[a-z0-9_]+\.py', source):
            parts.append(f'{source}:{crash.lineno}')
    return ' '.join(parts)


def pytest_sessionfinish(session, exitstatus):
    """Loaded with -p only in the isolated pytest child. Write a minimal receipt."""
    stats = session.config.pluginmanager.getplugin('terminalreporter').stats
    counts = {kind: len(stats.get(kind, ())) for kind in ('passed', *NON_PASS)}
    first = next((_failure(kind, stats[kind][0]) for kind, n in counts.items()
                  if kind != 'passed' and n), '')
    receipt = dict(collected=session.testscollected, **counts, first=first)
    Path(os.environ['GOLDEN_RECEIPT']).write_text(json.dumps(receipt), encoding='utf8')


def _python():
    # A source-only worktree often shares the checkout's Python 3.10 environment.
    for root in (TREE, TREE.parent.parent) if TREE.parent.name in ('tmp', 'sources', 'releases') else (TREE,):
        interpreter = root / '.venv-main/Scripts/python.exe'
        if interpreter.is_file():
            return interpreter
    return Path(sys.executable)


def _environment(folder, name):
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATHEXT', 'PATH', 'PROGRAMDATA',
                            'PROGRAMFILES', 'PROGRAMFILES(X86)', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE'}}
    env['PATH'] = str(TREE / 'tools/ffmpeg/bin') + os.pathsep + env.get('PATH', '')
    env.update(PYTHONPATH=str(TREE), PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', PYTHONNOUSERSITE='1',
               PYTEST_DISABLE_PLUGIN_AUTOLOAD='1', QT_QPA_PLATFORM='offscreen',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', TWOBYTEASR_TEST_ROOT=str(folder),
               TWOBYTE_REQUIRE_NATIVE_CONTRACT='1', GOLDEN_RECEIPT=str(folder / 'result.json'))
    for key in ('2BYTEASR_USER_DATA_ROOT', 'USERPROFILE', 'HOME', 'LOCALAPPDATA', 'APPDATA', 'TEMP', 'TMP'):
        env[key] = str(folder)
    env.update({k: str(TREE / path) for k, path in NATIVE.items()})
    if name in OPT_IN:
        env[OPT_IN[name]] = '1'
    if name in UNIFIED:
        env['PYTHONPATH'] = os.pathsep.join((str(TREE / 'scripts/unified_guard'), str(TREE)))
        env.update(TWOBYTE_UNIFIED_HOME=str(folder), TWOBYTE_UNIFIED_STUDIO='1')
    return env


def _invoke(command, env, deadline):
    from twobyteasr.system.process_job import RequestProcessJob

    if time.monotonic() >= deadline:
        raise TimeoutError
    proc = subprocess.Popen(command, cwd=TREE, env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW | 4)  # CREATE_SUSPENDED
    job = None
    try:
        job = RequestProcessJob(proc)
        data, _ = proc.communicate(timeout=max(0., deadline - time.monotonic()))
        return proc.returncode, data.decode('utf8', errors='replace')
    finally:
        try:
            if job is not None:
                job.close(timeout=3)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=2)
            proc.stdout.close()


def _duration(ms):
    return type(ms) in (int, float) and 0 < ms <= sys.float_info.max


def _check_edits(report):
    if (not isinstance(report, dict) or type(report.get('size')) is not int
            or type(report.get('cuts')) is not int or (report['size'], report['cuts']) != (10000, 60)
            or not isinstance(report.get('rows'), list) or not all(isinstance(r, dict) for r in report['rows'])
            or [r.get('op') for r in report['rows']] != list(EDIT_MS)):
        return 'incomplete 10000 cue benchmark'
    for row in report['rows']:
        op, ms = row['op'], row.get('blocked_ms')
        if row.get('undo_redo') is not True or not _duration(ms):
            return f'{op} invalid time or undo/redo'
        if ms > EDIT_MS[op]:
            return f'{op} {ms:.1f} ms > {EDIT_MS[op]} ms'
    return ''


def _counts(receipt):
    if not isinstance(receipt, dict) or any(type(receipt.get(k)) is not int or not 0 <= receipt[k] <= sys.maxsize
                                           for k in COUNTERS):
        return {}
    return {key: receipt[key] for key in COUNTERS}


def _check_tests(receipt):
    counts = _counts(receipt)
    if not counts or not isinstance(receipt.get('first'), str) or set(receipt) != {*COUNTERS, 'first'}:
        return 'invalid pytest receipt'
    # A first cause is presentation only. Counts decide the result even if
    # the cause is absent. Only allow the grammar produced by _failure().
    first = receipt['first']
    for kind in NON_PASS:
        if counts[kind]:
            pattern = (kind + r'(?: test_[a-z0-9_]+)?(?: (?:CUDA|NVDEC|NVENC|FFmpeg|Rust|Windows))*'
                       r'(?: (?:[A-Za-z_]+(?:Error|Exception|Exit)|Failed))?(?: [a-z0-9_]+\.py:\d+)?')
            return first if len(first) <= 320 and re.fullmatch(pattern, first) else f'pytest {kind}'
    if first or not counts['collected'] or counts['passed'] != counts['collected']:
        return 'empty or inconsistent pytest run'
    return ''


def _run(name, folder, deadline, row):
    env = _environment(folder, name)
    result = Path(env['GOLDEN_RECEIPT'])
    python = [_python(), '-X', 'utf8', '-B']
    if name == 'repo_rules.py':
        args = ['scripts/repo_rules.py', 'check']
    elif name == 'w2_edit_bench.py':
        args = ['scripts/w2_edit_bench.py', result, '--size', '10000', '--cuts', '60']
    else:
        filename, sep, test = name.partition('::')
        args = ['scripts/isolated_pytest.py', '-p', 'scripts.golden_gate', '-p', 'no:cacheprovider',
                '--tb=line', '-x', f'tests/test_{filename}.py{sep}{test}']
    code, output = _invoke(python + args, env, deadline)
    row['exit_code'] = code
    if name == 'repo_rules.py':
        failed = re.search(r'^FAIL ([a-z_0-9]+) ', output, re.M)
        row['rules'] = len(re.findall(r'^ok   [a-z_0-9]+ ', output, re.M))
        if failed:
            return 'rule_' + failed.group(1)
        if not row['rules']:
            return 'repository rules did not report'
    elif result.is_file():
        from twobyteasr.providers.response_json import loads
        receipt = loads(result.read_text(encoding='utf8'))  # reject duplicate fields and non-finite literals
        if name == 'w2_edit_bench.py':
            reason = _check_edits(receipt)
            if not reason:
                row['blocked_ms'] = {r['op']: round(r['blocked_ms'], 2) for r in receipt['rows']}
            row['limits_ms'] = EDIT_MS
        else:
            reason = _check_tests(receipt)
            row['pytest'] = _counts(receipt)
        if reason:
            return reason
    else:
        error = re.search(r'^([A-Za-z_]+(?:Error|Exception)):', output, re.M)
        return f'{error.group(1) if error else "missing receipt"} (exit {code})'
    # A native crash after pytest printed "passed" or wrote a receipt is still fatal.
    return f'process exit {code} (0x{code & 0xffffffff:08X})' if code else ''


def _step(group, name, scratch, deadline):
    start = time.monotonic()
    row = dict(group=group, name=name, status='FAIL', first_cause='')
    due = min(deadline, start + 180)
    if start >= deadline:
        row.update(status='BLOCKED', first_cause='global deadline')
    else:
        try:
            if name in UNIFIED:
                # The real trial writer accepts only the sandbox's PID-bound
                # root receipt. Have unified_guard install it inside the child.
                from scripts.unified_sandbox import BASE
                scratch = BASE
                scratch.mkdir(exist_ok=True, parents=True)
            with tempfile.TemporaryDirectory(dir=scratch) as folder:
                reason = _run(name, Path(folder), due, row)
            row.update(status='FAIL' if reason else 'PASS', first_cause=reason)
        except (TimeoutError, subprocess.TimeoutExpired):
            row.update(status='TIMEOUT', first_cause='process or cleanup timeout')
        except Exception as exc:
            row['first_cause'] = type(exc).__name__
    end = time.monotonic()  # includes closing the Job and removing the private directory
    if end >= due and row['status'] != 'BLOCKED':
        row.update(status='TIMEOUT', first_cause='global deadline' if end >= deadline
                   else '180 s process or cleanup timeout')
    row['seconds'] = round(end - start, 3)
    return row


def _write_json(path, report):
    with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=path.parent, delete=False) as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
    os.replace(stream.name, path)


def _publish(path, report, start):
    # Reserve the last seconds for error output and the independent hard stop.
    # Measure the full write + replace. Never leave a late green report in place.
    def stamp():
        elapsed = time.monotonic() - start
        report['seconds'] = round(elapsed, 3)
        if elapsed >= LIMIT - 2:
            report.update(passed=False, first_cause=report['first_cause'] or 'global deadline')

    def reject_late_green(target):
        if report['passed'] and time.monotonic() - start >= LIMIT - 2:
            stamp()
            _write_json(target, report)

    try:
        with tempfile.TemporaryDirectory(dir=path.parent) as staging:
            candidate = Path(staging) / path.name
            stamp()
            _write_json(candidate, report)
            before = report['seconds'], report['passed']
            stamp()
            if before != (report['seconds'], report['passed']):
                _write_json(candidate, report)
            reject_late_green(candidate)
            os.replace(candidate, path)
        reject_late_green(path)
    except OSError:
        stamp()
        report.update(passed=False, first_cause=report['first_cause'] or 'cannot publish JSON')


def _run_groups(home, deadline):
    """Use separate jobs and profiles. Keep hardware and latency samples exclusive."""
    from concurrent.futures import ThreadPoolExecutor
    from itertools import groupby

    def exclusive(item):
        return item[0] in {'W2', 'W9', 'W10', 'W12', 'W15'}

    def run(item):
        return _step(*item, home, deadline)

    with ThreadPoolExecutor(max_workers=3) as pool:
        for serial, items in groupby(CHECKS, exclusive):
            yield from (map(run, items) if serial else pool.map(run, items))


def main(start=None):
    start = time.monotonic() if start is None else start
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json', action='store_true', help='also emit JSON on stdout')
    args = parser.parse_args()
    out = sys.stderr if args.json else sys.stdout
    rows = []
    report = dict(passed=False, limit_seconds=LIMIT, checks=rows)
    path = TREE / 'tmp/golden_gate.json'
    print('Group  Result    Seconds  Check / first cause', file=out, flush=True)
    try:
        if os.name != 'nt':
            raise RuntimeError('Windows required')
        scratch = TREE / 'tmp'
        scratch.mkdir(exist_ok=True)
        # A crash or watchdog exit must not leave the previous run's PASS as evidence.
        _write_json(path, dict(report, first_cause='incomplete run', seconds=0))
        missing = [path for path in (*NATIVE.values(), 'tools/ffmpeg/bin/ffmpeg.exe', 'tools/ffmpeg/bin/ffprobe.exe')
                   if not (TREE / path).is_file()]
        run_root = Path(os.environ.get('TWOBYTEASR_TEST_ROOT', ''))
        if run_root.is_absolute() and run_root.resolve().is_relative_to(TREE.parent.parent / 'tmp'):
            scratch = run_root
            scratch.mkdir(parents=True, exist_ok=True)
        if missing:
            report['first_cause'] = 'missing ' + ', '.join(missing)
        else:
            with tempfile.TemporaryDirectory(dir=scratch) as home:
                # Import the stdlib-only process owner under isolation even when
                # launched from a Python installation without the GUI packages.
                sys.path.insert(0, str(TREE))
                os.environ['TWOBYTEASR_TEST_ROOT'] = os.environ['2BYTEASR_USER_DATA_ROOT'] = home
                for row in _run_groups(home, start + LIMIT - RESERVE):
                    group, name = row['group'], row['name']
                    rows.append(row)
                    detail = row['first_cause']
                    if 'blocked_ms' in row:
                        detail += f" {row['blocked_ms']} ms"
                    print(f"{group:6} {row['status']:8} {row['seconds']:7.2f}  {name} {detail}",
                          file=out, flush=True)
    except Exception as exc:
        report['first_cause'] = type(exc).__name__ if os.name == 'nt' else 'Windows required'
    report['tests_passed'] = sum(r.get('pytest', {}).get('passed', 0) for r in rows)
    report['checks_passed'] = sum(r['status'] == 'PASS' for r in rows)
    report['first_cause'] = report.get('first_cause') or next(
        (r['first_cause'] for r in rows if r['status'] != 'PASS'), '')
    report['passed'] = report['checks_passed'] == len(CHECKS) and not report['first_cause']
    _publish(path, report, start)
    if args.json:
        print(json.dumps(report, allow_nan=False))
    print(f"{'PASS' if report['passed'] else 'FAIL'}  {report['seconds']:.2f}/{LIMIT}s  "
          f"{report['checks_passed']}/{len(CHECKS)} checks  {report['tests_passed']} tests passed  "
          f"tmp/golden_gate.json  {report['first_cause']}", file=out)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    # Covers stalled filesystem cleanup and blocked console writes as well
    # as subprocesses. The Windows Job also kills descendants on handle close.
    started = time.monotonic()
    watchdog = threading.Timer(LIMIT - 1, os._exit, args=(124,))
    watchdog.daemon = True
    watchdog.start()
    raise SystemExit(main(started))
