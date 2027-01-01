"""Animated captions of a playing film, drawn in a process of their own (2026-12-09).

One frame of a letter-by-letter motion costs about 3 ms of Qt painting. On a thread of the app the same
frame took 11-80 ms: every one of its few hundred Qt calls gives the interpreter lock away and waits for
the GUI thread to hand it back, and the GUI thread waits just as often for the caption thread. Here the
app only says which captions are on screen and what time it is. This process runs the same painter
(``caption_scene.SceneRasterizer``), keeps the time itself from then on, and leaves every finished frame
in a file mpv reads.

Everything that happens once per frame goes through a small shared "board" and one semaphore each way.
Captions themselves (some 200 KB each) travel through a pipe, once, before they are needed.

Captions drawn by a web page, captions that follow a parent and captions being dragged are still drawn
by the app (``CaptionScene``), and so is everything while there is no process (starting, failed, Mac).
"""
from __future__ import annotations

from collections import OrderedDict, deque
from dataclasses import dataclass, replace
import os
from pathlib import Path
import queue
import sys
import threading
import time
import uuid

SLOTS = 4                       # files a frame can be in: drawn, on its way to mpv, and two to spare
MAX_PIXELS = 1_260_000          # slot capacity, including for a cropped native 4K overlay
HOLD_S = .25                    # how far a motion goes on without hearing from the GUI thread
FRAME_S = 1/60
MAX_LEAD_S = .06
STUCK_S = 2.                    # a file mpv never answered for is used again
KEPT = 48                       # captions the process remembers
START_TIMEOUT_S = 25.
RETRY_AFTER_S = 20.
MAX_FAILURES = 3

_HEAD, _RING, _RECORD, _RECORDS = 8, 16, 12, 8
_BUSY = _HEAD
_FIRST = _HEAD + _RING
_CELLS = _FIRST + _RECORD*_RECORDS


@dataclass(frozen=True)
class MotionFrame:
    """One finished frame: where its pixels are and which media time it shows."""
    scene: int
    slot: int                   # -1: the painter failed, the text is in the pipe
    ms: float
    started: float              # perf_counter, the same clock in both processes
    ready: float
    x: int
    y: int
    width: int
    height: int
    alpha_nonzero: int
    raster_ms: float


class Board:
    """The numbers both processes look at: scene, time and speed one way, finished frames the other."""

    def __init__(self, memory):
        import numpy as np
        self.memory = memory
        self.cells = np.ndarray((_CELLS,), np.float64, buffer=memory.buf)

    def clear(self):
        self.cells[:] = 0

    def set_time(self, scene, ms, at, rate):
        cells = self.cells
        cells[0] += 1           # odd while the four values do not belong together
        cells[1:5] = scene, ms, at, rate
        cells[0] += 1

    def time(self):
        while True:
            before = self.cells[0]
            values = self.cells[1:5].tolist()
            if before % 2 == 0 and self.cells[0] == before:
                return int(values[0]), *values[1:]

    @property
    def lead(self):
        return float(self.cells[5])

    @lead.setter
    def lead(self, seconds):
        self.cells[5] = max(0., min(MAX_LEAD_S, seconds))

    def put(self, frame):
        count = int(self.cells[6])
        start = _FIRST + (count % _RECORDS)*_RECORD
        self.cells[start:start+11] = (frame.scene, frame.slot, frame.ms, frame.started, frame.ready, frame.x, frame.y,
                                      frame.width, frame.height, frame.alpha_nonzero, frame.raster_ms)
        self.cells[6] = count + 1

    def get(self, count):
        start = _FIRST + (count % _RECORDS)*_RECORD
        row = self.cells[start:start+11].tolist()
        return MotionFrame(int(row[0]), int(row[1]), *row[2:5], *(int(v) for v in row[5:10]), row[10])

    def busy_since(self, slot):
        return float(self.cells[_BUSY + slot])

    def set_busy(self, slot, at):
        self.cells[_BUSY + slot] = at

    def close(self):
        self.cells = None
        try:
            self.memory.close()
        except BufferError:
            pass                # a last reader still looks at it; the memory goes with that reader


def due(anchor, lead, now, fps, window):
    """The frame to draw at ``now`` and the seconds until the next one is due.

    ``anchor``: media ms, the perf_counter time it was true, and the speed. The frame is the one on
    screen ``lead`` seconds from now, on the project's frame grid, never outside the captions' ``window``.
    """
    ms, at, rate = anchor
    ahead = max(0., min(HOLD_S, now + lead - at))
    start, end = window
    position = max(start, min(end, ms + ahead*1000*rate))
    frame = int(position*fps/1000 + 1e-4)
    following = ((frame+1)*1000/fps - position)/1000/max(.05, rate)
    return frame, following


class _Painter:
    """Inside the process: the scene on screen, the captions known, the files frames are left in."""

    def __init__(self, board, ready, pipe):
        from .caption_scene import SceneRasterizer
        self.board, self.ready, self.pipe = board, ready, pipe
        self.rasterizer = SceneRasterizer()
        self.snapshots = {}
        self.files, self.folder = [], None
        self.scene = None
        self.last = None            # the frame number drawn last in this scene
        self.began = 0.
        self.waiting = deque()      # captions to draw once before they are on screen

    # -- messages ---------------------------------------------------------------------------------
    def keep(self, key, snapshot):
        self.snapshots[key] = snapshot
        if (os.environ.get("TWOBYTEASR_NATIVE_CAPTION_FX") == "1"
                and getattr(snapshot, "word_animation", None)):
            from .native_caption_fx import prepare_playback_caption
            prepare_playback_caption(snapshot, key)

    def forget(self, keys):
        for key in keys:
            self.snapshots.pop(key, None)

    def open(self, folder, names):
        import mmap
        self.release()
        Path(folder).mkdir(parents=True, exist_ok=True)
        for name in names:
            path = Path(folder)/name
            # Short-lived: Windows keeps such a file in memory instead of writing every frame to the disk.
            handle = os.open(path, os.O_RDWR | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_BINARY', 0)
                             | getattr(os, 'O_SHORT_LIVED', 0))
            try:
                os.ftruncate(handle, MAX_PIXELS*4)
                self.files.append((path, mmap.mmap(handle, MAX_PIXELS*4)))
            finally:
                os.close(handle)
        self.folder = folder

    def release(self, *_):
        files, self.files, self.folder = self.files, [], None
        for path, pixels in files:
            pixels.close()
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass                # the overlay session removes it with its folder

    def show(self, scene, items, size, stacking, fps, window):
        self.scene = scene, self._captions(items), size, stacking, float(fps), window
        self.last = None

    def warm(self, items, times, size, stacking):
        self.waiting.append((self._captions(items), times, size, stacking))
        while len(self.waiting) > 12:
            self.waiting.popleft()

    def _captions(self, items):
        return tuple((cue_id, replace(light, snapshot=self.snapshots[key])) for cue_id, light, key in items)

    # -- drawing ----------------------------------------------------------------------------------
    def step(self):
        """Draw what is due. Returns the seconds until there is something to do again, None when idle."""
        scene, *anchor = self.board.time()
        if self.scene is None or scene != self.scene[0]:
            return 0. if self._warm_one() else None
        _, captions, size, stacking, fps, window = self.scene
        now = time.perf_counter()
        frame, following = due(anchor, self.board.lead, now, fps, window)
        if self.last is not None and frame <= self.last:
            if following > .006 and self._warm_one():
                return 0.
            return max(.001, min(following, .05))
        if (early := self.began + FRAME_S*.9 - now) > 0:
            return early            # 120 fps material or fast playback: no more than the screen shows
        slot = next((i for i in range(len(self.files)) if now - self.board.busy_since(i) > STUCK_S), None)
        if slot is None:
            return .003
        self.began, self.last = now, frame
        self._draw(slot, scene, captions, frame*1000/fps, size, stacking, now)
        return 0.

    def _draw(self, slot, scene, captions, ms, size, stacking, started):
        try:
            x, y, width, height, count = self._paint(self.files[slot][1], captions, ms, size, stacking)
        except Exception as error:  # noqa: BLE001 - the app draws this scene itself and says what is wrong
            self.scene = None
            self.pipe.send(f'{type(error).__name__}: {error}'[:1500])
            slot, x, y, width, height, count = -1, 0, 0, 0, 0, 0
        ready = time.perf_counter()
        if slot >= 0:
            self.board.set_busy(slot, ready)
        self.board.put(MotionFrame(scene, slot, ms, started, ready, x, y, width, height, count, (ready-started)*1000))
        self.ready.release()

    def _paint(self, pixels, captions, ms, size, stacking):
        import numpy as np
        from .alpha_geometry import alpha_metrics
        image, rows = self.rasterizer.frame(captions, ms, *size, measure_cue_geometry=False, stacking_enabled=stacking)
        wrong = next((row for row in rows if row['status'] != 'rendered'), None)
        if wrong is not None:
            raise RuntimeError(wrong.get('error') or wrong['status'])
        region = getattr(image, "_caption_fx_region", None)
        if size[0]*size[1] > MAX_PIXELS and region is None:
            raise ValueError("native viewport unavailable, retry on the application worker")
        if region is not None:
            from .native_caption_fx import cropped_alpha
            bounds, count = cropped_alpha(image, region)
        else:
            bounds, count = alpha_metrics(image)
        x, y, width, height = bounds or (0, 0, 1, 1)
        if width*height > MAX_PIXELS or width*height*4 > len(pixels):
            # The application worker handles large overlays without this slot.
            raise ValueError("caption region exceeds the shared frame slot")
        view = np.ndarray((image.height(), image.width(), 4), np.uint8, buffer=image.constBits(),
                          strides=(image.bytesPerLine(), 4, 1))
        np.ndarray((height, width, 4), np.uint8, buffer=pixels)[...] = view[y:y+height, x:x+width]
        return x, y, width, height, count

    def _warm_one(self):
        """The first drawing of a caption builds its glyph tiles: 15-20 ms that must not fall on its first frame."""
        if not self.waiting:
            return False
        captions, times, size, stacking = self.waiting.popleft()
        try:
            self.rasterizer.frame(captions, times[0], *size, measure_cue_geometry=False, stacking_enabled=stacking)
        except Exception:  # noqa: BLE001 - reported when the caption is shown
            return True
        if times[1:]:
            self.waiting.appendleft((captions, times[1:], size, stacking))
        return True


def _get_ready():
    """Load what the first caption needs: the modules, and Qt's list of system fonts (some 200 ms)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QFont, QPainterPath
    from ..caption_style import caption_keyframes, collision_layout, visual_snapshot, word_animation  # noqa: F401
    from ..design.font_warmup import SAMPLE
    from . import (advanced_live_renderer, alpha_geometry, caption_playback_cache, caption_pose,  # noqa: F401
                   letter_motion_live, studio_live_canvas)  # noqa: F401
    QPainterPath().addText(QPointF(0, 40), QFont(), SAMPLE)


def _serve(pipe, memory_name, wake, ready):
    """The process: draw frames as they fall due until the app goes away."""
    from multiprocessing import parent_process
    from multiprocessing.shared_memory import SharedMemory
    board = painter = None
    try:
        from PySide6.QtGui import QGuiApplication
        app = QGuiApplication(['caption-motion'])
        from ..design.font_warmup import register_bundled_fonts
        register_bundled_fonts()
        _get_ready()
        board = Board(SharedMemory(name=memory_name))
        painter = _Painter(board, ready, pipe)
        fine = _FineTimer()
        pipe.send('')
        heard = time.monotonic()
        while True:
            wait = painter.step()
            fine.set(wait is not None)
            if wait is None or wait > 0:
                if wake.acquire(True, .5 if wait is None else wait):
                    while wake.acquire(False):
                        pass
            while pipe.poll():
                name, *values = pipe.recv()
                if name == 'close':
                    return
                getattr(painter, name)(*values)
            if time.monotonic() - heard > .5:
                heard = time.monotonic()
                app.processEvents()     # Windows asks every process with a window for an answer
                if not parent_process().is_alive():
                    return
    except (EOFError, BrokenPipeError):
        pass
    except Exception as error:  # noqa: BLE001 - the app draws the captions itself
        try:
            pipe.send(f'{type(error).__name__}: {error}'[:1500])
        except OSError:
            pass
    finally:
        if painter is not None:
            painter.release()
        if board is not None:
            board.close()


class _FineTimer:
    """Waits of a few milliseconds instead of 15.6, only while something moves."""

    def __init__(self):
        self.on = False

    def set(self, on):
        if on != self.on and sys.platform == 'win32':
            import ctypes
            (ctypes.windll.winmm.timeBeginPeriod if on else ctypes.windll.winmm.timeEndPeriod)(1)
            self.on = on


class CaptionMotionSession:
    """The app's side. Every method returns at once; two threads talk to the process.

    An ``owner`` (CaptionScene) gets ``motion_frame(frame)`` on the reading thread and returns whether it
    passed the file on to mpv; it then calls ``free``. ``motion_failed(scene, error)`` hands a scene back.
    """

    def __init__(self):
        self.lock = threading.RLock()
        self.state = 'off'          # off, starting, ready, failed
        self.error = ''
        self.failures = 0
        self.failed_at = 0.
        self.closed = False
        self.process = self.board = self.wake = None
        self.outbox = None
        self.owner = self.folder = None
        self.paths = ()
        self.scene = self._count = self.first = 0   # first: the first scene whose frames are in ``paths``
        self.known = OrderedDict()  # captions the process has, oldest first
        self.warmed = OrderedDict()
        self.frames = 0

    # -- life of the process ----------------------------------------------------------------------
    def ready(self):
        """True when the process can draw now; otherwise makes sure it is being started."""
        if self.state == 'ready':
            return True
        if self.closed or self.state == 'starting' or self.failures >= MAX_FAILURES or not enabled():
            return False
        if self.state == 'failed' and time.monotonic() - self.failed_at < RETRY_AFTER_S:
            return False
        self.state = 'starting'
        threading.Thread(target=self._run, name='caption-motion', daemon=True).start()
        return False

    def wait(self, seconds=START_TIMEOUT_S):
        """Tests and benchmarks: start now and wait for the answer."""
        end = time.monotonic() + seconds
        while not self.ready() and self.state == 'starting' and time.monotonic() < end:
            time.sleep(.01)
        return self.state == 'ready'

    def _run(self):
        """Starts the process, then passes its frames on until it ends."""
        import multiprocessing
        from multiprocessing.shared_memory import SharedMemory
        process = pipe = board = None
        error = 'the caption process did not answer'
        try:
            context = multiprocessing.get_context('spawn')
            board = Board(SharedMemory(create=True, size=_CELLS*8))
            board.clear()
            board.lead = .02
            wake, ready = context.Semaphore(0), context.Semaphore(0)
            pipe, child = context.Pipe()
            process = context.Process(target=_serve, args=(child, board.memory.name, wake, ready), daemon=True,
                                      name='caption-motion')
            process.start()
            child.close()
            if pipe.poll(START_TIMEOUT_S):
                error = pipe.recv()
            if not error:
                outbox = queue.SimpleQueue()
                with self.lock:
                    if self.closed:
                        return
                    self.process, self.board, self.wake, self.outbox = process, board, wake, outbox
                    self.known.clear()
                    self.warmed.clear()
                    self.folder = None
                    self.state = 'ready'
                threading.Thread(target=self._write, args=(pipe, wake, outbox), name='caption-motion-post', daemon=True).start()
                error = self._read(process, pipe, board, ready)
        except Exception as problem:  # noqa: BLE001 - the app draws the captions itself
            error = f'{type(problem).__name__}: {problem}'
        finally:
            with self.lock:
                owner, scene, outbox = self.owner, self.scene, self.outbox
                self.process = self.board = self.wake = self.outbox = self.folder = None
                self.scene = 0
                if self.closed:
                    self.state = 'off'
                else:
                    self.error, self.state, self.failed_at = str(error), 'failed', time.monotonic()
                    self.failures += 1
            if outbox is not None:
                outbox.put(None)
            if process is not None and process.is_alive():
                process.join(.3)
                if process.is_alive():
                    process.kill()
            if pipe is not None:
                pipe.close()
            if board is not None:
                memory = board.memory
                board.close()
                memory.unlink()
            if owner is not None and scene and not self.closed:
                owner.motion_failed(scene, str(error))

    def _read(self, process, pipe, board, ready):
        count = 0
        while not self.closed:
            if not ready.acquire(True, .5):
                if not process.is_alive():
                    return 'the caption process ended'
                continue
            frame = board.get(count)
            count += 1
            owner = self.owner
            if frame.slot < 0:
                error = pipe.recv()
                with self.lock:
                    if self.scene == frame.scene:
                        self.scene = 0
                if owner is not None:
                    owner.motion_failed(frame.scene, error)
                continue
            self.frames += 1
            if owner is None or frame.scene != self.scene or not owner.motion_frame(frame):
                self.free(frame)
        return ''

    @staticmethod
    def _write(pipe, wake, outbox):
        """Pickles and sends: a caption is larger than the pipe, so the GUI thread must not do it."""
        while (message := outbox.get()) is not None:
            try:
                pipe.send(message)
                wake.release()
            except (OSError, ValueError):
                return

    def _post(self, *message):
        if self.outbox is not None:
            self.outbox.put(message)

    def close(self):
        with self.lock:
            self.closed = True
            self.owner = None
            self._post('close')
            process = self.process
        if process is not None:
            process.join(1.)
            if process.is_alive():
                process.kill()

    # -- what is on screen ------------------------------------------------------------------------
    def _light(self, items):
        """Captions without their large part, which is sent once and then named by its hash."""
        result = []
        for cue_id, prepared in items:
            key = prepared.snapshot_hash
            if key not in self.known:
                self._post('keep', key, prepared.snapshot)
                self.known[key] = None
            self.known.move_to_end(key)
            result.append((cue_id, replace(prepared, snapshot=None, font_signature=()), key))
        old = [key for key in list(self.known)[:max(0, len(self.known)-KEPT)] if all(key != row[2] for row in result)]
        if old:
            for key in old:
                del self.known[key]
            self._post('forget', old)
        return tuple(result)

    def show(self, owner, folder, items, size, *, stacking, fps, window):
        """These captions move from now on. Returns the scene's number (0: not possible, draw it yourself)."""
        if not 0 < size[0]*size[1] <= MAX_PIXELS:
            if (os.environ.get("TWOBYTEASR_NATIVE_CAPTION_FX") != "1" or min(size) <= 0
                    or max(size) > 4096 or size[0]*size[1] > 3840*2160):
                return 0
            from .native_caption_fx import native_viewport
            if not native_viewport(items):
                return 0
        with self.lock:
            if self.state != 'ready':
                return 0
            light = self._light(items)
            if self.owner is not owner or self.folder != folder:
                self.paths = tuple(Path(folder)/(uuid.uuid4().hex+'.rgba') for _ in range(SLOTS))
                for slot in range(SLOTS):
                    self.board.set_busy(slot, 0.)
                self._post('open', str(folder), [path.name for path in self.paths])
                self.owner, self.folder = owner, folder
                self.first = self._count + 1
            self._count += 1
            self.scene = self._count
            self._post('show', self.scene, light, tuple(size), bool(stacking), float(fps), tuple(window))
            return self.scene

    def move(self, scene, ms, at, rate):
        """Media time ``ms`` was on screen at ``at`` (perf_counter); it goes on at ``rate``."""
        with self.lock:
            if self.board is not None and scene and scene == self.scene:
                first = self.board.time()[0] != scene
                self.board.set_time(scene, float(ms), float(at), float(rate))
                if first:
                    self.wake.release()

    def stop(self, scene):
        with self.lock:
            if scene and scene == self.scene:
                self.scene = 0
                if self.board is not None:
                    self.board.set_time(0, 0., 0., 1.)

    def warm(self, items, size, *, stacking):
        """Captions that come next: their glyphs are drawn in the pauses between two frames."""
        with self.lock:
            if self.state != 'ready':
                return
            key = tuple(prepared.snapshot_hash for _, prepared in items), tuple(size)
            if key in self.warmed:
                return
            self.warmed[key] = None
            while len(self.warmed) > 2*KEPT:
                self.warmed.popitem(last=False)
            start = max(prepared.snapshot.start_ms for _, prepared in items)
            end = min(prepared.snapshot.end_ms for _, prepared in items)
            self._post('warm', self._light(items), (start + (end-start)/2, start + 1.), tuple(size), bool(stacking))

    def path(self, frame):
        return self.paths[frame.slot]

    def free(self, frame, applied_at=None):
        """mpv has read the file. ``applied_at`` (perf_counter): when the frame came on screen."""
        with self.lock:
            if self.board is not None and frame.scene >= self.first:
                self.board.set_busy(frame.slot, 0.)
                if applied_at is not None:
                    self.board.lead = self.board.lead*.9 + (applied_at-frame.started)*.1

    def leave(self, owner):
        """``owner`` is closing: its folder must not hold open files."""
        with self.lock:
            if self.owner is owner:
                self.stop(self.scene)
                self.owner = self.folder = None
                self._post('release')

    def snapshot(self):
        with self.lock:
            return dict(state=self.state, error=self.error, failures=self.failures, frames=self.frames, scene=self.scene,
                        lead_ms=round(self.board.lead*1000, 1) if self.board is not None else None)


_SHARED = None
_SHARED_LOCK = threading.Lock()


def shared():
    """The app's session (created on first use, closed with the app)."""
    global _SHARED
    with _SHARED_LOCK:
        if _SHARED is None:
            import atexit
            _SHARED = CaptionMotionSession()
            atexit.register(_SHARED.close)
        return _SHARED


def enabled():
    """``TWOBYTEASR_CAPTION_PROCESS=0`` draws every caption in the app. A Mac would show a second Dock icon."""
    return sys.platform == 'win32' and os.environ.get('TWOBYTEASR_CAPTION_PROCESS', '1') != '0'
