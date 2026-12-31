"""Block native-like tail calls without opening any GPU resources."""
from queue import Queue
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import cuda_drain, cuda_effect_route as route, static_caption_cuda
from twobyteasr.exports.export_failure import can_retry_render_route
from twobyteasr.exports.studio_render import RenderJob, RenderSettings


@pytest.mark.parametrize('shared, cancel', [(True, True), (False, True), (False, False)])
def test_blocked_flush_defers_all_native_owners(tmp_path, monkeypatch, shared, cancel):
    import av
    events = []
    blocked, resume, reclaimed = threading.Event(), threading.Event(), threading.Event()
    monkeypatch.setattr(cuda_drain, 'FLUSH_SECONDS', 3. if cancel else .10)
    monkeypatch.setattr(cuda_drain, 'STOP_SECONDS', .08)
    monkeypatch.setattr(cuda_drain, 'POLL_SECONDS', .01)
    main = threading.get_ident()
    class Mux:
        def __enter__(self):
            return self
        def __exit__(self,*args):
            events.append('mux-close')
    class Pump:
        def __init__(self,*args):
            self.driver = SimpleNamespace(
                pop=lambda:events.append(('pop',threading.get_ident())),
                push=lambda:events.append(('push',threading.get_ident())))
        def close(self):
            events.append('pool-close')
            self.driver.pop()
            reclaimed.set()
    class Lane:
        lent = 0
        def __init__(self,pump,first,last):
            self.failure, self.ready = [], Queue(maxsize=1)
            self.worker = None
        def open_decoder(self,halted):
            self.decoder = object()
        def start_encoder(self,*args):
            def encode():
                if self.ready.get(timeout=2) is None:
                    events.append('flushing')
                    blocked.set()
                    resume.wait(4)
                    events.append('returned')
            self.worker = threading.Thread(target=encode,daemon=True)
            self.worker.start()
        def close(self):
            events.append('decoder-close')
    monkeypatch.setattr(route,'Pump',Pump)
    monkeypatch.setattr(route,'_video_stream',lambda *_: object())
    monkeypatch.setattr(route,'_compose',lambda *_:None)
    monkeypatch.setattr(av,'open',lambda *a,**k:Mux())
    files = None if shared else [tmp_path/'part.mp4']
    try:
        started = time.monotonic()
        with pytest.raises(cuda_drain.DrainTimeout) as exc:
            route.pump_frames(dict(masks=[],count=1),None,None,None,tmp_path,
                lane_type=Lane,segment_files=files,cancelled=lambda:cancel and blocked.is_set())
        assert time.monotonic()-started < 1
        assert not can_retry_render_route(exc.value)
        assert exc.value.reclaimer.is_alive()
        assert events == ['flushing',('pop',main)]
    finally:
        resume.set()
        assert reclaimed.wait(3)
    assert events[2]=='returned'
    assert events[3][0]=='push' and events[3][1]!=main
    assert events[4:-1] == (['mux-close'] if shared else []) + ['decoder-close','pool-close']
    assert events[-1] == ('pop',events[3][1])


def test_late_cancel_also_interrupts_full_tail_queues(monkeypatch):
    monkeypatch.setattr(cuda_drain,'STOP_SECONDS',.08)
    monkeypatch.setattr(cuda_drain,'POLL_SECONDS',.01)
    halt, resume = threading.Event(), threading.Event()
    lanes = []
    for i in range(4):
        q = Queue(maxsize=1)
        q.put(i)
        worker = threading.Thread(target=resume.wait,args=(3,),daemon=True)
        worker.start()
        lanes.append(SimpleNamespace(ready=q,worker=worker,failure=[]))
    try:
        with pytest.raises(cuda_drain.DrainTimeout):
            cuda_drain.finish_encoders(lanes,lambda:True,halt)
        assert halt.is_set()
        assert [lane.ready.get_nowait() for lane in lanes] == list(range(4))
    finally:
        resume.set()
        for lane in lanes:
            lane.worker.join(timeout=1)


def test_success_drains_every_lane_without_dropping_a_frame():
    lanes, outputs = [], [[],[]]
    def drain(lane, output):
        while (value := lane.ready.get(timeout=2)) is not None:
            output.append(value)
    for i in range(2):
        lane = SimpleNamespace(ready=Queue(maxsize=1),failure=[])
        lane.ready.put(i)
        lane.worker = threading.Thread(target=drain,args=(lane,outputs[i]),daemon=True)
        lane.worker.start()
        lanes.append(lane)
    cuda_drain.finish_encoders(lanes,lambda:False,threading.Event())
    assert outputs==[[0],[1]] and not any(lane.worker.is_alive() for lane in lanes)


def test_pending_decoder_owns_container_until_thread_returns(monkeypatch):
    monkeypatch.setattr(cuda_drain,'STOP_SECONDS',.02)
    closed, resume = threading.Event(), threading.Event()
    decoder = object.__new__(route._Decoder)
    decoder.thread = threading.Thread(target=resume.wait,args=(3,),daemon=True)
    decoder.stop = threading.Event()
    decoder.container = SimpleNamespace(close=closed.set)
    decoder.thread.start()
    try:
        with pytest.raises(cuda_drain.DrainTimeout):
            decoder.close()
        decoder.close()
        assert not closed.is_set()
    finally:
        resume.set()
    assert closed.wait(2)


@pytest.mark.parametrize('stuck', [True, False])
def test_late_encoder_timeout_takes_priority_over_caption_cancellation(tmp_path, monkeypatch, stuck):
    from concurrent.futures import Future
    from twobyteasr.exports import parallel_video_export, studio_render
    from twobyteasr.exports.static_caption_stream import CaptionStream
    monkeypatch.setattr(studio_render, 'select_encoder', lambda *args: 'h264_nvenc')
    caption_checked = threading.Event()
    events = []
    class CaptionFuture(Future):
        def result(self, *args, **kwargs):
            events.append('caption')
            caption_checked.set()
            return super().result(*args, **kwargs)
    stream = CaptionStream([], 30, 1, 640, 360, None)
    stream.future = CaptionFuture()
    caption_error = InterruptedError('caption cancelled')
    stream.future.set_exception(caption_error)
    timeout = cuda_drain.DrainTimeout('编码线程')
    def encode(job, spec, files, cancelled, report):
        assert caption_checked.wait(2)
        # The encoder only fails while its owning executor is shutting down.
        until = time.monotonic()+2
        while not cancelled() and time.monotonic()<until:
            time.sleep(.001)
        assert cancelled()
        events.append('encoder')
        if stuck:
            raise timeout
        raise InterruptedError('encoder cancelled')
    monkeypatch.setattr(static_caption_cuda, 'encode', encode)
    output = tmp_path/'out.mp4'
    output.write_bytes(b'old')
    job = RenderJob('fixture','',str(output),
        RenderSettings(encoder='h264_nvenc',width=640,height=360,fps=30,audio_codec='none'),
        duration_seconds=1,export_context=dict(expected_output_audio=False,
            static_cuda=dict(count=30,sparse=stream.sparse),parallel_decision=dict(segments=1)))
    try:
        with pytest.raises(cuda_drain.DrainTimeout if stuck else InterruptedError) as caught:
            parallel_video_export._render_segments('ffmpeg',job,first_sources=[])
        assert caught.value is (timeout if stuck else caption_error)
        assert events == ['caption','encoder']
        assert output.read_bytes()==b'old' and not job.completion_metadata.get('published_monotonic')
    finally:
        stream.close()


def test_static_timeout_is_not_retried_or_reported_as_clean_cancel(tmp_path,monkeypatch):
    from twobyteasr.exports import parallel_video_export
    def stuck(*a, **kw):
        raise cuda_drain.DrainTimeout('编码线程')
    monkeypatch.setattr(static_caption_cuda,'plan',lambda *a:dict(workers=2))
    monkeypatch.setattr(parallel_video_export,'render_parallel_native',stuck)
    target = tmp_path/'test.mp4'
    target.write_bytes(b'old')
    job = RenderJob('fixture','',str(target),RenderSettings(encoder='h264_nvenc'))
    with pytest.raises(cuda_drain.DrainTimeout):
        static_caption_cuda.attempt(job,'ffmpeg',{},'h264_nvenc',640,360,60,1,None,lambda:True,None)
    assert target.read_bytes()==b'old' and 'static_cuda_failure' not in job.completion_metadata


def test_queue_reports_native_timeout_even_when_cancel_was_requested(tmp_path):
    from tests.test_render_lifecycle import queue_at
    started, finished = threading.Event(), threading.Event()
    def runner(*a, cancelled, **kw):
        started.set()
        if cancelled.event.wait(2):
            raise cuda_drain.DrainTimeout('编码线程')
    queue = queue_at(tmp_path,runner=runner)
    queue.add_listener(lambda: finished.set() if not queue.unfinished_count() else None)
    try:
        handle = queue.enqueue_id(RenderJob('','','test.mp4'))
        assert started.wait(2) and queue.cancel(handle)
        assert finished.wait(3)
        row, = queue.summaries()
        assert row['state']=='Failed' and '未按时退出' in row['error']
    finally:
        queue.stop(timeout=2)


def test_shared_mux_retains_stdin_until_native_writer_releases(monkeypatch):
    import io
    from twobyteasr.rendering import advanced_renderer
    closed, resume = threading.Event(), threading.Event()
    process = SimpleNamespace(stdout=io.StringIO(),stdin=SimpleNamespace(close=closed.set),
        wait=lambda **kw:0, poll=lambda:0,
        _request_job=SimpleNamespace(close=lambda **kw:None))
    monkeypatch.setattr(advanced_renderer,'popen_hidden_subprocess',lambda *a,**kw:process)
    reclaimer = threading.Thread(target=resume.wait,args=(3,),daemon=True)
    reclaimer.start()
    def feed(stdin):
        error = cuda_drain.DrainTimeout('编码线程')
        error.reclaimer = reclaimer
        raise error
    try:
        with pytest.raises(cuda_drain.DrainTimeout):
            advanced_renderer._run_streaming_process_impl(
                ['fake-consumer'],stdin_feeder=feed,cancelled=lambda:True)
        assert not closed.is_set()
    finally:
        resume.set()
    assert closed.wait(2)
