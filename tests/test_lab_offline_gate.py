"""Offline Lab verdicts only. Latencies are synthetic and deliberately favor B."""
import unittest

from scripts.performance_lab.compare import compare, exit_code


def paired(turns=6):
    return [
        dict(group='receipt', size='A', arm=arm, turn=turn,
             env=dict(lab='off', machine='fixture', player=[693, 390]),
             load=dict(cpu=dict(mean=12), free_mb=dict(low=4800)),
             quiet=True, outside_cpu=4, gaps=[], drops=None,
             rows=[dict(op='split', i=i, ms=80 if arm == 'A' else 20) for i in range(20)])
        for turn in range(turns) for arm in ('AB' if turn % 2 == 0 else 'BA')
    ]


class OfflineGate(unittest.TestCase):
    def verdict(self, rows, status):
        checks = compare(rows)
        self.assertEqual([c['status'] for c in checks], [status])
        self.assertEqual(exit_code(checks), 0 if status == 'improved' else 2)

    def test_clean_control(self):
        self.verdict(paired(), 'improved')

    def test_scheduler_fields(self):
        # Replay load fields, not timings. For #376 isolate CPU even if quiet.
        for job, quiet, outside in [(230, False, 42.7), (275, False, 37.5),
                                    (376, True, 16), (None, False, 0)]:
            with self.subTest(job=job):
                runs = paired()
                for r in runs:
                    r.update(job=job, quiet=quiet, outside_cpu=outside)
                self.verdict(runs, 'load')

    def test_geometry_and_sample_count_each_veto(self):
        runs = paired()
        for r in runs:
            if r['arm'] == 'B':
                r['env']['player'] = [735, 413]
        self.verdict(runs, 'environment')
        self.verdict(paired(2), 'insufficient')

    def test_missing_fields(self):
        for field in ('outside_cpu', 'quiet', 'load'):
            with self.subTest(field=field):
                runs = paired()
                del runs[-1][field]
                self.assertEqual(exit_code(compare(runs)), 2)

    def test_invalid_external_load_in_one_saved_run(self):
        for value in (-1, False, '3', float('nan')):
            with self.subTest(value=value):
                runs = paired()
                runs[-1]['outside_cpu'] = value
                self.verdict(runs, 'incomparable')

    def test_invalid_host_load_in_one_saved_run(self):
        for field, reading in [('cpu', {}), ('cpu', dict(mean=-1)), ('cpu', dict(mean=False)),
                               ('cpu', dict(mean=float('nan'))), ('free_mb', dict(low=None)),
                               ('free_mb', dict(low=float('inf'))), ('free_mb', dict(mean=4200))]:
            with self.subTest(field=field, reading=reading):
                runs = paired()
                runs[-1]['load'][field] = reading
                self.verdict(runs, 'incomparable')
