"""Queue state transactions and a real encoder crash across Python processes."""
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def wait_until(fn, seconds=5):
    deadline = time.monotonic() + seconds
    while not fn():
        if time.monotonic() >= deadline:
            raise AssertionError('队列没有进入预期状态')
        time.sleep(.02)


def test_pause_rendering_continue_order_and_cancel(tmp_path):
    started = threading.Event()
    done = []
    active = []

    def runner(_, job, *, progress, cancelled):
        name = Path(job.output_path).stem
        active.append(name)
        progress(dict(stage='encode', out_time_us=1000000, speed='2x'))
        if name == 'A' and active.count('A') == 1:
            started.set()
            assert cancelled.event.wait(4)
            raise InterruptedError()
        if name == 'C':
            raise OSError('disk full')

    store = RenderQueueStore(tmp_path / 'queue.json')
    q = StudioRenderQueue('ffmpeg', store=store, runner=runner)
    try:
        def add(name):
            return q.enqueue_id(RenderJob('a.mp4', '', str(tmp_path / (name + '.mp4')),
                                          duration_seconds=5), on_success=lambda: done.append(name))
        first = add('A')
        assert started.wait(3)
        b, c, d = add('B'), add('C'), add('D')
        assert q.pause(first)
        wait_until(lambda: q.summaries()[0]['status'] == 'Paused')
        assert q.retry(first)
        wait_until(lambda: not q.unfinished_count())
        assert done.count('A') == 1 and done.count('B') == done.count('D') == 1
        assert active.index('D') > active.index('C')
        assert q.summaries()[2]['status'] == 'Failed'
        assert q.summaries()[2]['advice']
        assert not q.cancel(c)
    finally:
        q.stop(cancel_current=True)


def test_move_atomic_across_reopen_and_queue_damage(tmp_path, monkeypatch):
    source = tmp_path / 'src.mp4'
    source.write_bytes(b'source')
    store = RenderQueueStore(tmp_path / 'queue.json')
    q = StudioRenderQueue('ffmpeg', store=store)
    monkeypatch.setattr(q, '_ensure_worker_locked', lambda: None)
    try:
        ids = [q.enqueue_id(RenderJob(str(source), '', str(tmp_path / (name + '.mp4'))))
               for name in ('A', 'B', 'C')]
        assert not q.move_up(ids[0])
        with monkeypatch.context() as p:
            p.setattr(store, 'save', lambda _: (_ for _ in ()).throw(OSError('disk full')))
            with pytest.raises(OSError):
                q.move_down(ids[0])
            assert [r['id'] for r in q.summaries()] == ids
        assert q.move_up(ids[1])
        assert q.move_down(ids[0])
        assert q.pause(ids[2])
        assert q.cancel(ids[0]) and not q.cancel(ids[0])
    finally:
        q.stop()
    expected = [(ids[1], 'Waiting'), (ids[2], 'Paused'), (ids[0], 'Cancelled')]
    assert [(x.id, x.status) for x in store.load()] == expected
    store.path.write_bytes(b'{"jobs": [')
    recovered = store.load()
    assert '备份' in store.recovery_notice
    assert [(x.id, x.status) for x in recovered] == expected
    assert next(tmp_path.glob('*.bak')).read_bytes() == b'{"jobs": ['
    assert all(not (tmp_path / (n + '.mp4')).exists() for n in 'ABC')


_CRASH = """
import os, sys, time
from PySide6.QtWidgets import QApplication
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
from twobyteasr.rendering import advanced_renderer
from twobyteasr.system.platform_media import ffmpeg_tool
app = QApplication([])
orig = advanced_renderer._run_streaming_process
seen = []
def abort_third(command, **kwargs):
    if kwargs.get('purpose') == 'ffmpeg studio render':
        seen.append(command[-1])
        print('encoder', seen, flush=True)
        if len(seen) == 3:
            os._exit(47)
    return orig(command, **kwargs)
advanced_renderer._run_streaming_process = abort_third
q = StudioRenderQueue(ffmpeg_tool(), store=RenderQueueStore(sys.argv[1]))
assert q.retry(q.summaries()[0]['id']), q.summaries()
deadline = time.monotonic()+45
while q.unfinished_count() and time.monotonic()<deadline:
    time.sleep(.05)
print(q.summaries(), flush=True)
q.stop(cancel_current=True)
"""


def test_real_process_crash_then_only_missing_segments(tmp_path):
    from PySide6.QtWidgets import QApplication
    from tests.test_delta_export import make_job, sample, decoded, render
    from twobyteasr.exports.studio_render_queue import _queue_entry
    from twobyteasr.system.platform_media import ffmpeg_tool

    app = QApplication.instance() or QApplication([])
    project, media = sample(tmp_path)
    job = make_job(project, tmp_path / 'recovered.mp4', 'N14')
    store = RenderQueueStore(tmp_path / 'queue.json')
    item = _queue_entry(job)
    store.save([item])
    r = subprocess.run([sys.executable, '-B', '-c', _CRASH, str(store.path)], capture_output=True, timeout=60)
    print(r.stdout.decode('utf8', 'replace'), r.stderr.decode('utf8', 'replace'))
    assert r.returncode == 47
    assert not Path(job.output_path).exists()
    q = StudioRenderQueue(ffmpeg_tool(), store=store)
    try:
        row, = q.summaries()
        print('reopened', row, flush=True)
        assert row['status'] == 'Interrupted'
        assert row['completed_segments'] == 2 and row['total_segments'] == 3
        assert not q.running and not row['restart_error'] and row['resumable']
        started = time.monotonic()
        assert q.retry(item.id)
        wait_until(lambda: not q.unfinished_count(), 45)
        recovered = q.summaries()[0]
        print('resumed', time.monotonic()-started, recovered, flush=True)
        assert recovered['status'] == 'Completed', recovered
        assert recovered['reused_segments'] == 2 and recovered['encoded_segments'] == 1
    finally:
        q.stop(cancel_current=True)
    reference = make_job(project, tmp_path / 'reference.mp4', 'N14')
    reference.export_context['output_collection_id'] = 'independent'
    assert render(reference) == [0, 1, 2]
    assert decoded(tmp_path / 'reference.mp4') == decoded(Path(job.output_path))


def test_cancel_while_resume_is_validating_cannot_start_a_stale_snapshot(tmp_path, monkeypatch):
    from twobyteasr.exports import studio_render_queue as mod
    store = RenderQueueStore(tmp_path/'q.json')
    queue = StudioRenderQueue('ffmpeg', store=store)
    monkeypatch.setattr(queue, '_ensure_worker_locked', lambda: None)
    entered, proceed = threading.Event(), threading.Event()
    source = tmp_path/'source'
    source.write_bytes(b'source')
    key = queue.enqueue_id(RenderJob(str(source), '', str(tmp_path/'out.mp4')))
    assert queue.pause(key)

    def verify(item, path):
        entered.set()
        assert proceed.wait(4)
        return ''

    monkeypatch.setattr(mod, 'restart_blocker', verify)
    results = []
    worker = threading.Thread(target=lambda: results.append(queue.resume(key)))
    try:
        worker.start()
        assert entered.wait(3)
        assert queue.try_summaries() is not None
        assert queue.cancel(key)
        proceed.set()
        worker.join(timeout=3)
        assert results == [False]
        assert queue.summaries()[0]['status'] == 'Cancelled'
        assert store.load()[0].status == 'Cancelled'
    finally:
        proceed.set()
        worker.join(timeout=4)
        queue.stop()


def test_resume_waiting_checks_current_order_and_skips_held_and_interrupted(tmp_path):
    from twobyteasr.exports.studio_render_queue import _queue_entry
    source = tmp_path/'source'
    source.write_bytes(b'synthetic')
    store = RenderQueueStore(tmp_path/'q.json')
    rows = [_queue_entry(RenderJob(str(source), '', str(tmp_path/f'{i}.mp4')), status=state)
            for i, state in enumerate(('Queued', 'Paused', 'Rendering', 'Queued', 'Queued'))]
    store.save(rows)
    seen = []
    def render(_, job, **kwargs):
        seen.append(Path(job.output_path).stem)
    queue = StudioRenderQueue('ffmpeg', store=store, runner=render)
    try:
        assert queue.move_up(rows[-1].id)
        assert queue.resume_waiting()
        wait_until(lambda: not queue.unfinished_count())
        assert seen == ['0', '4', '3']
        assert not queue.resume_waiting()
        assert [r['status'] for r in queue.summaries()][1:3] == ['Paused', 'Interrupted']
    finally:
        queue.stop()


def test_waiting_batch_refuses_new_collisions_without_losing_other_items(tmp_path, monkeypatch):
    from twobyteasr.exports.studio_render_queue import _queue_entry
    source = tmp_path/'source'
    source.write_bytes(b'synthetic')
    store = RenderQueueStore(tmp_path/'q.json')
    store.save([_queue_entry(RenderJob(str(source), '', str(tmp_path/f'{t}.mp4'))) for t in ('a','b','b','c')])
    q = StudioRenderQueue('ffmpeg', store=store)
    try:
        monkeypatch.setattr(q, '_ensure_worker_locked', lambda: None)
        (tmp_path/'a.mp4').write_bytes(b'other')
        assert q.resume_waiting()
        assert [r['status'] for r in q.summaries()] == ['Failed', 'Queued', 'Failed', 'Queued']
        assert (tmp_path/'a.mp4').read_bytes() == b'other'
    finally:
        q.stop()
