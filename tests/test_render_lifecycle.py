"""One owner per attempt, even when the page and the queue outlive each other."""
import threading

import pytest

from twobyteasr.exports.export_failure import ErrorEvidence, can_retry_render_route, ffmpeg_failure
from twobyteasr.exports.render_lifecycle import RenderRun
from twobyteasr.exports.studio_render import RenderJob, RenderSettings
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue


def queue_at(tmp_path, **options):
    return StudioRenderQueue("ffmpeg", store=RenderQueueStore(tmp_path / "queue.json"), **options)


def test_handoff_cancel_and_late_events(tmp_path):
    queue = queue_at(tmp_path)
    event = threading.Event()
    run = RenderRun(event)
    assert run.state == "Preparing"
    run.start()
    assert run.state == "Running"
    handle = queue.adopt(RenderJob("", "", "w.mp4"), event, run=run)
    assert run.state == "Background"
    assert queue.cancel(handle.id) and run()
    assert queue.summaries()[0]["state"] == "Cancelling"
    run.reclaim()
    assert not queue.cancel(handle.id) and run.state == "Reclaiming"
    handle.cancelled()
    handle.succeeded()
    handle.progress({"overall_percent": "100"})
    handle.failed("late")
    row = queue.summaries()[0]
    assert row["state"] == run.state == "Cancelled" and not row["error"] and not row["percent"]
    assert queue.store.load()[0].status == "Cancelled"


@pytest.mark.parametrize("explicit", [True, False])
def test_shutdown_waits_for_adopted_thread_and_distinguishes_explicit_cancel(tmp_path, explicit):
    queue = queue_at(tmp_path)
    run = RenderRun(threading.Event())
    handle = queue.adopt(RenderJob("", "", "w.mp4"), run.event, run=run)

    def render():
        if run.event.wait(2):
            handle.cancelled()

    run.worker = threading.Thread(target=render)
    run.worker.start()
    if explicit:
        assert queue.cancel(handle.id)
    queue.stop(cancel_current=True, interrupted=True, timeout=1)
    assert not run.worker.is_alive()
    assert run.state == "Cancelled" and not queue._adopted
    assert queue.store.load(recover=False)[0].status == ("Cancelled" if explicit else "Interrupted")


@pytest.mark.parametrize("late", ["cancelled","succeeded"])
def test_durable_cancel_precedes_drain_and_late_publication_wins(tmp_path, late):
    queue = queue_at(tmp_path)
    handle = queue.adopt(RenderJob("", "", "w.mp4"), threading.Event())
    assert queue.cancel(handle.id)
    assert queue.summaries()[0]["state"] == "Cancelling"
    path = tmp_path/"queue.json"
    assert list(tmp_path.glob("*.cancel"))
    assert RenderQueueStore(path).load()[0].status == "Cancelling"
    getattr(handle,late)()
    final = "Completed" if late == "succeeded" else "Cancelled"
    assert RenderQueueStore(path).load()[0].status == final
    assert not list(tmp_path.glob("*.cancel"))


def test_failed_encoder_changes_to_cpu_only_after_explicit_retry(tmp_path):
    encoders = []
    ended = threading.Event()

    def runner(_ffmpeg, job, **_options):
        encoders.append(job.settings.encoder)
        raise RuntimeError("second encoder also failed")

    queue = queue_at(tmp_path, runner=runner)
    job = RenderJob("", "", "w.mp4", RenderSettings(encoder="h264_nvenc"))
    handle = queue.adopt(job, threading.Event())
    job.export_context["failure"] = {"retry_cpu": True, "encoder": "h264_nvenc"}
    handle.failed("card unavailable")
    assert queue.summaries()[0]["retry_cpu"] and not encoders and not queue.running
    queue.add_listener(lambda: ended.set() if not queue.unfinished_count() else None)
    try:
        assert queue.retry(handle.id) and ended.wait(2)
        handle.succeeded()
        row = queue.summaries()[0]
        assert row["status"] == "Failed" and not row["retry_cpu"]
        assert encoders == ["libx264"]
    finally:
        queue.stop(timeout=1)


@pytest.mark.parametrize("line,category,retry", [
    ("[info] Stream #0: h264_nvenc", "ffmpeg", False),
    ("[info] 'invalid data found.mp4'", "ffmpeg", False),
    ("[error] Error while decoding stream #0:0", "input_media", True),
    ("[error] Invalid NAL unit size", "input_media", True),
    ("[error] No space left on device", "output_io", False),
    ("[out#0/mp4 @ 1] [fatal] Error opening output E:/unplugged/film.mp4: No such file or directory", "output_io", False),
])
def test_only_real_diagnostics_justify_recovery(line, category, retry):
    log = ErrorEvidence()
    log.feed("stderr", line)
    error = ffmpeg_failure(15, log.result(), encoder="h264_nvenc")
    assert error.evidence["category"] == category and not error.evidence["retry_cpu"]
    assert can_retry_render_route(error) is retry


def test_a_vulkan_picture_cuda_refuses_is_the_route_not_the_encoder():
    """The whole export used to end here with advice about the driver, although two other routes were left."""
    log = ErrorEvidence()
    log.feed("stderr", "[CUDA @ 1] [error] cu->cuImportExternalMemory(&dst_int->ext_mem[idx], &ext_desc) failed -> CUDA_ERROR_INVALID_VALUE: invalid argument")
    log.feed("stderr", "[hwupload @ 1] [error] Failed to upload frame: -542398533.")
    assert can_retry_render_route(ffmpeg_failure(3752568763, log.result(), encoder="h264_nvenc"))
    refused = ErrorEvidence()
    refused.feed("stderr", "[h264_nvenc @ 1] [error] OpenEncodeSessionEx failed: out of memory (10)")
    assert not can_retry_render_route(ffmpeg_failure(1, refused.result(), encoder="h264_nvenc"))


def test_unrequested_interruption_is_a_failure(tmp_path):
    def runner(*args, **kwargs):
        raise InterruptedError("unrelated I/O interruption")
    queue = queue_at(tmp_path, runner=runner)
    ended = threading.Event()
    queue.add_listener(lambda: ended.set() if not queue.unfinished_count() else None)
    try:
        queue.enqueue_id(RenderJob("", "", "w.mp4"))
        assert ended.wait(2)
        assert queue.summaries()[0]["state"] == "Failed"
    finally:
        queue.stop(timeout=1)


def test_when_ffmpeg_ends_first_its_own_reason_is_the_one_reported(tmp_path):
    """The card's route writes the pipe through PyAV: its broken pipe hid "no space left" and kept the card out for ten minutes."""
    import sys
    import av
    import numpy as np
    from twobyteasr.rendering.advanced_renderer import _run_streaming_process_impl
    ends = "import sys; sys.stdin.buffer.read(200000); print('No space left on device', file=sys.stderr); sys.exit(28)"
    met = []

    def feed(stdin):
        try:
            with av.open(stdin, 'w', format='nut') as box:
                stream = box.add_stream('rawvideo', rate=30)
                stream.width, stream.height, stream.pix_fmt = 320, 180, 'yuv420p'
                for number in range(400):
                    frame = av.VideoFrame.from_ndarray(np.zeros((270, 320), np.uint8), format='yuv420p')
                    frame.pts = number
                    box.mux(stream.encode(frame))
        except BaseException as error:
            met.append(type(error).__name__)
            raise
    code, log = _run_streaming_process_impl([sys.executable, '-c', ends], stdin_feeder=feed)
    assert code == 28 and 'No space left' in log and met


def test_what_goes_wrong_while_feeding_a_living_ffmpeg_is_still_reported():
    import sys
    from twobyteasr.rendering.advanced_renderer import _run_streaming_process_impl

    def feed(stdin):
        stdin.write(b'a')
        raise OSError(5, 'the source cannot be read')
    with pytest.raises(OSError, match='source cannot be read'):
        _run_streaming_process_impl([sys.executable, '-c', 'import sys, time; sys.stdin.buffer.read(); time.sleep(.2)'], stdin_feeder=feed)
