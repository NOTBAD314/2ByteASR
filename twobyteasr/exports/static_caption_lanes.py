"""Static caption lanes that never wait for one another. TWOBYTEASR_STATIC_LANES=0 goes back to the shared loop.

``cuda_effect_route.pump_frames`` composes every lane on one thread, one frame each in turn, and opens the source
again at each cut that jumps more than a second. One lane that waits for a cut, a painted picture or a caption
therefore stops the others. Here every lane has

- its own CUDA context, because the driver lets only one thread at a time into a context, also for NVDEC and NVENC;
- its own composing thread, which queues up to GROUP pictures on the card and waits for them once;
- two readers that keep one NVDEC session each and take the cuts in turn, so the next cut is decoded in advance;
- a clip that is only moved, scaled or turned drawn on the card, once ``static_caption_zoom`` has proved on this
  computer that QPainter would give the same bytes. Any other picture change is still painted by Qt.

Kernels, frame clock, captions, NVENC settings and the private MP4 segments are those of ``StaticLane``. A lane that
fails is tried again with one lane fewer, and at last by the shared loop (``parallel_video_export``).
"""
from bisect import bisect_right
from contextvars import copy_context
from fractions import Fraction
from functools import partial
import os
from queue import Empty, Full, Queue
import threading
import time
from types import SimpleNamespace

from . import cuda_drain, static_caption_zoom
from .cuda_effect_route import Pump, _append, _Progress, _video_stream, seek_points
from .export_resources import let_go
from .static_caption_cuda import StaticLane

SWITCH = 'TWOBYTEASR_STATIC_LANES'
CONTEXTS = 'TWOBYTEASR_LANE_CONTEXTS'       # 0: all lanes in the primary context
READERS = 2         # decoding sessions per lane
AHEAD = 6           # pictures kept ready for each run of cuts
GROUP = 4           # pictures queued on the card per wait
PAINTED = 2         # a picture painted by Qt takes a lane about as long as this many ordinary ones


def enabled():
    return os.environ.get(SWITCH, '').strip() != '0'


def _zoom_cuts(windows, size):
    if not static_caption_zoom.enabled():
        return frozenset()
    return {id(cut) for cut in windows if getattr(cut, 'paint', False) and static_caption_zoom.supported(cut, size)}


def left_to_qt(spec):
    """The cuts Qt has to paint. A zoom that fails its proof on this computer joins them later (``spec['left_to_qt']``)."""
    changed = [cut for cut in spec.get('source_windows') or () if getattr(cut, 'paint', False)]
    zoomed = _zoom_cuts(changed, (spec['width'], spec['height'])) if changed and enabled() else ()
    return [cut for cut in changed if id(cut) not in zoomed]


def partitions(spec, lanes):
    """Consecutive frame ranges that take each lane about as long. A picture Qt has to paint counts as PAINTED ordinary ones."""
    count = spec['count']
    even = [(k*count//lanes, (k+1)*count//lanes) for k in range(lanes)]
    if lanes < 2 or not enabled() or spec.get('shared_loop'):
        return even
    slow = [(cut.first, cut.last) for cut in left_to_qt(spec)]
    if not slow:
        return even
    total = count+sum(last-first for first, last in slow)*(PAINTED-1)

    def frame_at(work):
        for first, last in slow:            # in order: walk to where this much work is done
            if work <= first:
                return work
            if work <= first+(last-first)*PAINTED:
                return first+(work-first)//PAINTED
            work -= (last-first)*(PAINTED-1)
        return work
    edges = [0, *(frame_at(k*total//lanes) for k in range(1, lanes)), count]
    return list(zip(edges, edges[1:])) if all(a < b for a, b in zip(edges, edges[1:])) else even


class Run:
    """Cuts one forward read can serve, limited to one lane's frames."""
    def __init__(self, path):
        self.path, self.parts, self.pictures = path, [], Queue(maxsize=AHEAD)


def runs_of(windows, first, last, direct):
    """Read on through a forward gap of at most one second of the same source, as ``StaticLane`` does."""
    runs, stamp = [], None
    for cut in windows:
        low, high = max(first, cut.first), min(last, cut.last)
        if low >= high or not direct(cut):
            continue
        begin = cut.stamp(low)
        if not runs or runs[-1].path != cut.path or not 0 <= begin-stamp <= 1:
            runs.append(Run(cut.path))
        runs[-1].parts.append((low, high, cut))
        stamp = cut.stamp(high-1)
    return runs


class Reader:
    """One NVDEC session per source, from a lane's first cut to its last."""
    def __init__(self, runs, halted, driver):
        self.runs, self.halted, self.driver = runs, halted, driver
        self.open = {}
        self.first = threading.Event()
        self.stop = threading.Event()
        self.error = None
        self.opened = self.seeks = 0
        self.thread = threading.Thread(target=self._work, name='static-lane-read', daemon=True)
        self.thread.start()

    def _session(self, path):
        if path not in self.open:
            import av
            from av.codec.hwaccel import HWAccel
            if len(self.open) > 1:      # the first stays: NVENC learns the frame context's place from it
                self.open.pop(list(self.open)[-1])[0].close()
            box = av.open(path, timeout=(4., 4.), hwaccel=HWAccel('cuda', allow_software_fallback=False, is_hw_owned=True,
                                                                  options=dict(primary_ctx='0', current_ctx='1')))
            stream = box.streams.video[0]
            stream.codec_context.thread_count = 1
            stream.codec_context.thread_type = 'SLICE'
            self.open[path] = box, stream, Fraction(box.start_time or 0, 1_000_000)
            self.driver.watch(stream.codec_context)
            self.opened += 1
        return self.open[path]

    def _put(self, run, frame):
        while not (self.stop.is_set() or self.halted()):
            try:
                return run.pictures.put(frame, timeout=.1)
            except Full:
                continue
        raise InterruptedError('render cancelled')

    def _work(self):
        try:
            with self.driver.current():
                for run in self.runs:
                    self._serve(run)
        except BaseException as error:      # noqa: BLE001 - raised again by the composing thread
            self.error = error
            let_go(error)           # what it was reading keeps the decoder
            self.first.set()

    def _serve(self, run):
        box, stream, origin = self._session(run.path)

        def wanted():
            for low, high, cut in run.parts:
                for index in range(low, high):
                    tick = (cut.stamp(index)+origin)/stream.time_base
                    if tick.denominator != 1:
                        raise ValueError('a picture time between two ticks of the source')
                    yield tick.numerator
        ask = wanted()
        want = next(ask)
        for point in seek_points(want, int(origin/stream.time_base), stream.time_base):
            box.seek(point, stream=stream, backward=True)
            self.seeks += 1
            if self._read(run, box, stream, want, ask):
                return
        raise ValueError('unexpected NVDEC frame or presentation time')

    def _read(self, run, box, stream, want, ask):
        """False when the first picture already lies behind the wanted one: the seek has to go further back."""
        served = False
        for packet in box.demux(stream):
            if self.stop.is_set() or self.halted():
                raise InterruptedError('render cancelled')
            # Before the wanted picture only reference pictures matter: the others are neither shown nor used.
            stream.codec_context.skip_frame = 'NONREF' if packet.pts is not None and packet.pts < want else 'DEFAULT'
            for frame in packet.decode():
                self.first.set()
                while frame.pts == want:
                    self._put(run, frame)
                    served, want = True, next(ask, None)
                if want is None:
                    return True
                if frame.pts > want:
                    if not served:
                        return False
                    raise ValueError('unexpected NVDEC frame or presentation time')
        raise ValueError('the source ended before the wanted picture')

    def close(self):
        self.stop.set()
        self.thread.join(cuda_drain.STOP_SECONDS)
        if self.thread.is_alive():
            cuda_drain.defer_release([self.thread], self._release)
            raise cuda_drain.DrainTimeout('显卡解码线程')
        self._release()

    def _release(self):
        for run in self.runs:
            while not run.pictures.empty():
                run.pictures.get_nowait()
        boxes = [box for box, *_ in self.open.values()]
        self.open.clear()
        self.runs, self.error = [], None
        for box in boxes:
            box.close()


class OwnLoop:
    """A lane that composes on a thread of its own. ``effect_lanes`` uses it as well."""
    def _rewrites(self, index):
        """Whether this frame overwrites memory that queued kernels may still read."""
        return False

    def compose(self, halted, dump):
        pushed = False
        cpu = time.thread_time()
        try:
            self.pump.driver.push()         # the CUDA context is per thread
            pushed = True
            while self.next < self.last:
                if halted():
                    raise InterruptedError('已取消画面合成')
                group, sources = [], []     # the decoded pictures stay referenced until their kernels are done
                while self.next < self.last and len(group) < GROUP and not (group and self._rewrites(self.next)):
                    self.submit_next()
                    group.append(self.pending)
                    sources.append(self.prepared)
                began = time.perf_counter()
                self.pump.driver.synchronize(self.stream)
                self.pending = None
                self.stats['card_wait'] = self.stats.get('card_wait', 0.)+time.perf_counter()-began
                for item in group:
                    if dump is not None:
                        dump(item[0], self, item[1])
                    self.hand_over(item, halted)
        except BaseException as error:      # noqa: BLE001 - raised by pump_frames
            self.failure.append(error)
        finally:
            self.stats['compose_cpu'] = time.thread_time()-cpu
            if pushed:
                try:
                    self.pump.driver.pop()
                except BaseException as error:      # preserve any earlier composition failure
                    self.failure.append(error)


class IndependentLane(OwnLoop, StaticLane):
    readers = ()
    zoomed = frozenset()
    proof = None

    def _direct(self, cut):
        return not getattr(cut, 'black', False) and (not getattr(cut, 'paint', False) or id(cut) in self.zoomed)

    def open_decoder(self, halted):
        try:
            self.halted = halted
            self.windows = self.pump.spec['source_windows']
            size = self.pump.spec['width'], self.pump.spec['height']
            self.zoomed = _zoom_cuts(self.windows, size)
            self.runs = runs_of(self.windows, self.first, self.last, self._direct)
            if not self.runs:           # NVENC needs a frame context even when a lane has no direct picture
                cut = next(c for c in self.windows if self._direct(c))
                self.runs = runs_of([cut], cut.first, cut.first+1, self._direct)
            self.position, self.until = -1, -1
            self.readers = []       # one that started is closed also when the next does not
            for i in range(min(READERS, len(self.runs))):
                self.readers.append(Reader(self.runs[i::READERS], halted, self.pump.driver))
            head = self.readers[0]
            while not head.first.wait(.2):
                if halted():
                    raise InterruptedError('render cancelled')
            if head.error:
                raise head.error
            stream = next(iter(head.open.values()))[1]
            self.decoder = SimpleNamespace(stream=stream, close=lambda: None)       # the readers own the session
        except BaseException as error:      # noqa: BLE001 - raised by pump_frames
            self.failure.append(error)

    def _decoded_surface(self, window, index):
        if index >= self.until:
            self.position += 1
            self.until = self.runs[self.position].parts[-1][1]
        reader = self.readers[self.position % READERS]
        while True:
            try:
                frame = self.runs[self.position].pictures.get(timeout=.2)
                break
            except Empty:
                if reader.error:
                    raise reader.error
                if self.halted():
                    raise InterruptedError('render cancelled') from None
        w, h = self.pump.spec['width'], self.pump.spec['height']
        if frame.is_corrupt:
            raise RuntimeError('NVDEC returned a damaged picture')      # may be chance, unlike what follows
        if frame.format.name != 'cuda' or (frame.width, frame.height) != (w, h) or len(frame.planes) != 2:
            raise ValueError('unexpected NVDEC frame or presentation time')
        self.prepared = frame
        if getattr(window, 'paint', False):
            self._transform(window, index, frame)
        y, uv = frame.planes
        if y.line_size != uv.line_size or y.line_size < w:
            raise ValueError('unexpected NV12 stride')
        return y.buffer_ptr, uv.buffer_ptr, y.line_size

    def _transform(self, window, index, frame):
        """The card draws this cut when it has proved to draw what QPainter would; otherwise Qt does, this cut only."""
        layer = self.painted
        if layer is None:
            layer = self.painted = static_caption_zoom.CardLayer(self, window)
        if isinstance(layer, static_caption_zoom.CardLayer):
            layer.show(frame)
            if layer.proved(self.proof, index):
                self.stats['card_transform_frames'] = self.stats.get('card_transform_frames', 0)+1
                return
            from .export_run_log import note_export
            from .static_caption_raster import PaintedLayer
            note_export('static_zoom_left_to_qt', dict(first=window.first, last=window.last, siting=self.proof.sitings.get(window.path)))
            self.pump.spec.get('left_to_qt', []).append((max(window.first, self.first), min(window.last, self.last)))
            layer.close()
            self.painted = None
            self.painted = PaintedLayer(self, window)

    def _rewrites(self, index):
        """Whether this frame overwrites memory that queued kernels may still read: a painted picture, a shape or a new caption."""
        window = self._window(index)
        if self.overlays:
            return True
        if getattr(window, 'paint', False):
            layer = self.painted        # until a zoom is proved, Qt may still have to paint it
            if (id(window) not in self.zoomed or layer is None or layer.cut is not window
                    or not isinstance(layer, static_caption_zoom.CardLayer) or not layer.sited):
                return True
        if self.pump.captions.get('stream') is None:
            return False
        spans = self.pump.captions['spans']
        position = bisect_right(spans, index, key=lambda span: span[0])-1
        return position >= 0 and index < spans[position][1] and position != getattr(self, '_scene', None)

    def close(self):
        from contextlib import ExitStack
        self.stats.update(decoder_opens=sum(r.opened for r in self.readers), decoder_seeks=sum(r.seeks for r in self.readers))
        readers, self.readers = self.readers, ()
        with self.pump.driver.current(), ExitStack() as steps:
            steps.callback(super().close)
            for reader in readers:
                steps.callback(reader.close)
            if self.stream and self.calls is not None:
                steps.callback(self.pump.driver.synchronize, self.stream)
            self.prepared, self.runs = None, []


class Pumps:
    """The device state of every lane, in the lane's own context, for ``cuda_drain`` to close as one."""
    def __init__(self, spec, captions, own):
        self.spec, self.captions, self.own = spec, captions, own
        self.made, self.lock = [], threading.Lock()
        self.driver = SimpleNamespace(push=lambda: None, pop=lambda: None)      # nothing is current between two steps

    def pump(self, driver, first, last):
        """The device state of the lane for these frames; only its captions are uploaded."""
        captions = dict(self.captions, spans=[span for span in self.captions['spans'] if span[0] < last and span[1] > first])
        return Pump(self.spec, captions, None, driver=driver)

    def lane(self, lane_type, first, last):
        own = self.open(first, last)
        with own.driver.current():
            lane = lane_type(own, first, last)
        lane.proof = static_caption_zoom.Proof(own)
        return lane

    def open(self, first, last):
        from .cuda_driver import Driver
        driver = Driver.own() if self.own else Driver.shared()
        try:
            pump = self.pump(driver, first, last)
        except BaseException:
            driver.close()
            raise
        driver.pop()                # ``Pump`` left it current on this thread
        with self.lock:
            self.made.append(pump)
        return pump

    @staticmethod
    def _end(driver):
        if not driver.close():
            from .export_run_log import note_export
            note_export('card_context_left', dict(devices=len(driver.devices)))

    def close(self):
        from contextlib import ExitStack
        made, self.made = self.made, []
        with ExitStack() as steps:
            for pump in made:
                steps.callback(self._end, pump.driver)
                steps.callback(pump.close)
                steps.callback(pump.driver.push)


def _while_opening(error):
    """PyAV passes on the code of a session that did not open, not FFmpeg's words. A lane that never got a picture out says it instead."""
    try:
        error.while_opening = True
    except AttributeError:
        pass
    return error


def pump_frames(spec, job, captions, sink, folder, lanes=1, cancelled=None, progress=None, dump=None, *,
                lane_type=IndependentLane, segment_files=None):
    """``cuda_effect_route.pump_frames`` for private MP4 segments, one composing thread per lane."""
    if segment_files is None or len(segment_files) != lanes or any(path.suffix != '.mp4' for path in segment_files):
        raise ValueError('one private MP4 per lane required')
    if not issubclass(lane_type, IndependentLane):
        lane_type = IndependentLane
    from . import lane_process
    bounds = partitions(spec, lanes)

    def here(bounds, files, cancelled, counter=None):
        return lanes_here(spec, job, captions, bounds, files, lane_type, cancelled=cancelled, progress=progress, counter=counter, dump=dump)
    near = lane_process.kept(spec, lanes)
    if near < lanes:
        counter = _Progress(spec['count'], progress, static=True)
        try:
            return lane_process.run(spec, job, captions, bounds, segment_files, near, partial(here, counter=counter), cancelled, counter)
        except lane_process.Lost as lost:
            from .export_run_log import note_export
            note_export('export_helper_lost', dict(error=str(lost)[:500]))
            let_go(lost)
            spec.get('left_to_qt', []).clear()
            if cancelled and cancelled():
                raise InterruptedError('已取消画面合成') from None
        finally:
            spec['one_process'] = True      # whoever asks again had a failure, and one process needs less of everything
    return here(bounds, segment_files, cancelled)


def lanes_here(spec, job, captions, bounds, files, lane_type=IndependentLane, *, cancelled=None, progress=None, counter=None, dump=None):
    """These lanes in this process, each to its own file."""
    pumps = Pumps(dict(spec, kernels=(*spec['kernels'], *static_caption_zoom.CardLayer.KERNELS)), captions, own_contexts(spec, len(bounds)))
    return run_lanes(pumps, job, bounds, files, lane_type, cancelled=cancelled, progress=progress, counter=counter, dump=dump)


def own_contexts(spec, lanes):
    return bool(lanes > 1 and spec.get('own_contexts', True) and os.environ.get(CONTEXTS, '').strip() != '0')


def run_lanes(pump, job, bounds, files, lane_type, *, sink=None, cancelled=None, progress=None, counter=None, dump=None):
    """Every lane from its first frame to its last. ``files`` names what each one writes. The first may be None: its packets go straight
    to ``sink`` (a writable file), and those of the later lanes, kept in NUT files meanwhile, follow in order."""
    from contextlib import ExitStack
    stop = threading.Event()

    def halted():
        return stop.is_set() or bool(cancelled and cancelled())
    began = time.perf_counter()
    spec, lanes = pump.spec, len(bounds)
    runs, stats = [], {}
    mux = stream = retained = drain_error = None
    outputs = ExitStack()
    try:
        def prepare(lane):
            try:
                with lane.pump.driver.current():
                    lane.open_decoder(halted)
                    if hasattr(lane_type, 'prepare_assets'):
                        lane_type.prepare_assets(lane.pump, halted)
            except BaseException as error:      # noqa: BLE001 - raised below
                lane.failure.append(error)
        for first, last in bounds:
            try:
                runs.append(pump.lane(lane_type, first, last))
            except BaseException as error:
                raise _while_opening(error)
        ready = time.perf_counter()
        openers = [threading.Thread(target=prepare, args=(lane,), daemon=True) for lane in runs]
        with cuda_drain.running_threads(openers, stop):
            pass
        for lane in runs:
            if lane.failure:
                raise _while_opening(lane.failure[0])
        if files[0] is None:
            import av
            mux = outputs.enter_context(av.open(sink, 'w', format='nut'))
            stream = _video_stream(mux, job, spec)
        started = time.perf_counter()
        counter = counter or _Progress(spec['count'], progress, static=files[0] is not None)
        finished = False
        try:
            for lane, part in zip(runs, files):
                lane.start_encoder(job, None if part else (mux, stream), part, halted, counter)
            workers = [threading.Thread(target=copy_context().run, args=(lane.compose, halted, dump), name='static-lane-compose', daemon=True)
                       for lane in runs]
            with cuda_drain.running_threads(workers, stop):
                while any(worker.is_alive() for worker in workers):
                    for worker in workers:
                        worker.join(cuda_drain.POLL_SECONDS)
                    if any(lane.failure for lane in runs):
                        stop.set()
            finished = not any(lane.failure for lane in runs)
        finally:
            if not finished:
                stop.set()
            try:
                cuda_drain.finish_encoders(runs, halted, stop)
            except BaseException as error:
                stop.set()
                if any(lane.worker and lane.worker.is_alive() for lane in runs):
                    retained, drain_error = outputs.pop_all(), error
                raise
        failures = [lane.failure[0] for lane in runs if lane.failure]
        if failures:
            error = next((e for e in failures if not isinstance(e, InterruptedError)), failures[0])
            if any(lane.failure and lane.failure[0] is error and not lane.stats.get('encode_seconds') for lane in runs):
                _while_opening(error)
            raise error
        if cancelled and cancelled():
            raise InterruptedError('已取消画面合成')
        ended = time.perf_counter()
        if mux is not None:
            for lane, part in zip(runs[1:], files[1:]):
                _append(mux, stream, part, lane, halted)
                part.unlink(missing_ok=True)        # the finished film grows by as much
        outputs.close()
        stats.update(lanes=lanes, independent=1, contexts=lanes if pump.own else 1, start_seconds=started-began, gpu_setup_seconds=ready-began,
                     decoder_setup_seconds=started-ready, frames_seconds=ended-started, append_seconds=time.perf_counter()-ended)
        return stats
    except BaseException as error:
        let_go(error)
        raise
    finally:
        stop.set()
        failures = mux = stream = None
        for lane in runs:           # a stored traceback would keep packets, and with them the encoder and its pictures
            if not (lane.worker and lane.worker.is_alive()):
                let_go(*lane.failure)
        if drain_error is not None:
            reclaimer = cuda_drain.retain_until_idle(pump, runs, retained)
            if isinstance(drain_error, cuda_drain.DrainTimeout):
                drain_error.reclaimer = reclaimer
        else:
            cuda_drain.release(pump, runs, outputs)
            for lane in runs:
                for key, value in lane.stats.items():
                    stats[key] = stats.get(key, 0.)+value
