"""Qt pull contract, verified with a real QIODevice and no physical audio outputs."""
from types import SimpleNamespace

import numpy as np
import pytest

from twobyteasr.playback.rolling_output import QtAudioOutput, SampleQueue


@pytest.fixture
def output(monkeypatch):
    from PySide6 import QtMultimedia as mm
    from PySide6.QtCore import QCoreApplication

    app = QCoreApplication.instance() or QCoreApplication([])
    events = []
    class Sink:
        def __init__(self, *args):
            self.frames = 0
        def setBufferSize(self, size):
            self.frames = size
        def start(self, device):
            events.append('start')
        def stop(self):
            events.append('stop')
        def suspend(self):
            events.append('suspend')
        def resume(self):
            events.append('resume')
        def deleteLater(self):
            events.append('delete')
    device = SimpleNamespace(isNull=lambda: False, isFormatSupported=lambda fmt: True)
    monkeypatch.setattr(mm, 'QMediaDevices', SimpleNamespace(defaultAudioOutput=lambda: device))
    monkeypatch.setattr(mm, 'QAudioSink', Sink)
    queue = SampleQueue(SimpleNamespace(graph=SimpleNamespace(revision=1), stops=[9600]), 0)
    audio = QtAudioOutput(queue, None)
    try:
        yield audio, queue, events
    finally:
        audio.close()
        app.processEvents()


def test_paused_queue_keeps_prebuffer_private_until_resume(output):
    audio, queue, events = output
    raw = np.arange(1920, dtype='<f4').tobytes()
    assert queue.offer(1, 0, raw)
    assert queue.available() == 960
    assert audio.device.bytesAvailable() == 0
    assert bytes(audio.device.read(100)) == b''
    audio.pause(False)
    assert events == ['start']
    assert audio.device.bytesAvailable() == len(raw)
    assert bytes(audio.device.read(960)) == raw[:960]
    audio.pause(True)
    assert audio.device.bytesAvailable() == 0
    assert queue.available() == 840
    assert bytes(audio.device.read(960)) == b''
    audio.pause(False)
    assert bytes(audio.device.read(len(raw))) == raw[960:]


def test_paused_at_empty_ring_resumes_on_first_new_generation_block(output):
    audio, queue, events = output
    assert queue.offer(1, 0, b'a' * 800)
    audio.pause(False)
    assert bytes(audio.device.read(800)) == b'a' * 800
    audio.pause(True)
    queue.fence(SimpleNamespace(graph=SimpleNamespace(revision=2), stops=[9600]), 100)
    audio.pause(False)
    audio.tick()
    assert events == ['start', 'suspend']
    assert not queue.offer(1, 100, b'a' * 800)
    assert queue.offer(2, 100, b'b' * 800)
    audio.tick()
    audio.tick()
    assert events == ['start', 'suspend', 'resume']
    assert not audio.suspended
    assert bytes(audio.device.read(800)) == b'b' * 800
    audio.close()
    audio.tick()
    audio.close()
    assert events[-2:] == ['stop', 'delete']


def test_close_stops_new_ticks_and_keeps_ring_inaccessible(output):
    audio, queue, events = output
    assert queue.offer(1, 0, b'x' * 800)
    audio.pause(False)
    audio.close()
    audio.close()
    audio.pause(False)
    audio.tick()
    assert events == ['start', 'stop', 'delete']
    assert audio.device.bytesAvailable() == 0
