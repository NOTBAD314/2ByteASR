"""Regression checks for isolated export workers and job-owned diagnostics."""
from pathlib import Path
from types import SimpleNamespace
import json
import os
import subprocess
import sys
import time

import pytest
from PIL import Image

from twobyteasr.recognition import lama_inpaint as lama
from twobyteasr.exports import audio_delivery as audio, export_run_log as logs
from twobyteasr.exports.studio_render import RenderJob


@pytest.mark.parametrize('mode', ['same', 'hardlink', 'cancel', 'fail'])
def test_erasure_protects_source_and_other_files(tmp_path, monkeypatch, mode):
    source = tmp_path / 'source.mp4'
    source.write_bytes(b'original')
    output = source if mode == 'same' else tmp_path / 'out.mp4'
    if mode == 'hardlink':
        os.link(source, output)
    old = tmp_path / 'out.part.mp4'
    old.write_bytes(b'other job')
    stopped = False

    def run(args, *_):
        nonlocal stopped
        path = Path(args[-1])
        if path.suffix == '.png':
            Image.new('RGB', (16, 16)).save(path)
        else:
            path.write_bytes(b'partial')
            if mode == 'fail':
                raise OSError('disk full')
            stopped = True

    monkeypatch.setattr(lama, '_ffmpeg', lambda: 'fake')
    monkeypatch.setattr(lama, '_run', run)
    item = SimpleNamespace(source_ms=0, start_ms=0, end_ms=1000, box=(0, 0, .5, .5))
    expected = {'cancel': lama.LamaCancelled, 'fail': OSError}.get(mode, ValueError)
    before = set(tmp_path.iterdir())
    with pytest.raises(expected):
        lama.erase_video(source, [item], output, cancel=lambda: stopped,
                         erase=lambda jobs, **kw: [jobs[0][0]])
    assert source.read_bytes() == b'original' and old.read_bytes() == b'other job'
    assert set(tmp_path.iterdir()) == before


@pytest.mark.parametrize('silent', [True, False])
def test_download_silent_cancel_and_variant(tmp_path, monkeypatch, silent):
    script = tmp_path / 'standin.py'
    script.write_text('import time; time.sleep(2)' if silent else 'print("ready")')
    monkeypatch.setattr(lama, 'prepare_script', lambda: script)
    monkeypatch.setattr(lama, 'model_path', lambda kind='lama': tmp_path / kind)
    if silent:
        start = time.monotonic()
        with pytest.raises(lama.LamaCancelled):
            lama.download(python=sys.executable, cancel=lambda: time.monotonic()-start > .15)
        assert time.monotonic()-start < 1.5
    else:
        assert lama.download(python=sys.executable, kind='manga') == tmp_path / 'manga'


def test_cancel_during_probe_terminates_child(tmp_path, monkeypatch):
    children = []

    def spawn(*args, **kwargs):
        process = subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(2)'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        children.append(process)
        return process

    monkeypatch.setattr(audio, 'popen_hidden_subprocess', spawn)
    with pytest.raises(InterruptedError):
        audio.probe_audio('ffmpeg', tmp_path / 'input', cancelled=lambda: bool(children))
    assert children and children[0].poll() is not None


def test_register_finished_log_and_bound_stream(tmp_path, monkeypatch):
    from twobyteasr.projects import studio_project
    from twobyteasr.storage import storage_service
    monkeypatch.delenv('TWOBYTEASR_EXPORT_LOG_ROOT', raising=False)
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda: tmp_path)
    seen = []
    monkeypatch.setattr(storage_service, 'register_cache', lambda path, cat, **kw: seen.append((Path(path), cat)))
    monkeypatch.setattr(logs, 'STREAM_BYTES', 256, raising=False)
    log = logs.ExportRunLog(tmp_path / 'missing.exe', RenderJob('', '', str(tmp_path / 'out.mp4')))
    proc = log.process_started(['ffmpeg'], 'test', SimpleNamespace(pid=123))
    for i in range(20):
        proc.output('stderr', 'bad frame ' * 5 + '\n')
    assert not seen
    log.finish()
    stream = log.path / '001.stderr.log'
    assert (stream, 'log') in seen and (log.path / 'manifest.json', 'log') in seen
    assert stream.stat().st_size <= 256 and proc.dropped_chunks > 0
    assert json.loads((log.path/'manifest.json').read_text('utf8'))['dropped_log_chunks'] > 0


def test_event_budget_never_splits_json_and_excludes_custom_root(tmp_path, monkeypatch):
    from twobyteasr.storage import storage_service
    monkeypatch.setenv('TWOBYTEASR_EXPORT_LOG_ROOT', str(tmp_path))
    monkeypatch.setattr(storage_service, 'register_cache', lambda *a, **kw: pytest.fail('external root'))
    log = logs.ExportRunLog(tmp_path / 'missing.exe', RenderJob('', '', str(tmp_path / 'test.mp4')))
    history = log.path / 'processes.jsonl'
    limit = history.stat().st_size + 20
    monkeypatch.setattr(logs, 'EVENT_BYTES', limit)
    log.note('huge', 'x' * 100)
    log.finish()
    assert history.stat().st_size <= limit
    assert [json.loads(x)['event'] for x in history.read_text('utf8').splitlines()] == ['job_started']
    assert json.loads((log.path / 'manifest.json').read_text('utf8'))['dropped_log_events'] == 2


def test_probe_cancellation_between_cached_sources(tmp_path, monkeypatch):
    paths = [tmp_path / name for name in ('a', 'b')]
    for path in paths:
        path.touch()
    calls = []

    def cached(*args):
        calls.append(args)
        return {'streams': [{'sample_rate': 48000, 'channels': 2}]}

    monkeypatch.setattr(audio, '_source_audio_metadata', cached)
    with pytest.raises(InterruptedError):
        audio.mix_format('ffmpeg', [{'source_path': str(p)} for p in paths], None, cancelled=lambda: bool(calls))
    assert len(calls) == 1
