"""An export that has stopped doing anything ends by itself, says why, and the queue goes on.

2026-12-12. Real FFmpeg children; the waiting times are shortened. A slow export is never stopped.
"""
from dataclasses import replace
from pathlib import Path
import socket
import threading
import time
from types import SimpleNamespace

import pytest

from tests.test_background_export_queue import _job, _wait
from tests.test_export_reliability_real import FFMPEG
from twobyteasr.exports import stuck_watch
from twobyteasr.exports.export_failure import ErrorEvidence, ExportFailure, ffmpeg_failure
from twobyteasr.exports.studio_render_queue import RenderQueueStore, StudioRenderQueue
from twobyteasr.rendering.advanced_renderer import _run_streaming_process

needs_ffmpeg = pytest.mark.skipif(not FFMPEG.is_file(), reason='no bundled FFmpeg')


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(stuck_watch, 'SAMPLE_SECONDS', .2)
    monkeypatch.setattr(stuck_watch, 'IDLE_SECONDS', 1.5)
    monkeypatch.setattr(stuck_watch, 'FED_IDLE_SECONDS', 3.)


def silent_input():
    """FFmpeg arguments that wait for a sender who never comes, like an encoder that never answers."""
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    return ['-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', '64x64', '-i', f'tcp://127.0.0.1:{port}?listen=1']


@needs_ffmpeg
@pytest.mark.parametrize('encoder,hardware', [('h264_nvenc', True), ('hevc_amf', True), ('libx264', False)])
def test_a_hung_encoder_is_stopped_with_a_plain_reason(tmp_path, quick, encoder, hardware):
    started = time.monotonic()
    with pytest.raises(ExportFailure) as caught:
        _run_streaming_process([str(FFMPEG), '-y', '-nostdin', *silent_input(), '-c:v', encoder,
                                '-progress', 'pipe:1', str(tmp_path / 'out.mp4')])
    assert 1. < time.monotonic() - started < 15
    failure = caught.value.evidence
    assert failure['category'] == 'stuck' and failure['retry_cpu'] is hardware
    assert '没有任何进展' in failure['reason'] and ('改用 CPU' in failure['suggestion']) is hardware


@needs_ffmpeg
def test_slow_work_is_left_alone(tmp_path, quick):
    """Real time input: many seconds, little processor time, but new frames all along."""
    code, _log = _run_streaming_process([str(FFMPEG), '-y', '-nostdin', '-re', '-f', 'lavfi', '-i',
        'color=c=red:s=64x64:r=5:d=5', '-c:v', 'libx264', '-tune', 'zerolatency',
        '-progress', 'pipe:1', str(tmp_path / 'out.mp4')])
    assert code == 0 and (tmp_path / 'out.mp4').stat().st_size


@needs_ffmpeg
def test_frames_the_app_is_still_drawing_get_longer(tmp_path, quick):
    def feed(pipe):
        for _ in range(2):
            time.sleep(2.2)                     # longer than the limit for an encoder on its own
            pipe.write(bytes(64 * 64 * 4))
            pipe.flush()
    code, _log = _run_streaming_process([str(FFMPEG), '-y', '-f', 'rawvideo', '-pix_fmt', 'bgra', '-s', '64x64',
        '-i', 'pipe:0', '-c:v', 'libx264', '-progress', 'pipe:1', str(tmp_path / 'out.mp4')], stdin_feeder=feed)
    assert code == 0


class Child:
    def __init__(self):
        self.cpu, self.bytes = 0., 0

    def cpu_times(self):
        return SimpleNamespace(user=self.cpu, system=0.)

    def io_counters(self):
        return SimpleNamespace(read_bytes=self.bytes, write_bytes=0)


def watched(monkeypatch, step=2., seconds=3000., **each):
    """Seconds until a child that does ``each`` per step is called stuck, or None."""
    clock, child = [0.], Child()
    monkeypatch.setattr(stuck_watch, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    watch = stuck_watch.StuckWatch(None)
    watch.process, watch.io = child, 0
    number = 0
    while clock[0] < seconds:
        clock[0] += step
        number += 1
        child.cpu += each.get('cpu', 0.)
        child.bytes += each.get('bytes', 0)
        if each.get('lines'):
            watch.line(each['lines'].format(n=number))
        if watch.stuck():
            return clock[0]
    return None


def test_what_counts_as_a_sign_of_life(monkeypatch):
    assert watched(monkeypatch) == 180
    assert watched(monkeypatch, lines='frame=7') in (180, 182)              # the same line over and over
    assert watched(monkeypatch, bytes=400) == 180                           # only its progress lines
    assert watched(monkeypatch, lines='frame={n}') is None
    assert watched(monkeypatch, lines='fx0={n}') is None                    # several segments in one command
    assert watched(monkeypatch, bytes=1_000_000) is None                    # moving the index of a big file
    assert watched(monkeypatch, cpu=1.8) == 1200                            # computing without any result


def test_a_computer_that_slept_does_not_count_as_hung(monkeypatch):
    clock = [0.]
    monkeypatch.setattr(stuck_watch, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    watch = stuck_watch.StuckWatch(None)
    watch.process, watch.io = Child(), 0
    for seconds in (2, 4, 8 * 3600):
        clock[0] = seconds
        assert not watch.stuck()


@pytest.mark.parametrize('encoder,line', [
    ('h264_qsv', '[h264_qsv @ 1] Error initializing an internal MFX session: unsupported (-3)'),
    ('hevc_amf', '[hevc_amf @ 1] CreateComponent failed, no capable devices found'),
    ('h264_mf', '[h264_mf @ 1] could not find any MFT for the given media type')])
def test_every_card_maker_gets_the_processor_retry(encoder, line):
    log = ErrorEvidence()
    log.feed('stderr', line)
    assert ffmpeg_failure(1, log.result(), encoder=encoder).evidence['retry_cpu']
    assert not ffmpeg_failure(1, log.result(), encoder='libx264').evidence['retry_cpu']


def card_job(tmp_path, name):
    job = _job(tmp_path, name)
    return replace(job, settings=replace(job.settings, encoder='auto'))


def stuck_queue(tmp_path, encoders):
    def runner(_ffmpeg, job, *, progress, cancelled):
        encoders.append((Path(job.output_path).name, job.settings.encoder))
        if Path(job.output_path).name == 'a.mp4' and not job.settings.encoder.startswith('lib'):
            error = ExportFailure('压制进程约 3 分钟没有任何进展，已经自动停下。', stage='encode', category='stuck',
                                  encoder='h264_nvenc', retry_cpu=True)
            job.export_context['failure'] = error.evidence
            raise error
        progress({'notice': '并行编码已启用'})
        progress({'notice': '显卡并行编码会话不足，已改为单路重试。', 'fallback': '1'})
        progress({'stage': 'encode', 'percent': '50'})
    return StudioRenderQueue(tmp_path / 'ffmpeg.exe', store=RenderQueueStore(tmp_path / 'q.json'), runner=runner)


def test_the_next_export_still_runs_and_a_retry_uses_the_processor(tmp_path):
    ran = []
    queue = stuck_queue(tmp_path, ran)
    first = queue.enqueue(card_job(tmp_path, 'a.mp4'))
    queue.enqueue(_job(tmp_path, 'b.mp4'))
    assert _wait(lambda: [row['status'] for row in queue.summaries()] == ['Failed', 'Completed'])
    rows = queue.summaries()
    assert rows[0]['retry_cpu'] and not rows[1]['retry_cpu'] and '已经自动停下' in rows[0]['error']
    queue.stop()
    queue = stuck_queue(tmp_path, ran)                      # the choice survives a restart
    assert queue.summaries()[0]['retry_cpu'] and queue.retry(first.id)
    assert _wait(lambda: queue.summaries()[0]['status'] == 'Completed')
    assert ran[-1] == ('a.mp4', 'libx264')
    queue.stop()


def test_a_finished_job_keeps_what_it_had_to_do_differently(tmp_path):
    queue = stuck_queue(tmp_path, [])
    queue.enqueue(_job(tmp_path, 'b.mp4'))
    assert _wait(lambda: queue.summaries()[0]['status'] == 'Completed')
    assert queue.summaries()[0]['fallbacks'] == ['显卡并行编码会话不足，已改为单路重试。']
    queue.stop()


def test_an_export_handed_to_the_background_can_use_the_processor_too(tmp_path):
    queue = stuck_queue(tmp_path, [])
    job = card_job(tmp_path, 'a.mp4')
    handle = queue.adopt(job, threading.Event())
    job.export_context['failure'] = dict(encoder='h264_nvenc', retry_cpu=True)
    handle.failed('压制进程没有进展')
    assert queue.summaries()[0]['retry_cpu']
    queue.stop()
