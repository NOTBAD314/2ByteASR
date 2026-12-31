"""The pictures clone stamps copy from (2026-12-11, motion workbench M4).

A clone stroke names its source (``timeline/content_paint``): a picture kept beside the strokes
(锁定源时间), or a file and which of its moments to take (follows the film). Here that becomes a picture the
kernel has, under a name that says what is in it, so every painter copies the same bytes.

**What the source looks like.** The plain picture of the file, centred in the layer's own pixels with its
proportions kept, see-through around it; a larger one is scaled down, a smaller one up. The source clip's
transform, crop, colour and effects are not in it. Shape, text and paint layers have no file: they can only
be locked (``capture_layer``).

**Which frame.** The last one that has begun at the asked moment, half a millisecond of layer time early, as
the player asks for times rounded to a millisecond; the first one before the beginning, the last one after
the end. Frames are always decoded by the CPU, so a project looks the same on every machine and in an export.

**Waiting.** A thread that asks for a frame gets that frame: exports, the playback and snapshot threads. Only
the Studio's GUI thread, once ``watch`` named it, never decodes: it gets the last frame there was (or none), a
worker reads the right one, the watcher is told, and ``stood_in`` says that the picture just described must
not be kept. Inside ``exact()`` (every export) that thread waits too, and a source that is gone stops the
export with a reason instead of leaving the stroke out.

**Memory.** At most ``BUDGET`` bytes of pictures are registered with the kernel, the latest ones; what a
thread described last stays until it describes something else. Decoders are closed after a few idle seconds,
so no file is held open for long.

Safe on any thread, no Qt.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import threading
import time
import weakref
from collections import OrderedDict
from contextlib import contextmanager
from fractions import Fraction

from ..i18n import tr
from ..system.cache_identity import file_revision
from ..timeline import content_paint as cp
from .paint_store import PaintStoreError, kernel_with, put_still, still_pixels

BUDGET = 384 * 1024 * 1024          # 48 pictures at 1080p
READERS = 4                         # open decoders that nobody uses right now
IDLE_SECONDS = 8.
GO_ON_SECONDS = 2                   # decode on instead of seeking when the frame is this near
RETRY_SECONDS = 10.
STAMP_SECONDS = 1.                  # how long a file is taken to be the one it was
_log = logging.getLogger(__name__)

_lock = threading.RLock()
_held: OrderedDict = OrderedDict()  # kernel name -> bytes, the latest last
_frames: dict = {}                  # (file id, size) -> {kernel name: (begins, ends)} in media ms
_last: dict = {}                    # (file id, size) -> kernel name of the frame used last
_idle: list = []                    # decoders nobody uses
_files: dict = {}                   # document path -> (checked at, File or its error)
_broken: dict = {}                  # file id -> (when, why it could not be read)
_moved: dict = {}                   # asset id -> path, as the open projects have them now
_asked: OrderedDict = OrderedDict() # (file id, size) -> (File, media ms, size): what the GUI thread waits for
_worker = None
_tidier = None
_watcher = None                     # (GUI thread id, weak method called on the worker)
_warned: set = set()


class File:
    """A source file as it is now: ``id`` changes when the file does."""

    def __init__(self, path):
        self.path = path
        self.id = hashlib.sha256(f'{os.path.normcase(os.path.abspath(path))}|{file_revision(path)}'.encode()).hexdigest()[:24]


class _Use:
    """What one thread is doing with the pictures."""

    def __init__(self):
        self.keys, self.stood_in, self.exact = set(), False, 0


_local = threading.local()
_uses: weakref.WeakSet = weakref.WeakSet()


def _use() -> _Use:
    use = getattr(_local, 'use', None)
    if use is None:
        use = _local.use = _Use()
        with _lock:
            _uses.add(use)
    return use


@contextmanager
def exact():
    """This thread waits for every frame and is told of every one that cannot be had."""
    use = _use()
    use.exact += 1
    try:
        yield
    finally:
        use.exact -= 1


def stood_in() -> bool:
    """Whether the picture this thread described last is not the final one: a frame is still being read, or a
    source is gone."""
    return _use().stood_in


def watch(told) -> None:
    """``told()`` (a bound method, kept weakly; called on a worker) when a frame this thread asked for is there.
    From now on this thread never decodes outside ``exact()``."""
    global _watcher
    _watcher = threading.get_ident(), weakref.WeakMethod(told)


def unwatch(told) -> None:
    global _watcher
    if _watcher is not None and _watcher[1]() in (None, told):
        _watcher = None


def _waits() -> bool:
    if _watcher is None or _watcher[0] != threading.get_ident() or _use().exact:
        return True
    if _watcher[1]() is None:
        unwatch(None)
        return True
    return False


# ---------------------------------------------------------------- files

def bound_effects(effects, assets, *, health=None):
    """Resolve references on a disposable graph. Project files keep their editable asset IDs.

    A frozen graph must not consult the asset IDs of the last project opened.
    The monitor already has health receipts. Only a captured graph probes files.
    """
    if not cp.has_paint(effects):
        return effects
    authored = effects[cp.KEY]
    doc = authored.get("doc")
    rows = doc.get("media") if isinstance(doc, dict) else None
    if not isinstance(rows, dict) or not rows:
        return effects
    bound = {}
    for name, row in rows.items():
        if not isinstance(row, dict) or not row.get("path"):
            return effects
        asset = assets.get(row.get("asset"))
        source = asset.get("canonical_source") if isinstance(asset, dict) else getattr(asset, "canonical_source", None)
        path = str(source or row["path"])
        if health is None:
            try:
                revision = file_revision(path)
            except OSError:
                revision = "unavailable"
        else:
            revision = health.get(path, {}).get("file_revision") or row.get("fingerprint", "")
        bound[name] = dict(row, asset="", path=path, fingerprint=revision)
    return {**effects, cp.KEY: dict(authored, doc=dict(doc, media=bound))}


def know(media_pool) -> None:
    """Where the assets of an open project are now (``MediaAsset`` objects or their dictionaries): a document
    follows its asset, so a file linked anew needs no change in the layer (the path in it is for a project
    whose media pool does not know the asset)."""
    with _lock:
        for asset in media_pool or ():
            read = asset.get if isinstance(asset, dict) else lambda key, asset=asset: getattr(asset, key, None)
            if read('asset_id') and read('canonical_source'):
                if _moved.get(read('asset_id')) != str(read('canonical_source')):
                    _moved[read('asset_id')] = str(read('canonical_source'))
                    _files.clear()


def _find(path, asset) -> File:
    for place in dict.fromkeys((_moved.get(asset), path)):
        if not place:
            continue
        try:
            os.stat(place)
        except OSError:
            continue
        if str(place).lower().endswith('.flv'):
            # A recording with gaps: the timeline counts its content, not its time stamps, as everywhere else.
            from ..media.indexed_media import GLOBAL_INDEXED_MEDIA
            place = GLOBAL_INDEXED_MEDIA.prepare_timeline_source(str(place))['path']
        return File(str(place))
    raise PaintStoreError('missing', tr('找不到仿制图章的源素材：{path}', path=path))


def locate(row) -> File:
    """The file of a document's media row; ``PaintStoreError`` when it is gone."""
    key, now = (row['path'], row.get('asset', ''), row.get('fingerprint', '')), time.monotonic()
    with _lock:
        hit = _files.get(key)
    if hit is None or _use().exact or now - hit[0] > STAMP_SECONDS:
        try:
            found = _find(*key[:2])
        except PaintStoreError as exc:
            found = exc
        except (OSError, RuntimeError) as exc:
            found = PaintStoreError('corrupt', tr('仿制图章的源素材读不了：{path}（{reason}）', path=row['path'], reason=tr(str(exc))))
        hit = now, found
        with _lock:
            _files[key] = hit
            while len(_files) > 200:
                _files.pop(next(iter(_files)))
    if isinstance(hit[1], PaintStoreError):
        raise hit[1]
    return hit[1]


def missing(layer) -> list[str]:
    """The files clone stamps of the layer follow that are not there, each once (for the card)."""
    used, gone = {name for item in layer['doc']['drawings'] for name in item.get('media', ())}, []
    for name, row in layer['doc'].get('media', {}).items():
        if name in used:
            try:
                locate(row)
            except PaintStoreError:
                gone.append(row['path'])
    return list(dict.fromkeys(gone))


# ---------------------------------------------------------------- frames

def fitted(width, height, pixels, size) -> bytes:
    """A picture (B, G, R, A) centred in ``size`` with its proportions kept, see-through around it."""
    wide, high = size
    scale = min(wide / width, high / height)
    inner = min(wide, max(1, round(width * scale))), min(high, max(1, round(height * scale)))
    if (width, height) == (wide, high):
        return bytes(pixels)
    from PIL import Image
    image = Image.frombuffer('RGBA', (width, height), pixels, 'raw', 'RGBA', 0, 1)      # the channels' order does not matter here
    if inner != (width, height):
        # Colour under see-through pixels must not bleed in: PIL weighs by alpha in its own 'RGBa'.
        clear = image.getextrema()[3][0] < 255
        image = image.convert('RGBa') if clear else image
        image = image.resize(inner, Image.Resampling.BICUBIC if scale > 1 else Image.Resampling.LANCZOS)
        image = image.convert('RGBA') if clear else image
    if inner == (wide, high):
        return image.tobytes()
    sheet = Image.new('RGBA', (wide, high), (0, 0, 0, 0))
    sheet.paste(image, ((wide - inner[0]) // 2, (high - inner[1]) // 2))
    return sheet.tobytes()


class _Images:
    """GIFs and pictures."""

    def __init__(self, file):
        from ..media.animated_gif import GifFrames
        self.file, self.frames, self.position = file, GifFrames(file.path), 0.

    def read(self, ms, size):
        (width, height, pixels), begins, ends, _index = self.frames.frame_at(max(0., ms))
        if len(self.frames.metadata['frame_starts_ms']) == 1:
            begins, ends = -math.inf, math.inf
        return f'{begins}', begins if begins > 0 else -math.inf, ends, lambda: fitted(width, height, pixels, size)

    def close(self):
        self.frames.close()


class _Video:
    """One open video: sequential reading decodes on, anything else seeks to the keyframe before."""

    def __init__(self, file):
        from .video_decode_worker import open_decoder
        self.file = file
        self.container, self.stream, _info = open_decoder(file.path, 'cpu')
        self.origin = Fraction(self.container.start_time or 0, 1_000_000)
        self.pictures = self.current = self.future = None

    @property
    def position(self):
        picture = self.current or self.future
        return 0. if picture is None else self._ms(picture)

    def _ms(self, picture):
        return float((picture.pts * picture.time_base - self.origin) * 1000)

    def _next(self):
        for picture in self.pictures:
            if picture.pts is not None and not getattr(picture, 'is_corrupt', False):
                return picture
        return None

    def _seek(self, target):
        from .video_decode_worker import decode_skipping_damaged
        for preroll in (0, 2, 10, None):        # some indexes overshoot: look at the first picture that comes
            seek = self.origin if preroll is None else max(self.origin, target - preroll)
            self.container.seek(int(seek / self.stream.time_base), stream=self.stream, backward=True)
            self.pictures = decode_skipping_damaged(self.container, self.stream, [])
            self.current, self.future = None, self._next()
            if seek == self.origin or self.future is not None and self.future.pts * self.future.time_base <= target:
                return

    def read(self, ms, size):
        from .video_decode_worker import display_bgra
        target = Fraction(ms) / 1000 + self.origin
        begun = self.current is not None and self.current.pts * self.current.time_base <= target
        ahead = self.future is not None and target - self.future.pts * self.future.time_base > GO_ON_SECONDS
        if self.pictures is None or not begun and (self.current is not None or self.future is None) or ahead:
            self._seek(target)
        while self.future is not None and self.future.pts * self.future.time_base <= target:
            self.current, self.future = self.future, self._next()
        picture = self.current or self.future
        if picture is None:
            raise ValueError('没有能解码的画面')

        def pixels():
            return fitted(*display_bgra(picture, float(self.stream.sample_aspect_ratio or 1), tuple(size), copy=False), size)
        return (f'{picture.pts}', -math.inf if self.current is None or self._ms(picture) <= 0 else self._ms(picture),
                math.inf if self.future is None else self._ms(self.future), pixels)

    def close(self):
        self.container.close()


def _open(file):
    from ..media.animated_gif import is_frame_image
    return (_Images if is_frame_image(file.path) else _Video)(file)


def _take(file, ms):
    with _lock:
        own = [reader for reader in _idle if reader.file.id == file.id]
        behind = [reader for reader in own if reader.position <= ms]
        reader = max(behind, key=lambda item: item.position) if behind else own[0] if own else None
        if reader is not None:
            _idle.remove(reader)
    return reader or _open(file)


def _give(reader) -> None:
    global _tidier
    reader.since = time.monotonic()
    with _lock:
        _idle.append(reader)
        spare = _idle[:-READERS]
        del _idle[:-READERS]
        if _tidier is None:
            _tidier = threading.Thread(target=_tidy, name='paint-sources-tidy', daemon=True)
            _tidier.start()
    for reader in spare:
        reader.close()


def _tidy() -> None:
    global _tidier
    while True:
        time.sleep(IDLE_SECONDS / 4)
        with _lock:
            old = [reader for reader in _idle if time.monotonic() - reader.since > IDLE_SECONDS]
            _idle[:] = [reader for reader in _idle if reader not in old]
            ends = not _idle
            if ends:
                _tidier = None
        for reader in old:
            reader.close()
        if ends:
            return


def _moment(ms, rate=1.):
    return float(ms) + cp.EARLY_MS * rate


def _check(file) -> None:
    """A file that could not be read is not tried again for every picture."""
    with _lock:
        at, why = _broken.get(file.id, (-math.inf, ''))
    if time.monotonic() - at < RETRY_SECONDS:
        raise PaintStoreError('corrupt', why)


def _with_frame(file, ms, size, use):
    """``use(name, begins, ends, pixels)`` with the frame at media time ``ms``, while its decoder is ours."""
    if not _use().exact:
        _check(file)
    try:
        reader = _take(file, ms)
        try:
            result = use(*reader.read(ms, size))
        except BaseException:
            reader.close()
            raise
        _give(reader)
        return result
    except PaintStoreError:
        raise
    except Exception as exc:
        why = tr('仿制图章的源素材读不了：{path}（{reason}）', path=file.path, reason=tr(str(exc)))
        with _lock:
            _broken[file.id] = time.monotonic(), why
        raise PaintStoreError('corrupt', why) from exc


def frame_pixels(row, ms, size) -> bytes:
    """The source's picture at media time ``ms``, fitted to ``size``: B, G, R, A. Decodes; not for the GUI thread."""
    return _with_frame(locate(row), _moment(ms), tuple(size), lambda _name, _begins, _ends, pixels: pixels())


# ---------------------------------------------------------------- in the kernel

def _register(name, width, height, data) -> None:
    kernel = kernel_with('clone')
    with _lock:
        _use().keys.add(name)
        if name in _held and kernel.picture_registered(name):
            _held.move_to_end(name)
            return
        used = set().union(*(use.keys for use in _uses))
        spare, room = [], sum(_held.values()) + len(data) - BUDGET
        for other, size in _held.items():
            if room <= 0:
                break
            if other not in used:
                spare.append(other)
                room -= size
        if spare:
            _drop(kernel, spare)
        try:
            kernel.register_picture(name, width, height, data)
        except ValueError as exc:
            raise PaintStoreError('memory', tr('这一帧里仿制图章的来源画面太多，内存放不下（{reason}）', reason=str(exc))) from exc
        _held[name] = len(data)


def _drop(kernel, names) -> None:
    kernel.forget_pictures(names)
    for name in names:
        _held.pop(name, None)
    for key, rows in list(_frames.items()):
        for name in names:
            rows.pop(name, None)
        if _last.get(key) not in rows:
            _last.pop(key, None)
        if not rows:
            del _frames[key]


def _has(name) -> bool:
    """Whether the kernel has the picture; it is this thread's from now on."""
    with _lock:
        if name not in _held or not kernel_with('clone').picture_registered(name):
            return False
        _held.move_to_end(name)
        _use().keys.add(name)
        return True


def still(sha) -> str:
    """The kernel's name of a locked source."""
    if not _has(sha):
        _register(sha, *still_pixels(sha))
    return sha


def _load(file, ms, size) -> str:
    """Decodes a frame and hands it to the kernel."""
    key = file.id, size

    def hand_over(number, begins, ends, pixels):
        name = f'{file.id}:{size[0]}x{size[1]}:{number}'
        if not _has(name):
            _register(name, *size, pixels())
        with _lock:
            _frames.setdefault(key, {})[name] = begins, ends
            _last[key] = name
        return name
    return _with_frame(file, ms, size, hand_over)


def frame(row, ms, size, rate=1.) -> str | None:
    """The kernel's name of the source's picture at media time ``ms``; on the watched GUI thread maybe an
    earlier one, or None (see the top)."""
    file, ms, size = locate(row), _moment(ms, rate), tuple(size)
    key = file.id, size
    with _lock:
        found = next((name for name, (begins, ends) in _frames.get(key, {}).items() if begins <= ms < ends), None)
    if found is not None and _has(found):
        with _lock:
            _last[key] = found
        return found
    if _waits():
        return _load(file, ms, size)
    _check(file)
    with _lock:
        _asked[key] = file, ms, size
        last = _last.get(key)
    _work()
    _use().stood_in = True
    return last if last is not None and _has(last) else None


def _work() -> None:
    global _worker
    with _lock:
        if _worker is not None:
            return
        _worker = threading.Thread(target=_answer, name='paint-sources', daemon=True)
        _worker.start()


def _answer() -> None:
    global _worker
    while True:
        with _lock:
            if not _asked:
                _worker = None
                return
            _key, (file, ms, size) = _asked.popitem(last=False)
        use = _use()
        use.keys.clear()
        try:
            _load(file, ms, size)
        except Exception as exc:            # whoever draws next says it
            if not isinstance(exc, PaintStoreError):
                _log.exception('仿制图章的源素材没有读到')
        told = _watcher[1]() if _watcher is not None else None
        if told is not None:
            try:
                told()
            except RuntimeError:        # its window has been closed meanwhile
                unwatch(told)


# ---------------------------------------------------------------- for paint_store

def begin() -> None:
    """This thread starts describing a picture: what it used before may go."""
    use = _use()
    use.keys, use.stood_in = set(), False


def picture_of(layer, stroke, source_ms) -> str | None:
    """The kernel's name of what a clone stroke copies from at ``source_ms``; None (and ``stood_in``) when it
    cannot be had now. Raises inside ``exact()`` instead."""
    source = stroke['source']
    try:
        if 'still' in source:
            return still(source['still'])
        row = layer['doc'].get('media', {}).get(source['media'])
        if row is None:
            raise PaintStoreError('missing', '画笔图层里没有这支仿制图章的源素材')
        return frame(row, cp.media_ms(source, source_ms), source.get('fit_size') or layer['doc']['size'], source['rate'])
    except PaintStoreError as exc:
        use = _use()
        if use.exact:
            raise
        use.stood_in = True
        if str(exc) not in _warned:
            _warned.add(str(exc))
            _log.warning('%s；预览里先不画这一笔，导出会停下来说明', exc)
        return None


# ---------------------------------------------------------------- choosing a source

def capture(row, ms, size) -> dict:
    """锁定源时间: the SOURCE for the file's picture at media time ``ms``, stored beside the strokes. Decodes and
    writes a PNG: for a worker."""
    return dict(still=put_still(*size, frame_pixels(row, ms, size)))


def capture_layer(effects, source_ms, size) -> dict:
    """The same for a shape, text or paint layer: its picture at ``source_ms`` as it is now."""
    from . import content_layer
    width, height = size
    drawn, _receipt = content_layer.frame_bytes(((width, height, bytes(width * height * 4)), {}), effects, source_ms)
    return dict(still=put_still(width, height, bytes(drawn[2])))


def forget() -> None:
    """Drops everything kept in memory (tests, a rebuilt kernel)."""
    with _lock:
        _asked.clear()
        readers, _idle[:] = list(_idle), []
        names = list(_held)
        for cache in (_held, _frames, _last, _files, _broken, _moved, _warned):
            cache.clear()
        for use in _uses:
            use.keys = set()
    for reader in readers:
        reader.close()
    if names:
        try:
            kernel_with('clone').forget_pictures(names)
        except RuntimeError:
            pass
