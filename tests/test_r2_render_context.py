"""A worker without a CUDA context must fail the export, even before it submits a picture."""
from contextlib import nullcontext
import threading
from types import SimpleNamespace

import pytest

from twobyteasr.exports import cuda_driver, static_caption_lanes as lanes


@pytest.mark.parametrize('stage', ['push', 'pop'])
def test_failed_worker_context_reaches_pump(monkeypatch, tmp_path, stage):
    calls = []
    refused = RuntimeError('CUDA context refused')

    def context(action):
        if threading.current_thread().name != 'static-lane-compose':
            return
        calls.append(action)
        if action == stage:
            raise refused

    class Lane(lanes.IndependentLane):
        lent = 0
        worker = None

        def __init__(self, pump, first, last):
            self.pump, self.next, self.last = pump, first, last
            self.failure, self.stats = [], {}

        @staticmethod
        def prepare_assets(pump, halted):
            pass

        def open_decoder(self, halted):
            pass

        def start_encoder(self, *args):
            pass

        def submit_next(self):
            self.pending, self.prepared, self.stream = (self.next, 0), None, 1
            self.next += 1

        def hand_over(self, item, halted):
            calls.append('frame')

        def close(self):
            calls.append('closed')

    driver = SimpleNamespace(push=lambda: context('push'), pop=lambda: context('pop'), current=nullcontext, close=lambda: True,
                             synchronize=lambda _: None)
    monkeypatch.setattr(cuda_driver, 'Driver', SimpleNamespace(shared=lambda: driver))
    pump = SimpleNamespace(driver=driver, close=lambda: calls.append('released'))
    monkeypatch.setattr(lanes, 'Pump', lambda *_, driver: pump)
    with pytest.raises(RuntimeError) as caught:
        lanes.pump_frames(dict(count=1, kernels=()), None, dict(spans=[]), None, tmp_path, lane_type=Lane,
                          segment_files=[tmp_path / 'one.mp4'])
    assert caught.value is refused
    expected = ['push'] if stage == 'push' else ['push', 'frame', 'pop']
    assert calls == [*expected, 'closed', 'released']


def test_zoom_uses_painter_chroma_conversion_and_full_width():
    from twobyteasr.exports import static_caption_zoom as zoom
    from twobyteasr.exports.cuda_effect_route import conversion_integers

    driver = SimpleNamespace()
    size = 1920, 1080
    spec = dict(width=size[0], height=size[1], color_signature=(1, 1, 1, 1))
    kernels = {name: name for name in ('nv12_to_bgra', 'spans', 'place')}
    pump = SimpleNamespace(spec=spec, driver=driver, kernels=kernels, buffers=SimpleNamespace(alloc=lambda _: 1))
    lane = SimpleNamespace(pump=pump, stream=1)
    cut = SimpleNamespace(clip={'transform': {'scale_x': 1.25, 'scale_y': 1.25}}, shape=size, layers=())
    assert zoom.supported(cut, size)
    call = zoom.CardLayer(lane, cut).convert
    assert call.function == 'nv12_to_bgra'
    assert call.grid == (60, 135)
    assert tuple(v.value for v in call.holders[6:12]) == conversion_integers(1, 1)
    assert call.holders[12].value == 1      # H.264 and HEVC keep their colour samples on the even column
    cut.clip['transform'] = {'scale_x': .35, 'scale_y': .35}
    assert not zoom.supported(cut, size)


def test_only_plain_zooms_may_leave_qt_and_the_switch_brings_them_back(monkeypatch):
    monkeypatch.delenv(lanes.SWITCH, raising=False)
    monkeypatch.setenv('TWOBYTEASR_STATIC_ZOOM', '0')
    size = 1920, 1080
    zoom = SimpleNamespace(clip={'transform': {'scale_x': 1.25, 'scale_y': 1.25}}, shape=size, layers=(), paint=True)
    mixed = SimpleNamespace(clip={'transform': {'opacity': .5}}, shape=size, layers=(), paint=True)
    cuts = [SimpleNamespace(paint=False), zoom, mixed]
    assert lanes.enabled()
    assert not lanes._zoom_cuts(cuts, size)
    monkeypatch.delenv('TWOBYTEASR_STATIC_ZOOM')
    assert lanes._zoom_cuts(cuts, size) == {id(zoom)}
