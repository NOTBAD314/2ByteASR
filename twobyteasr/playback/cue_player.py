"""Cancellable caption audition with a bounded PCM cache and real pause.

The export audio graph owns media/time conversion. One sink owns output;
request IDs fence preparation and paused intent fences late auto-starts.
"""
from __future__ import annotations

import copy
import subprocess
import time
import weakref
from collections import OrderedDict

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QObject, Qt, QThread, QTimer, Signal

from .cue_audio_preview import (PreviewUnavailable, plan_cue_preview, preview_cache_key,
                                preview_command, record_preview)


class _PreviewThread(QThread):
    decoded = Signal(str, bytes)
    failed = Signal(str, str)

    def __init__(self, request_id, plan, parent=None):
        super().__init__(parent)
        # The decode writes the resolved layers into its plan; the caller's stays what it asked for (and
        # with it the key under which the sound is remembered).
        self.request_id, self.plan = request_id, copy.copy(plan)
        self._process = None
        self._cancelled = False
        self.fail_code = ''

    def cancel(self):
        self._cancelled = True
        process = self._process
        if process is not None and process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass

    def run(self):
        from ..system.platform_media import ffmpeg_tool
        from ..system.processes import popen_hidden_subprocess
        from ..diagnostics.event_log import emit
        from .audio_diagnostics import AudioStderr
        started = time.perf_counter()
        row = {"event": "proofread_preview_prepare", **self.plan.diagnostic()}
        ffmpeg = ffmpeg_tool()
        try:
            # Recognition's 16 kHz mono PCM is analysis input, never audition
            # audio. Interpolating it cannot restore bandwidth or stereo.
            command, receipts = preview_command(self.plan, ffmpeg, cancelled=lambda: self._cancelled)
            row.update(layers=self.plan.diagnostic()["layers"],
                       source_clocks={k: {"kind": v.get("kind"), "path": v.get("path")} for k, v in receipts.items()},
                       graph_ready_ms=round((time.perf_counter() - started) * 1000, 2))
            if self._cancelled:
                raise InterruptedError("superseded")
            self._process = popen_hidden_subprocess(command, purpose='Cue audition PCM decoder',
                                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            # cancel may race the Popen; do not wait on a superseded decoder.
            if self._cancelled:
                self.cancel()
            payload, errors = self._process.communicate(timeout=60)
            if self._cancelled:
                raise InterruptedError("superseded")
            if self._process.returncode or not payload:
                collector = AudioStderr()
                collector.append(errors)
                row['stderr'] = collector.text()
                raise PreviewUnavailable("FFmpeg 退出码 " + str(self._process.returncode)
                                         if self._process.returncode else "解码器没有返回声音", 'decode_failed')
            row.update(outcome="decoded", source="original_media_graph", format="s16le", sample_rate=48000,
                       channels=2, pcm_frames=len(payload)//4, pcm_bytes=len(payload),
                       elapsed_ms=round((time.perf_counter()-started)*1000, 2))
            record_preview(row)
            self.decoded.emit(self.request_id, payload)
        except InterruptedError:
            record_preview({**row, "outcome": "cancelled"})
        except Exception as exc:
            record_preview({**row, "outcome": "failed", "error": str(exc)[:400]})
            if not self._cancelled:
                process = self._process
                emit('audio.cue.failure', level='ERROR', result='failed', phase='decode_cue',
                     request_id=self.request_id, program=str(ffmpeg),
                     child_pid=process.pid if process is not None else None,
                     exit_code=process.poll() if process is not None else None,
                     stderr=row.get('stderr'), error=str(exc))
                self.fail_code = getattr(exc, 'code', '') or 'decode_failed'
                self.failed.emit(self.request_id, f"这一句的音频无法读取：{str(exc)[:240]}")
        finally:
            process = self._process
            if process is not None and process.poll() is None:
                try:
                    process.kill()
                except OSError:
                    pass
                process.communicate()


class CuePlayer(QObject):
    state_changed = Signal(str, str)  # loading | playing | paused | failed | ''
    failed = Signal(str)
    prefetched = Signal(str)  # cache key of a clip decoded ahead of its first play
    CACHE_BYTES = 24 * 1024 * 1024
    CACHE_ENTRIES = 32

    def __init__(self, parent=None):
        super().__init__(parent)
        self._sink = self._buffer = self._thread = None
        self._threads = set()
        self._pending_plan = None
        self.request_id = self.cue_id = self.state = ""
        self.fail_code = ""     # why the last request failed, by name (see listen_clip.REFUSALS)
        self.last_plan = None
        self.volume = 1.0
        self._expected_ms = 0
        self._cache = OrderedDict()
        self._cache_bytes = 0
        self._key = ""
        self._project_ref = None
        self._wants_play = False
        self._payload = None
        self._started_at = self._clicked_at = 0.0
        self._output_started = False
        self._drain_deadline = None
        self._drain_remaining = None
        self._device_id = None
        self._played_ms = 0.0
        self._prefetch = None
        self._prefetch_key = ""
        self._prefetch_next = None
        self._awaits_prefetch = ""
        self._end_timer = QTimer(self)
        self._end_timer.setInterval(20)
        self._end_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._end_timer.timeout.connect(self._check_finished)

    def _state(self, value):
        self.state = value
        self.state_changed.emit(self.cue_id, value)

    def _trace(self, event, **values):
        record_preview({"event": event, "cue_id": self.cue_id, "request_id": self.request_id,
                        "click_elapsed_ms": round((time.perf_counter()-self._clicked_at)*1000, 2), **values})

    def play(self, project, cue_id):
        self.stop()
        self._clicked_at = time.perf_counter()
        self.cue_id = str(cue_id)
        try:
            plan = plan_cue_preview(project, cue_id)
            self._key = preview_cache_key(plan)
        except Exception as exc:
            self._fail(str(exc), getattr(exc, 'code', ''))
            return
        self._project_ref = weakref.ref(project)
        self._begin_plan(plan, cue_id)

    def play_plan(self, plan, key):
        """Preserve the daily audio-track picker's already-resolved plan API."""
        self.stop()
        self._clicked_at = time.perf_counter()
        self._project_ref = None
        self.cue_id = str(key)
        try:
            self._key = preview_cache_key(plan)
        except Exception as exc:
            self._fail(str(exc), getattr(exc, 'code', '') or 'unreadable')
            return
        self._begin_plan(plan, key)

    def _begin_plan(self, plan, key):
        self.last_plan = plan
        self.request_id = plan.request_id
        self.cue_id = str(key)
        self._wants_play = True
        self._state("loading")
        payload = self._cache.get(self._key)
        # Which files and seconds is written once, by the row of the decode.
        self._trace("proofread_preview_click", cache_hit=payload is not None, clock=plan.clock,
                    play_range_ms=list(plan.play_range_ms))
        if payload is not None:
            self._cache.move_to_end(self._key)
            self._start(self.request_id, payload)
            return
        if self._prefetch is not None and self._prefetch_key == self._key:
            # The decode ahead is this very clip: take its sound, do not start a second decoder.
            self._awaits_prefetch = self.request_id
            return
        if self._thread is not None and self._thread.isRunning():
            self._pending_plan = (plan, key)
            self._thread.cancel()
            return
        self._decode_plan(plan)

    def _decode_plan(self, plan):
        thread = _PreviewThread(plan.request_id, plan, self)
        thread.decoded.connect(self._start)
        thread.failed.connect(self._decode_failed)
        thread.finished.connect(lambda done=thread: self._thread_finished(done))
        self._thread = thread
        self._threads.add(thread)
        thread.start()

    def _thread_finished(self, thread):
        self._threads.discard(thread)
        owns_decoder = self._thread is thread
        if owns_decoder:
            self._thread = None
        thread.deleteLater()
        if not owns_decoder:
            return  # an older queued finished signal cannot consume a newer pending request
        pending, self._pending_plan = self._pending_plan, None
        if pending is not None and pending[0].request_id == self.request_id:
            self._decode_plan(pending[0])

    def _fail(self, message, code=''):
        self.fail_code = code
        self._trace("proofread_preview_failed", error=message, code=code)
        self._wants_play = False
        self.request_id = ""
        self._end_timer.stop()
        self._reset_output()
        self._state("failed")
        self.failed.emit(message)

    def _decode_failed(self, request_id, message):
        if request_id == self.request_id:
            self._fail(message, getattr(self._thread, "fail_code", "") or "decode_failed")

    def _still_current(self):
        if self._project_ref is None:
            return True
        project = self._project_ref()
        try:
            return project is not None and preview_cache_key(plan_cue_preview(project, self.cue_id)) == self._key
        except Exception:
            return False

    def _remember(self, key, payload):
        if not key or len(payload) > self.CACHE_BYTES:
            return
        previous = self._cache.pop(key, None)
        self._cache_bytes -= len(previous) if previous is not None else 0
        self._cache[key] = payload
        self._cache_bytes += len(payload)
        while len(self._cache) > self.CACHE_ENTRIES or self._cache_bytes > self.CACHE_BYTES:
            _, old = self._cache.popitem(last=False)
            self._cache_bytes -= len(old)

    def cached(self, plan):
        """The decoded PCM of this plan when the bounded cache still has it, else None."""
        try:
            return self._cache.get(preview_cache_key(plan))
        except Exception:
            return None

    def position_ms(self):
        """Milliseconds of the current clip the device has taken; None when nothing is playing."""
        if not self.cue_id or self._buffer is None or self.state not in ("playing", "paused"):
            return None
        return max(0.0, min(float(self._played_ms), float(self._expected_ms)))

    def prefetch(self, plan):
        """Decode a clip ahead into the same bounded cache. At most one such decode runs; the
        current request is never cancelled, delayed or restarted by it. A plan that comes while
        one decodes waits its turn; only the newest one waits."""
        try:
            key = preview_cache_key(plan)
        except Exception:
            return False
        if key in self._cache or key == self._prefetch_key:
            return False
        if self._prefetch is not None:
            self._prefetch_next = plan
            return True
        thread = _PreviewThread(plan.request_id, plan, self)
        self._prefetch, self._prefetch_key = thread, key
        thread.decoded.connect(lambda _request, payload, key=key: self._prefetch_decoded(key, payload))
        thread.finished.connect(lambda done=thread: self._prefetch_finished(done))
        self._threads.add(thread)
        thread.start()
        return True

    def _prefetch_decoded(self, key, payload):
        self._remember(key, payload)
        self.prefetched.emit(key)
        waiting, self._awaits_prefetch = self._awaits_prefetch, ""
        if waiting and waiting == self.request_id and key == self._key:
            self._start(waiting, payload)

    def _prefetch_finished(self, thread):
        self._threads.discard(thread)
        if self._prefetch is not thread:
            thread.deleteLater()
            return
        self._prefetch, self._prefetch_key = None, ""
        thread.deleteLater()
        later, self._prefetch_next = self._prefetch_next, None
        if later is not None:
            self.prefetch(later)
        waiting, self._awaits_prefetch = self._awaits_prefetch, ""
        if waiting and waiting == self.request_id and self.last_plan is not None:
            # The decode ahead failed or was cancelled: this request decodes for itself.
            if self._thread is not None and self._thread.isRunning():
                self._pending_plan = (self.last_plan, self.cue_id)
                self._thread.cancel()
            else:
                self._decode_plan(self.last_plan)

    def _ensure_sink(self):
        from PySide6.QtMultimedia import QAudioFormat, QMediaDevices
        from .audio_output_worker import AudioOutputSink
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            raise PreviewUnavailable("没有可用的音频输出设备，请检查耳机或扬声器连接", 'no_device')
        if self._sink is not None and (device.id() != self._device_id or getattr(self._sink,"closed",False)):
            self._reset_output()
            self._sink.shutdown()
            self._sink.deleteLater()
            self._sink = None
        if self._sink is None:
            fmt = QAudioFormat()
            fmt.setSampleRate(48000)
            fmt.setChannelCount(2)
            fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
            if not device.isFormatSupported(fmt):
                raise PreviewUnavailable("当前音频设备不支持 48kHz 双声道试听，请选择其他输出设备", 'device_format')
            self._sink = AudioOutputSink(device, fmt, self)
            self._device_id = device.id()
            # A short device queue bounds pause/cancel tails. reset() discards
            # queued output; stop() can drain it on some Qt backends.
        return self._sink

    def _start(self, request_id, payload):
        if request_id != self.request_id:
            return
        if not self._still_current():
            self._fail("字幕时间或素材已改变，请重新点击试听")
            return
        self._payload = payload
        self._remember(self._key, payload)
        self._trace("proofread_preview_ready", pcm_bytes=len(payload), wants_play=self._wants_play)
        if not self._wants_play:
            self._state("paused")
            return
        try:
            sink = self._ensure_sink()
            self._reset_output()
            previous, self._buffer = self._buffer, QBuffer(self)
            self._buffer.setData(QByteArray(payload))
            self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            if previous is not None:
                previous.close()
                previous.deleteLater()
            sink.setVolume(float(self.volume))
            self._expected_ms = len(payload) / 192
            self._played_ms = 0.0
            self._output_started = False
            self._drain_deadline = None
            self._started_at = time.perf_counter()
            sink.start(self._buffer)
            self._trace("proofread_preview_sink_start", buffer_bytes=sink.bufferSize())
            self._end_timer.start()
        except Exception as exc:
            self._fail(f"无法打开音频输出：{exc}", getattr(exc, 'code', '') or 'output_failed')

    def _check_finished(self):
        if not self.cue_id or self._sink is None or self.state == "paused":
            return
        from PySide6.QtMultimedia import QAudio
        sink = self._sink
        snapshot = sink.output_snapshot() if hasattr(sink, 'output_snapshot') else None
        played = (snapshot[0] if snapshot else sink.processedUSecs())/1000
        self._played_ms = played
        state = snapshot[1] if snapshot else sink.state() if hasattr(sink, "state") else None
        error = snapshot[2] if snapshot else sink.error() if hasattr(sink, "error") else QAudio.Error.NoError
        if error not in (QAudio.Error.NoError, QAudio.Error.UnderrunError):
            self._fail(f"音频输出失败（{error.name}），请检查默认输出设备", 'output_failed')
            return
        if played > 0 and not self._output_started:
            self._output_started = True
            self._trace("proofread_preview_output_progress", processed_ms=played)
            self._state("playing")
        if self._drain_deadline is not None:
            if time.perf_counter() >= self._drain_deadline:
                self._finish_naturally()
            return
        # An initial/transient Idle or an underrun is not EOF. Observe the
        # worker-owned finite PCM buffer as well as actual sink progress.
        consumed = bool(snapshot and snapshot[5] > 0 and snapshot[4] >= snapshot[5])
        if played >= self._expected_ms or state == QAudio.State.IdleState and consumed:
            # EOF means the backend has accepted the last samples, not that
            # the physical queue has played them. reset() here cut ~50ms in
            # the output loopback. Let this finite cue drain naturally; only
            # explicit pause/switch/leave may discard pending output.
            queued_ms = sink.bufferSize()/192 if hasattr(sink, "bufferSize") else 0
            if queued_ms:
                self._drain_deadline = time.perf_counter()+(queued_ms+20)/1000
            else:
                self._finish_naturally()
        elif not self._output_started and time.perf_counter()-self._started_at > 3:
            self._fail("音频设备已打开但没有开始输出，请检查系统输出设备后重试", 'output_silent')
        elif not self._end_timer.isActive():
            self._end_timer.start()

    def pause(self):
        if not self.cue_id or self.state in ("paused", "failed"):
            return
        self._wants_play = False
        self._end_timer.stop()
        self._drain_remaining = max(0, self._drain_deadline-time.perf_counter()) if self._drain_deadline is not None else None
        if self._sink is not None and self._buffer is not None:
            self._sink.suspend()
        self._trace("proofread_preview_pause")
        self._state("paused")

    def resume(self):
        if self.state != "paused" or not self.request_id:
            return
        if not self._still_current():
            self._fail("字幕时间或素材已改变，请重新点击试听")
            return
        self._clicked_at = time.perf_counter()
        self._wants_play = True
        self._state("loading")
        if self._buffer is not None and self._sink is not None:
            self._started_at = time.perf_counter()
            self._output_started = False
            if self._drain_remaining is not None:
                self._drain_deadline = time.perf_counter()+self._drain_remaining
            self._sink.resume()
            self._end_timer.start()
        elif self._payload is not None:
            self._start(self.request_id, self._payload)
        # Otherwise preparation still owns this request. It may start only
        # after this explicit resume, never from the earlier paused intent.

    def _reset_output(self):
        if self._sink is not None:
            reset = getattr(self._sink, "reset", None) or self._sink.stop
            reset()

    def _finish_naturally(self):
        self._end_timer.stop()
        self._sink.stop()  # finite PCM has drained; never discard its tail
        self._trace("proofread_preview_finished")
        self._drain_deadline = self._drain_remaining = None
        self.request_id = ""
        self._wants_play = False
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        self._payload = None
        self._state("")
        self.cue_id = ""

    def stop(self):
        self._wants_play = False
        self._drain_deadline = self._drain_remaining = None
        self.request_id = ""  # fence before cancelling any asynchronous work
        self._pending_plan = None
        self._awaits_prefetch = ""
        self._end_timer.stop()
        if self._thread is not None:
            self._thread.cancel()
        self._reset_output()
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        self._payload = None
        if self.cue_id:
            self._trace("proofread_preview_stop")
            self._state("")
        self.cue_id = ""

    def shutdown(self):
        self.stop()
        self._prefetch_next = None
        for thread in list(self._threads):
            thread.cancel()
        for thread in list(self._threads):
            thread.wait(5000)
        self._cache.clear()
        self._cache_bytes = 0
        if self._sink is not None and hasattr(self._sink,"shutdown"):
            self._sink.shutdown()
