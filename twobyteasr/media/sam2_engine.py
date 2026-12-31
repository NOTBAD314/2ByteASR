"""SAM 2.1 for Studio's object masks: where its files live and the process that runs it.

2026-12-04 (user): 「AI 对象蒙版」 should cut out like a real object mask. The model is SAM 2.1
(base+), run by ``scripts/sam2_mask_worker.py`` with the model runtime's Python, so the Studio
window never loads torch. The weights are one file the user downloads when they first reach
for the feature (``scripts/prepare_sam2_model.py``); nothing here ships with the app or an
update. Without the file, a CUDA runtime, or the worker, callers keep their older methods.
"""
from __future__ import annotations

import atexit
from contextlib import contextmanager
import os
import json
import logging
from functools import lru_cache
from pathlib import Path
import subprocess
import tempfile
import threading
import time

import numpy as np

LABEL = 'SAM 2.1'
MODEL_FOLDER = 'SAM2'
MODEL_NAME = 'sam2.1_hiera_base_plus.pt'
MODEL_SIZE = 323_606_802
MODEL_SHA256 = 'a2345aede8715ab1d5d31b4a509fb160c5a4af1970f199d9054ccfb746c004c5'
_HF = '/facebook/sam2.1-hiera-base-plus/resolve/b7320756a13354e7530a63935656d35b2f91a290/' + MODEL_NAME
MODEL_URLS = ('https://hf-mirror.com' + _HF,
              'https://dl.fbaipublicfiles.com/segment_anything_2/092824/' + MODEL_NAME,
              'https://huggingface.co' + _HF)
EFFICIENT_NAME = 'efficienttam_s_512x512.pt'
EFFICIENT_SIZE = 136379145
EFFICIENT_SHA256 = '67b5840012737ed2c94a4cb8787c5c1b27b3a946045d2e602e65ef77230b6085'
_EFFICIENT_URL = '/yunyangx/efficient-track-anything/resolve/9bdd8ab585b19ef95f9c9ed847ac9478301890b4/' + EFFICIENT_NAME
EFFICIENT_URLS = tuple(host + _EFFICIENT_URL for host in ('https://hf-mirror.com', 'https://huggingface.co'))
EFFICIENT_LABEL = 'EfficientTAM-S 512'
VRAM_MB = 1536
# The worker (and its video memory) goes away after this long unused. 2026-12-04 (user): 150 s
# meant another ten-second load after a short while on another page; half an hour now, and the
# panel has a 「释放显存」 button for giving the memory back sooner.
# 2026-12-23 (user): it is not loaded twice in one session of work. An open film keeps it
# (``keep``); the half hour counts from leaving the workbench. The low-memory setting gives it
# back after two quiet minutes instead.
IDLE_SECONDS = 1800
SMALL_IDLE_SECONDS = 120
START_SECONDS = 180
# A small object is followed in a square crop this many times its size (2026-12-06). Since
# 2026-12-08 the crop moves with the object instead of giving way to the whole picture.
VIEW_SCALE = 2.5
VIEW_MINIMUM = 224
VIEW_STEADY_FRAMES = 8      # frames the object must be seen in the whole picture before cropping in again
# Two consecutive frames of one shot correlate above 0.85 on a 68 x 38 thumbnail; across a cut
# the measured values were below 0.3 (2026-12-08, game cutscenes at 30 and 60 fps).
CUT_CORRELATION = .4
AREA_JUMP = 1.8             # the mask growing or shrinking this much in one step is not the same object
# After a cut the model sometimes reports another thing as the object for a second or more. Until
# it has been seen steadily again, a candidate must be about the size and the colours of the
# object in the last good frame; otherwise the frame counts as "not in the picture" (reason 4).
PROBE_AREA = 3.
# Measured 2026-12-08 on two clips with hard cuts: the object back in view scores 0.97-0.98,
# other things the model offered 0.30-0.62.
PROBE_COLOUR = .75          # histogram intersection, 64 RGB bins
REPLY_SECONDS = 120

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_engine = None
_refused = ''               # why this machine cannot run it; decided once per app run
_exit_hooked = False
_leaving = threading.Lock() # held until a worker that was given up is gone; taken before _lock, never inside it
LEAVE_SECONDS = 5.          # about how long a job waits for that at most, whatever hangs
_uses = 0                   # selections and tracking runs under way: the worker is not given up beneath them
_small = False              # 节省显存: one picture's features, no tracking model until it is used, back early


def _paths():
    from ..runtime_paths import get_runtime_paths
    return get_runtime_paths()


def model_path() -> Path:
    return Path(_paths().model_root) / MODEL_FOLDER / MODEL_NAME


def efficient_model_path():
    return model_path().with_name(EFFICIENT_NAME)


@lru_cache(maxsize=4)
def _valid_light(path, size, mtime):
    import hashlib
    with path.open('rb') as file:
        digest = hashlib.sha256()
        for block in iter(lambda:file.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest() == EFFICIENT_SHA256


def light_file_present():
    try:
        p = efficient_model_path()
        return p.stat().st_size == EFFICIENT_SIZE and p not in _bad_light_files
    except OSError:
        return False


_bad_light_files = set()


def tracking_weights(profile):
    if profile != 'ultra':
        path = efficient_model_path()
        try:
            stat = path.stat()
            if stat.st_size == EFFICIENT_SIZE:
                if _valid_light(path, stat.st_size, stat.st_mtime_ns):
                    _bad_light_files.discard(path)
                    return path
                _bad_light_files.add(path)
        except OSError:
            pass
    return None


def worker_script() -> Path:
    return Path(_paths().install_root) / 'scripts' / 'sam2_mask_worker.py'


def runtime_python() -> str:
    from ..system.runtime_registry import resolve_runtime_python
    try:
        return resolve_runtime_python('main') or ''
    except Exception:
        return ''


def status() -> str:
    """'ready', or why not: 'unsupported' (this machine), 'no-runtime', 'no-model'."""
    if _refused or not worker_script().is_file():
        return 'unsupported'
    if not runtime_python():
        return 'no-runtime'
    try:
        model = model_path()
        if not model.is_file() or model.stat().st_size != MODEL_SIZE:
            return 'no-model'
    except OSError:
        return 'no-model'
    return 'ready'


class EngineError(RuntimeError):
    pass


class Engine:
    """One worker process; requests are answered in order, one at a time."""

    presence_reasons = True

    def __init__(self, command, *, environment=None, cwd=None):
        self.command = [str(part) for part in command]
        self.environment, self.cwd = environment, cwd
        self.process = None
        self.batch_supported = False
        self.batch_size = 3
        self.shared_input = None
        self.shared_supported = False
        self.resized_output = False
        self.device = ''
        self.ready = False          # the model is loaded and the worker has said so
        self.retired = False
        self.startup_ms = {}
        self.preparation_ms = {}
        self.cached = False         # the last selection reused the picture's encoded features
        self.busy = threading.RLock()
        self.used = time.monotonic()
        self.log = None
        self._reaper = None
        self.gentle = False         # loading ahead of any request: below normal priority
        self.small = False          # keep as little in video memory as possible
        self.light_source = None    # callable giving the tracking model's file, asked when the worker starts
        self._viewport = self._last_view_seed = self._light = self._side = None
        self._steady, self._thumb, self._area, self._probe = 0, None, 0, None
        self.tracking_label = LABEL

    # ---- process
    def _start(self):
        from ..system.processes import popen_hidden_subprocess
        started = time.perf_counter()
        self.log = tempfile.TemporaryFile(prefix='2byteasr-sam2-')
        command = list(self.command)
        try:
            light = self.light_source() if self.light_source else None
        except Exception:
            light = None
        if light:
            # Ready means the selection model has run once; this one follows in the worker's quiet
            # moments, or as soon as tracking asks for it (2026-12-23).
            command += ['--light', str(light)]
        if self.gentle:
            command.append('--gentle')
        if self.small:
            command.append('--small')
        launch = time.perf_counter()
        self.process = popen_hidden_subprocess(
            command, purpose='SAM 2.1 object mask worker', log_command=['SAM 2.1 object mask worker'],
            cwd=self.cwd, env=self.environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log)
        created = time.perf_counter()
        try:
            if self.retired:
                self._kill()
                raise EngineError('SAM 2.1 已释放')
            header, _ = self._read(START_SECONDS)
        except Exception:
            self.close()
            raise
        if not header.get('ok'):
            reason = str(header.get('error') or 'failed to start')
            self.close()
            raise EngineError(reason)
        timings = dict(header.get('startup_ms') or {})
        entry = timings.pop('entry', created)
        self.startup_ms = dict(timings, host=(launch-started)*1000, spawn=(created-launch)*1000,
                               python=max(0., entry-created)*1000, total=(time.perf_counter()-started)*1000)
        self.device = str(header.get('device') or '')
        self.stream_supported = bool(header.get('nvdec'))
        self.batch_supported = bool(header.get('batch'))
        self.batch_size = max(1, min(16, int(header.get('batch_size', 3))))
        self.resized_output = bool(header.get('resized_output'))
        self.shared_supported = os.name == 'nt' and bool(header.get('shared_input'))
        self.ready = True

    def start(self):
        """Make sure the worker is running; loading the model takes around ten seconds."""
        with self.busy:
            if self.retired:
                raise EngineError('SAM 2.1 已释放')
            if self.process is None or self.process.poll() is not None:
                self.close()
                self._start()
            self.used = time.monotonic()
            self._watch_idle()

    def hurry(self):
        """Somebody waits for the model now: a load that started quietly goes on at normal priority."""
        gentle, self.gentle = self.gentle, False
        process = self.process
        if not gentle or self.ready or process is None:
            return
        try:
            import psutil
            parent = psutil.Process(process.pid)
            for item in (parent, *parent.children(recursive=True)):
                item.nice(psutil.NORMAL_PRIORITY_CLASS if os.name == 'nt' else 0)
        except Exception:
            pass

    def _read(self, seconds):
        process = self.process
        watchdog = threading.Timer(seconds, self._kill)
        watchdog.daemon = True
        watchdog.start()
        try:
            line = process.stdout.readline()
            if not line:
                raise EngineError('SAM 2.1 进程已退出' + self._tail())
            header = json.loads(line)
            count = int(header.get('bytes', 0))
            payload = process.stdout.read(count) if count else b''
            if len(payload) != count:
                raise EngineError('SAM 2.1 进程中途退出' + self._tail())
            return header, payload
        finally:
            watchdog.cancel()

    def _tail(self):
        try:
            self.log.seek(0, 2)
            self.log.seek(max(0, self.log.tell() - 600))
            words = self.log.read().decode('utf-8', 'replace').strip().splitlines()
            return '：' + words[-1][:200] if words else ''
        except Exception:
            return ''

    def _kill(self, deadline=None):
        process = self.process
        if process is not None and process.poll() is None:
            try:
                from ..system.processes import stop_process_tree
                stop_process_tree(process, deadline_monotonic=deadline)
            except Exception:
                process.kill()

    def _ask(self, header, payload=b'', seconds=REPLY_SECONDS):
        with self.busy:
            self.start()
            try:
                parts = payload if isinstance(payload, tuple) else (payload,)
                length = sum(len(part) for part in parts)
                if self.shared_supported and length >= 65536:
                    from multiprocessing.shared_memory import SharedMemory
                    if self.shared_input is None or self.shared_input.size < length:
                        self._close_input()
                        self.shared_input = SharedMemory(create=True, size=length)
                    offset = 0
                    for part in parts:
                        self.shared_input.buf[offset:offset + len(part)] = part
                        offset += len(part)
                    header = dict(header, shared_input=self.shared_input.name, shared_bytes=length)
                    parts, length = (), 0
                self.process.stdin.write(json.dumps(dict(header, bytes=length)).encode('utf-8') + b'\n')
                for part in parts:
                    self.process.stdin.write(part)
                self.process.stdin.flush()
                reply, body = self._read(seconds)
            except (OSError, ValueError) as error:
                self.close()
                raise EngineError('SAM 2.1 进程没有回应' + self._tail()) from error
            self.used = time.monotonic()
            self._watch_idle()
            if not reply.get('ok'):
                raise EngineError(str(reply.get('error') or 'SAM 2.1 failed'))
            return reply, body

    def _watch_idle(self):
        if self._reaper is not None:
            self._reaper.cancel()
        self._reaper = threading.Timer(self.idle_seconds(), self._idle)
        self._reaper.daemon = True
        self._reaper.start()

    def idle_seconds(self):
        return SMALL_IDLE_SECONDS if self.small else IDLE_SECONDS

    def _idle(self):
        if self.busy.acquire(blocking=False):
            try:
                if time.monotonic() - self.used >= self.idle_seconds() - 1:
                    self.close()
                elif self.process is not None:
                    self._watch_idle()          # kept meanwhile: count again
            finally:
                self.busy.release()

    def _close_input(self):
        if self.shared_input is not None:
            self.shared_input.close()
            self.shared_input.unlink()
            self.shared_input = None

    def close(self):
        self._viewport = self._last_view_seed = None
        self._close_input()
        process, self.process = self.process, None
        self.ready = False
        self.gentle = False
        if self._reaper is not None:
            self._reaper.cancel()
            self._reaper = None
        if process is None:
            return
        try:
            if process.poll() is None:
                process.stdin.write(b'{"op": "quit", "bytes": 0}\n')
                process.stdin.flush()
                process.wait(3)
        except Exception:
            pass
        if process.poll() is None:
            self.process = process
            self._kill()
            self.process = None
        for pipe in (process.stdin, process.stdout):
            try:
                pipe.close()
            except Exception:
                pass

    # ---- requests
    @staticmethod
    def _picture(rgb):
        rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
        if rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError('expected RGB uint8 frame')
        return rgb, int(rgb.shape[1]), int(rgb.shape[0])

    def prepare(self, rgb):
        rgb, width, height = self._picture(rgb)
        reply, _ = self._ask(dict(op='prepare', width=width, height=height), memoryview(rgb).cast('B'))
        self.preparation_ms = reply['selection_ms']
        self.prepared_cached = bool(reply.get('cached'))

    def segment(self, rgb, points=(), box=None, *, candidates=False):
        """The object's soft alpha (h, w) uint8. With ``candidates``: [(alpha, predicted IoU or None)], every answer the
        model had for a single positive point, or the one it chose when it had no choice."""
        rgb, width, height = self._picture(rgb)
        header = dict(op='segment', width=width, height=height,
                      points=[[float(x), float(y), bool(positive)] for x, y, positive in points],
                      box=[float(value) for value in box] if box is not None else None)
        if candidates:
            header['candidates'] = True
        payload = (memoryview(rgb).cast('B'),)
        reply, body = self._ask(header, payload)
        self.cached = bool(reply.get('cached'))
        self.selection_ms = reply.get('selection_ms', {})
        scores = reply.get('candidates') if candidates else None
        if isinstance(scores, list) and scores and len(body) == len(scores)*width*height:
            masks = np.frombuffer(body, np.uint8).reshape(len(scores), height, width)
            return [(masks[index], float(score)) for index, score in enumerate(scores)]
        mask = np.frombuffer(body, np.uint8).reshape(height, width)
        return [(mask, None)] if candidates else mask

    def seed(self, rgb, alpha, *, side=None, light=None):
        self._viewport = self._last_view_seed = None
        self._light, self._side, self._steady, self._probe = light, side, 0, None
        self._thumb = None
        self._stable_seed = (rgb, alpha)
        self._cuts([rgb])
        self._area = int(np.count_nonzero(np.asarray(alpha) > 127))
        if light and self._enter_view(rgb, alpha):
            return
        self._send_seed(rgb, alpha, side=side, light=light)

    def _cuts(self, images):
        """For each frame, whether a new shot starts on it (a hard cut from the frame before)."""
        marks = []
        for rgb in images:
            thumb = rgb[8::16, 8::16].astype(np.float32).mean(axis=2)
            thumb -= thumb.mean()
            previous, self._thumb = self._thumb, thumb
            cut = False
            if previous is not None and previous.shape == thumb.shape:
                scale = float(np.sqrt((previous*previous).sum()*(thumb*thumb).sum()))
                cut = scale > 0 and float((previous*thumb).sum())/scale < CUT_CORRELATION
            marks.append(cut)
        return marks

    @staticmethod
    def _view_box(alpha, shape):
        """A square around the object with room to move in, or None when it fills the picture."""
        from PIL import Image
        box = Image.fromarray((np.asarray(alpha) > 127).astype(np.uint8)).getbbox()
        if not box:
            return None
        h, w = shape
        l, t, r, b = box
        extent = max(VIEW_MINIMUM, round(max(r-l, b-t)*VIEW_SCALE))
        if extent >= .85*min(h, w):
            return None
        x = min(max(0, (l+r-extent)//2), w-extent)
        y = min(max(0, (t+b-extent)//2), h-extent)
        return x, y, x+extent, y+extent

    def _enter_view(self, rgb, alpha):
        """Seed the tracking model on a crop around a small object. False: the object is too large."""
        box = self._view_box(alpha, rgb.shape[:2])
        if box is None:
            return False
        x, y, r, b = box
        self._send_seed(rgb[y:b, x:r], alpha[y:b, x:r], side=512, light=self._light)
        if self.tracking_label != EFFICIENT_LABEL:
            # The worker could not use the tracking model: Base+ takes the whole picture.
            self._light = None
            self._send_seed(rgb, alpha, side=self._side)
            self.tracking_label = LABEL+' · 轻模型回退'
            return True
        self._viewport = box
        self._last_view_seed = rgb, alpha
        return True

    def _send_seed(self, rgb, alpha, *, side=None, light=None):
        rgb, width, height = self._picture(rgb)
        alpha = np.ascontiguousarray(alpha, dtype=np.uint8)
        if alpha.shape != (height, width):
            raise ValueError('mask and frame sizes differ')
        reply, _ = self._ask(dict(op='seed', width=width, height=height, side=side, light=str(light or '')), (memoryview(rgb).cast('B'), memoryview(alpha).cast('B')))

        self.tracking_label = reply.get('backend') or LABEL
        self.batch_size = max(1,min(16,int(reply.get('batch_size',self.batch_size))))

    @staticmethod
    def _colours(rgb, mask):
        """Coarse colour histogram of the pixels under a mask (64 bins), or None for an empty one."""
        pixels = rgb[mask]
        if not len(pixels):
            return None
        levels = (pixels >> 6).astype(np.int32)
        counts = np.bincount(levels[:, 0]*16+levels[:, 1]*4+levels[:, 2], minlength=64).astype(np.float32)
        return counts/counts.sum()

    def next_batch(self, images, *, output_size=None, with_reasons=False):
        from .mask_stability import guarded_batch
        if (with_reasons and hasattr(self, '_stable_seed')
                and (not output_size or tuple(output_size) == images[0].shape[1::-1])):
            return guarded_batch(self, images, output_size)
        return self._model_batch(images, output_size=output_size, with_reasons=with_reasons)

    def _model_batch(self, images, *, output_size=None, with_reasons=False):
        from .mask_alpha_region import AlphaRegion
        w, h = images[0].shape[1::-1]
        native = not output_size or tuple(output_size) == (w, h)
        cuts = self._cuts(images)
        if self._viewport is None:
            return self._whole_batch(images, cuts, output_size, with_reasons)
        if not native:
            raise ValueError('viewport needs native mask coordinates')
        result, start, moved = [], 0, -1
        while start < len(images):
            x, y, r, b = self._viewport
            group = self._next_batch([rgb[y:b, x:r] for rgb in images[start:]], with_reasons=True)
            again = None
            for offset, (region, present, code) in enumerate(group):
                index = start+offset
                l, t, u, v = region.box
                area = int(np.count_nonzero(region.pixels > 127)) if present else 0
                # A new shot, or a mask that is suddenly another size: what the crop shows is no
                # longer known to be the object. It is looked for again from the last good frame.
                suspect = cuts[index] or (present and self._area and not 1/AREA_JUMP < area/self._area < AREA_JUMP)
                margin = max(12, min(r-x, b-y)//12)
                # The object reached an inner edge of the crop, or shrank to a fifth of it.
                drifted = present and index != moved and (
                    x > 0 and l < margin or y > 0 and t < margin or r < w and u > r-x-margin or b < h and v > b-y-margin
                    or (r-x > VIEW_MINIMUM and max(u-l, v-t)*VIEW_SCALE*2 < r-x))
                if not present or suspect or drifted:
                    again = index, present and not suspect
                    break
                full = AlphaRegion((w, h), (l+x, t+y, u+x, v+y), region.pixels)
                self._last_view_seed, self._area = (images[index], full), area
                result.append((full, present, code) if with_reasons else (full.at((0, 0, w, h)), present))
            if again is None:
                break
            index, follow = again
            # The rejected prediction is dropped. The last accepted picture seeds the next view,
            # and only the frames after it are computed again.
            old_rgb, old_mask = self._last_view_seed
            if isinstance(old_mask, AlphaRegion):
                old_mask = old_mask.at((0, 0, w, h))
            self._viewport = None
            if follow and self._enter_view(old_rgb, old_mask):
                # 2026-12-08: the crop follows the object. Before, any approach to its edge sent the
                # rest of the run to the whole picture at 512, where a small object was soon lost.
                if self._viewport is not None:
                    start = moved = index
                    continue
            else:
                # Gone from the crop (a cut, or it left quickly), or grown to fill the picture:
                # the whole picture is searched, with the last good frame as the reference.
                self._steady = 0
                if not follow:
                    self._probe = self._colours(old_rgb, old_mask > 127)
                self._send_seed(old_rgb, old_mask, side=512, light=self._light)
            result.extend(self._whole_batch(images[index:], cuts[index:], output_size, with_reasons))
            break
        return result

    def _whole_batch(self, images, cuts, output_size, with_reasons):
        """Track in the whole picture; after a cut only what still looks like the object counts."""
        from .mask_alpha_region import AlphaRegion
        result = self._next_batch(images, output_size=output_size, with_reasons=with_reasons)
        if not with_reasons or not result or not isinstance(result[0][0], AlphaRegion):
            return result
        h, w = images[0].shape[:2]
        scale_x, scale_y = w/result[0][0].size[0], h/result[0][0].size[1]
        for index, ((region, present, code), cut) in enumerate(zip(result, cuts)):
            if cut:
                self._steady = 0
                if self._probe is None and self._last_view_seed is not None:
                    old_rgb, old_mask = self._last_view_seed
                    if isinstance(old_mask, AlphaRegion):
                        old_mask = old_mask.at((0, 0, *old_mask.size))
                    if old_mask.shape == old_rgb.shape[:2]:
                        self._probe = self._colours(old_rgb, old_mask > 127)
            if not present:
                self._steady = 0
                continue
            solid = region.pixels > 127
            area = int(np.count_nonzero(solid)*scale_x*scale_y)
            if self._probe is not None:
                l, t, r, b = (round(v*f) for v, f in zip(region.box, (scale_x, scale_y)*2))
                seen = None
                if scale_x == scale_y == 1 and area:
                    seen = self._colours(images[index][t:b, l:r], solid)
                same = (area and (not self._area or 1/PROBE_AREA < area/self._area < PROBE_AREA)
                        and (seen is None or float(np.minimum(seen, self._probe).sum()) >= PROBE_COLOUR))
                if not same:
                    result[index] = (AlphaRegion(region.size, (0, 0, 0, 0), np.zeros((0, 0), np.uint8)), False, 4)
                    self._steady = 0
                    continue
            self._steady += 1
            self._area = area
            if scale_x == scale_y == 1:
                self._last_view_seed = images[index], region
            if self._steady >= VIEW_STEADY_FRAMES:
                self._probe = None
        if self._light and self._steady >= VIEW_STEADY_FRAMES and scale_x == scale_y == 1 and result[-1][1]:
            # Seen steadily in the whole picture: a small object goes back to a crop of its own.
            mask = np.where(result[-1][0].at((0, 0, w, h)) > 127, 255, 0).astype(np.uint8)
            self._steady = 0
            if self._view_box(mask, (h, w)) is not None:
                self._enter_view(images[-1], mask)
        return result

    def _next_batch(self, images, *, output_size=None, with_reasons=False):
        first, width, height = self._picture(images[0])
        if not 1 <= len(images) <= self.batch_size or any(image.shape != first.shape for image in images):
            raise ValueError('tracking batch dimensions differ')
        w, h = output_size or (width, height)
        reply, body = self._ask(dict(op='batch', width=width, height=height, count=len(images), output_size=[w,h], regions=with_reasons),
                                tuple(memoryview(np.ascontiguousarray(image)).cast('B') for image in images))
        if 'regions' in reply:
            from .mask_alpha_region import unpack_regions
            planes = unpack_regions((w,h),reply['regions'],body)
        else:
            planes = np.frombuffer(body, np.uint8).reshape(len(images), h, w)
        if with_reasons and 'reasons' in reply:
            return list(zip(planes, reply['present'], reply['reasons'], strict=True))
        return list(zip(planes, reply['present'], strict=True))

    def next(self, rgb, *, output_size=None):
        """Mask of the seeded object on the next frame, and whether the model still sees it."""
        rgb, width, height = self._picture(rgb)
        w, h = output_size or (width, height)
        reply, body = self._ask(dict(op='next', width=width, height=height, output_size=[w,h]), memoryview(rgb).cast('B'))
        return np.frombuffer(body, np.uint8).reshape(h, w), bool(reply.get('present', True))

    def end(self):
        self._stable_seed = None
        self._viewport = self._last_view_seed = None
        self._steady, self._thumb, self._probe = 0, None, None
        if self.process is not None and self.process.poll() is None:
            try:
                self._ask(dict(op='end'), seconds=20)
            except EngineError:
                pass


KERNEL_CACHE_BYTES = 768 * 1024**2


def _own_kernel_cache(environment, cache_root):
    """Keep what the graphics driver works out for this model's kernels in a folder of our own.

    Measured 2026-12-23, RTX 5070 Ti, driver 621.47, torch 2.11+cu128. PyTorch does carry native code for this card
    (all 404 of its kernel modules, no PTX at all), and still the driver works each module over again before its first
    use: 0.3 to 4.5 seconds each, 43 modules and about 210 MB seen for one box. Switching translation off
    (``CUDA_DISABLE_JIT``) does not stop it. It gave this about sixteen seconds in each process and loaded the rest as
    it is, without keeping it: three starts on one folder added 10, 26 and 7 files, never the same one twice. So every
    start did the next sixteen seconds' worth until, after four or more, everything was here. ``_kernel_threads``
    shortens that.

    The driver knows the files by the code, the card and itself, works them out again after a change of any of these,
    and drops the oldest when the folder reaches its limit: so its documentation says; no change was tried here. Each
    file is written as soon as its module is ready, and stays when the worker is ended by force."""
    folder = Path(cache_root) / 'sam2-gpu-kernels'
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return                                  # the driver's own folder, as before
    environment.setdefault('CUDA_CACHE_PATH', str(folder))
    environment.setdefault('CUDA_CACHE_MAXSIZE', str(KERNEL_CACHE_BYTES))


def _kernel_threads(environment):
    """Let the driver work the kernels over on several cores; left alone it uses one.

    A documented setting of the CUDA driver, for this one process. Measured 2026-12-23 with eight threads and an empty
    folder: the first nine modules in 3.9 seconds instead of 16, and every file byte for byte the same as with one."""
    environment.setdefault('CUDA_BINARY_LOADER_THREAD_COUNT', str(max(1, min(8, (os.cpu_count() or 1) - 2))))


def shared():
    """The app's engine when SAM 2.1 can run here, else None. Starting it is left to first use."""
    global _engine, _exit_hooked
    if status() != 'ready':
        return None
    with _lock:
        if not _exit_hooked:
            _exit_hooked = True
            atexit.register(shutdown)
        if _engine is None:
            from ..system.processes import sanitized_child_environment
            paths = _paths()
            environment = sanitized_child_environment()
            environment['TQDM_DISABLE'] = '1'
            _own_kernel_cache(environment, paths.cache_root)
            _kernel_threads(environment)
            _engine = Engine([runtime_python(), '-B', '-X', 'utf8', '-I', worker_script(), '--model', model_path()],
                             environment=environment, cwd=str(paths.install_root))
            _engine.light_source = lambda: tracking_weights('standard')
            _engine.small = _small
            from ..system import gpu_room
            gpu_room.on_wanted(make_way)
        return _engine


def loaded() -> bool:
    """The app's worker is running with the model in video memory."""
    engine = _engine
    return bool(engine is not None and engine.ready and engine.process is not None
                and engine.process.poll() is None)


def set_small(small):
    """「节省显存」 on or off, for the running worker too: its idle time counts from now."""
    global _small
    _small = bool(small)
    engine = _engine
    if engine is not None and engine.small != _small:
        engine.small = _small
        if engine.ready and engine.process is not None:
            engine.used = time.monotonic()
            engine._watch_idle()


def keep():
    """A film is open in the workbench: the idle time does not run (2026-12-23, no second load in one session)."""
    engine = _engine
    if engine is not None and engine.ready and not engine.small:
        engine.used = time.monotonic()


def unused_for() -> float:
    """Seconds since the last answer of the worker, or since it was kept."""
    engine = _engine
    return time.monotonic() - engine.used if engine is not None else 0.


def hurry():
    """The user reached for the mask tool, or drew a box, while the model was being loaded quietly."""
    engine = _engine
    if engine is not None:
        engine.hurry()


def warm(gentle=False) -> bool:
    """Load the model ahead of the first selection (the mask page calls this from a thread when
    it opens), so the ten seconds are spent while the user is still drawing. Quiet: a failure
    here is found again, and reported, by the selection itself."""
    from ..system import gpu_room
    engine = shared()
    # Asked after the engine is there: a job that starts now finds and closes it, one that started before is seen.
    if engine is None or gpu_room.busy():
        return False
    if not engine.ready:
        engine.gentle = gentle
    try:
        engine.start()
    except Exception as error:
        if str(error) == 'no-gpu':
            refuse('no-gpu')
        return False
    return True


# What has to be free before the model is loaded ahead of a request, by how long it has been put off.
# Measured 2026-12-23: the worker takes about 1.5 GB of video memory. MiB of video memory, GiB of memory.
ROOM = {'still': (VRAM_MB + 2560, 6), 'patient': (VRAM_MB + 768, 4), 'urgent': (VRAM_MB + 128, 2.5)}


def preheat_block(observe, stage='still'):
    """('', '') when the model may be loaded now, else (what is in the way, the numbers behind it).

    ``stage`` 'still': the first tries, only on a machine with nothing else to do. 'patient': it has
    waited long enough, so a busy graphics card no longer counts, only missing room does. 'urgent': the
    mask tool is open or under the pointer; the next box would load the model anyway.
    Called only on a worker thread.
    """
    from ..system import gpu_room
    from ..system.memory_budget import memory_status
    if status() != 'ready':
        return 'missing', ''
    if gpu_room.busy():
        return 'room', ''
    if stage != 'urgent':
        from ..system.vram_scheduler import shared_scheduler
        state = shared_scheduler().snapshot()
        if state['active'] or state['waiting']:
            return 'queue', ''
    video, memory = ROOM[stage]
    now = memory_status()
    free = min(now['available'], now.get('commit_available', now['available'])) / 1024**3
    if free < memory:
        return 'memory', f'{free:.1f} GB / {memory:g} GB'
    device = observe()
    if 'free_vram_bytes' not in device:
        # Missing telemetry never implies a free GPU; a request, or a long wait, tries all the same.
        return ('unknown', '') if stage == 'still' else ('', '')
    if device['free_vram_bytes'] < video * 1024**2:
        return 'video', f"{device['free_vram_bytes']/1024**3:.1f} GB / {video/1024:.1f} GB"
    if stage == 'still' and (device.get('gpu_percent', 100) >= 35 or device.get('encoder_percent', 100) > 0
                             or device.get('decoder_percent', 100) >= 5):
        return 'busy', f"{device.get('gpu_percent', 100)}%"
    return '', ''


def can_prewarm(observe):
    """Whether this is a quiet moment to load the model behind the user's back."""
    return not loaded() and not preheat_block(observe)[0]


def prewarm(urgent=False, gentle=None):
    """``gentle``: below normal priority; left out, everything but an urgent load is."""
    from ..system.vram_scheduler import shared_scheduler
    scheduler = shared_scheduler()
    state = scheduler.snapshot()
    if not urgent and (state['active'] or state['waiting']):
        return False
    try:
        with scheduler.lease('object-mask:prewarm', VRAM_MB, priority=0 if urgent else -10, timeout=20 if urgent else 0):
            ready = warm(gentle=not urgent if gentle is None else gentle)
        if ready:
            # What cleans the answer up (``smart_object_mask``) is not loaded inside the first click.
            try:
                import cv2  # noqa: F401
            except ImportError:
                pass
            from ..timeline.object_masks import load_tools
            load_tools()
        return ready
    except (TimeoutError, ValueError):
        return False


def prepare_frame(rgb, cancelled):
    """Best effort only. Never queue behind another GPU user or restart a released worker."""
    from ..system.vram_scheduler import shared_scheduler
    engine = _engine
    scheduler = shared_scheduler()
    state = scheduler.snapshot()
    if not engine or cancelled() or state['active'] or state['waiting']:
        return False
    try:
        with scheduler.lease('object-mask:prepare', VRAM_MB, priority=-10, timeout=0):
            if not engine.busy.acquire(blocking=False):
                return False
            try:
                if cancelled() or engine is not _engine or not loaded():
                    return False
                engine.prepare(rgb)
                return not cancelled()
            finally:
                engine.busy.release()
    except (TimeoutError, ValueError, EngineError):
        return False


def refuse(reason):
    """Remember that this machine cannot run it (no CUDA in the runtime), so nobody asks again."""
    global _refused
    _refused = str(reason or 'unsupported')
    shutdown()


def shutdown():
    global _engine
    held = _leaving.acquire(timeout=LEAVE_SECONDS)
    try:
        with _lock:
            engine, _engine = _engine, None
        _retire(engine)
    finally:
        if held:
            _leaving.release()


@contextmanager
def using():
    """Around a selection or a tracking run, from before it asks for the worker."""
    global _uses
    with _lock:
        _uses += 1
    try:
        yield
    finally:
        with _lock:
            _uses -= 1


def make_way():
    """Recognition or another large model is about to load (``system.gpu_room``, on its thread): the worker
    goes, loaded or still loading, unless somebody works with it right now. True when it did.

    A second job that starts meanwhile waits here too: it hears "nothing to give" only once the memory is free."""
    global _engine
    if not _leaving.acquire(timeout=LEAVE_SECONDS+1):
        _log.warning('SAM 2.1 is still being closed; the job goes on without waiting for it')
        return False
    try:
        with _lock:
            if _engine is None or _uses:
                return False
            engine, _engine = _engine, None
        _retire(engine, at_once=True)
        return True
    finally:
        _leaving.release()


def _retire(engine, at_once=False):
    """Close a worker nobody can reach any more. ``at_once``: end it without asking it to quit first. Returns
    within about LEAVE_SECONDS even when the process cannot be ended or its last request never returns."""
    if engine is None:
        return
    # A background encode may still be using shared_input and the pipe.
    # Stop the worker before waiting on a long startup read at app exit.
    engine.retired = True
    if at_once or not engine.busy.acquire(timeout=.25):
        process, limit = engine.process, time.monotonic()+LEAVE_SECONDS
        engine._kill(limit)
        if (process is not None and process.poll() is None
                or not engine.busy.acquire(timeout=max(.25, limit-time.monotonic()))):
            _log.warning('SAM 2.1 could not be closed in %g seconds and is left alone', LEAVE_SECONDS)
            return
    try:
        engine.close()
    finally:
        engine.busy.release()


@contextmanager
def lease(*, timeout=.25):
    """Video memory for one click or one tracking run; other GPU work waits its turn."""
    from ..system.vram_scheduler import shared_scheduler
    with using(), shared_scheduler().lease('object-mask:SAM2', VRAM_MB, timeout=timeout) as held:
        yield held

