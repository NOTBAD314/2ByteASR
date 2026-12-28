"""匯出進行中會一直在工作上記東西；這時加入佇列、轉到背景、列出工作都要正常，佇列也不能卡住。

佇列、執行緒和佇列檔都是真的；只有算圖換成一個「不停記東西」的替身，讓兩件事每次都撞在一起。
"""
import json
import threading
import time

import pytest

from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def job(folder, name):
    noted = {str(i): {'frames': list(range(400))} for i in range(300)}
    return RenderJob(str(folder / 'in.mp4'), str(folder / 'c.ass'), str(folder / f'{name}.mp4'),
                     RenderSettings(), duration_seconds=10., export_context=noted)


def until(condition, seconds=8.):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(.01)
    return False


class Notes:
    """What a render does all the time: it adds to its job, at the top and further down."""

    def __init__(self):
        self.enough, self.started, self.count = threading.Event(), threading.Event(), 0

    def write(self, context):
        inner = context.setdefault('native_windows', {})
        while not self.enough.is_set():
            self.count += 1
            context[f'note{self.count}'] = inner[f'part{self.count}'] = self.count
            self.started.set()
            time.sleep(.0002)


@pytest.fixture
def notes():
    made = Notes()
    yield made
    made.enough.set()


@pytest.fixture
def queue(tmp_path, notes):
    def render(_ffmpeg, job, *, progress, cancelled):
        if 'long' in job.output_path:
            notes.write(job.export_context)

    made = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path / 'q.json'), runner=render)
    yield made
    notes.enough.set()
    made.stop(cancel_current=True)


def states(queue):
    return {row['output_path'].rsplit('/', 1)[-1].rsplit('\\', 1)[-1][:-4]: row['status'] for row in queue.summaries()}


def test_a_job_can_be_added_and_the_list_read_while_another_one_renders(queue, notes, tmp_path):
    queue.enqueue(job(tmp_path, 'long'))
    assert notes.started.wait(5)
    for name in ('second', 'third'):
        queue.enqueue(job(tmp_path, name))
        assert len(queue.jobs()) == len(states(queue))
    assert states(queue) == {'long': 'Rendering', 'second': 'Queued', 'third': 'Queued'}
    notes.enough.set()
    assert until(lambda: set(states(queue).values()) == {'Completed'})


def test_an_export_goes_to_the_background_while_a_queued_one_renders(queue, notes, tmp_path):
    queue.enqueue(job(tmp_path, 'long'))
    assert notes.started.wait(5)
    handle = queue.adopt(job(tmp_path, 'front'), threading.Event())
    handle.succeeded()
    notes.enough.set()
    queue.enqueue(job(tmp_path, 'after'))
    assert until(lambda: states(queue) == {'long': 'Completed', 'front': 'Completed', 'after': 'Completed'})


def test_the_export_that_goes_to_the_background_is_itself_noting_things(queue, notes, tmp_path):
    front = job(tmp_path, 'front')
    page = threading.Thread(target=notes.write, args=(front.export_context,), daemon=True)
    page.start()
    assert notes.started.wait(5)
    handle = queue.adopt(front, threading.Event())
    notes.enough.set()
    page.join(5)
    handle.succeeded()
    queue.enqueue(job(tmp_path, 'after'))
    assert until(lambda: states(queue) == {'front': 'Completed', 'after': 'Completed'})


@pytest.fixture
def full_disk(queue, monkeypatch):
    save, full = queue.store.save, threading.Event()

    def refused(jobs):
        if full.is_set():
            raise OSError(28, 'No space left on device')
        return save(jobs)
    monkeypatch.setattr(queue.store, 'save', refused)
    return full


@pytest.mark.parametrize('way', ['added', 'moved to the background'])
def test_a_job_that_could_not_be_written_down_is_not_half_there(queue, full_disk, tmp_path, way):
    full_disk.set()
    with pytest.raises(OSError):
        queue.enqueue(job(tmp_path, 'lost')) if way == 'added' else queue.adopt(job(tmp_path, 'lost'), threading.Event())
    assert states(queue) == {} and queue.unfinished_count() == 0
    full_disk.clear()
    queue.enqueue(job(tmp_path, 'after'))
    assert until(lambda: states(queue) == {'after': 'Completed'})


def test_everything_a_job_noted_is_kept_and_is_the_queues_own(tmp_path):
    held = threading.Event()
    queue = StudioRenderQueue('ffmpeg', store=RenderQueueStore(tmp_path / 'q.json'),
                              runner=lambda *_a, **_k: held.wait(5))
    try:
        mine = job(tmp_path, 'one')
        mine.export_context = {'job_id': 'a', 'canvas': {'size': [1920, 1080], 'parts': [{'x': 1}, {'x': 2}]}, 'none': None}
        queue.enqueue(mine)
        mine.export_context['canvas']['parts'][0]['x'] = 99
        kept = json.loads((tmp_path / 'q.json').read_text('utf-8'))['jobs'][0]['job']['export_context']
        kept.pop('queue_job_id', None)
        assert kept == {'job_id': 'a', 'canvas': {'size': [1920, 1080], 'parts': [{'x': 1}, {'x': 2}]}, 'none': None}
    finally:
        held.set()
        queue.stop(cancel_current=True)
