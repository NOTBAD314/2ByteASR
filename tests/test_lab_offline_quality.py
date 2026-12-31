"""Offline receipts only. A deliberately faster B must not mask missing observations."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.performance_lab import data
from scripts.performance_lab.compare import compare, exit_code


def receipt(arm):
    ms = 80 if arm == 'A' else 20
    rows = []
    for i in range(7):
        for edit in ('split', 'Q', 'W', 'delete', 'ripple'):
            rows.extend(dict(name=name, iteration=i, elapsed=ms, operation=edit)
                        for name in ('select', edit, 'undo', 'redo', 'undo'))
        for frame in (25, 150, 50):
            rows.append(dict(name='seek', iteration=i, elapsed=ms, expected_frame=frame,
                             observed_frame=frame, readback='mpv_video', mpv_video_ms=ms+2))
    summary = {}
    for name in {r['name'] for r in rows}:
        n = sum(r['name'] == name for r in rows)
        summary[name] = dict(n=n, elapsed=dict(n=n, maximum=ms, p50=ms))
        if n >= 20:
            summary[name]['elapsed']['p95'] = ms
    summary['seek']['mpv_video_ms'] = dict(n=21, maximum=ms+2, p50=ms+2, p95=ms+2)
    return dict(completed=True, errors=[], rows=rows, summary=summary, lab='off',
                fixture_sha256='test', media_sha256='test', script_sha256='test', qt='test',
                python='test', dpr=1.75, window=[1440,925], timeline=[1440,280], player=[693,390],
                repeat=7, clips=3, cues=50, method='test', binaries={}, mpv_ready=True,
                rust_final=dict(revision=140), startup_ready_ms=ms, open_dispatch_ms=ms)


def replay(change):
    entries, reports = [], {}
    for turn in range(6):
        for arm in ('AB' if turn % 2 == 0 else 'BA'):
            entry = dict(tree=arm, size='A', turn=turn, completed=True, errors=[], code=0,
                         machine='test', quiet=True, outside_cpu=4,
                         load=dict(cpu=dict(mean=12), free_mb=dict(low=4800)))
            report = receipt(arm)
            change(entry, report)
            entries.append(entry)
            reports[f'A-{turn}-{arm}'] = report

    def read(path):
        return entries if path.name == 'runs.json' else reports[path.parent.parent.name]

    with patch.object(data, 'read', read):
        return compare(data.load(Path('offline-fixture')))


class OfflineQuality(unittest.TestCase):
    def test_clean(self):
        checks = replay(lambda e, d: None)
        self.assertEqual(exit_code(checks), 0)
        self.assertEqual({c['status'] for c in checks}, {'improved'})

    def test_one_frame_per_process(self):
        def thin(entry, d):
            row = d['rows'][-1]
            row['readback'] = 'desktop'
            row['desktop_ms'] = row.pop('mpv_video_ms')
            group = d['summary']['seek']
            group['mpv_video_ms']['n'] -= 1
            group['desktop_ms'] = dict(n=1, maximum=row['desktop_ms'])
        checks = replay(thin)
        status = {c['op']: c['status'] for c in checks}
        self.assertEqual(status['mpv_video'], 'improved')
        self.assertEqual(status['desktop'], 'insufficient')
        self.assertEqual(exit_code(checks), 2)

    def test_inconsistent_receipts(self):
        def missing(entry, d):
            # Same omitted trial on both arms defeats pairwise comparison.
            d['rows'].pop(1)

        def no_frame(entry, d):
            d['rows'][-1].update(expected_frame=None, observed_frame=None)

        def invalid_rank(entry, d):
            d['summary']['seek']['mpv_video_ms']['p95'] = -1

        def wrong_rank(entry, d):
            d['summary']['seek']['elapsed']['p95'] += 1

        def timeout(entry, d):
            d['rows'][-1]['frame_timeout'] = True

        def dropped_from_summary_too(entry, d):
            missing(entry, d)
            d['summary']['split']['n'] -= 1
            d['summary']['split']['elapsed']['n'] -= 1

        def hidden_timeout(entry, d):
            d['rows'][-1]['timeout'] = True

        def hidden_failure(entry, d):
            d['rows'][-1]['failed'] = True

        def no_exit(entry, d):
            entry['code'] = None

        for change in (missing, no_frame, invalid_rank, wrong_rank, timeout,
                       hidden_timeout, hidden_failure, dropped_from_summary_too, no_exit):
            with self.subTest(case=change.__name__):
                with self.assertRaises(ValueError):
                    replay(change)

    def test_slow_readbacks_without_timeout_flag_still_count(self):
        def slow(entry, d):
            row = d['rows'][-1]
            row['mpv_video_ms'] += 2100
            d['summary']['seek']['mpv_video_ms']['maximum'] = row['mpv_video_ms']
        checks = replay(slow)
        self.assertEqual(exit_code(checks), 2)
        result = next(c for c in checks if c['op'] == 'mpv_video')
        self.assertEqual(result['status'], 'existing-tail')
        self.assertEqual(result['seconds'], [6, 6])
