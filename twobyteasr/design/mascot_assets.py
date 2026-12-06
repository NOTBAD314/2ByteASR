"""Decode/scale the authored PNG rig off the GUI; publish bounded pixmaps on it."""
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import MappingProxyType

from PySide6.QtCore import QObject, QPointF, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QApplication

MAX_BYTES = 24 * 1024 * 1024
# Chat card, tutorial, save and recovery questions, loading pages: a few sizes at once, each well
# under a megabyte at normal zoom, so the prepared ones stay instead of being prepared again.
MAX_SIZES = 8
QUIET_WAIT_S = 2.0
MAX_FAILED_SIZES = 16
SOURCE_CACHE_BYTES = 32 * 1024 * 1024
UPLOAD_BUDGET_S = 0.002


@dataclass(frozen=True)
class MascotLayerSet:
    key: tuple[int, float]
    images: MappingProxyType
    offsets: MappingProxyType
    size: int
    layers: tuple


def _wait_for_quiet(until: float) -> None:
    """Hold the next layer while a dialog or page motion plays (at most until ``until``).

    2026-11-20 (user: the settings open at a low frame rate): decoding and scaling one layer is a
    single Qt call of tens of milliseconds that keeps Python's lock, so the GUI thread could not
    run the motion's frames; opened during a start, the settings stood still for 350 ms while
    her layers were prepared for the window's bunny. Nothing waits on these pictures."""
    try:
        from .transitions import motion_playing
        while time.monotonic() < until and motion_playing():
            time.sleep(0.02)
    except Exception:  # noqa: BLE001 - preparation goes on regardless
        return


class MascotAssets(QObject):
    decoded = Signal(object)
    ready = Signal(object)

    def __init__(self, app):
        super().__init__(app)
        from .bunny_mascot import mascot_root
        self.root = mascot_root()
        try:
            self.rig = json.loads((self.root / 'rig.json').read_text('utf8'))
        except (OSError, ValueError):
            self.rig = None
        self.cache = OrderedDict()
        self.pending = {}
        self.uploads = OrderedDict()
        self._warm_queue = OrderedDict()
        self.failed = OrderedDict()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix='mascot-assets')
        self._closed = threading.Event()
        self._source_images = OrderedDict()
        self._source_bytes = 0
        self._source_bounds = None
        self.bytes = 0
        self._upload_timer = QTimer(self)
        self._upload_timer.setSingleShot(True)
        self._upload_timer.setInterval(8)
        self._upload_timer.timeout.connect(self._upload_slice)
        self._warm_timer = QTimer(self)
        self._warm_timer.setSingleShot(True)
        self._warm_timer.setInterval(100)
        self._warm_timer.timeout.connect(self._warm_next)
        self._release_timer = QTimer(self)
        self._release_timer.setSingleShot(True)
        self._release_timer.setInterval(750)
        self._release_timer.timeout.connect(self._release_idle_sources)
        self.decoded.connect(self.commit, Qt.ConnectionType.QueuedConnection)
        app.aboutToQuit.connect(self.close)

    def close(self):
        if self._closed.is_set():
            return
        self._closed.set()
        self._upload_timer.stop()
        self._warm_timer.stop()
        self._release_timer.stop()
        self.pending.clear()
        self.uploads.clear()
        self._warm_queue.clear()
        # All source-image access, including destruction, belongs to this
        # serial worker. Already queued jobs observe _closed before decoding.
        self.executor.submit(self._clear_sources)
        self.executor.shutdown(wait=False)

    def _clear_sources(self):
        self._source_images.clear()
        self._source_bytes = 0

    def _release_idle_sources(self):
        if not self.pending and not self._closed.is_set():
            self.executor.submit(self._clear_sources)

    def queue_prewarm(self, heights, ratio):
        for height in heights:
            key = (int(height), float(ratio))
            if key not in self.cache and key not in self.pending:
                self._warm_queue[key] = None
                if len(self._warm_queue) > MAX_SIZES:
                    self._warm_queue.popitem(last=False)
        self._schedule_prewarm()

    def _schedule_prewarm(self):
        # The first actor requests the exact size for its current screen.
        # Speculative sizes wait for that atlas and the actual widget requests.
        if (not self.pending and self._warm_queue and not self._closed.is_set()
                and not self._warm_timer.isActive()):
            self._warm_timer.start(100 if self.cache else 350)

    def _warm_next(self):
        if self._warm_queue and not self.pending and not self._closed.is_set():
            from .transitions import motion_playing
            if motion_playing():
                self._schedule_prewarm()
                return
            key, _ = self._warm_queue.popitem(last=False)
            self.request(*key)
            self._schedule_prewarm()

    def _source_image(self, name):
        # Accessed by the one decode worker. Scaled atlases share decoded,
        # premultiplied source images without sharing mutable output buffers.
        cached = self._source_images.get(name)
        if cached is not None:
            self._source_images.move_to_end(name)
            return cached
        if self._source_bounds is None:
            manifest = json.loads((self.root / 'alpha-bounds.json').read_text('utf8'))
            self._source_bounds = manifest.get('images', {})
        data = (self.root / name).read_bytes()
        source = QImage.fromData(data)
        if source.isNull():
            raise ValueError('Invalid mascot image: ' + name)
        source = source.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        entry = self._source_bounds.get(name)
        box = entry['box'] if entry and hashlib.sha256(data).hexdigest() == entry['sha256'] else None
        size = source.sizeInBytes()
        if size <= SOURCE_CACHE_BYTES:
            while self._source_images and self._source_bytes + size > SOURCE_CACHE_BYTES:
                _, (old, _) = self._source_images.popitem(last=False)
                self._source_bytes -= old.sizeInBytes()
            self._source_images[name] = (source, box)
            self._source_bytes += size
        return source, box

    def _decode_atlas(self, key):
        from .mascot_atlas_file import load_prepared, scale_layer
        height, ratio = key
        prepared = load_prepared(self.root, self.rig, height, ratio, MAX_BYTES)
        if prepared is not None:
            return prepared
        images, offsets = {}, {}
        factor = height / self.rig['trim'][3] * ratio
        quiet_until = time.monotonic() + QUIET_WAIT_S
        for layer in self.rig['layers']:
            for name in (layer.get('img'), layer.get('mask')):
                if not name or name in images:
                    continue
                if self._closed.is_set():
                    return None
                _wait_for_quiet(quiet_until)
                source, box = self._source_image(name)
                image, left, top = scale_layer(source, box, factor)
                image.setDevicePixelRatio(ratio)
                images[name] = image
                offsets[name] = (left / ratio, top / ratio)
        return images, offsets

    def request(self, height, ratio):
        key = (int(height), float(ratio))
        self._warm_queue.pop(key, None)
        if key in self.cache:
            self.cache.move_to_end(key)
        elif (not self._closed.is_set() and key not in self.pending and key not in self.failed and self.rig is not None
              and len(self.pending) < 4):
            self._release_timer.stop()
            generation = self.pending[key] = object()
            def decode():
                images, offsets = {}, {}
                error = ''
                try:
                    decoded = self._decode_atlas(key)
                    if decoded is None:
                        return
                    images, offsets = decoded
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    error = str(exc)
                try:
                    self.decoded.emit((key, generation, images, offsets, error))
                except RuntimeError:
                    pass  # Application already closed; no callback outlives Qt.
            self.executor.submit(decode)
        return key

    @Slot(object)
    def commit(self, result):
        key, generation, images, offsets, error = result
        if self.pending.get(key) is not generation or key in self.uploads:
            return
        if error:
            self._finish_upload(key, failed=True)
            import logging
            logging.getLogger(__name__).warning('Mascot preparation: %s', error)
            return
        size = sum(image.sizeInBytes() for image in images.values())
        required = {name for layer in self.rig['layers'] for name in (layer.get('img'), layer.get('mask')) if name}
        if size > MAX_BYTES or images.keys() != required or offsets.keys() != required:
            self._finish_upload(key, failed=True)
            return
        self.uploads[key] = (generation, iter(images.items()), offsets, size, {})
        if not self._upload_timer.isActive():
            self._upload_slice()

    def _upload_slice(self):
        deadline = time.perf_counter() + UPLOAD_BUDGET_S
        while self.uploads:
            key = next(iter(self.uploads))
            generation, images, offsets, size, pixmaps = self.uploads[key]
            if self.pending.get(key) is not generation:
                del self.uploads[key]
                continue
            layer = next(images, None)
            if layer is None:
                self._publish(key, pixmaps, offsets, size)
                self._finish_upload(key)
            else:
                name, image = layer
                pixmap = QPixmap.fromImage(image)
                if pixmap.isNull():
                    self._finish_upload(key, failed=True)
                else:
                    pixmaps[name] = pixmap
            if time.perf_counter() >= deadline:
                if self.uploads:
                    self._upload_timer.start()
                return

    def _finish_upload(self, key, *, failed=False):
        self.uploads.pop(key, None)
        self.pending.pop(key, None)
        if failed:
            self.failed[key] = None
            if len(self.failed) > MAX_FAILED_SIZES:
                self.failed.popitem(last=False)
        self.ready.emit(key)
        self._schedule_prewarm()
        if not self.pending and not self._closed.is_set():
            self._release_timer.start()

    def _publish(self, key, pixmaps, offsets, size):
        while self.cache and (len(self.cache) >= MAX_SIZES or self.bytes+size > MAX_BYTES):
            _, previous = self.cache.popitem(last=False)
            self.bytes -= previous.size
        from .bunny_physics import DEPTH, LAYER_PART
        scale = key[0] / self.rig["trim"][3]
        positions = {name: QPointF(*offset) for name, offset in offsets.items()}
        layers = []
        for layer in self.rig["layers"]:
            name = layer["name"]
            role = layer.get("role") or ""
            at = QPointF(layer["shift"][0] * scale, layer["shift"][1] * scale) + positions[layer["img"]]
            pivot = QPointF(layer["pivot"][0] * scale, layer["pivot"][1] * scale)
            part = LAYER_PART.get(name)
            joint = QPointF(part.pivot[0] * scale, part.pivot[1] * scale) if part else None
            layers.append((layer, name, role, role.partition(":")[0], pixmaps[layer["img"]],
                           at, pivot, part, joint, DEPTH.get(name, 0.0)))
        self.cache[key] = MascotLayerSet(key, MappingProxyType(pixmaps),
                                         MappingProxyType(positions), size, tuple(layers))
        self.bytes += size


def prewarm(heights, ratio):
    """Start preparing her layers for these heights in the background (nothing waits for it)."""
    provider().queue_prewarm(heights, ratio)


def provider():
    app = QApplication.instance()
    from .bunny_mascot import mascot_root
    if not hasattr(app, '_mascot_assets') or app._mascot_assets.root != mascot_root():
        app._mascot_assets = MascotAssets(app)
    return app._mascot_assets
