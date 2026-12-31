"""A renderer may hold a progress callback after cancellation, but never needs its old job."""
import threading
import time
import weakref

from twobyteasr.exports.studio_render import RenderJob
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def test_late_progress_does_not_own_the_job_after_cancel_and_remove(tmp_path):
    delayed = []
    running = threading.Event()

    def runner(_ffmpeg, job, *, progress, cancelled):
        delayed.append(progress)
        progress({'frame': '9'})
        running.set()
        assert cancelled.event.wait(5)
        raise InterruptedError('cancelled')

    queue = StudioRenderQueue('unused', store=RenderQueueStore(tmp_path / 'late.json'), runner=runner)
    try:
        key = queue.enqueue_id(RenderJob('film', 'captions', str(tmp_path / 'out.mp4'),
                                         export_project_data={'cues': [{'text': 'A'}]}))
        assert running.wait(5)
        assert queue._jobs[0].progress['frame'] == '9'
        row = weakref.ref(queue._jobs[0])
        assert queue.cancel(key)
        end = time.monotonic() + 5
        while queue.unfinished_count() and time.monotonic() < end:
            time.sleep(.005)
        assert queue.summaries()[0]['status'] == 'Cancelled'
        assert queue.remove(key)
        # Let the asynchronous watch finish without collecting or stopping the queue.
        end = time.monotonic() + 1
        while row() is not None and time.monotonic() < end:
            time.sleep(.005)
        assert row() is None and queue.running
        delayed[0]({'frame': '11'})
        assert not queue.summaries()
    finally:
        queue.stop(cancel_current=True)
