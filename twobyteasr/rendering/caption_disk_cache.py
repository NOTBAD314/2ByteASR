"""Disposable, content-addressed static caption frames, used only on workers."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import time
import uuid

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QImage, QPainter

from ..system.cache_identity import checksum, digest_file


def _restore_frame(image, metadata, expected_size):
    if image.isNull():
        return None
    size = metadata.get('size')
    if expected_size is not None and size != list(expected_size):
        return None
    crop = metadata.get('crop')
    if crop is None:
        return image if size == [image.width(), image.height()] else None
    # The scene's dimensions are trusted, not the values in the cache file.
    if expected_size is None:
        return None
    bounds = QRect(*crop)
    if bounds.size() != image.size() or not QRect(0, 0, *expected_size).contains(bounds):
        return None
    canvas = QImage(QSize(*expected_size), QImage.Format_ARGB32_Premultiplied)
    if canvas.isNull():
        return None
    canvas.fill(Qt.GlobalColor.transparent)
    painter = QPainter(canvas)
    painter.setCompositionMode(QPainter.CompositionMode_Source)
    painter.drawImage(bounds.topLeft(), image)
    painter.end()
    return canvas


class CaptionDiskCache:
    SCHEMA = 'static-caption-scene-v1'
    MAX_BYTES = 512 * 1024 * 1024
    MAX_ENTRIES = 8192

    def __init__(self, root=None, *, max_bytes=MAX_BYTES, max_entries=MAX_ENTRIES):
        if root is None:
            from ..projects.studio_project import studio_data_root
            root = studio_data_root() / 'caption-scene-cache'
        self.root = Path(root)
        self.max_bytes, self.max_entries = max_bytes, max_entries
        self.entries = None
        self.hits = self.misses = self.writes = self.evictions = self.errors = 0

    @classmethod
    def key(cls, dependencies, *, renderer_version=None):
        from .advanced_live_renderer import LIVE_RENDERER_VERSION
        return hashlib.sha256(repr((cls.SCHEMA, renderer_version or LIVE_RENDERER_VERSION, dependencies)).encode('utf-8')).hexdigest()

    @classmethod
    def compatible_keys(cls, dependencies, *, renderer_version):
        from .advanced_live_renderer import LIVE_RENDERER_VERSION, LEGACY_LIVE_RENDERER_VERSION
        primary = cls.key(dependencies, renderer_version=renderer_version)
        if renderer_version == 'qt-live-v7-affine-line-loop':
            # These two published contracts are identical for legacy pixels.
            return (primary, cls.key(dependencies, renderer_version='qt-live-v8-effect-paints'))
        return (primary,)

    def _scan(self):
        if self.entries is not None:
            return
        self.entries = {}
        self.root.mkdir(parents=True, exist_ok=True)
        for path in self.root.glob('*.png'):
            if len(path.stem) != 64 or any(c not in '0123456789abcdef' for c in path.stem) or path.is_symlink():
                continue
            try:
                meta = path.with_suffix('.json')
                info = path.stat()
                self.entries[path.stem] = (info.st_mtime, info.st_size + meta.stat().st_size)
            except OSError:
                continue
        self._trim()

    def _trim(self):
        size = sum(item[1] for item in self.entries.values())
        for key, (_, weight) in sorted(self.entries.items(), key=lambda row: row[1][0]):
            if size <= self.max_bytes and len(self.entries) <= self.max_entries:
                break
            for suffix in ('.png', '.json'):
                try:(self.root / (key+suffix)).unlink(missing_ok=True)
                except OSError:pass
            size -= weight
            self.entries.pop(key, None)
            self.evictions += 1

    def get(self, key, *, expected_size=None):
        try:
            self._scan()
            if key in self.entries:
                meta = json.loads((self.root / (key+'.json')).read_text('utf-8'))
                image = None
                if (isinstance(meta, dict) and meta.get('schema') == self.SCHEMA
                        and meta.get('key') == key and meta.pop('proof', None) == checksum(meta)):
                    # Verify the same bytes we decode, including the crop and row association.
                    raw = (self.root / (key+'.png')).read_bytes()
                    if hashlib.sha256(raw).hexdigest() == meta.get('sha256'):
                        image = _restore_frame(QImage.fromData(raw, 'PNG'), meta, expected_size)
                if image is not None:
                    self.hits += 1
                    now = time.time()
                    self.entries[key] = (now, self.entries[key][1])
                    os.utime(self.root / (key+'.png'), (now, now))
                    return image.convertToFormat(QImage.Format_ARGB32_Premultiplied), meta['rows']
        except (OSError, ValueError, KeyError, TypeError, OverflowError, RecursionError):
            self.errors += 1
        self.misses += 1
        return None

    def put(self, key, image, rows, *, bounds=None):
        temporary = self.root / (key+'.'+uuid.uuid4().hex+'.tmp')
        metadata = temporary.with_suffix('.json.tmp')
        try:
            self._scan()
            payload = dict(schema=self.SCHEMA, size=[image.width(), image.height()], rows=rows)
            disk_image = image
            if bounds is not None:
                crop = QRect(*bounds)
                if not crop.isEmpty() and crop != image.rect() and image.rect().contains(crop):
                    disk_image = image.copy(crop)
                    payload['crop'] = list(bounds)
            if not disk_image.save(str(temporary), 'PNG'):
                return
            payload.update(key=key, sha256=digest_file(temporary))
            payload['proof'] = checksum(payload)
            metadata.write_text(json.dumps(payload, ensure_ascii=False, separators=(',', ':')), 'utf-8')
            weight = temporary.stat().st_size + metadata.stat().st_size
            if weight > self.max_bytes:
                return
            os.replace(temporary, self.root / (key+'.png'))
            os.replace(metadata, self.root / (key+'.json'))
            self.entries[key] = (time.time(), weight)
            self.writes += 1
            self._trim()
        except (OSError, ValueError, TypeError, OverflowError):
            self.errors += 1  # Cache failure never fails the current frame.
        finally:
            for path in (temporary, metadata):
                try:path.unlink(missing_ok=True)
                except OSError:pass

    def stats(self):
        return dict(hits=self.hits, misses=self.misses, writes=self.writes, evictions=self.evictions,
                    errors=self.errors, entries=len(self.entries or {}),
                    bytes=sum(row[1] for row in (self.entries or {}).values()),
                    budget_bytes=self.max_bytes, max_entries=self.max_entries)
