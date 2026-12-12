import threading
import time
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def test_transient_queue_file_lock_does_not_stop_jobs_or_lose_final_state(tmp_path, monkeypatch):
    store = RenderQueueStore(tmp_path / 'queue.json')
    locked, go, finished = threading.Event(), threading.Event(), threading.Event()
    calls=[]
    def export(ffmpeg, job, *, progress, cancelled):
        go.wait(2)
        progress(dict(stage='encode', percent='90'))
        calls.append(job.output_path)
        if len(calls)==2:
            finished.set()
        return job.output_path
    queue = StudioRenderQueue('ffmpeg.exe', store=store, runner=export)
    try:
        for i in range(2):
            queue.enqueue(RenderJob('input.mp4','',str(tmp_path/f'{i}.mp4'),RenderSettings()))
        actual = store.save
        def save(jobs):
            if locked.is_set():
                raise PermissionError('simulated reader denies rename')
            return actual(jobs)
        monkeypatch.setattr(store,'save',save)
        locked.set(); go.set()
        assert finished.wait(3)
        assert queue.running
        locked.clear()
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if all(j.status=='Completed' for j in store.load()): break
            time.sleep(.025)
        assert len(calls)==2
        assert [j.status for j in store.load()]==['Completed','Completed']
    finally:
        go.set(); locked.clear()
        queue.stop(timeout=2)
