"""Evaluate one fixed checkout against the Windows cover and find acceptance gates."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import statistics
import subprocess


# ID, statistic, limit, minimum valid samples, phase. Each timing is a
# distinct observation. In particular a Qt paint cannot satisfy a screen gate.
GATES = (
    ('find_first_screen_frame_ms', 'p95', 100, 30, 'source'),
    ('find_first_character_ms', 'p95', 120, 30, 'source'),
    ('find_cold_first_screen_frame_ms', 'p95', 150, 30, 'source'),
    ('create_cover_first_visible_feedback_ms', 'p95', 100, 30, 'source'),
    ('ordinary_cover_canvas_ready_ms', 'p95', 400, 30, 'source'),
    ('complex_cover_canvas_ready_ms', 'p95', 800, 30, 'source'),
    ('export_click_first_visible_feedback_ms', 'p95', 100, 30, 'source'),
    ('save_picker_first_screen_frame_ms', 'p95', 600, 30, 'source'),
    ('gui_dispatch_ms', 'p95', 33.3, 30, 'source'),
    ('application_long_dispatch_ms', 'max', 200, 30, 'source'),
    # 1000 / mean frame interval is the delivered frame rate.
    ('active_cover_frame_interval_ms', 'mean', 20, 30, 'source'),
    ('cover_motion_without_periodic_stalls', 'all', True, 30, 'source'),
    ('windows_native_save_dialog', 'all', True, 30, 'source'),
    ('ordinary_export_and_focus', 'all', True, 30, 'source'),
    ('cover_open_close', 'all', True, 30, 'source'),
    ('duplicate_export_requests', 'all', True, 30, 'source'),
    ('overwrite_refusal_and_cancel', 'all', True, 30, 'source'),
    ('complex_template_motion', 'all', True, 30, 'source'),
    ('long_project_playing_find', 'all', True, 30, 'source'),
    ('long_project_find_screen_frame_ms', 'p95', 100, 30, 'source'),
    ('long_project_find_character_ms', 'p95', 120, 30, 'source'),
    ('immediate_typing_and_focus', 'all', True, 30, 'source'),
    ('visible_flicker_white_black_frames', 'all', True, 30, 'source'),
    ('windows_dpi_and_monitor_matrix', 'all', True, 1, 'source'),
    ('export_project_names_and_directory', 'all', True, 1, 'source'),
    ('full_resolution_png_pixels', 'all', True, 1, 'source'),
    ('replace_edit_split_merge_delete_undo_redo_save', 'all', True, 1, 'source'),
    ('full_regression', 'all', True, 1, 'source'),
    ('isolated_package_source_and_payload_identity', 'all', True, 1, 'package'),
    ('isolated_setup_exe_bat_acceptance', 'all', True, 1, 'package'),
    ('daily_previous_package_rollback', 'all', True, 1, 'package'),
    ('daily_launch_after_promotion', 'all', True, 1, 'daily'),
)

LONG_TERM_GATES = (
    ('find_first_screen_frame_ms', 'p95', 50, 30, 'long_term'),
    ('find_first_character_ms', 'p95', 80, 30, 'long_term'),
    ('find_cold_first_screen_frame_ms', 'p95', 100, 30, 'long_term'),
    ('create_cover_first_visible_feedback_ms', 'p95', 50, 30, 'long_term'),
    ('export_click_first_visible_feedback_ms', 'p95', 50, 30, 'long_term'),
    ('save_picker_first_screen_frame_ms', 'p95', 200, 30, 'long_term'),
    ('gui_dispatch_ms', 'p95', 16.7, 30, 'long_term'),
    ('application_long_dispatch_ms', 'max', 50, 30, 'long_term'),
    ('active_cover_frame_interval_ms', 'p95', 16.7, 30, 'long_term'),
    ('long_project_find_screen_frame_ms', 'p95', 50, 30, 'long_term'),
    ('long_project_find_character_ms', 'p95', 80, 30, 'long_term'),
)


def check_gate(spec, record, revision, evidence_root):
    key, statistic, limit, minimum, phase = spec
    result = dict(id=key, phase=phase, statistic=statistic, threshold=limit,
                  minimum_valid_samples=minimum, commit=revision, evidence=[],
                  actual=None, valid_samples=0, failed_samples=0, status='NOT_TESTED')
    if record is None:
        return result
    result['evidence'] = record.get('evidence', [])
    if record.get('commit') != revision:
        result.update(status='FAIL', reason='Evidence commit differs from evaluated commit')
        return result
    if not result['evidence'] or not all((evidence_root / name).is_file() for name in result['evidence']):
        result.update(status='FAIL', reason='Raw evidence is missing')
        return result
    if record.get('blocked'):
        result.update(status='BLOCKED', reason=record['blocked'])
        return result
    samples = record.get('samples', [])
    if statistic == 'all':
        values = [sample for sample in samples if type(sample) is bool]
        failures = len(samples) - sum(value is True for value in values)
        actual = all(values) if values else None
    else:
        values = sorted(sample for sample in samples if type(sample) in (int, float)
                        and math.isfinite(sample) and sample >= 0)
        failures = len(samples) - len(values)
        actual = (dict(mean=statistics.mean(values), median=statistics.median(values),
                       p95=values[math.ceil(.95 * len(values)) - 1],
                       max=values[-1]) if values else None)
        if key == 'active_cover_frame_interval_ms' and actual and actual['mean'] > 0:
            actual['mean_fps'] = 1000 / actual['mean']
    result.update(actual=actual, valid_samples=len(values), failed_samples=failures)
    if failures:
        result.update(status='FAIL', reason='Failed or unreadable samples')
    elif len(values) < minimum:
        result['reason'] = 'Insufficient valid samples'
    elif statistic == 'all' or actual[statistic] <= limit:
        result['status'] = 'PASS'
    else:
        result.update(status='FAIL', reason='Threshold exceeded')
    return result


def evaluate(revision, records, evidence_root, *, clean=True):
    gates = [check_gate(spec, records.get(spec[0]), revision, evidence_root) for spec in GATES]
    source = clean and all(gate['status'] == 'PASS' for gate in gates if gate['phase'] == 'source')
    may_promote = source and all(gate['status'] == 'PASS' for gate in gates if gate['phase'] == 'package')
    long_term = [check_gate(spec, records.get(spec[0]), revision, evidence_root) for spec in LONG_TERM_GATES]
    return dict(commit=revision, working_tree_clean=clean, source_passed=source, eligible_for_daily=may_promote,
                passed=clean and all(gate['status'] == 'PASS' for gate in gates), gates=gates,
                long_term_goals=long_term)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--measurements', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()
    clean = not subprocess.check_output(['git', 'status', '--porcelain'], cwd=root, text=True).strip()
    records = json.loads(args.measurements.read_text(encoding='utf-8-sig'))
    result = evaluate(revision, records, args.measurements.resolve().parent, clean=clean)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
