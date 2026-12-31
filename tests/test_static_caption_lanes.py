"""Independent lanes: which cuts share one forward read, and how a failure or a cancellation leaves the threads."""
from contextlib import contextmanager
from fractions import Fraction
from types import SimpleNamespace
import threading

import pytest

from twobyteasr.exports import static_caption_lanes as lanes, static_caption_zoom


def cut(first, last, second, path='a.mp4', black=False, paint=False):
    return SimpleNamespace(first=first, last=last, path=path, black=black, paint=paint,
                           stamp=lambda index: Fraction(second)+Fraction(index-first, 60))


def direct(item):
    return not item.black and not item.paint


def test_cuts_are_grouped_by_one_forward_read():
    windows = [cut(0, 60, 10), cut(60, 120, Fraction(23, 2)), cut(120, 180, 100), cut(180, 200, 100, paint=True),
               cut(200, 260, 102), cut(260, 320, 103, path='b.mp4'), cut(320, 330, 0, black=True), cut(330, 390, 50, path='b.mp4')]
    runs = lanes.runs_of(windows, 0, 390, direct)
    assert [[(a, b) for a, b, _ in run.parts] for run in runs] == [
        [(0, 60), (60, 120)], [(120, 180)], [(200, 260)], [(260, 320)], [(330, 390)]]


def test_a_lane_only_reads_its_own_frames():
    runs = lanes.runs_of([cut(0, 600, 10), cut(600, 1200, 300)], 500, 700, direct)
    assert [[(a, b) for a, b, _ in run.parts] for run in runs] == [[(500, 600)], [(600, 700)]]


@pytest.mark.parametrize('want,points', [(0, [0]), (900, [900, 0]), (6000, [6000, 5000, 1000, 0]), (90000, [90000, 89000, 85000, 0])])
def test_a_seek_that_lands_behind_the_picture_goes_further_back(want, points):
    from twobyteasr.exports.cuda_effect_route import seek_points
    assert list(seek_points(want, 0, Fraction(1, 1000))) == points


def test_on_by_default_and_the_shared_loop_can_be_asked_for(monkeypatch):
    monkeypatch.delenv(lanes.SWITCH, raising=False)
    assert lanes.enabled()
    monkeypatch.setenv(lanes.SWITCH, '0')
    assert not lanes.enabled()


@pytest.mark.parametrize('lane_count', [1, 2, 3, 4])
@pytest.mark.parametrize('painted', [(), ((8004, 9400),), ((0, 1),), ((0, 60000),), ((100, 5000), (5000, 9000), (59000, 65433))])
def test_a_stretch_qt_paints_is_shared_out_and_no_frame_is_lost(monkeypatch, lane_count, painted):
    monkeypatch.delenv(lanes.SWITCH, raising=False)
    count = 65433
    edges = sorted({0, count, *(edge for pair in painted for edge in pair)})
    windows = [SimpleNamespace(first=a, last=b, paint=any(a >= x and b <= y for x, y in painted), clip=dict(transform=dict(opacity=.5)), shape=(1920, 1080), layers=())
               for a, b in zip(edges, edges[1:])]
    spec = dict(count=count, width=1920, height=1080, source_windows=windows)
    parts = lanes.partitions(spec, lane_count)
    assert len(parts) == lane_count and parts[0][0] == 0 and parts[-1][1] == count
    assert all(a < b for a, b in parts) and all(x[1] == y[0] for x, y in zip(parts, parts[1:]))
    work = [last-first+(lanes.PAINTED-1)*sum(max(0, min(last, y)-max(first, x)) for x, y in painted) for first, last in parts]
    assert max(work)-min(work) <= lanes.PAINTED+1
    even = [(k*count//lane_count, (k+1)*count//lane_count) for k in range(lane_count)]
    assert painted or parts == even
    assert lanes.partitions(dict(spec, shared_loop=True), lane_count) == even       # the loop of earlier versions is left as it was


class Lane(lanes.IndependentLane):
    """No card: the loop, its errors and its order only."""
    fail_at = None
    overlays = ()
    lent = 0

    def _window(self, index):
        return SimpleNamespace(paint=False)

    def __init__(self, pump, first, last):
        self.pump, self.first, self.last, self.next = pump, first, last, first
        self.failure, self.stats, self.written = [], {}, []
        self.worker = None
        self.calls = self.stream = self.prepared = None

    def open_decoder(self, halted):
        self.halted = halted

    @staticmethod
    def prepare_assets(pump, halted):
        pass

    def start_encoder(self, job, target, part, halted, counter):
        from queue import Queue
        self.ready = Queue(maxsize=4)

        def work():
            from queue import Empty
            while not halted():
                try:
                    item = self.ready.get(timeout=.05)
                except Empty:
                    continue
                if item is None:
                    return
                self.written.append(item[0])
            self.failure.append(InterruptedError('render cancelled'))       # as Lane._encode does
        self.worker = threading.Thread(target=work)
        self.worker.start()

    def submit_next(self):
        if self.next == self.fail_at:
            raise ValueError('bad picture')
        self.pending, self.next = (self.next, 0), self.next+1

    def close(self):
        assert not self.worker or not self.worker.is_alive()
        self.pump.closed.append(self.first)


class Driver:
    """A context that notices when it is left current somewhere, used after its end, or ended while in use."""
    made, room = [], 99

    def __init__(self, owned=True):
        self.owned, self.depth, self.ended, self.devices = owned, 0, 0, []
        Driver.made.append(self)

    @classmethod
    def own(cls):
        if len(cls.made) >= cls.room:
            raise RuntimeError('cuCtxCreate: CUDA_ERROR_OUT_OF_MEMORY: out of memory')
        return cls()

    @classmethod
    def shared(cls):
        return cls(owned=False)

    def push(self):
        assert not self.ended
        self.depth += 1

    def pop(self):
        self.depth -= 1

    @contextmanager
    def current(self):
        self.push()
        try:
            yield self
        finally:
            self.pop()

    def synchronize(self, _):
        pass

    def close(self):
        assert not self.depth
        self.ended += 1
        return True


@pytest.fixture
def pump(monkeypatch):
    from twobyteasr.exports import cuda_driver
    kept = SimpleNamespace(closed=[], pumps=[])

    def opened(spec, captions, guards, driver):
        driver.push()               # as ``Pump`` does; its ``close`` takes it back
        kept.pumps.append(SimpleNamespace(driver=driver, captions=captions, closed=kept.closed, close=driver.pop))
        return kept.pumps[-1]
    monkeypatch.setattr(Driver, 'made', [])
    monkeypatch.setattr(Driver, 'room', 99)
    monkeypatch.setattr(lanes, 'Pump', opened)
    monkeypatch.setattr(cuda_driver, 'Driver', Driver)
    yield kept
    assert all(not driver.depth and driver.ended == 1 for driver in Driver.made)


def run(tmp_path, lane, count=400, captions=None, own=True, **more):
    made = []

    class Kept(lane):
        def __init__(self, *args):
            super().__init__(*args)
            made.append(self)
    files = [tmp_path/f'{i}.mp4' for i in range(4)]
    return made, lambda: lanes.pump_frames(dict(count=count, kernels=(), own_contexts=own), None, captions or dict(spans=[]), None, tmp_path, lanes=4, lane_type=Kept, segment_files=files, **more)


def test_every_lane_writes_its_frames_in_order(pump, tmp_path):
    made, call = run(tmp_path, Lane)
    assert call()['lanes'] == 4
    assert [n for lane in made for n in lane.written] == list(range(400))
    assert sorted(pump.closed) == [0, 100, 200, 300]


def test_every_lane_has_its_own_context_and_only_its_own_captions(pump, tmp_path):
    spans = [(0, 5, 'a'), (90, 110, 'b'), (100, 101, 'c'), (399, 400, 'd')]
    made, call = run(tmp_path, Lane, captions=dict(spans=spans, bounds=1))
    assert call()['contexts'] == 4
    assert [driver.owned for driver in Driver.made] == [True] * 4
    assert [[span[2] for span in one.captions['spans']] for one in pump.pumps] == [['a', 'b'], ['b', 'c'], [], ['d']]


def test_lanes_share_one_context_when_told_to(pump, tmp_path, monkeypatch):
    assert run(tmp_path, Lane, own=False)[1]()['contexts'] == 1
    monkeypatch.setenv(lanes.CONTEXTS, '0')
    assert run(tmp_path, Lane)[1]()['contexts'] == 1
    assert not any(driver.owned for driver in Driver.made)


def test_a_context_that_does_not_fit_is_a_shortage(pump, tmp_path, monkeypatch):
    from twobyteasr.exports.parallel_video_export import lane_step, opening_failure
    monkeypatch.setattr(Driver, 'room', 2)
    made, call = run(tmp_path, Lane)
    with pytest.raises(RuntimeError) as caught:
        call()
    assert opening_failure(caught.value) and lane_step(caught.value, 4, {}, 0) == (3, False)
    assert len(Driver.made) == 2 and len(pump.closed) == 2


def test_one_bad_lane_stops_the_others_and_reports_its_own_error(pump, tmp_path):
    bad = type('Bad', (Lane,), dict(fail_at=250))
    made, call = run(tmp_path, bad)
    with pytest.raises(ValueError, match='bad picture'):
        call()
    assert len(pump.closed) == 4


def test_cancelling_leaves_no_thread(pump, tmp_path):
    before = threading.active_count()
    asked = iter(range(10**9))
    made, call = run(tmp_path, Lane, count=40000, cancelled=lambda: next(asked) > 200)
    with pytest.raises(InterruptedError):
        call()
    assert threading.active_count() == before and len(pump.closed) == 4


@pytest.mark.parametrize('change,expected', [
    ({}, True), (dict(transform=dict(scale_x=3.01, scale_y=3.01)), True), (dict(transform=dict(rotation=8.)), True),
    (dict(effects=dict(chromaKey=dict(enabled=False, color='#00FF00'), blendMode='normal')), True), (dict(effects=dict(chromaKey=dict(enabled=True))), False),
    (dict(transform=dict(opacity=.5)), False), (dict(effects=dict(crop={'left': .1})), False), (dict(effects=dict(blendMode='screen')), False),
    (dict(envelopes=[dict(start_ms=0, end_ms=5)]), False), (dict(transform=dict(scale_x=1e-4, scale_y=1e-4)), False)])
def test_only_a_plain_transform_is_drawn_on_the_card(change, expected):
    from twobyteasr.exports.static_caption_zoom import supported
    item = SimpleNamespace(clip=dict(change), shape=(1920, 1080), layers=())
    assert supported(item, (1920, 1080)) is expected
    assert not supported(SimpleNamespace(clip=dict(change), shape=(1280, 720), layers=()), (1920, 1080))
    assert not supported(SimpleNamespace(clip=dict(change), shape=None, layers=()), (1920, 1080))


def test_a_group_never_overwrites_memory_queued_kernels_still_read():
    lane = object.__new__(lanes.IndependentLane)
    painted, zoomed, plain = (SimpleNamespace(first=n*10, last=n*10+10, paint=n < 2) for n in range(3))
    lane.windows, lane.zoomed, lane.overlays = [painted, zoomed, plain], {id(zoomed)}, []
    lane.pump = SimpleNamespace(captions=dict(spans=[(20, 23, 'a'), (25, 30, 'b')]))
    assert [lane._rewrites(i) for i in (5, 15, 25)] == [True, True, False]         # an unproved zoom may still have to be painted
    lane.painted = object.__new__(static_caption_zoom.CardLayer)
    lane.painted.cut, lane.painted.sited = zoomed, True
    assert [lane._rewrites(i) for i in (5, 15, 25)] == [True, False, False]        # pictures prepared in advance never change
    lane.painted.sited = False                                                      # its source has not told yet: each picture is compared
    assert lane._rewrites(15)
    lane.painted = SimpleNamespace(cut=zoomed)                                      # Qt had to take it
    assert lane._rewrites(15)
    lane.pump.captions['stream'] = object()
    lane._scene = 0
    assert [lane._rewrites(i) for i in (22, 24, 25)] == [False, False, True]
    lane.overlays = [object()]
    assert lane._rewrites(22)
