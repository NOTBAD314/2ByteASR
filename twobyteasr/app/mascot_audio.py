"""Own the optional Qt audio device outside the editor process."""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import struct
import sys
import threading
import time

from PySide6.QtCore import QCoreApplication, QIODevice, QObject, QProcess, QProcessEnvironment, QTimer

MAX_PACKET = 256 * 1024
MAX_PENDING = 12


class MascotAudio(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self._process = None
        self._failed = False
        self._stopping = False
        self.device_status = None
        self.last_pcm = None
        self.last_fade = None
        self._levels = (100, 100)

    def set_levels(self, effects, voice):
        if self._levels != (effects, voice):
            self._levels = (effects, voice)
            self.send(b'M' + bytes(self._levels), start=False)

    def warm(self):
        from PySide6.QtGui import QGuiApplication
        if self._failed or self._stopping or QGuiApplication.platformName() in ('offscreen', 'minimal'):
            return None
        if self._process is not None:
            return self._process
        app = QCoreApplication.instance()
        if app is None:
            return None
        process = self._process = QProcess(app)
        self.device_status = None
        self.last_pcm = None
        process.setStandardErrorFile(QProcess.nullDevice())
        arguments = ['--mascot-audio']
        program = Path(sys.executable)
        if not getattr(sys, 'frozen', False):
            arguments.insert(0, str(Path(__file__).resolve().parents[2] / 'quick_start.py'))
            windowless = program.with_name('pythonw.exe')
            if os.name == 'nt' and windowless.is_file():
                program = windowless
        process.setProgram(str(program))
        environment = QProcessEnvironment.systemEnvironment()
        # Syllable synthesis uses elementwise arrays. A BLAS thread pool only
        # adds committed stacks and competes with the playback processes.
        environment.insert('OPENBLAS_NUM_THREADS', '1')
        environment.insert('OMP_NUM_THREADS', '1')
        process.setProcessEnvironment(environment)
        process.setArguments(arguments)
        requested = time.perf_counter()
        from ..diagnostics.editor_diagnostics import record
        process.started.connect(lambda: record('bunny.audio.process.started',
            duration_ms=round((time.perf_counter() - requested) * 1000, 3), worker_pid=process.processId()))

        from shiboken6 import isValid

        def diagnostics():
            while isValid(process) and process.canReadLine():
                try:
                    status = json.loads(bytes(process.readLine(512)))
                except (ValueError, TypeError):
                    continue
                if isinstance(status, dict):
                    if status.get('result') == 'pcm_queued':
                        self.last_pcm = status
                    elif status.get('result') == 'faded':
                        self.last_fade = status
                    else:
                        self.device_status = status
                    record('bunny.audio.device', **status)

        process.readyReadStandardOutput.connect(diagnostics)

        def retire(*_args):
            if self._process is process:
                self._process = None
                self._failed = not self._stopping
                self._stopping = False
            if isValid(process):
                process.deleteLater()

        process.finished.connect(retire)
        process.errorOccurred.connect(lambda error: retire() if error == QProcess.ProcessError.FailedToStart else None)
        app.aboutToQuit.connect(process.kill)
        process.start()
        self.send(b'M' + bytes(self._levels), start=False)
        return process

    def send(self, packet: bytes, start: bool = True) -> bool:
        """Queue ``packet`` for the audio process; ``start`` False: only if that process already runs."""
        if len(packet) > MAX_PACKET:
            return False
        process = self.warm() if start else self._process
        if process is None or self._stopping:
            return False
        if packet[:1] != b'M' and process.bytesToWrite() + len(packet) + 4 > MAX_PACKET:
            return False
        return process.write(struct.pack('<I', len(packet)) + packet) > 0

    def close(self):
        process = self._process
        self._failed = False
        if process is None or self._stopping:
            return
        self._stopping = True
        process.closeWriteChannel()
        QTimer.singleShot(1500, process, process.kill)


def _standard_pipe(stream, windows_handle, number, mode):
    if stream is not None:
        return stream.buffer
    if os.name == 'nt':
        import ctypes
        import msvcrt
        handle = ctypes.windll.kernel32.GetStdHandle
        handle.restype = ctypes.c_void_p
        return os.fdopen(msvcrt.open_osfhandle(handle(windows_handle), os.O_BINARY), mode)
    return os.fdopen(os.dup(number), mode)


def child_main() -> int:
    """Read only bounded requests from the process's inherited private pipe."""
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices
    from .tour_mascot import MascotVoice, RATE, _BabbleStream, syllable_pcm
    from .bunny_sfx import _scaled, sound_pcm
    # Load every compiled module playback needs before the stdin reader starts: on Windows, loading a
    # DLL while another thread waits in a synchronous pipe read can stall until that read returns (her
    # audio device then opened only when her first sound arrived, and that sound came late or not at all).
    import numpy
    import numpy.random  # noqa: F401 - her synthesized sounds
    import zipfile  # noqa: F401 - her sound bank (with its compression modules)
    numpy.random.default_rng(0)

    app = QGuiApplication([sys.argv[0]])
    queue = deque(maxlen=MAX_PENDING)
    ended = threading.Event()
    audit_receipts = os.environ.get('TWOBYTEASR_BUNNY_ENTRY_AUDIT') == '1'
    started = time.perf_counter()
    try:
        output = _standard_pipe(sys.stdout, -11, 1, 'wb')
    except (OSError, ValueError):
        output = None

    def report(**values):
        if output is None:
            return
        try:
            output.write((json.dumps(values) + '\n').encode('ascii'))
            output.flush()
        except (OSError, ValueError):
            pass

    def read():
        levels = (100, 100)
        try:
            with _standard_pipe(sys.stdin, -10, 0, 'rb') as stream:
                while (header := stream.read(4)) and len(header) == 4:
                    size, = struct.unpack('<I', header)
                    if not 0 < size <= MAX_PACKET:
                        break
                    packet = stream.read(size)
                    if len(packet) != size:
                        break
                    # Keep the latest level even if a burst evicts its control packet.
                    if packet[:1] == b'M' and len(packet) == 3 and max(packet[1:]) <= 100:
                        levels = tuple(packet[1:])
                    queue.append((time.monotonic(), packet, levels))
        finally:
            ended.set()

    threading.Thread(target=read, name='bunny-audio-input', daemon=True).start()
    device = QMediaDevices.defaultAudioOutput()
    fmt = QAudioFormat()
    fmt.setSampleRate(RATE)
    fmt.setChannelCount(2)
    fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    if device.isNull() or not device.isFormatSupported(fmt):
        report(result='unavailable', duration_ms=round((time.perf_counter() - started) * 1000, 3))
        return 0
    stream = _BabbleStream(app)
    stream.open(QIODevice.OpenModeFlag.ReadOnly)
    sink = QAudioSink(device, fmt, app)
    sink.setBufferSize(7680)
    sink.setVolume(MascotVoice.VOLUME)
    sink.start(stream)
    report(result='started', duration_ms=round((time.perf_counter() - started) * 1000, 3),
           state=sink.state().name, error_code=sink.error().value)
    pcm_reported = False

    def drain():
        nonlocal pcm_reported
        if ended.is_set():
            app.quit()
            return
        for _ in range(MAX_PENDING):
            if not queue:
                break
            issued, packet, levels = queue.popleft()
            if levels != stream._levels:
                stream.set_levels(*levels)
                if audit_receipts:
                    report(result='faded', channel='mixer', effects=levels[0], voice=levels[1])
            if time.monotonic() - issued > .3:
                continue
            try:
                code, body = packet[:1], packet[1:]
                effect, style, channel = '', '', ''
                if code == b'P':
                    pcm = body
                elif code == b'V':
                    channel = 'voice'
                    pcm = syllable_pcm(*json.loads(body))
                elif code == b'E':
                    # (name, variant, pitch, volume[, style[, channel]]) — 2026-12-11: sound styles, her purr
                    effect, variant, pitch, volume, *rest = json.loads(body)
                    style = str(rest[0]) if rest else 'bunny'
                    channel = str(rest[1]) if len(rest) > 1 else ''
                    if channel == 'voice':
                        channel = ''
                    pcm = sound_pcm(effect, variant, pitch, style)
                    if volume != 1.0:
                        pcm = _scaled(pcm, volume)
                elif code == b'F':
                    fade_channel, seconds = json.loads(body)
                    stream.fade(str(fade_channel), float(seconds))
                    if audit_receipts:
                        report(result='faded', channel=str(fade_channel), seconds=float(seconds))
                    continue
                else:
                    continue
                if pcm and len(pcm) % 4 == 0:
                    stream.push(pcm, channel)
                    if not pcm_reported or audit_receipts:
                        pcm_reported = True
                        report(result='pcm_queued', effect=effect, style=style, channel=channel, pcm_bytes=len(pcm),
                               sample_rate=RATE, channels=2, sink_processed_us=sink.processedUSecs(),
                               level=levels[int(channel == 'voice')])
            except (ValueError, TypeError, KeyError, OSError):
                continue

    timer = QTimer()
    timer.timeout.connect(drain)
    timer.start(8)
    result = app.exec()
    sink.stop()
    stream.close()
    return result
