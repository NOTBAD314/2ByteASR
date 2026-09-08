"""One process owns Studio PCM and WASAPI, isolated from the GUI GIL.

The private named pipe carries commands/observations, never a second clock.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import time
from collections import deque
from multiprocessing.connection import Client, Listener

from PySide6.QtCore import QCoreApplication, QObject, QThread, Signal, Slot


def _send(connection, payload):
    connection.send_bytes(json.dumps(payload, ensure_ascii=False).encode('utf8'))


def _receive(connection):
    return json.loads(connection.recv_bytes().decode('utf8'))


class AudioProcessBridge(QObject):
    telemetry = Signal(object)
    synchronize_complete = Signal()

    def __init__(self, ffmpeg):
        super().__init__()
        self.ffmpeg = Path(ffmpeg)
        self.process = self.connection = None
        self._stderr = None
        self._closed = False
        self._session = 0

    def _ensure(self):
        if self.connection is not None:
            if self.process.poll() is not None:
                raise RuntimeError('Audio endpoint process exited')
            return
        from .processes import popen_hidden_subprocess
        address = r'\\.\pipe\2byte-audio-' + secrets.token_hex(16)
        key = secrets.token_bytes(32)
        listener = Listener(address, family='AF_PIPE', authkey=key)
        connected = threading.Event()
        result = {}
        def accept():
            try: result['connection'] = listener.accept()
            except Exception as exc: result['error'] = str(exc)
            finally: connected.set()
        threading.Thread(target=accept, name='audio-pipe-accept', daemon=True).start()
        args = [address, key.hex(), str(self.ffmpeg)]
        command = ([sys.executable, '--studio-audio-worker', *args] if getattr(sys, 'frozen', False)
                   else [sys.executable, '-m', 'twobyteasr.audio_process', *args])
        log_dir = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))/'2ByteASR'/'logs'
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir/f'audio-endpoint-{secrets.token_hex(6)}.log'
        self._stderr = self.log_path.open('wb')
        self.process = popen_hidden_subprocess(command, purpose='Studio audio endpoint',
            log_command=[*command[:-3], '<private-pipe>', '<ephemeral-key>', str(self.ffmpeg)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self._stderr)
        if not connected.wait(8) or 'connection' not in result:
            self.process.kill()
            listener.close()
            raise RuntimeError(result.get('error', f'Audio endpoint startup timed out; {self.log_path}'))
        self.connection = result['connection']
        listener.close()
        def receive():
            try:
                while not self._closed:
                    message = _receive(self.connection)
                    if message.get('kind') == 'telemetry':
                        state = message['payload']
                        state.setdefault('endpoint_pid', self.process.pid)
                        state['endpoint_backend'] = 'isolated-wasapi'
                        self.telemetry.emit(state)
                    elif message.get('kind') == 'ack':
                        self.synchronize_complete.emit()
            except (EOFError, OSError, ValueError):
                if not self._closed:
                    self.telemetry.emit({'state':'ENDPOINT_FAILED', 'windows_sink_count':0,
                        'session_generation':self._session, 'decoder_error':'Audio endpoint disconnected'})
                    self.synchronize_complete.emit()
        threading.Thread(target=receive, name='audio-pipe-receiver', daemon=True).start()

    @Slot(object)
    def synchronize(self, payload):
        self._session = int(payload.get('session_generation', 0))
        if self.connection is None and not payload.get('audible') and not payload.get('drain'):
            self.telemetry.emit({'state':'SILENT','source_path':'','windows_sink_count':0,
                                 'session_generation':self._session,'clock_sequence':1})
            self.synchronize_complete.emit()
            return
        try:
            self._ensure()
            _send(self.connection, {'kind':'sync','payload':payload})
        except Exception as exc:
            self.telemetry.emit({'state':'ENDPOINT_FAILED','windows_sink_count':0,
                                 'session_generation':self._session,'decoder_error':str(exc)})
            self.synchronize_complete.emit()

    @Slot(object)
    def capture(self, payload):
        self._ensure()
        _send(self.connection, {'kind':'capture','payload':payload})

    def prepare_shutdown(self):
        pass  # No native audio objects exist in the GUI process.

    @Slot()
    def shutdown(self):
        self._closed = True
        try:
            if self.connection is not None:
                _send(self.connection, {'kind':'shutdown'})
            if self.process is not None:
                try: self.process.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    from .processes import stop_process_tree
                    stop_process_tree(self.process)
        except (OSError, EOFError):
            pass
        finally:
            if self.connection is not None: self.connection.close()
            if self._stderr is not None: self._stderr.close()
            QThread.currentThread().quit()


def main(args=None):
    address, key, ffmpeg = list(args if args is not None else sys.argv[1:])
    if not address.startswith(r'\\.\pipe\2byte-audio-'):
        raise ValueError('Invalid private audio endpoint')
    os.environ['TWOBYTEASR_PROCESS_ROLE'] = 'studio-audio'
    connection = Client(address, family='AF_PIPE', authkey=bytes.fromhex(key))
    app = QCoreApplication([])
    from .audio_engine import _AudioEngineWorker
    worker = _AudioEngineWorker(Path(ffmpeg))
    condition = threading.Condition()
    controls = deque()
    latest = [None]
    closed = threading.Event()
    def queue_control(value):
        with condition:
            controls.append(value)
            condition.notify()
    def telemetry(value):
        with condition:
            latest[0] = {'kind':'telemetry','payload':{**value,'endpoint_pid':os.getpid()}}
            condition.notify()
    def writer():
        try:
            while not closed.is_set():
                with condition:
                    condition.wait_for(lambda: controls or latest[0] is not None or closed.is_set())
                    messages = list(controls); controls.clear()
                    if latest[0] is not None:
                        messages.insert(0, latest[0]); latest[0] = None
                for value in messages: _send(connection, value)
        except (OSError, EOFError):
            app.quit()
    threading.Thread(target=writer, name='audio-observation-writer', daemon=True).start()
    worker.telemetry.connect(telemetry)
    worker.synchronize_complete.connect(lambda: queue_control({'kind':'ack'}))

    class Receiver(QObject):
        message = Signal(object)
        def __init__(self):
            super().__init__(); self.recorder = None
            self.message.connect(self.dispatch)
        @Slot(object)
        def dispatch(self, message):
            kind = message.get('kind')
            if kind == 'sync': worker.synchronize(message['payload'])
            elif kind == 'capture':
                if self.recorder is None:
                    from .audio_pcm_audit import EndpointRecorder
                    self.recorder = EndpointRecorder()
                self.recorder.command(message['payload'])
            elif kind == 'shutdown': worker.shutdown()
    receiver = Receiver()
    def reader():
        try:
            while not closed.is_set(): receiver.message.emit(_receive(connection))
        except (EOFError, OSError, ValueError):
            try: receiver.message.emit({'kind':'shutdown'})
            except RuntimeError: pass
    threading.Thread(target=reader, name='audio-command-reader', daemon=True).start()
    # Scoped timer accuracy belongs to the endpoint's lifetime.
    import ctypes
    multimedia = ctypes.WinDLL('winmm')
    multimedia.timeBeginPeriod(1)
    try: return app.exec()
    finally:
        closed.set()
        with condition: condition.notify_all()
        connection.close()
        multimedia.timeEndPeriod(1)


if __name__ == '__main__':
    raise SystemExit(main())
