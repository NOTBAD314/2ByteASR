"""Half of the static caption lanes in a process of their own, for the export speed 极速 (NVENC p2) only.

Python runs one thread at a time. With p4 that does not show: every lane waits for the encoder. With p2 the encoders would take
half as many pictures again as four lanes in one process hand them. Measured 2027-01-01 on an RTX 5070 Ti with an 18 minute film at
1080p60: four lanes in one process 1,300 pictures a second, two lanes in each of two 1,750, which is all FFmpeg alone gets from that card.

The first lanes stay in the program, because the preview and the first picture come from lane 0. The later ones go to one helper
process (``_serve``), which gets the cut list, the encoder settings and where the caption pictures lie, never a picture. It writes the
same private MP4 segments, so the joiner, the sound and the checks do not know the difference.

Whatever goes wrong here, the film is made again from its first frame by one process, as before (``spec['one_process']``). A helper whose
program has ended finds its pipe closed and ends as well. TWOBYTEASR_LANE_PROCESSES=0 keeps every lane in the program.
"""
from contextvars import copy_context
from itertools import islice
import multiprocessing
import os
import pickle
import threading
import time
from types import SimpleNamespace

from .cuda_drain import DrainTimeout

SWITCH = 'TWOBYTEASR_LANE_PROCESSES'
PRESETS = ('p2',)           # 极速. Nothing slower has anything to gain
LEAST = 3                   # lanes worth a second process. Two lanes made 1,170 pictures a second in one process and 1,140 in two
STOP_SECONDS = 10.          # for a helper that was told to stop; then it is ended
TELL_SECONDS = .1
# What a lane needs to know about the film. Everything else in the plan belongs to the program.
SPEC = ('width', 'height', 'rate', 'start', 'offset', 'count', 'path', 'source_windows', 'origins', 'masks', 'color_signature',
        'own_contexts', 'kernels')


class Lost(RuntimeError):
    """The helper failed as a process. This says nothing about the film or the card."""


def enabled():
    return os.environ.get(SWITCH, '').strip() != '0'


def count(settings, lanes, pixels, pictures_bytes, free_card, free_memory):
    """Processes for this export: two when the preset gains from it and the card and the main memory hold a second one."""
    from . import export_memory, lane_budget
    if not enabled() or settings.preset not in PRESETS or not settings.encoder.endswith('_nvenc') or lanes < LEAST:
        return 1
    return 2 if (lane_budget.second_process(lanes, pixels, pictures_bytes, free_card)
                 and export_memory.second_process(lanes, pixels, free_memory)) else 1


def kept(spec, lanes):
    """How many of the lanes stay in the program."""
    alone = spec.get('processes', 1) < 2 or spec.get('one_process') or spec.get('overlays') or lanes < LEAST
    return lanes if alone else lanes - lanes//2


# ------------------------------------------------------------------ the program's side
class Helper:
    """The process with the later lanes. Nothing here blocks the caller except ``result`` and ``close``."""
    def __init__(self, work, stream, counter):
        context = multiprocessing.get_context('spawn')
        self.stop = context.Event()
        self.pipe, child = context.Pipe()
        self.process = context.Process(target=_serve, args=(child, self.stop), name='export-lanes', daemon=True)
        try:
            self.process.start()
        except BaseException:
            self.pipe.close()
            raise
        finally:
            child.close()
        self.work, self.stream, self.counter = work, stream, counter
        self.ended = threading.Event()
        self.stats = self.error = self.first = None
        self.began = time.perf_counter()
        # Two threads, because a message longer than the pipe waits until the other side reads it.
        self.threads = [threading.Thread(target=copy_context().run, args=(job,), name='export-lanes-'+name, daemon=True)
                        for name, job in (('hear', self._hear), ('tell', self._tell))]
        for thread in self.threads:
            thread.start()

    def _hear(self):
        from .export_run_log import note_export
        try:
            while self.stats is None and self.error is None:
                name, *values = self.pipe.recv()
                if name == 'frames':
                    if self.first is None:
                        self.first = time.perf_counter()-self.began
                    self.counter.add(values[0])
                elif name == 'note':
                    note_export(values[0], dict(values[1], process='helper'))
                elif name == 'done':
                    self.stats = values[0]
                elif name == 'failed':
                    self.error = _error(*values)
        except (EOFError, OSError):
            pass
        except Exception as error:      # noqa: BLE001 - a message nobody can read
            self.error = Lost(f'{type(error).__name__}: {error}')
        finally:
            self.ended.set()

    def _tell(self):
        """The work, then each caption picture once it lies on the disk."""
        try:
            self.pipe.send_bytes(self.work)
            stream, told = self.stream, 0
            while stream is not None and not self.ended.is_set():
                finished = stream.future.done()         # asked first: what it published before is among ``layers`` then
                with stream.condition:
                    layers = list(islice(stream.layers.items(), told, None))
                    if not layers and not finished:
                        stream.condition.wait(.05)
                        continue
                for index, layer in layers:
                    self.pipe.send(('layer', index, layer and dict(path=layer['path'], bounds=layer['bounds'])))
                told += len(layers)
                if finished and not layers:
                    break
            if stream is not None and not self.ended.is_set():
                failed = stream.future.cancelled() or stream.future.exception()
                self.pipe.send(('captions', bool(failed)))
        except (OSError, ValueError):       # it has ended; ``_hear`` says how
            pass

    def failed(self):
        return self.ended.is_set() and self.stats is None

    def failure(self):
        """Why there is no result. A process that ended without a word is the helper's own fault."""
        painter = self.stream and self.stream.future
        if painter and painter.done() and not painter.cancelled() and painter.exception():
            return painter.exception()          # the helper only knows that the captions stopped coming
        if self.error is not None:
            return self.error
        self.process.join(1)
        return Lost(f'the helper process ended with {self.process.exitcode}')

    def result(self, cancelled):
        while not self.ended.wait(.05):
            if cancelled and cancelled():
                raise InterruptedError('已取消画面合成')
        if self.stats is None:
            raise self.failure()
        return self.stats

    def close(self):
        """Returns once the process is gone, so that nobody writes into the folder that is removed next."""
        self.stop.set()
        self.process.join(STOP_SECONDS)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(STOP_SECONDS)
        for thread in self.threads:
            thread.join(STOP_SECONDS)
        self.pipe.close()


def _error(raw, text, marks):
    """The lanes' own error, so that a shortage is still told from a fault. One that cannot travel arrives as its words."""
    error = None
    if raw is not None:
        try:
            error = pickle.loads(raw)
        except Exception:       # noqa: BLE001 - PyAV's errors ask for more than they pack
            pass
    if not isinstance(error, Exception):
        error = RuntimeError(text)
    for name, value in marks.items():
        try:
            setattr(error, name, value)
        except AttributeError:
            pass
    return error


def run(spec, job, captions, bounds, files, near, here, cancelled, counter):
    """``here(bounds, files, cancelled)`` runs the first ``near`` lanes in the program while the helper runs the others. Returns their
    counters added up."""
    stream = captions.get('stream')
    live = stream if hasattr(stream, 'condition') else None
    sparse = {key: value for key, value in captions.items() if key != 'stream'}
    kind = None if stream is None else 'live' if live is not None else 'files'
    began = time.perf_counter()
    try:
        work = pickle.dumps(({key: spec[key] for key in SPEC if key in spec}, job.settings, sparse, kind, bounds[near:], files[near:]),
                            pickle.HIGHEST_PROTOCOL)
        helper = Helper(work, live, counter)
    except Exception as error:
        raise Lost(f'{type(error).__name__}: {error}') from error
    try:
        try:
            stats = here(bounds[:near], files[:near], lambda: helper.failed() or bool(cancelled and cancelled()))
        except InterruptedError:
            if helper.failed() and not (cancelled and cancelled()):
                raise helper.failure() from None
            raise
        alone = time.perf_counter()
        others = dict(helper.result(cancelled))
    finally:
        helper.close()
    ended = time.perf_counter()
    spec.get('left_to_qt', []).extend(others.pop('left_to_qt', ()))
    whole = ('start_seconds', 'gpu_setup_seconds', 'decoder_setup_seconds', 'append_seconds', 'independent', 'frames_seconds')
    for key, value in others.items():
        if key not in whole:
            stats[key] = stats.get(key, 0) + value
    stats.update(processes=2, frames_seconds=ended-began-stats['start_seconds'], helper_first_seconds=helper.first or 0.,
                 helper_wait_seconds=ended-alone)
    return stats


# ------------------------------------------------------------------ the helper's side
class _Counter:
    """Takes the place of ``_Progress``: pictures done, told a few times a second."""
    def __init__(self, tell):
        self.tell, self.new, self.next = tell, 0, 0.
        self.lock = threading.Lock()

    def add(self, amount=1):
        with self.lock:
            self.new += amount
            if time.monotonic() < self.next:
                return
            self.next = time.monotonic()+TELL_SECONDS
            new, self.new = self.new, 0
        self.tell('frames', new)

    def rest(self):
        with self.lock:
            new, self.new = self.new, 0
        if new:
            self.tell('frames', new)


class _Notes:
    """Takes the place of the export log: what the lanes note goes to the program's."""
    def __init__(self, tell):
        self.job, self.manifest = SimpleNamespace(export_context={}), {}
        self.note = lambda event, payload: tell('note', event, payload)


def _captions(kind, bounds):
    from concurrent.futures import Future
    from .static_caption_stream import CaptionStream, PictureFiles
    if kind == 'files':
        return PictureFiles(bounds)
    stream = CaptionStream((), 1, 0, *bounds[2:], None)     # its pictures arrive through the pipe instead of from a painter
    stream.future = Future()
    return stream


def _serve(pipe, stop):
    """The helper process: its lanes from first to last, then the end of the process without a clean-up that could fail."""
    import ctypes
    os.environ['TWOBYTEASR_PROCESS_ROLE'] = 'export-lanes'
    ctypes.windll.kernel32.SetErrorMode(0x8003)     # the program notices a crash and carries on; no window about it
    lock, halt = threading.Lock(), threading.Event()

    def tell(*message):
        try:
            with lock:
                pipe.send(message)
        except (OSError, ValueError):               # the program is gone
            halt.set()
    try:
        spec, settings, captions, kind, bounds, files = pickle.loads(pipe.recv_bytes())
        stream = _captions(kind, captions['bounds']) if kind else None
        if stream is not None:
            captions['stream'] = stream
        threading.Thread(target=_listen, args=(pipe, stop, halt, stream), name='export-lanes-listen', daemon=True).start()
        from . import export_run_log, static_caption_lanes
        export_run_log._CURRENT.set(_Notes(tell))
        counter = _Counter(tell)
        spec.update(sparse=captions, left_to_qt=[])
        job = SimpleNamespace(settings=settings, completion_metadata={}, export_context={})
        stats = static_caption_lanes.lanes_here(spec, job, captions, bounds, files, cancelled=halt.is_set, counter=counter)
        counter.rest()
        tell('done', dict(stats, left_to_qt=spec['left_to_qt']))
    except EOFError:
        pass
    except BaseException as error:      # noqa: BLE001 - the program decides what it means
        tell('failed', *_packed(error))
    finally:
        pipe.close()
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        kernel.TerminateProcess(kernel.GetCurrentProcess(), 0)


def _packed(error):
    text = f'{type(error).__name__}: {error}'
    if isinstance(error, DrainTimeout):         # what hangs here ends with this process
        error = Lost(text)
    marks = {name: getattr(error, name) for name in ('while_opening', 'errno', 'evidence', 'log') if getattr(error, name, None) is not None}
    try:
        pickle.dumps(marks)
    except Exception:       # noqa: BLE001
        marks = {}
    try:
        raw = pickle.dumps(error)
    except Exception:       # noqa: BLE001
        raw = None
    return raw, text[:2000], marks


def _listen(pipe, stop, halt, stream):
    """Caption pictures, the wish to stop, and the end of the program."""
    try:
        while not halt.is_set():
            if stop.is_set():
                break
            if not pipe.poll(.1):
                continue
            name, *values = pipe.recv()
            if name == 'layer':
                stream.publish(*values)
            elif name == 'captions':
                if values[0]:
                    stream.future.set_exception(RuntimeError('caption preparation failed'))
                else:
                    stream.future.set_result(None)
    except (EOFError, OSError, ValueError):
        pass
    halt.set()
