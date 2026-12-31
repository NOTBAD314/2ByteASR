"""Fail the second thread start with its sibling still using the export's resources. No CUDA calls."""
from contextlib import nullcontext
from queue import Queue
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.exports import cuda_driver, cuda_effect_route, effect_lanes, static_caption_lanes


@pytest.mark.parametrize('route, stage', [
    (cuda_effect_route, 'open_decoder'),
    (static_caption_lanes, 'open_decoder'),
    (cuda_effect_route, 'encode'),
    (static_caption_lanes, 'encode'),
    (static_caption_lanes, 'compose'),
    (effect_lanes, 'open_decoder'),
    (effect_lanes, 'encode'),
    (effect_lanes, 'compose'),
])
def test_partial_start_stops_peers_before_freeing_the_pool(tmp_path, monkeypatch, route, stage):
    threads, closed = [], []
    refused = RuntimeError("can't start new thread")
    start = threading.Thread.start

    def start_or_refuse(thread):
        step, *rest = thread._target, *thread._args
        if rest and isinstance(getattr(rest[0], '__self__', None), Lane):       # ``Context.run`` with a lane's method
            step = rest[0]
        lane = getattr(step, '__self__', None) or next(iter(rest), None)        # or a function that is given the lane
        if isinstance(lane, Lane):
            if step.__name__ in (stage, 'prepare' if stage == 'open_decoder' else stage) and lane.first:
                raise refused
            threads.append(thread)
        start(thread)

    def close():
        closed.append([thread.name for thread in threads if thread.is_alive()])

    class Lane(static_caption_lanes.IndependentLane):
        lent = 0

        def __init__(self, pump, first, last):
            self.pump, self.first, self.worker, self.decoder = pump, first, None, None
            self.failure, self.stats, self.ready = [], {}, Queue()

        @staticmethod
        def prepare_assets(pump, halted):
            pass

        def open_decoder(self, halted):
            if stage == 'open_decoder':
                self.wait_for_stop(halted)
            self.decoder = object()

        def wait_for_stop(self, halted):
            deadline = time.monotonic() + 2
            while not halted() and time.monotonic() < deadline:
                time.sleep(.005)

        def start_encoder(self, job, target, part, halted, counter):
            self.worker = threading.Thread(target=self.encode, args=(halted,), daemon=True)
            self.worker.start()

        def encode(self, halted):
            self.wait_for_stop(halted)

        def compose(self, halted, dump):
            self.wait_for_stop(halted)

        def close(self):
            close()

    context = SimpleNamespace(owned=False, push=lambda: None, pop=lambda: None, current=nullcontext, close=lambda: True)
    monkeypatch.setattr(cuda_driver, 'Driver', SimpleNamespace(own=lambda: context, shared=lambda: context))
    monkeypatch.setattr(route, 'Pump', lambda *_, driver=None: SimpleNamespace(driver=context, close=close))
    monkeypatch.setattr(threading.Thread, 'start', start_or_refuse)
    named = dict(lane_type=Lane, segment_files=[tmp_path/'a.mp4', tmp_path/'b.mp4'])
    if route is effect_lanes:
        monkeypatch.setattr(effect_lanes, 'EffectLane', Lane)
        monkeypatch.setattr(static_caption_lanes, '_video_stream', lambda *_: None)
        named = {}
    pumps = 1 if route is cuda_effect_route else 2      # one for all lanes, or one each
    try:
        with open(tmp_path/'frames.nut', 'wb') as sink, pytest.raises(RuntimeError) as caught:
            route.pump_frames(dict(masks=[], count=4, kernels=()), None, dict(spans=[]), sink, tmp_path, lanes=2, **named)
        assert caught.value is refused
        assert closed == [[]] * (2+pumps)
    finally:
        for thread in threads:
            thread.join(3)
