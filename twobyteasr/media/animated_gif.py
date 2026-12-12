"""Recoverable, bounded GIF frames. No playback clock and no Qt dependency.

Pillow performs GIF local-frame/disposal composition sequentially once in the
ingest worker. Composed RGBA PNGs and original delays live in an atomic SQLite
cache; readers load only demanded frames, with a byte-bounded LRU.
"""
from __future__ import annotations
from bisect import bisect_right
from collections import OrderedDict
from contextlib import closing
import hashlib
import io
import json
from math import gcd
import os
from pathlib import Path
import sqlite3

from ..storage.sqlite_paths import read_only_uri
import threading
import time
import uuid

SCHEMA = 1
MEMORY_BYTES = 16 * 1024 * 1024
DISK_BYTES = 1024 * 1024 * 1024
MAX_ASSET_BYTES = 512 * 1024 * 1024
MAX_FRAME_PIXELS = 16_777_216
_build_lock = threading.Lock()


# 2026-11-18 (user: adding pictures should be as easy as in Premiere / 剪映):
# a still picture is a one-frame animation. It rides the GIF path everywhere
# (preview frames, export, no audio lane, right edge drags longer), so the
# callers ask ``is_frame_image`` instead of comparing the suffix with ".gif".
STILL_IMAGE_SUFFIXES = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
FRAME_IMAGE_SUFFIXES = ('.gif',) + STILL_IMAGE_SUFFIXES
STILL_IMAGE_DURATION_MS = 5000   # length of a picture when first placed
STILL_IMAGE_FPS = 30.
STILL_IMAGE_MAX_SIDE = 4096      # larger photos are scaled down once, on import
_FRAME_FORMATS = {'GIF', 'PNG', 'JPEG', 'MPO', 'WEBP', 'BMP'}


def is_gif(path):
    return str(path).lower().endswith('.gif')


def is_still_image(path):
    return str(path).lower().endswith(STILL_IMAGE_SUFFIXES)


def is_one_picture(path, duration_ms, fps=None):
    """A picture file with a single frame (``prepare_gif`` gives it ``STILL_IMAGE_DURATION_MS``), not an
    animated WebP: playback holds its one frame for as long as the clip is, like a colour matte."""
    return (is_still_image(path) and int(duration_ms or 0) == STILL_IMAGE_DURATION_MS
            and (not fps or abs(float(fps) - STILL_IMAGE_FPS) < 1e-6))


def is_frame_image(path):
    """A GIF or a picture: frames come from this module, never from a video decoder."""
    return str(path).lower().endswith(FRAME_IMAGE_SUFFIXES)


def sampling_fps(metadata):
    """A frame lattice preserving every GIF delay boundary, not average FPS."""
    durations = metadata['frame_durations_ms']
    if len(durations) == 1 and int(durations[0]) >= 1000:
        return STILL_IMAGE_FPS   # a picture has no delays to preserve
    step = 0
    for duration in durations:
        step = gcd(step, int(duration))
    return 1000. / max(10, step)


def _cancel(cancelled):
    if cancelled and cancelled():
        raise InterruptedError('GIF 解析已取消')


def _root():
    from ..runtime_paths import user_data_root
    return user_data_root() / 'SubtitleStudioPreview' / 'cache' / 'animated-gif-v1'


def _identity(source):
    stat = source.stat()
    return dict(path=str(source), size=stat.st_size, mtime_ns=stat.st_mtime_ns, schema=SCHEMA)


def _manifest(path):
    with closing(sqlite3.connect(read_only_uri(path), uri=True)) as db:
        data = json.loads(db.execute('select json from metadata').fetchone()[0])
        if db.execute('select count(*) from frames').fetchone()[0] != data['frame_count']:
            raise ValueError('GIF 帧缓存不完整')
        return data


def prepare_gif(path, *, cancelled=None):
    """Background-only on a cache miss; no decoded animation is held in RAM."""
    from PIL import Image
    source = Path(path).resolve()
    identity = _identity(source)
    key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    root = _root()
    target = root / f'{key}.sqlite'
    _cancel(cancelled)
    # SQLite commit + replace publishes only complete animations. Multiple
    # processes may build the same identity; each owns its temporary file.
    with _build_lock:
        if target.is_file():
            try:
                data = _manifest(target)
                if data['identity'] == identity:
                    return target, data
            except (OSError, sqlite3.Error, ValueError, KeyError, TypeError):
                pass
        root.mkdir(parents=True, exist_ok=True)
        temporary = root / f'{key}.{uuid.uuid4().hex}.building'
        started = time.perf_counter()
        try:
            with Image.open(source) as gif, closing(sqlite3.connect(temporary)) as db:
                picture = not is_gif(source)
                if gif.format != 'GIF' if not picture else gif.format not in _FRAME_FORMATS:
                    raise ValueError('文件内容不是有效图片' if picture else '文件内容不是有效 GIF')
                # Photos are often larger than 16 MP; they are scaled to the
                # 4K box below instead of being refused.
                if not picture and gif.width * gif.height > MAX_FRAME_PIXELS:
                    raise ValueError('GIF 单帧超过 1600 万像素，请先缩小素材尺寸')
                animated = not picture or gif.format in ('PNG', 'WEBP')
                loop = gif.info.get('loop')
                size = None
                db.execute('create table frames (id integer primary key, png blob not null)')
                db.execute('create table metadata (json text not null)')
                starts, durations, elapsed, stored = [], [], 0, 0
                index = 0
                while True:
                    _cancel(cancelled)
                    if index and not animated:
                        break  # e.g. a camera MPO: only its first picture
                    try:
                        gif.seek(index)
                    except EOFError:
                        break
                    # GIF delays are centiseconds. Missing/zero delays receive
                    # one explicit 100ms fallback, shared by every consumer.
                    duration = int(gif.info.get('duration') or 100)
                    duration = max(10, duration)
                    frame = gif
                    if picture and index == 0:
                        # Phone photos are stored sideways with a rotation tag.
                        from PIL import ImageOps
                        frame = ImageOps.exif_transpose(gif)
                    rgba = frame.convert('RGBA')
                    if picture and max(rgba.size) > STILL_IMAGE_MAX_SIDE:
                        rgba.thumbnail((STILL_IMAGE_MAX_SIDE, STILL_IMAGE_MAX_SIDE), Image.Resampling.LANCZOS)
                    size = size or rgba.size
                    buffer = io.BytesIO()
                    rgba.save(buffer, format='PNG', compress_level=1)
                    payload = buffer.getvalue()
                    stored += len(payload)
                    if stored > MAX_ASSET_BYTES or index >= 100_000:
                        raise ValueError('GIF 帧缓存超过 512 MB 或 10 万帧，请先缩小或裁短素材')
                    db.execute('insert into frames values (?, ?)', (index, payload))
                    starts.append(elapsed); durations.append(duration)
                    elapsed += duration
                    index += 1
                if not starts:
                    raise ValueError('GIF 没有可解码画面')
                if picture and index == 1:
                    # One frame: a still. It shows for as long as its clip is.
                    durations, elapsed = [STILL_IMAGE_DURATION_MS], STILL_IMAGE_DURATION_MS
                data = dict(identity=identity, width=size[0], height=size[1],
                    frame_starts_ms=starts, frame_durations_ms=durations, duration_ms=elapsed,
                    frame_count=index, loop=loop, compressed_bytes=stored,
                    preparation_ms=round((time.perf_counter()-started)*1000, 2))
                db.execute('insert into metadata values (?)', (json.dumps(data),))
                db.commit()
            _cancel(cancelled)
            if _identity(source) != identity:
                raise ValueError('GIF 在解析期间发生变化，请重新导入')
            try:
                os.replace(temporary, target)
            except PermissionError:
                # An identical complete cache can already be open on Windows.
                if not target.is_file() or _manifest(target)['identity'] != identity:
                    raise
            _prune(root, target)
            return target, data
        finally:
            temporary.unlink(missing_ok=True)


def _prune(root, keep):
    files = []
    for path in root.glob('*.sqlite'):
        try:
            stat = path.stat()
            files.append((stat.st_mtime_ns, stat.st_size, path))
        except OSError:
            continue  # Another cache builder may already have evicted it.
    files.sort(reverse=True)
    used = keep.stat().st_size
    for _modified, size, item in files:
        if item == keep:
            continue
        if used + size > DISK_BYTES:
            try:
                item.unlink()
            except OSError:
                pass  # Active SQLite readers retain their cache on Windows.
        else:
            used += size


class GifFrames:
    def __init__(self, path, *, cancelled=None, memory_bytes=MEMORY_BYTES):
        self.source_path = str(Path(path).resolve())
        self.cache_path, self.metadata = prepare_gif(path, cancelled=cancelled)
        # Export opens the reader on one thread and reads its frames on another (2026-12-09: a picture
        # above the main video failed the export with "SQLite objects created in a thread ..."); the
        # lock keeps the read-only connection and the frame cache to one reader at a time.
        self.db = sqlite3.connect(read_only_uri(self.cache_path), uri=True, check_same_thread=False)
        self.lock = threading.Lock()
        self.cache = OrderedDict()
        self.memory_bytes = max(0, int(memory_bytes))
        self.cached_bytes = self.loads = 0

    def frame_at(self, source_ms, max_size=None):
        """Return BGRA pixels, unwrapped start/end and frame id for a demand."""
        meta = self.metadata
        source_ms = max(0., float(source_ms))
        cycle = int(source_ms // meta['duration_ms'])
        local = source_ms % meta['duration_ms']
        index = max(0, bisect_right(meta['frame_starts_ms'], local)-1)
        width, height = meta['width'], meta['height']
        if max_size:
            scale = min(1., max_size[0]/width, max_size[1]/height)
            width, height = max(1, round(width*scale)), max(1, round(height*scale))
        key = (index, width, height)
        with self.lock:
            pixels = self._pixels(key)
        start = cycle*meta['duration_ms'] + meta['frame_starts_ms'][index]
        return (width, height, pixels), start, start+meta['frame_durations_ms'][index], index

    def _pixels(self, key):
        from PIL import Image
        index, width, height = key
        pixels = self.cache.get(key)
        if pixels is None:
            row = self.db.execute('select png from frames where id=?', (index,)).fetchone()
            if row is None:
                raise ValueError('GIF 帧缓存损坏，请重新导入素材以重建')
            with Image.open(io.BytesIO(row[0])) as image:
                image = image.convert('RGBA')
                if image.size != (width, height):
                    image = image.resize((width, height), Image.Resampling.LANCZOS)
                pixels = image.tobytes('raw', 'BGRA')
            self.loads += 1
            if len(pixels) <= self.memory_bytes:
                while self.cache and self.cached_bytes + len(pixels) > self.memory_bytes:
                    _, old = self.cache.popitem(last=False)
                    self.cached_bytes -= len(old)
                self.cache[key] = pixels
                self.cached_bytes += len(pixels)
        else:
            self.cache.move_to_end(key)
        return pixels

    def close(self):
        with self.lock:
            self.cache.clear()
            self.cached_bytes = 0
            self.db.close()
