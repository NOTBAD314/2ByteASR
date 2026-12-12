"""Long Japanese reviews must report progress (2026-12-11 user report).

A 6-hour stream reviewed by Cohere Transcribe 2 or Haas-ja showed only
「没有新进度」: the Cohere worker's progress lines were dropped and Haas was
read only after a whole batch of 32 windows. Silence for 30 minutes also ends
the whole recognition (``queue_process.SILENCE_LIMIT_SECONDS``).
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def _record(monkeypatch):
    events = []
    monkeypatch.setattr('twobyteasr.recognition.cache.record_run_event',
                        lambda name, **payload: events.append((name, payload)))
    from twobyteasr.recognition import pipeline_activity
    monkeypatch.setattr(pipeline_activity, 'WINDOW_EVENT_SECONDS', 0.0)
    return events


def _progress(events):
    return [(row['done'], row['total'], row['state']) for name, row in events if name == 'pipeline_work_progress']


def test_cohere_worker_progress_reaches_the_task(tmp_path, monkeypatch, capsys):
    from twobyteasr.recognition import cohere_backend
    events = _record(monkeypatch)
    worker = tmp_path / 'worker.py'
    worker.write_text('''
import json, sys
args = dict(zip(sys.argv[1::2], sys.argv[2::2]))
manifest = json.load(open(args['--manifest'], encoding='utf-8'))
def emit(event, **row): print('[2BYTEASR_COHERE] ' + json.dumps(dict(event=event, **row)), flush=True)
jobs = manifest['jobs']
emit('loading', jobs=len(jobs)); emit('loaded', device='cpu')
for index in range(len(jobs)): emit('progress', done=index + 1, total=len(jobs))
emit('completed')
json.dump(dict(protocol=manifest['policy']['version'], policy=manifest['policy'], task=args['--task'],
               audio_sha256=manifest['audio'].get('sha256'), device='cpu',
               results=[dict(job, status='transcribed', text='はい。', chunks=[]) for job in jobs]),
          open(args['--output'], 'w', encoding='utf-8'))
''', encoding='utf-8')
    monkeypatch.setattr(cohere_backend, 'runtime_python', lambda: sys.executable)
    monkeypatch.setattr(cohere_backend, 'model_dir', lambda key: str(tmp_path))
    monkeypatch.setattr(cohere_backend, 'worker_path', lambda: str(worker))
    regions = [{'start': 0.0, 'end': 25.0}, {'start': 30.0, 'end': 55.0}, {'start': 60.0, 'end': 85.0}]
    rows = cohere_backend.transcribe('cohere_transcribe', np.zeros(16000 * 90, np.float32), regions,
                                     SimpleNamespace(requested_language='ja'))
    assert len(rows) == 3
    assert _progress(events) == [(0, 3, 'running'), (1, 3, 'running'), (2, 3, 'running'), (3, 3, 'running'),
                                 (3, 3, 'completed')]
    shown = capsys.readouterr().out
    assert '正在用 CPU 识别 3 段' in shown and '已完成 3/3 段' in shown


def test_cohere_time_limit_grows_with_the_audio():
    from twobyteasr.recognition.cohere_backend import worker_timeout
    assert worker_timeout([dict(window_start_ms=0, window_end_ms=29_000)]) == 3600
    six_hours = [dict(window_start_ms=i * 29_000, window_end_ms=(i + 1) * 29_000) for i in range(748)]
    assert worker_timeout(six_hours) > 2 * 748 * 29


def test_cohere_reports_more_often_on_the_cpu():
    import importlib.util
    spec = importlib.util.spec_from_file_location('cohere_worker_progress_test', ROOT / 'cohere_asr_worker.py')
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    sizes = [len(group) for group in worker.batches(list(range(5)), lambda _item: 29.0, worker.CPU_BATCH_WINDOWS)]
    assert sizes == [2, 2, 1]


def test_haas_reports_every_window_while_the_batch_runs(tmp_path, monkeypatch, capsys):
    from twobyteasr.recognition import haas_backend
    events = _record(monkeypatch)
    model = tmp_path / 'haas.gguf'
    model.write_bytes(b'model')
    seen_during_run = []

    class Process:
        def __init__(self, command, cwd, stdout, **_):
            self.root, self.left = Path(cwd), command.count('-f')
            self.written, self.code = 0, None
            stdout.write(f'crispasr {haas_backend.RUNTIME_VERSION} (git {haas_backend.RUNTIME_REVISION},'.encode())

        def wait(self, timeout=None):
            import subprocess
            seen_during_run.append(_progress(events)[-1][0])
            if self.written < self.left:
                (self.root / f'{self.written:02}.json').write_text(json.dumps({'transcription': [
                    {'text': 'はい', 'offsets': {'from': 0, 'to': 500}}]}), encoding='utf-8')
                self.written += 1
                raise subprocess.TimeoutExpired('crispasr', timeout)
            self.code = 0
            return 0

        def poll(self):
            return self.code

    monkeypatch.setattr(haas_backend.subprocess, 'Popen', Process)
    monkeypatch.setattr(haas_backend, 'bundle', lambda config: (tmp_path / 'crispasr.exe', model))
    monkeypatch.setattr(haas_backend, 'BATCH_WINDOWS', 2)
    regions = [{'start': 0.0, 'end': 25.0}, {'start': 30.0, 'end': 55.0}, {'start': 60.0, 'end': 85.0}]
    rows = haas_backend.transcribe(np.zeros(16000 * 90, np.float32), regions,
                                   SimpleNamespace(requested_language='ja', asr_settings_snapshot={'models': {}}))
    assert len(rows) == 3
    assert seen_during_run == [0, 1, 2, 2, 3]
    assert _progress(events)[-1] == (3, 3, 'completed')
    assert '正在用 CPU 识别 3 段' in capsys.readouterr().out


def test_home_says_beforehand_when_the_text_service_cannot_search():
    from twobyteasr.glossary.domain_terms import transport_can_search
    assert transport_can_search('deepseek', 'openai_compatible', 'https://api.deepseek.com/v1')
    assert not transport_can_search('deepseek', 'openai_compatible', 'https://relay.example/v1')
    assert not transport_can_search('openai', 'openai_compatible', 'https://api.openai.com/v1')
    assert transport_can_search('bailian', 'openai_compatible')
    assert transport_can_search('grok', 'grok_cli') and transport_can_search('antigravity', 'antigravity_cli')
    assert not transport_can_search('codex', 'codex_cli')
