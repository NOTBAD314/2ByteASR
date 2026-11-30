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

        def diagnostics():
            while process.canReadLine():
                try:
                    status = json.loads(bytes(process.readLine(512)))
                except (ValueError, TypeError):
                    continue
                if isinstance(status, dict):
                    if status.get('result') == 'pcm_queued':
                        self.last_pcm = status
                    else:
                        self.device_status = status
                    record('bunny.audio.device', **status)

        process.readyReadStandardOutput.connect(diagnostics)

        def retire(*_args):
            if self._process is process:
                self._process = None
                self._failed = not self._stopping
                self._stopping = False
            process.deleteLater()

        process.finished.connect(retire)
        process.errorOccurred.connect(lambda error: retire() if error == QProcess.ProcessError.FailedToStart else None)
        app.aboutToQuit.connect(process.kill)
        process.start()
        return process

    def send(self, packet: bytes) -> bool:
        if len(packet) > MAX_PACKET:
            return False
        process = self.warm()
        if process is None or process.bytesToWrite() + len(packet) + 4 > MAX_PACKET:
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
        try:
            with _standard_pipe(sys.stdin, -10, 0, 'rb') as stream:
                while (header := stream.read(4)) and len(header) == 4:
                    size, = struct.unpack('<I', header)
                    if not 0 < size <= MAX_PACKET:
                        break
                    packet = stream.read(size)
                    if len(packet) != size:
                        break
                    queue.append((time.monotonic(), packet))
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
            issued, packet = queue.popleft()
            if time.monotonic() - issued > .3:
                continue
            try:
                code, body = packet[:1], packet[1:]
                effect = ''
                if code == b'P':
                    pcm = body
                elif code == b'V':
                    pcm = syllable_pcm(*json.loads(body))
                elif code == b'E':
                    effect, variant, pitch, volume = json.loads(body)
                    pcm = sound_pcm(effect, variant, pitch)
                    if volume != 1.0:
                        pcm = _scaled(pcm, volume)
                else:
                    continue
                if pcm and len(pcm) % 4 == 0:
                    stream.push(pcm)
                    if not pcm_reported or audit_receipts:
                        pcm_reported = True
                        report(result='pcm_queued', effect=effect, pcm_bytes=len(pcm),
                               sample_rate=RATE, channels=2, sink_processed_us=sink.processedUSecs())
            except (ValueError, TypeError, KeyError, OSError):
                continue

    timer = QTimer()
    timer.timeout.connect(drain)
    timer.start(8)
    result = app.exec()
    sink.stop()
    stream.close()
    return result
