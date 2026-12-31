"""An export that stops on the way must let go of its encoders at once.

Every picture lent to NVENC sits in ``cuda_driver``'s list until the encoder returns it, with a way back to its lane. A lane that kept
its error, whose traceback kept the encoder, was therefore never freed, not even by the collector. After eight such encoders the driver
refuses every further export until the program is restarted.
"""
import gc
import queue
import threading
from types import SimpleNamespace
import weakref

import pytest

from twobyteasr.exports import cuda_driver
from twobyteasr.exports.cuda_effect_route import Lane


class Video:
    """An encoder that gives one packet for every picture. A packet knows its encoder, as PyAV's does."""
    codec_context = None

    def encode(self, frame):
        packet = type('Packet', (), {})()
        packet.pts, packet.stream = 0, self
        return [packet]


@pytest.fixture
def lane(monkeypatch):
    import av
    monkeypatch.setattr(av.video.frame, 'CudaContext', lambda *_: None)
    monkeypatch.setattr(cuda_driver, 'lend_picture', lambda *_: SimpleNamespace())
    monkeypatch.setattr(cuda_driver, 'share_frames_context', lambda *_, own: None)
    lane = object.__new__(Lane)
    lane.pump = SimpleNamespace(spec=dict(width=4, height=4), pitch=4, driver=SimpleNamespace(owned=False, destroy_stream=lambda _: None))
    lane.first, lane.failure, lane.stats, lane.ready = 0, [], dict(encode_seconds=0.), queue.Queue()
    lane.decoder = SimpleNamespace(stream=SimpleNamespace(codec_context=None), close=lambda: None)
    lane.stream = lane.calls = None
    lane.lent, lane.lock = 0, threading.Lock()
    return lane


def full(packet):
    raise OSError(28, 'No space left on device')


@pytest.mark.parametrize('pictures,mux,halted', [
    pytest.param(1, full, lambda: False, id='the disk is full'),
    pytest.param(1, lambda packet: None, iter((False, True)).__next__, id='cancelled beside a packet'),
    pytest.param(0, lambda packet: None, lambda: True, id='cancelled while waiting')])
def test_a_stopped_encoder_is_freed_while_its_error_is_still_kept(lane, pictures, mux, halted):
    for n in range(pictures):
        lane.ready.put((n, 100))
    video = Video()
    encoder = weakref.ref(video)
    target = [SimpleNamespace(mux=mux), video]
    del video
    lane._encode(SimpleNamespace(completion_metadata={}), target, None, halted, SimpleNamespace(add=lambda: None))
    target.clear()
    gc.collect()
    assert len(lane.failure) == 1 and lane.failure[0].__traceback__ is not None
    assert encoder() is None


def test_a_closed_lane_forgets_its_error(lane):
    """The error also passes through the function that owns the first lane's encoder."""
    lane.failure.append(RuntimeError('this lane broke'))
    lane.close()
    assert not lane.failure
