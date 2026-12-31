"""A job can be retried while listed. An idle queue no longer owns removed jobs."""
import json
import threading
import weakref

import pytest

from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


class Completion:
    def __init__(self, calls):
        self.calls = calls

    def __call__(self):
        self.calls.append('done')


def _idle(queue):
    idle = threading.Event()
    wait = queue._condition.wait

    def waiting(*args, **kwargs):
        idle.set()
        return wait(*args, **kwargs)

    queue._condition.wait = waiting
    return idle


@pytest.mark.parametrize('outcome', ['Cancelled', 'Failed', 'Completed'])
def test_idle_thread_does_not_own_discarded_snapshot_or_completion(tmp_path, outcome):
    entered = threading.Event()
    finish = threading.Event()
    calls = []
    owners = []

    def run(_tool, job, *, progress, cancelled):
        assert job.export_project_data['cues'][0]['text'] == 'before'
        owners.append(weakref.ref(cancelled))
        entered.set()
        assert finish.wait(5)
        if cancelled():
            raise InterruptedError('cancel')
        if outcome == 'Failed':
            raise OSError('encode')

    store = RenderQueueStore(tmp_path / 'jobs.json')
    queue = StudioRenderQueue('encoder', store=store, runner=run)
    idle = _idle(queue)
    try:
        job = RenderJob('film', 'captions', str(tmp_path / 'out.mp4'),
                        export_project_data={'cues': [{'text': 'before'}]})
        callback = Completion(calls)
        cb = weakref.ref(callback)
        key = queue.enqueue_id(job, on_success=callback)
        del callback
        assert entered.wait(5)
        job.export_project_data['cues'][0]['text'] = 'after'
        queued = weakref.ref(queue._jobs[0])
        if outcome == 'Cancelled':
            assert queue.cancel(key)
        finish.set()
        assert idle.wait(5)
        assert queue.summaries()[0]['status'] == outcome
        assert calls == (['done'] if outcome == 'Completed' else [])
        assert json.loads(queued()._snapshot.encoded)['cues'][0]['text'] == 'before'
        assert queued().job.export_project_data is None
        assert queue.remove(key) and not queue.summaries()
        assert queue.running
        assert (queued() is None, cb() is None, owners[0]() is None) == (True, True, True)
    finally:
        finish.set()
        queue.stop(cancel_current=True)


def test_cancel_retry_owns_original_snapshot_and_drops_old_progress(tmp_path):
    start = [threading.Event(), threading.Event()]
    finish = [threading.Event(), threading.Event()]
    observed = []
    saved_progress = []

    def run(_tool, job, *, progress, cancelled):
        n = len(observed)
        observed.append(job.export_project_data['label'])
        if not n:
            saved_progress.append(progress)
        start[n].set()
        assert finish[n].wait(5)
        if cancelled():
            raise InterruptedError('cancel')

    queue = StudioRenderQueue('encoder', store=RenderQueueStore(tmp_path / 'retry.json'), runner=run)
    idle = _idle(queue)
    try:
        job = RenderJob('film', 'captions', str(tmp_path / 'out.mp4'), export_project_data={'label': 'A'})
        key = queue.enqueue_id(job)
        assert start[0].wait(5)
        job.export_project_data['label'] = 'B'
        assert queue.cancel(key)
        finish[0].set()
        assert idle.wait(5) and queue.summaries()[0]['status'] == 'Cancelled'
        idle.clear()
        assert queue.retry(key) and start[1].wait(5)
        before = dict(queue._jobs[0].progress)
        saved_progress.pop()({'frame': '35', 'out_time_us': '1500000'})
        assert queue._jobs[0].progress == before
        finish[1].set()
        assert idle.wait(5) and queue.summaries()[0]['status'] == 'Completed'
        assert observed == ['A', 'A']
        owner = weakref.ref(queue._jobs[0])
        assert queue.clear_finished() == 1
        assert queue.running and owner() is None
    finally:
        for event in finish:
            event.set()
        queue.stop(cancel_current=True)
